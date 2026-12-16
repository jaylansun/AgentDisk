"""Bounded extractive overview. No model, network access or transcript persistence."""

from datetime import datetime
import io
import json
import re


# Read both ends of a large plain record. Never seek to the end of a compressed
# stream (which would silently expand the entire transcript).
SEED = 32 * 1024
WINDOW = 512 * 1024
MAX_LINE = 256 * 1024
MAX_EVENTS = 5000
IGNORED = ("# agents.md instructions", "<environment_context", "<instructions", "<system-reminder",
           "<local-command-", "<command-name", "<command-message", "<turn_aborted", "<task-notification",
           "<subagent_notification", "<send_user_message", "<image", "<user_instructions", "<system>",
           "<developer_instructions", "<app-context", "<permissions instructions", "<collaboration_mode",
           "<user_message>", "side conversation boundary", "<side_conversation", "this session is being continued from a previous conversation")
SENSITIVE = re.compile(
    r"(?i)(?:bearer\s+[^\s]+|(?:api[_ -]?key|token|password|passwd|secret|authorization|密码|密钥|令牌)"
    r"\s*['\"]?\s*(?:[=:：]|是)\s*.*|(?:sk-|gh[pousr]_|github_pat_|AKIA)[a-zA-Z0-9_.-]{8,}"
    r"|[A-Za-z0-9_+/=-]{48,}|https?://\S+|(?<![\w.+-])[\w.+-]{1,100}@[\w.-]{1,200}\.\w{1,30}|/(?:Users|home)/[^\s]+)"
)


BOUNDARY = re.compile(r"^[#>*\-\s]*(?:<[^>\n]{1,60}>\s*)?side conversation boundary\b", re.I)


def timestamp(value):
    """Accept ISO dates with a zone and Unix seconds/milliseconds. Never invent a timezone."""
    if isinstance(value, str):
        try:
            date = datetime.fromisoformat(value.replace("Z", "+00:00"))
            value = date.timestamp() if date.tzinfo else 0
        except (OverflowError, OSError, ValueError):
            return 0
    if type(value) not in (int, float):
        return 0
    if 100000000000 <= value < 10000000000000:
        value /= 1000
    return value if 946684800 <= value < 4102444800 else 0


def native_title(value):
    """Keep the actual title's spelling and punctuation. Reject embedded instructions and obvious secrets."""
    if not isinstance(value, str) or len(value) > 4096:
        return ""
    text = " ".join("".join(c if c.isprintable() else " " for c in value).split())
    if text.lower().startswith("# files mentioned by the user:"):
        return short(clean(value), 120)
    if (text.lower().startswith(IGNORED)
            or BOUNDARY.match(text) or "-----BEGIN " in text or "-----END " in text):
        return ""
    text = SENSITIVE.sub("〔已隐藏〕", text).strip()
    return short(text, 180) if text != "〔已隐藏〕" else ""


def clean(value):
    """Discard scaffolding and obvious secrets. A summary is still private."""
    if not isinstance(value, str):
        return ""
    value = value[:4096].strip()
    if value.lower().startswith("# files mentioned by the user:"):
        value = value.partition("## My request:")[2].strip()
    if value.lower().startswith(IGNORED) or BOUNDARY.match(value) or "-----BEGIN " in value or "-----END " in value:
        return ""
    value = value.split("\n<image", 1)[0].split("\n<environment_context", 1)[0].split("```", 1)[0]
    value = re.sub(r"\[([^]\n]{1,150})\]\([^\n)]*\)", r"\1", value)
    value = re.sub(r"^[#*>\s-]+", "", value.replace("**", ""))
    value = " ".join("".join(c if c.isprintable() else " " for c in value).split())
    value = SENSITIVE.sub("〔已隐藏〕", value).strip()
    return value if value != "〔已隐藏〕" else ""


def short(text, limit):
    if len(text) <= limit:
        return text
    return text[:limit-1].rstrip() + "…"


def content_text(content, expected):
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return ""
    # Never concatenate tool results, images, reasoning or untyped blocks.
    return "\n".join(x["text"] for x in content[:24]
                     if isinstance(x, dict) and x.get("type") == expected and isinstance(x.get("text"), str))


def message(source, obj, uuid):
    if source == "codex":
        p = obj.get("payload")
        if not isinstance(p, dict):
            return
        t = obj.get("type")
        if t == "session_meta" and p.get("id") and str(p["id"]).lower() != uuid:
            raise ValueError("unexpected thread")
        if p.get("phase") == "commentary":
            return
        if t == "event_msg":
            if p.get("type") == "user_message":
                return "user", p.get("message")
            if p.get("type") == "agent_message":
                return "assistant", p.get("message")
            if p.get("type") == "task_complete":
                return "assistant", p.get("last_agent_message")
        if t == "response_item" and p.get("type") == "message" and p.get("role") in ("user", "assistant"):
            return p["role"], content_text(p.get("content"), "input_text" if p["role"] == "user" else "output_text")
    if source == "claude" and not (obj.get("isMeta") or obj.get("isSidechain") or obj.get("isApiErrorMessage")):
        role, msg = obj.get("type"), obj.get("message")
        if role not in ("user", "assistant") or not isinstance(msg, dict) or msg.get("role", role) != role:
            return
        if obj.get("sessionId") and str(obj["sessionId"]).lower() != uuid:
            return
        blocks = msg.get("content")
        if isinstance(blocks, list) and any(isinstance(b, dict) and b.get("type") in ("tool_result", "tool_use")
                                            for b in blocks):
            return
        return role, content_text(blocks, "text")


class Brief:
    def __init__(self):
        self.first = self.latest = self.reply = ""
        self.partial = self.branched = False
        self.custom_title = self.ai_title = ""
        self.created = self.first_at = self.last_at = 0

    def add(self, source, uuid, buf, checkpoint):
        for i, line in enumerate(buf.split(b"\n", MAX_EVENTS)):
            if not i % 64:
                checkpoint()
            if not line or line.isspace():
                continue
            if i == MAX_EVENTS or len(line) > MAX_LINE:
                self.partial = True
                continue
            try:
                obj = json.loads(line)
            except (ValueError, RecursionError):
                self.partial = True
                continue
            if not isinstance(obj, dict):
                continue
            if (source == "claude" and obj.get("type") in ("custom-title", "ai-title")
                    and str(obj.get("sessionId", "")).lower() == uuid and not obj.get("isSidechain")):
                if obj["type"] == "custom-title":
                    self.custom_title = native_title(obj.get("customTitle"))
                else:
                    self.ai_title = native_title(obj.get("aiTitle"))
                continue
            if source == "codex" and obj.get("type") == "session_meta":
                meta = obj.get("payload")
                if isinstance(meta, dict) and str(meta.get("id", "")).lower() == uuid:
                    self.created = self.created or timestamp(meta.get("timestamp"))
            event = message(source, obj, uuid)
            if not event:
                continue
            role, raw = event
            if source == "codex" and isinstance(raw, str) and BOUNDARY.match(raw[:4096]):
                # A fork can carry the complete parent conversation before this marker.
                self.first = self.latest = self.reply = ""
                self.first_at = self.last_at = 0
                self.branched = True
                continue
            text = clean(raw)
            if not text:
                continue
            self.last_at = timestamp(obj.get("timestamp"))
            if role == "user":
                if not self.first:
                    self.first_at = self.last_at
                self.first = self.first or text
                self.latest = text
                self.reply = ""
            elif self.first:
                self.reply = text

    def result(self):
        if not self.first:
            return None
        # Recognizable task first. A short acknowledgement is a poor title.
        base = self.first if len(self.first) > 5 or len(self.latest) <= 5 else self.latest
        base = re.sub(r"^(?:你好[，,！! ]*)?(?:请你|麻烦你|请|帮我|帮忙)+\s*", "", base) or base
        title = re.split(r"[。\n？！!?]", base, maxsplit=1)[0] or base
        result = dict(title=short(title, 34), start=short(self.first, 125),
                      latest=short(self.latest, 125) if self.first != self.latest else "",
                      reply=short(self.reply, 160), partial=self.partial)
        # Excerpt boundaries are not session boundaries. Only date a complete
        # selection of messages and keep those dates separate from the index.
        if not self.partial:
            if self.first_at:
                result["firstAt"] = self.first_at
            if self.last_at and self.last_at >= self.first_at:
                result["lastAt"] = self.last_at
        return result


def sample(stream, compressed, size, brief, source, uuid, checkpoint):
    if compressed:
        try:
            from compression import zstd
        except ImportError:  # Python 3.13 and earlier
            from backports import zstd
        try:
            # Bound compressed input too, including streams of empty/skippable frames.
            encoded = io.BytesIO(stream.read(4 * WINDOW))
            with zstd.ZstdFile(encoded, options={zstd.DecompressionParameter.window_log_max: 23}) as reader:
                head = reader.read(2 * WINDOW + 1)
        except (zstd.ZstdError, EOFError) as error:
            raise ValueError("unreadable compressed transcript") from error
        if len(head) > 2 * WINDOW:
            brief.partial = True
            head = head.rpartition(b"\n")[0]
        brief.add(source, uuid, head, checkpoint)
    elif size <= 2 * SEED:
        brief.add(source, uuid, stream.read(size), checkpoint)
    else:
        # A complete first request and a recent exchange often fit in 64 KiB.
        # Only widen the windows for noisy transcripts. Never re-read the ends.
        head = stream.read(SEED)
        stream.seek(size - SEED)
        tail = stream.read(SEED)
        probe = Brief()
        probe.add(source, uuid, head.rpartition(b"\n")[0], checkpoint)
        previous = probe.latest
        probe.reply = ""
        probe.add(source, uuid, tail.partition(b"\n")[2], checkpoint)
        if previous and (probe.reply or probe.latest != previous):
            if probe.branched:
                brief.first = ""
                brief.branched = True
            brief.created = brief.created or probe.created
            brief.first = brief.first or probe.first
            brief.latest, brief.reply = probe.latest, probe.reply
            brief.custom_title = probe.custom_title or brief.custom_title
            brief.ai_title = probe.ai_title or brief.ai_title
            brief.partial = True
            return
        checkpoint()
        stream.seek(SEED)
        if size <= 2 * WINDOW:
            data = head + stream.read(size - 2 * SEED) + tail
            brief.add(source, uuid, data, checkpoint)
            return
        brief.partial = True
        head += stream.read(WINDOW - SEED)
        stream.seek(size - WINDOW)
        tail = stream.read(WINDOW - SEED) + tail
        brief.add(source, uuid, head.rpartition(b"\n")[0], checkpoint)
        brief.reply = ""
        brief.add(source, uuid, tail.partition(b"\n")[2], checkpoint)

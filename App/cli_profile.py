"""Isolated command-line profiles. No conversation, tool or project configuration."""

import json
import os
from pathlib import Path
import re
import stat
import tomllib
from urllib.parse import urlsplit
from urllib.request import getproxies

if __package__:
    from . import advisor
    from .storage import Unavailable
else:
    import advisor
    from storage import Unavailable


def local_proxy():
    """GUI launches may see a Mac loopback proxy only via SystemConfiguration."""
    proxies = getproxies()
    result = {}
    for scheme in ("http", "https"):
        try:
            endpoint = urlsplit(proxies.get(scheme, ""))
            if (endpoint.scheme in ("http", "https") and endpoint.hostname in ("localhost", "127.0.0.1", "::1")
                    and endpoint.port and not (endpoint.username or endpoint.password or endpoint.query
                                               or endpoint.fragment or endpoint.path not in ("", "/"))):
                result[scheme.upper() + "_PROXY"] = endpoint.geturl()
        except ValueError:
            continue
    if result:
        result["NO_PROXY"] = "localhost,127.0.0.1,::1"
    return result


def codex_options(directory):
    """Keep the model and OpenAI transport, never carry over hooks or endpoints."""
    path = directory / "config.toml"
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return []
    with os.fdopen(fd, "rb") as stream:
        meta = os.fstat(fd)
        if not stat.S_ISREG(meta.st_mode) or meta.st_uid != os.getuid() or meta.st_size > 1024 * 1024:
            raise Unavailable("无法核对 Codex 配置")
        try:
            config = tomllib.loads(stream.read(1024 * 1024 + 1).decode("utf-8"))
        except (ValueError, RecursionError):
            raise Unavailable("无法解析 Codex 本机配置") from None
    model = config.get("model")
    provider = config.get("model_provider", "openai")
    options = []
    if isinstance(model, str) and re.fullmatch(r"[a-zA-Z0-9_.-]{1,90}", model):
        options.append("model=" + json.dumps(model))
    if config.get("openai_base_url") or config.get("chatgpt_base_url"):
        raise Unavailable("独立分析不支持自定义服务地址，可在设置中切换分析方式")
    if provider != "openai":
        if not isinstance(provider, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,80}", provider):
            raise Unavailable("无法核对 Codex 提供方")
        profiles = config.get("model_providers")
        settings = profiles.get(provider) if isinstance(profiles, dict) else None
        if (not isinstance(settings, dict) or settings.get("requires_openai_auth") is not True
                or settings.get("wire_api", "responses") != "responses"
                or settings.keys() - {"name", "wire_api", "requires_openai_auth", "supports_websockets",
                                     "supports_standalone_web_search", "request_max_retries", "stream_max_retries",
                                     "stream_idle_timeout_ms", "websocket_connect_timeout_ms"}):
            raise Unavailable("该提供方需要额外配置，可在设置中切换分析方式")
        websockets = "true" if settings.get("supports_websockets") is True else "false"
        options.extend([
            'model_provider="agentdisk"',
            'model_providers.agentdisk={name="OpenAI",wire_api="responses",requires_openai_auth=true,'
            'supports_websockets=' + websockets + ',request_max_retries=0,stream_max_retries=0}',
        ])
    return options


def prepare(home, lookup, scratch):
    """Give the CLI its normal login without copying credentials into a profile."""
    codex = lookup["id"] == "codex"
    relative = ".codex" if codex else ".claude"
    user = home / relative
    if codex and home == Path.home() and os.environ.get("CODEX_HOME"):
        user = Path(os.environ["CODEX_HOME"]).expanduser().resolve()
    isolated = scratch / "home"
    config = isolated / relative
    config.mkdir(mode=0o700, parents=True)
    # Only the CLI opens the existing login. Never copy the profile, auth
    # data, AGENTS.md, skills, histories or the caller's environment.
    auth = user / ("auth.json" if codex else ".credentials.json")
    try:
        meta = auth.lstat()
    except FileNotFoundError:
        pass
    else:
        if not stat.S_ISREG(meta.st_mode) or meta.st_uid != os.getuid():
            raise Unavailable("无法核对本机登录文件")
        (config / auth.name).symlink_to(auth)
    env = advisor.environment(isolated, lookup["path"])
    env.update(local_proxy())
    env["TMPDIR"] = str(scratch)
    options = []
    if codex:
        env["CODEX_HOME"] = str(config)
        options = codex_options(user)
    else:
        env.update(CLAUDE_CODE_DISABLE_AUTO_MEMORY="1", CLAUDE_CODE_SKIP_PROMPT_HISTORY="1",
                   CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC="1")
    return env, options

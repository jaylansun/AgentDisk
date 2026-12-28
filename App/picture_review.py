"""A page-scoped picture review. Only decoded samples enable a manual selection."""

import os
import re
import secrets

if __package__:
    from .pictures import protection, task_map
    from .storage import Unavailable, checked_stream, identity, open_directory
    from .targets import FileInventory, Inspection, Target, verify_files
    from .thumbnails import MAX_INPUT, thumbnail
else:
    from pictures import protection, task_map
    from storage import Unavailable, checked_stream, identity, open_directory
    from targets import FileInventory, Inspection, Target, verify_files
    from thumbnails import MAX_INPUT, thumbnail


PAGE_SIZE = 12
CHANGED = "图片或位置已变化，请重新扫描"


def location(catalog, node):
    chain = catalog.ancestry(node)
    root = catalog.roots[chain[0]["root"]].path
    path = root.joinpath(*(node["name"] for node in chain[1:]))
    return path, tuple(node["fid"] for node in chain[:-1])


def verify_run(root, group, targets):
    """A new adjacent frame or an ambiguous ordinal means the run changed.
    Other tasks, exports or unrelated series can be active in the meantime.
    """
    folder = targets[0].path.parent
    names = {item.path.name for item in targets}
    prefix, suffix, first, last = group.pattern
    pattern = re.compile(re.escape(prefix) + r"([0-9]{1,9})" + re.escape(suffix))
    with open_directory(folder) as fd:
        for name in os.listdir(fd):
            match = pattern.fullmatch(name)
            if match and first - 1 <= int(match[1]) <= last + 1 and name not in names:
                raise Unavailable("图片组已有变化，请重新扫描")
    while folder.is_relative_to(root):
        with open_directory(folder) as fd:
            if os.fstat(fd).st_uid != os.getuid() or any(
                    name.casefold() == ".git" for name in os.listdir(fd)):
                raise Unavailable("目录含仓库或其他用户的数据，已保护")
        folder = folder.parent


class PicturePage:
    def __init__(self, catalog, category, offset):
        self.catalog = catalog
        self.category = category
        self.token = secrets.token_hex(16)
        self.seen = set()
        groups = catalog.pictures.rows[category]
        self.count = len(groups)
        self.more = offset + PAGE_SIZE < self.count
        self.groups = {catalog.token(group.items[0].node, "p"): group
                       for group in groups[offset:offset + PAGE_SIZE]}

    def public(self, risk, saved):
        catalog = self.catalog
        tasks = task_map(risk)
        rows = []
        for key, group in self.groups.items():
            first = group.items[0]
            generated = first.role == "generated"
            path = catalog.path(first.node)
            task = tasks.get(first.task)
            rows.append(dict(id=key, name=group.name, folder=catalog.display(path.parent),
                             reveal=catalog.token(first.node if generated else catalog.node(first.node)["parent"]),
                             task="" if generated else str(path.parent.relative_to(
                                 catalog.roots["work"].path / first.task[0])),
                             kept=task["kept"] if task else 0,
                             output=catalog.token(task["output_node"]) if task else "",
                             modified=group.modified, amount=group.amount, count=len(group.items),
                             recent=bool(task and task["recent"]),
                             samples=list(group.samples), reason=protection(catalog, saved, tasks, group)))
        return dict(token=self.token, rows=rows, count=self.count, more=self.more, pageSize=PAGE_SIZE)

    def preview(self, key, index, large):
        group = self.groups.get(key)
        if not group or not 0 <= index < len(group.items):
            raise Unavailable("请重新打开图片预览")
        item = group.items[index]
        path, parents = location(self.catalog, item.node)
        self.seen.discard(item.node)
        if item.stamp[1] > MAX_INPUT:
            return dict(reason="原图超过 32 MiB，请在 Finder 中核对")
        try:
            with checked_stream(path, parents, item.stamp) as stream:
                raw = stream.read(item.stamp[1])
                if len(raw) != item.stamp[1]:
                    return dict(reason=CHANGED)
        except (OSError, Unavailable):
            return dict(reason=CHANGED)
        try:
            result = thumbnail(raw, path.suffix[1:].lower(), large)
        except Unavailable as exc:
            return dict(reason=str(exc))
        except Exception:
            # A codec error is scoped to this sample, never an authorization.
            return dict(reason="无法解码这张图片，请在 Finder 中核对")
        # Only the required samples gate selection. Browsing a long sequence
        # must not accumulate per-frame state in the review.
        if index in group.samples:
            self.seen.add(item.node)
        return dict(**result, name=path.name, reveal=self.catalog.token(item.node), amount=item.amount)

    def inspect(self, ids, risk, saved):
        frames = self.category == "frames"
        if (not 1 <= len(ids) <= (1 if frames else PAGE_SIZE)
                or not all(type(i) is str and i in self.groups for i in ids) or len(set(ids)) != len(ids)):
            raise Unavailable("请在当前页手动选择图片")
        catalog = self.catalog
        tasks = task_map(risk)
        groups = [self.groups[key] for key in ids]
        for group in groups:
            reason = protection(catalog, saved, tasks, group)
            if reason:
                raise Unavailable(reason)
            if any(group.items[i].node not in self.seen for i in group.samples):
                raise Unavailable("请先完成图片预览")

        if frames:
            item = groups[0].items[0]
            task = tasks[item.task]
            root = catalog.roots["work"].path.joinpath(*item.task)
            outputs = root / "outputs"

        def check():
            if frames:
                with open_directory(outputs) as fd:
                    info = os.fstat(fd)
                    if identity(info) != task["outputs"]:
                        raise Unavailable("交付目录已变化，请重新扫描")

        def batch(targets):
            if frames:
                verify_run(root, groups[0], targets)

        review = Inspection("连续图片" if frames else "生成图片", self.category, check, verify_batch=batch)
        check()
        for group in groups:
            first = group.items[0].node
            path, parents = location(catalog, first)
            parent = catalog.node(first)["parent"]
            for image in group.items:
                node = catalog.node(image.node)
                if node["parent"] != parent or not node["name"].isprintable():
                    raise Unavailable(CHANGED)
                target = path.with_name(node["name"])
                inventory = FileInventory(parents, image.stamp, image.amount)
                review.targets.append(Target(len(review.targets) + 1, target.name, target, inventory,
                                             "可能是唯一副本，移走后原路径将失效。", "frame" if frames else "generated"))
        batch(review.targets)
        verify_files(review.targets)
        return review

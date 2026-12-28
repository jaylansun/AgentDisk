"""Explicit local-only Docker Desktop usage query. No daemon mutation or remote contexts."""

import json
import os
from pathlib import Path
import re
import stat
import subprocess
from tempfile import TemporaryDirectory

if __package__:
    from .storage import Unavailable, open_directory
else:
    from storage import Unavailable, open_directory

BIN = Path("/Applications/Docker.app/Contents/Resources/bin/docker")
TYPES = {"Images": "镜像", "Containers": "容器", "Local Volumes": "本地卷", "Build Cache": "构建缓存"}
SIZE = re.compile(r"\d+(?:\.\d+)?\s*[kKMGTPE]?i?B")
UNAVAILABLE = "未连接本机 Docker Desktop。请先打开 Docker Desktop，再试一次。"


def parse(raw):
    result = []
    seen = set()
    for line in raw.splitlines():
        item = json.loads(line)
        if not isinstance(item, dict):
            raise ValueError()
        key = item.get("Type")
        size = str(item.get("Size", "")).strip()
        reclaim = str(item.get("Reclaimable", "")).split("(")[0].strip()
        if key in TYPES and key not in seen and SIZE.fullmatch(size) and SIZE.fullmatch(reclaim):
            seen.add(key)
            result.append(dict(name=TYPES[key], size=size, reclaim=reclaim))
    if not result:
        raise ValueError()
    return result


def endpoint(home):
    folder = home / ".docker/run"
    with open_directory(folder) as fd:
        info = os.stat("docker.sock", dir_fd=fd, follow_symlinks=False)
        if not stat.S_ISSOCK(info.st_mode) or info.st_uid != os.getuid():
            raise Unavailable(UNAVAILABLE)
    with open_directory(BIN.parent) as fd:
        info = os.stat(BIN.name, dir_fd=fd, follow_symlinks=False)
        if (not stat.S_ISREG(info.st_mode) or info.st_mode & 0o022
                or info.st_uid not in (0, os.getuid())):
            raise Unavailable(UNAVAILABLE)
    return "unix://" + str(folder / "docker.sock")


def usage(home):
    try:
        socket = endpoint(home)
        with TemporaryDirectory(prefix="agentdisk-docker-") as tmp:
            task = subprocess.run([str(BIN), "--config", tmp, "--host", socket, "system", "df",
                                   "--format", "{{json .}}"],
                                  cwd=tmp, env=dict(PATH="/usr/bin:/bin", HOME=tmp, LC_ALL="C"),
                                  stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                  timeout=8, check=True)
        return parse(task.stdout)
    except (OSError, TypeError, ValueError, subprocess.SubprocessError, Unavailable):
        raise Unavailable(UNAVAILABLE) from None

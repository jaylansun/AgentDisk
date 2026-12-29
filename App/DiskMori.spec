"""DiskMori desktop bundle. PyInstaller provides SPECPATH and the build targets."""

import json
import os
from pathlib import Path
import platform
import sys

from PyInstaller.utils.hooks import copy_metadata

root = Path(SPECPATH).parent
arch = os.environ.get("DISKMORI_ARCH", platform.machine())
stage = root / ".build" / arch
version = json.loads((root / "UI" / "package.json").read_text())["version"]
icon = str(stage / "AppIcon.icns")
core = stage / "libdiskmori.dylib"
analysis = Analysis(
    [str(root / "App" / "preview.py")],
    binaries=[(str(core), ".")] if core.is_file() else [],
    datas=[
        *(copy_metadata("backports.zstd") if sys.version_info < (3, 14) else []),
        (str(root / "UI" / "dist" / "index.html"), "UI/dist"),
        (str(stage / "DiskMori.icns"), "."),
    ],
    hiddenimports=["webview.platforms.cocoa"],
)
archive = PYZ(analysis.pure)
executable = EXE(
    archive, analysis.scripts, [],
    exclude_binaries=True, name="DiskMori", console=False, icon=icon, target_arch=arch,
)
files = COLLECT(executable, analysis.binaries, analysis.datas, name="DiskMori")
app = BUNDLE(
    # Keep the installed product identity stable across the public name change.
    files, name="DiskMori.app", icon=icon, bundle_identifier="app.agentdisk.preview", version=version,
    # Keep system-provided controls in the classic appearance as well.
    info_plist={
        "CFBundleDisplayName": "DiskMori",
        "CFBundleVersion": version,
        "UIDesignRequiresCompatibility": True,
        "NSDocumentsFolderUsageDescription": "用于统计文稿和 Codex 工作目录占用。图片预览在本机读取，媒体比对另行确认。整盘清理只移动你选中并确认的文件。",
        "NSDownloadsFolderUsageDescription": "用于统计下载文件的大小，列出安装包、压缩包和其他文件供你核对。",
        "NSDesktopFolderUsageDescription": "用于统计桌面文件的大小。只将你选中并确认的文件移入废纸篓。",
    },
)

"""AgentDisk desktop bundle. PyInstaller provides SPECPATH and the build targets."""

from pathlib import Path
import sys

from PyInstaller.utils.hooks import copy_metadata

root = Path(SPECPATH).parent
icon = str(root / ".build" / "AppIcon.icns")
core = root / ".build" / "libagentdisk.dylib"
analysis = Analysis(
    [str(root / "App" / "preview.py")],
    binaries=[(str(core), ".")] if core.is_file() else [],
    datas=[
        *(copy_metadata("backports.zstd") if sys.version_info < (3, 14) else []),
        (str(root / "UI" / "dist" / "index.html"), "UI/dist"),
        (str(root / ".build" / "AgentDisk.icns"), "."),
        *[(str(root / "UI" / "node_modules" / package / notice), "Licenses/" + package)
          for package, notice in (("@thegw/liquidglass-vue", "LICENSE"),
                                  ("@thegw/liquidglass-vue", "LICENSE.upstream"),
                                  ("@ui-sdk/core", "LICENSE"), ("@ui-sdk/vue", "LICENSE"))],
    ],
    hiddenimports=["webview.platforms.cocoa"],
)
archive = PYZ(analysis.pure)
executable = EXE(
    archive, analysis.scripts, [],
    exclude_binaries=True, name="AgentDisk", console=False, icon=icon,
)
files = COLLECT(executable, analysis.binaries, analysis.datas, name="AgentDisk")
app = BUNDLE(
    files, name="AgentDisk.app", icon=icon, bundle_identifier="app.agentdisk.preview",
    # The Python runtime may target an older SDK. Opt into the host design
    # on macOS 26 without modifying Mach-O headers or the user's preferences.
    info_plist={
        "UIDesignRequiresCompatibility": False,
        "NSDocumentsFolderUsageDescription": "用于统计文稿和 Codex 工作目录占用。图片预览在本机读取，媒体比对另行确认。整盘清理只移动你选中并确认的文件。",
        "NSDownloadsFolderUsageDescription": "用于统计下载文件的大小，列出安装包、压缩包和其他文件供你核对。",
        "NSDesktopFolderUsageDescription": "用于统计桌面文件的大小。只将你选中并确认的文件移入废纸篓。",
    },
)

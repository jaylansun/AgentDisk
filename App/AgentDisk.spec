"""AgentDisk desktop bundle. PyInstaller provides SPECPATH and the build targets."""

from pathlib import Path

root = Path(SPECPATH).parent
icon = str(root / ".build" / "AppIcon.icns")
analysis = Analysis(
    [str(root / "App" / "preview.py")],
    datas=[
        (str(root / "UI" / "dist" / "index.html"), "UI/dist"),
        (str(root / ".build" / "AgentDisk.icns"), "."),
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
        "NSDocumentsFolderUsageDescription": "用于统计 Codex 工作目录和你选择的文件夹大小，不读取聊天正文。",
    },
)

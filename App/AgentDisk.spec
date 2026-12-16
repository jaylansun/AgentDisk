"""AgentDisk desktop bundle. PyInstaller provides SPECPATH and the build targets."""

from pathlib import Path

root = Path(SPECPATH).parent
icon = str(root / ".build" / "AppIcon.icns")
analysis = Analysis(
    [str(root / "App" / "preview.py")],
    datas=[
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
        "NSDocumentsFolderUsageDescription": "用于统计 Codex 工作目录和所选文件夹大小。经你确认后可在本机比对任务媒体，不读取聊天正文。",
    },
)

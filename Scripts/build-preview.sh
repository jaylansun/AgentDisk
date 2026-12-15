#!/bin/sh
# Build the macOS UI preview locally without bundling Chrome or a scan service.
set -eu
cd "$(dirname "$0")/.."
npm --prefix UI run build
node UI/scripts/icon.mjs
iconutil -c icns .build/AgentDisk.iconset -o .build/AgentDisk.icns
.venv/bin/pyinstaller --noconfirm --windowed --onedir \
  --specpath .build --workpath .build/packaging --distpath dist \
  --name AgentDisk --osx-bundle-identifier app.agentdisk.preview \
  --icon "$PWD/.build/AgentDisk.icns" \
  --add-data "$PWD/UI/dist/index.html:UI/dist" \
  --hidden-import webview.platforms.cocoa App/preview.py

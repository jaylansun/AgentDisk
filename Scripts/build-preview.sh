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
codesign --verify --deep --strict dist/AgentDisk.app
cmp UI/dist/index.html dist/AgentDisk.app/Contents/Resources/UI/dist/index.html

if [ "${1:-}" = "--dmg" ]; then
  stage=$(mktemp -d "$PWD/.build/preview.XXXXXXXX")
  trap 'rm -rf "$stage"' EXIT
  arch=$(lipo -archs dist/AgentDisk.app/Contents/MacOS/AgentDisk | tr ' ' '-')
  mkdir "$stage/volume"
  ditto dist/AgentDisk.app "$stage/volume/AgentDisk.app"
  hdiutil create -quiet -volname "AgentDisk Preview" -fs HFS+ -format UDZO \
    -srcfolder "$stage/volume" "$stage/base.dmg"
  hdiutil convert -quiet -format ULMO "$stage/base.dmg" -o "$stage/preview.dmg"
  hdiutil verify -quiet "$stage/preview.dmg"
  mv "$stage/preview.dmg" "dist/AgentDisk-preview-macOS-$arch.dmg"
fi

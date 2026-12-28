#!/bin/sh
# Build the local app with the in-process scanner and system WebView.
set -eu
cd "$(dirname "$0")/.."
npm --prefix UI run build
sh Scripts/build-core.sh
mkdir -p .build
iconutil -c icns UI/.vite/AppIcon.iconset -o .build/AppIcon.icns
iconutil -c icns UI/.vite/AgentDisk.iconset -o .build/AgentDisk.icns
.venv/bin/pyinstaller --noconfirm --workpath .build/packaging --distpath dist App/AgentDisk.spec
test "$(plutil -extract UIDesignRequiresCompatibility raw dist/AgentDisk.app/Contents/Info.plist)" = false
test "$(plutil -extract CFBundleIconFile raw dist/AgentDisk.app/Contents/Info.plist)" = AppIcon.icns
cmp .build/AppIcon.icns dist/AgentDisk.app/Contents/Resources/AppIcon.icns
cmp .build/AgentDisk.icns dist/AgentDisk.app/Contents/Resources/AgentDisk.icns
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

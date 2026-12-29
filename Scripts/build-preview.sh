#!/bin/sh
# Native by default. Cross-builds also need a universal Python and compatible wheels.
set -eu
cd "$(dirname "$0")/.."
arch=${AGENTDISK_ARCH:-$(uname -m)}
case "$arch" in
  arm64|x86_64) ;;
  *) echo "Unsupported Mac architecture: $arch" >&2; exit 2 ;;
esac
export AGENTDISK_ARCH="$arch"
python=${AGENTDISK_PYTHON:-.venv/bin/python}
version=$(node -p "require('./UI/package.json').version")
echo "$version" | grep -Eq '^[0-9]+\.[0-9]+\.[0-9]+$'
stage=".build/$arch"
out=dist
label=preview
case "${1:-}" in
  '') ;;
  --dmg) ;;
  --release) out="dist/$version/$arch"; label="$version" ;;
  *) echo "Usage: $0 [--dmg|--release]" >&2; exit 2 ;;
esac

npm --prefix UI run build
sh Scripts/build-core.sh
if [ "$label" != preview ] && [ ! -s "$stage/libagentdisk.dylib" ]; then
  echo "A release requires the Rust scanner for $arch." >&2
  exit 1
fi
iconutil -c icns UI/.vite/AppIcon.iconset -o "$stage/AppIcon.icns"
iconutil -c icns UI/.vite/AgentDisk.iconset -o "$stage/AgentDisk.icns"
"$python" -m PyInstaller --noconfirm --clean --workpath "$stage/packaging" --distpath "$out" App/AgentDisk.spec
app="$out/AgentDisk.app"
check_bundle() {
  codesign --verify --deep --strict "$1"
  test "$(plutil -extract CFBundleShortVersionString raw "$1/Contents/Info.plist")" = "$version"
  test "$(plutil -extract CFBundleVersion raw "$1/Contents/Info.plist")" = "$version"
  test "$(plutil -extract UIDesignRequiresCompatibility raw "$1/Contents/Info.plist")" = true
  test "$(plutil -extract CFBundleIconFile raw "$1/Contents/Info.plist")" = AppIcon.icns
  cmp "$stage/AppIcon.icns" "$1/Contents/Resources/AppIcon.icns"
  cmp "$stage/AgentDisk.icns" "$1/Contents/Resources/AgentDisk.icns"
  cmp UI/dist/index.html "$1/Contents/Resources/UI/dist/index.html"
  test "$(lipo -archs "$1/Contents/MacOS/AgentDisk")" = "$arch"
}
check_bundle "$app"

if [ -n "${1:-}" ]; then
  tmp=$(mktemp -d "$PWD/.build/image.XXXXXXXX")
  mounted=false
  cleanup() {
    if [ "$mounted" = true ]; then hdiutil detach -quiet "$tmp/mount" || return 1; fi
    rm -rf "$tmp"
  }
  trap cleanup EXIT
  mkdir "$tmp/volume" "$tmp/mount"
  ditto "$app" "$tmp/volume/AgentDisk.app"
  ln -s /Applications "$tmp/volume/Applications"
  hdiutil create -quiet -volname "AgentDisk $label" -fs HFS+ -format UDZO \
    -srcfolder "$tmp/volume" "$tmp/base.dmg"
  hdiutil convert -quiet -format ULMO "$tmp/base.dmg" -o "$tmp/installer.dmg"
  hdiutil verify -quiet "$tmp/installer.dmg"
  hdiutil attach -quiet -nobrowse -readonly -mountpoint "$tmp/mount" "$tmp/installer.dmg"
  mounted=true
  test "$(readlink "$tmp/mount/Applications")" = /Applications
  check_bundle "$tmp/mount/AgentDisk.app"
  cmp "$app/Contents/MacOS/AgentDisk" "$tmp/mount/AgentDisk.app/Contents/MacOS/AgentDisk"
  if [ "$label" != preview ]; then
    "$python" -I Tests/check_bundle.py "$tmp/mount/AgentDisk.app" "$arch"
  fi
  hdiutil detach -quiet "$tmp/mount"
  mounted=false
  dmg="$out/AgentDisk-$label-macOS-$arch.dmg"
  mv "$tmp/installer.dmg" "$dmg"
  shasum -a 256 "$dmg"
fi

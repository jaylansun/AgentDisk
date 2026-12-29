#!/bin/sh
# Native by default. Cross-builds also need a universal Python and compatible wheels.
set -eu
cd "$(dirname "$0")/.."
arch=${DISKMORI_ARCH:-$(uname -m)}
case "$arch" in
  arm64|x86_64) ;;
  *) echo "Unsupported Mac architecture: $arch" >&2; exit 2 ;;
esac
export DISKMORI_ARCH="$arch"
python=${DISKMORI_PYTHON:-.venv/bin/python}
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
if [ "$label" != preview ] && [ ! -s "$stage/libdiskmori.dylib" ]; then
  echo "A release requires the Rust scanner for $arch." >&2
  exit 1
fi
iconutil -c icns UI/.vite/AppIcon.iconset -o "$stage/AppIcon.icns"
iconutil -c icns UI/.vite/DiskMori.iconset -o "$stage/DiskMori.icns"
"$python" -m PyInstaller --noconfirm --clean --workpath "$stage/packaging" --distpath "$out" App/DiskMori.spec
app="$out/DiskMori.app"
check_bundle() {
  codesign --verify --deep --strict "$1"
  test "$(plutil -extract CFBundleShortVersionString raw "$1/Contents/Info.plist")" = "$version"
  test "$(plutil -extract CFBundleVersion raw "$1/Contents/Info.plist")" = "$version"
  test "$(plutil -extract UIDesignRequiresCompatibility raw "$1/Contents/Info.plist")" = true
  test "$(plutil -extract CFBundleIconFile raw "$1/Contents/Info.plist")" = AppIcon.icns
  cmp "$stage/AppIcon.icns" "$1/Contents/Resources/AppIcon.icns"
  cmp "$stage/DiskMori.icns" "$1/Contents/Resources/DiskMori.icns"
  cmp UI/dist/index.html "$1/Contents/Resources/UI/dist/index.html"
  test "$(lipo -archs "$1/Contents/MacOS/DiskMori")" = "$arch"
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
  ditto "$app" "$tmp/volume/DiskMori.app"
  ln -s /Applications "$tmp/volume/Applications"
  hdiutil create -quiet -volname "DiskMori $label" -fs HFS+ -format UDZO \
    -srcfolder "$tmp/volume" "$tmp/base.dmg"
  hdiutil convert -quiet -format ULMO "$tmp/base.dmg" -o "$tmp/installer.dmg"
  hdiutil verify -quiet "$tmp/installer.dmg"
  hdiutil attach -quiet -nobrowse -readonly -mountpoint "$tmp/mount" "$tmp/installer.dmg"
  mounted=true
  test "$(readlink "$tmp/mount/Applications")" = /Applications
  check_bundle "$tmp/mount/DiskMori.app"
  cmp "$app/Contents/MacOS/DiskMori" "$tmp/mount/DiskMori.app/Contents/MacOS/DiskMori"
  if [ "$label" != preview ]; then
    "$python" -I Tests/check_bundle.py "$tmp/mount/DiskMori.app" "$arch"
  fi
  hdiutil detach -quiet "$tmp/mount"
  mounted=false
  dmg="$out/DiskMori-$label-macOS-$arch.dmg"
  mv "$tmp/installer.dmg" "$dmg"
  shasum -a 256 "$dmg"
fi

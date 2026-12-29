#!/bin/sh
# Optional acceleration. No dependencies or package downloads.
set -eu
cd "$(dirname "$0")/.."
arch=${AGENTDISK_ARCH:-$(uname -m)}
case "$arch" in
  arm64) target=aarch64-apple-darwin ;;
  x86_64) target=x86_64-apple-darwin ;;
  *) echo "Unsupported Mac architecture: $arch" >&2; exit 2 ;;
esac
# Source runs use .build directly. Keep packaging targets separate.
out=.build${AGENTDISK_ARCH:+/$arch}
mkdir -p "$out"
compiler="${RUSTC:-rustc}"
if ! command -v "$compiler" >/dev/null && [ -z "${RUSTC:-}" ]; then
  host=$(uname -m)
  if [ "$host" = arm64 ]; then host=aarch64; fi
  compiler="$HOME/.rustup/toolchains/stable-$host-apple-darwin/bin/rustc"
fi
if ! command -v "$compiler" >/dev/null; then
  echo 'Rust unavailable. Using the bounded Python metadata walker.'
  rm -f "$out/libagentdisk.dylib"
  exit 0
fi
"$compiler" --edition=2021 --crate-type=cdylib -C opt-level=3 -C panic=abort -C strip=symbols \
  --target "$target" -o "$out/libagentdisk.dylib" Core/measure.rs

#!/bin/sh
# Optional acceleration. No dependencies or package downloads.
set -eu
cd "$(dirname "$0")/.."
mkdir -p .build
compiler="${RUSTC:-rustc}"
if ! command -v "$compiler" >/dev/null && [ -z "${RUSTC:-}" ]; then
  compiler="$HOME/.rustup/toolchains/stable-$(uname -m)-apple-darwin/bin/rustc"
fi
if ! command -v "$compiler" >/dev/null; then
  echo 'Rust unavailable. Using the bounded Python metadata walker.'
  rm -f .build/libagentdisk.dylib
  exit 0
fi
"$compiler" --edition=2021 --crate-type=cdylib -C opt-level=3 -C panic=abort -C strip=symbols \
  -o .build/libagentdisk.dylib Core/measure.rs

#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
tmp=$(mktemp -d)
trap 'rm -f "$tmp/test"; rmdir "$tmp"' EXIT
clang -fobjc-arc -Wall -framework AppKit -framework QuartzCore -framework Carbon -framework CoreImage -framework CoreMedia -framework CoreVideo -framework ScreenCaptureKit -framework Security -framework Speech -framework AVFoundation voice.m tests/panel.m -o "$tmp/test"
"$tmp/test" "${1:-$PWD/glint}"

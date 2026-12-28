#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
mkdir "$tmp/decision"
cp decision/decide.py "$tmp/decision/"
clang -fobjc-arc -Wall -framework AppKit -framework QuartzCore -framework Carbon -framework CoreImage -framework CoreMedia -framework CoreVideo -framework ScreenCaptureKit -framework Speech -framework AVFoundation voice.m agent.m tests/panel.m -o "$tmp/test"
"$tmp/test" "${1:-$PWD/glint}"

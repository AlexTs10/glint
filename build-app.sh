#!/bin/sh
set -eu
cd "$(dirname "$0")"
export PATH="$HOME/.blood/bin:$PATH"
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
contents="$tmp/Glint.app/Contents"
mkdir -p "$contents/MacOS" "$contents/Resources" "$tmp/Glint.iconset"
blood build -o ./glint
cp ./glint "$contents/MacOS/Glint"
cp decision/decide.py "$contents/Resources/decide.py"
cp packaging/Info.plist "$contents/Info.plist"
plutil -lint "$contents/Info.plist"
clang -fobjc-arc -framework AppKit packaging/icon.m -o "$tmp/icon"
"$tmp/icon" "$tmp/Glint.iconset"
iconutil -c icns "$tmp/Glint.iconset" -o "$contents/Resources/Glint.icns"
codesign --force --sign - "$tmp/Glint.app"
ditto "$tmp/Glint.app" Glint.app
codesign --verify --strict Glint.app
echo "Ready to open $PWD/Glint.app"

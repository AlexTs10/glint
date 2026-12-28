#!/bin/sh
set -eu
cd "$(dirname "$0")"
export PATH="$HOME/.blood/bin:$PATH"

# Keep the selected certificate local to this checkout. Never switch teams
# or fall back to ad hoc signing because a configured key is unavailable.
identity=$(git config --local --get glint.signingIdentity 2>/dev/null || true)
app="$PWD/Glint.app"
if [ "$(git config --local --bool --get glint.install 2>/dev/null || true)" = true ]; then
    app="$HOME/Applications/Glint.app"
    if [ -z "$identity" ] || [ "$identity" = - ]; then
        echo "Configure glint.signingIdentity before installing in ~/Applications." >&2
        exit 1
    fi
fi
if [ -z "$identity" ]; then
    echo "Ad hoc build. Configure glint.signingIdentity for persistent macOS permissions." >&2
    identity=-
fi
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
codesign --force --sign "$identity" --timestamp=none "$tmp/Glint.app"
codesign --verify --strict "$tmp/Glint.app"
if [ -e "$app" ]; then
    test "$(plutil -extract CFBundleIdentifier raw "$app/Contents/Info.plist")" = dev.glint.commandbar
    # macOS remembers the old build's designated requirement for privacy grants.
    # An ad hoc build has a per-build hash and needs a one-time migration.
    old=$(codesign -d -r- "$app" 2>&1 | sed -n 's/^# //;s/^designated => //p')
    case "$old" in
        'cdhash '*) ;;
        '') echo "Could not verify the existing Glint signature." >&2; exit 1 ;;
        *) codesign --verify -R="$old" "$tmp/Glint.app" || {
            echo "Signing identity changed. Keeping the existing Glint app." >&2
            exit 1
        } ;;
    esac
fi
ditto "$tmp/Glint.app" "$app"
codesign --verify --strict "$app"
echo "Ready to open $app"

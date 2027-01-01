#!/bin/bash
# Keep the original bundle identity across builds so macOS can recognize the application.
set -euo pipefail
cd "$(dirname "$0")"
identity=$(git config --local --get glint.signingIdentity || true)
if [[ -z "$identity" || "$identity" == "-" ]]; then
    echo "Set glint.signingIdentity in Glint's local Git config to an Apple Development identity." >&2
    exit 1
fi
swift test --package-path mac
swift build --package-path mac -c release --product SkydiveNeo
bin=$(swift build --package-path mac -c release --show-bin-path)
mkdir -p dist
stage=$(mktemp -d "$PWD/dist/.stage.XXXXXX")
trap 'rm -rf "$stage"' EXIT
candidate="$stage/SkydiveNeo.app"
mkdir -p "$candidate/Contents/"{MacOS,Resources}
cp "$bin/SkydiveNeo" "$candidate/Contents/MacOS/"
cp mac/AppIcon.icns connect.py "$candidate/Contents/Resources/"
cp mac/Info.plist "$candidate/Contents/"
codesign --force --options runtime --timestamp=none --entitlements mac/Audio.entitlements \
         --sign "$identity" "$candidate"
codesign --verify --deep --strict -R='identifier "ai.skydiveneo.desktop" and anchor apple generic' "$candidate"
dest="$HOME/Applications/Skydive Neo"
app="$dest/SkydiveNeo.app"
if [[ -e "$app" ]]; then
    [[ "$(plutil -extract CFBundleIdentifier raw "$app/Contents/Info.plist")" == ai.skydiveneo.desktop ]]
    previous=$(codesign -d -r- "$app" 2>&1 | sed -n 's/^# //;s/^designated => //p')
    [[ -n "$previous" ]] && codesign --verify -R="$previous" "$candidate" || exit 1
fi
rm -rf dist/SkydiveNeo.app
mv "$candidate" dist/
if [[ "$#" == 0 ]]; then
    echo "Verified $PWD/dist/SkydiveNeo.app"
    exit 0
fi
if [[ "$1" != "--install" || "$#" != 2 || -z "$2" ]]; then
    echo "Usage: ./build-mac.sh [--install MODAL_PROFILE]" >&2
    exit 1
fi
if pgrep -x SkydiveNeo >/dev/null; then
    echo "Quit SkydiveNeo before replacing the running app." >&2
    exit 1
fi
umask 077
backups="$HOME/Library/Application Support/SkydiveNeo/Backups"
mkdir -p "$dest" "$backups"
backup=$(mktemp -d "$backups/$(date +%Y%m%d-%H%M%S).XXXXXX")
incoming=$(mktemp -d "$dest/.install.XXXXXX")
trap 'rm -rf "$stage" "$incoming"' EXIT
ditto dist/SkydiveNeo.app "$incoming/SkydiveNeo.app"
codesign --verify --deep --strict "$incoming/SkydiveNeo.app"
cp 'Start Neo.command' "$incoming/"
printf '%s\n' "$2" > "$incoming/modal-profile"
# Keep old bundles out of Launch Services and restore any files moved before an error.
items=(SkydiveNeo.app 'Start Neo.command' modal-profile skydiveneo-cli connect.py)
moved=()
installed=()
restore_previous_neo() {
    trap - ERR
    set +u  # Bash 3.2 treats empty arrays as unbound.
    local name
    for name in "${installed[@]}"; do
        mv "$dest/$name" "$incoming/$name"
    done
    for name in "${moved[@]}"; do
        mv "$backup/$name.previous" "$dest/$name"
    done
}
trap 'restore_previous_neo' ERR
for item in "${items[@]}"; do
    if [[ -e "$dest/$item" ]]; then
        mv "$dest/$item" "$backup/$item.previous"
        moved+=("$item")
    fi
done
for item in SkydiveNeo.app 'Start Neo.command' modal-profile; do
    mv "$incoming/$item" "$dest/$item"
    installed+=("$item")
done
codesign --verify --deep --strict "$app"
trap - ERR
echo "Installed $app. Previous files are in $backup. Drive remains off."

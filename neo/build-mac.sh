#!/bin/bash
# Keep the original bundle identity across builds so macOS can recognize the application.
set -euo pipefail
cd "$(dirname "$0")"
identity=$(git config --local --get glint.signingIdentity || true)
if [[ -z "$identity" || "$identity" == "-" ]]; then
    echo "Set glint.signingIdentity in Glint's local Git config to an Apple Development identity." >&2
    exit 1
fi
unset NEO_ORT_ROOT
options=(--package-path mac)
product=SkydiveNeo.app
if [[ "${NEO_LOCAL_DECISIONS:-0}" == 1 ]]; then
    [[ "$(uname -m)" == arm64 ]] || { echo "The local speech build needs Apple Silicon." >&2; exit 1; }
    if [[ -x .venv/bin/python ]]; then
        .venv/bin/python -m evals.decision.assets --stage
    else
        uv run --no-project --python 3.12 -m evals.decision.assets --stage
    fi
    export NEO_ORT_ROOT="$PWD/artifacts/decision/ort"
    options+=(--scratch-path "$PWD/artifacts/decision/swift")
    product=SkydiveNeo-Local.app
fi
swift test "${options[@]}"
swift build "${options[@]}" -c release --product SkydiveNeo
bin=$(swift build "${options[@]}" -c release --show-bin-path)
mkdir -p dist
stage=$(mktemp -d "$PWD/dist/.stage.XXXXXX")
trap 'rm -rf "$stage"' EXIT
candidate="$stage/SkydiveNeo.app"
mkdir -p "$candidate/Contents/"{MacOS,Resources}
cp "$bin/SkydiveNeo" "$candidate/Contents/MacOS/"
cp mac/AppIcon.icns connect.py "$candidate/Contents/Resources/"
cp mac/Info.plist "$candidate/Contents/"
if [[ -n "${NEO_ORT_ROOT:-}" ]]; then
    models="$candidate/Contents/Resources/Decision"
    frameworks="$candidate/Contents/Frameworks"
    mkdir -p "$models" "$frameworks"
    cp artifacts/decision/release/{timing,intent,ending,encoder_model_int8}.onnx "$models/"
    cp artifacts/decision/release/continuation.json "$models/"
    cp checkpoints/decision/{NOTICE.md,manifest.json} artifacts/decision/moonshine-license "$models/"
    cp "$NEO_ORT_ROOT"/{LICENSE,ThirdPartyNotices.txt} "$models/"
    lib=libonnxruntime.1.24.4.dylib
    cp "$NEO_ORT_ROOT/lib/$lib" "$frameworks/"
    codesign --force --options runtime --timestamp=none --sign "$identity" "$frameworks/$lib"
fi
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
rm -rf "dist/$product"
mv "$candidate" "dist/$product"
if [[ "$#" == 0 ]]; then
    echo "Verified $PWD/dist/$product"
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
ditto "dist/$product" "$incoming/SkydiveNeo.app"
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

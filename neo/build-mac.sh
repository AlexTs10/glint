#!/bin/bash
# Build the pinned Neo app with the same local signing identity on each update.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd -P)
source_dir=$(cd "${1:?Usage: build-mac.sh /path/to/Skydive-Neo [model-dir]}" && pwd -P)
model_dir=$(cd "${2:-$source_dir/../Model}" && pwd -P)
identity=$(git -C "$here" config --local --get glint.signingIdentity || true)
if [[ -z "$identity" || "$identity" == "-" ]]; then
    echo "Set glint.signingIdentity in Glint's local Git config to an Apple Development identity." >&2
    exit 1
fi

cd "$source_dir"
if [[ "$(git rev-parse HEAD)" != aabcd1e0e9033a4f63216bbdd80cfabbf0b95c7a ]]; then
    echo "Expected the Skydive-Neo revision pinned in neo/README.md." >&2
    exit 1
fi
if ! git apply --reverse --check "$here/macos-en.patch" 2>/dev/null; then
    git apply "$here/macos-en.patch"
fi
bash desktop/macos/scripts/bundle.sh --model-dir "$model_dir" --sign "$identity" --test

dest="$HOME/Applications/Skydive Neo"
app="$dest/SkydiveNeo.app"
build=desktop/macos/build
if pgrep -x SkydiveNeo >/dev/null; then
    echo "Quit SkydiveNeo before replacing the running app." >&2
    exit 1
fi
candidate="$build/SkydiveNeo.app"
codesign --verify --deep --strict -R='identifier "ai.skydiveneo.desktop" and anchor apple generic' "$candidate"
if [[ -e "$app" ]]; then
    [[ "$(plutil -extract CFBundleIdentifier raw "$app/Contents/Info.plist")" == ai.skydiveneo.desktop ]]
    previous=$(codesign -d -r- "$app" 2>&1 | sed -n 's/^# //;s/^designated => //p')
    case "$previous" in
        'cdhash '*) echo "Switching from ad hoc signing. macOS may ask for access again." ;;
        '') echo "Could not read the installed app's signing requirement." >&2; exit 1 ;;
        *) codesign --verify -R="$previous" "$candidate" ;;
    esac
fi
mkdir -p "$dest"
ditto "$candidate" "$app"
ditto "$build/skydiveneo-cli" "$dest/skydiveneo-cli"
codesign --verify --deep --strict "$app"
"$dest/skydiveneo-cli" test-vad
echo "Installed $app"

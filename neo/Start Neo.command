#!/bin/zsh
set -eu
cd -- "${0:A:h}"
if [[ "${1:-}" == "--check" ]]; then
    export MODAL_PROFILE="$(<modal-profile)" MODAL_ENVIRONMENT=main
    uv_bin="$(command -v uv || echo "$HOME/.local/bin/uv")"
    exec "$uv_bin" run --python 3.12 SkydiveNeo.app/Contents/Resources/connect.py --check
fi
exec /usr/bin/open ./SkydiveNeo.app

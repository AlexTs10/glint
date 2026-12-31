#!/bin/zsh
set -eu
cd -- "${0:A:h}"

# A Finder launch must not follow changes to the CLI's default billing workspace.
if [[ ! -s modal-profile ]]; then
    echo "Missing modal-profile. Save the deployment's Modal profile name in this folder."
    exit 1
fi
MODAL_PROFILE="$(<modal-profile)"
export MODAL_PROFILE="${MODAL_PROFILE:?Empty Modal profile}" MODAL_ENVIRONMENT=main
uv_bin="$(command -v uv || echo "$HOME/.local/bin/uv")"
exec "$uv_bin" run --python 3.12 connect.py "$@"

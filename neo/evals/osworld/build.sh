#!/bin/sh
# Send only these two public files to the image builder. Task data stays outside the image layers.
set -eu
cd "$(dirname "$0")"
context="$(mktemp -d)"
trap 'rm -rf "$context"' EXIT
cp Dockerfile requirements.txt "$context"
docker build --progress=plain -t glint-osworld-office:v1 "$context"

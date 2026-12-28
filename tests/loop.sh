#!/bin/sh
# Link the production Blood loop against a tiny disposable desktop. No GUI,
# network, input events, permissions or test-only switches in the shipped app.
set -eu
cd "$(dirname "$0")/.."
export PATH="$HOME/.blood/bin:$PATH"
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
cp ./*.blood "$tmp/"
sed 's/c_sources: .*/c_sources: ["fixture.m"]/' package.blood > "$tmp/package.blood"
cp tests/fixture.m "$tmp/"
cd "$tmp"
blood build -o ./loop
test "$(echo 'copy a link' | ./loop --task 1 0 drive)" = "observe Share
missing
observe Share
press Share
observe Copy Link
press Copy Link
observe Copied"
test "$(echo 'search' | ./loop --task 1 0 drive)" = "observe Share
key cmd+f
observe Search"
for retired in background guide preview; do
    if echo 'search' | ./loop --task 1 0 "$retired" >/dev/null; then exit 1; else test "$?" = 1; fi
done
if echo 'loop' | ./loop --task 1 0 drive >/dev/null; then exit 1; else test "$?" = 22; fi
echo 'Blood observation, recovery, verification, Drive restrictions and turn budget passed.'

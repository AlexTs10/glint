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
# Inject each pre-write failure and require a new observation, focus
# action and exactly one successful replacement. Uncertain delivery,
# stale targets and protected fields must never reach that retry.
for code in 9 27 28; do
    reason="blocked $code"
    if test "$code" = 9; then reason="no editable focus"; fi
    test "$(echo 'Go to Gmail' | ./loop --task "$code" 0 drive)" = "observe Share
$reason
observe Share
key cmd+l
observe Address bar
type https://mail.google.com/
observe URL entered"
done
for code in 4 11 26; do
    if echo 'Go to Gmail' | ./loop --task "$code" 0 drive >/dev/null; then exit 1; else test "$?" = "$code"; fi
done
# A standalone link completes in one decision. Only a compound request
# should observe the browser and ask for another action.
test "$(printf URL | ./loop --task 0 0 drive)" = "observe Share
open website"
test "$(echo 'URL and search' | ./loop --task 0 0 drive)" = "observe Share
open website
observe Browser
key cmd+f
observe Search"
if printf URL | ./loop --task 1 101 drive >/dev/null; then exit 1; else test "$?" = 2; fi
# A launch can establish the first window. Pinned requests and
# missing Accessibility permission cannot take that route.
test "$(echo 'Chrome' | ./loop --task 0 0 drive)" = "observe Share
open Google Chrome
observe Chrome
key cmd+f
observe Search"
if echo 'search' | ./loop --task 0 0 drive >/dev/null; then exit 1; else test "$?" = 4; fi
if echo 'Chrome' | ./loop --task 0 12 drive >/dev/null; then exit 1; else test "$?" = 2; fi
if echo 'Chrome' | ./loop --task 2 0 drive >/dev/null; then exit 1; else test "$?" = 3; fi
for retired in background guide preview; do
    if echo 'search' | ./loop --task 1 0 "$retired" >/dev/null; then exit 1; else test "$?" = 1; fi
done
if echo 'loop' | ./loop --task 1 0 drive >/dev/null; then exit 1; else test "$?" = 22; fi
echo 'Blood observation, recovery, verification, Drive restrictions and turn budget passed.'

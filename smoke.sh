#!/bin/sh
set -eu
cd "$(dirname "$0")"
export PATH="$HOME/.blood/bin:$PATH"

blood test
blood check
blood lint
blood build -o ./glint
# Live click requests must fail before the countdown or any AX access.
if output=$(./glint --live 'click Show notes' 2>&1); then exit 1; fi
test "$output" = "Live mode can only point to controls."
output=$(./glint --demo 'click Show notes' 'point to Hide notes' 'click Hide notes' 'stop' 'click Show details')
test "$output" = "Verified Show notes → Hide notes.
Highlighted control 1.
Verified Hide notes → Show notes."
printf '%s\n' "$output"
if output=$(./glint --demo 'find show' 2>&1); then exit 1; fi
test "$output" = "Multiple matches. Try a more specific label."
echo "Native smoke test passed."

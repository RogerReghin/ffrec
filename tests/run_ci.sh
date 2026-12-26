#!/bin/bash
# The tests on a computer that nobody watches: tests/run_ci.sh [test...]   A test that fails is repeated once, because some watch the
# clock and such a computer can be slow. Nothing may be skipped. LOGS=folder keeps the logs.
HERE=$(cd "$(dirname "$0")" && pwd)
OUT=$(mktemp); trap 'rm -f "$OUT"' EXIT
again=""
for turn in 1 2; do
    "$HERE/run_qt.sh" ${again:-"$@"} 2>&1 | tee "$OUT"
    if [ -n "$LOGS" ]; then mkdir -p "$LOGS/$turn"; cp "$(sed -n 's/.*(logs: \(.*\))$/\1/p' "$OUT")"/* "$LOGS/$turn/"; fi
    if grep -q "^SKIP" "$OUT"; then echo "Tests were skipped: something is not installed."; exit 1; fi
    grep -q "^=== [1-9][0-9]* passed, 0 failed, 0 skipped" "$OUT" && exit 0
    again=$(sed -n 's/^FAIL  \([a-z0-9_]*\) .*/\1/p' "$OUT" | tr '\n' ' ')
    if [ $turn = 2 ] || [ -z "$again" ]; then exit 1; fi
    if [ "$(echo $again | wc -w)" -gt 4 ]; then echo "Too many failed to be chance."; exit 1; fi
    echo "Repeated once: $again"
    if [ -n "$GITHUB_ACTIONS" ]; then echo "::warning title=Tests repeated::These tests failed the first time: $again"; fi
done

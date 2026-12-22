#!/bin/bash
# Full regression run of ../ffrec.py. Usage: tests/run_all.sh [name...]     (e.g. tests/run_all.sh v41 fuzz1)
# The full output of every test is kept in the log folder named on the last line.
# The tests are staged into a temporary folder so they can keep their fixed layout.
ROOT=$(cd "$(dirname "$0")" && pwd)
. "$ROOT/env.sh"
need_tools xvfb-run Xvfb /usr/bin/python3.12 ffmpeg ffprobe import convert xrandr
for m in tkinter gi; do
  /usr/bin/python3.12 -c "import $m" 2>/dev/null || { echo "Cannot run the tests: /usr/bin/python3.12 has no module $m"; echo "Install with:  $APT_LINE"; exit 2; }
done
ONLY=" $* "
V=$(grep -m1 '^APP_VERSION' "$ROOT/../ffrec.py" | sed 's/.*"\(v[0-9.]*\)".*/\1/')
WORK=$(mktemp -d)
cp -r "$ROOT"/. "$WORK"/
mkdir -p "$WORK/appimage" "$WORK/v24mod" "$WORK/out_aud" "$WORK/out_lost" "$WORK/out_scr" "$WORK/out_tray"
cp "$ROOT/../ffrec.py" "$WORK/appimage/ffrec.$V.py"
find "$WORK" \( -name '*.py' -o -name '*.sh' \) -exec sed -i "s#/home/claude/work#$WORK#g" {} +
APP=$WORK/appimage/ffrec.$V.py
cd "$WORK"
for f in t_v24.py t_v24b.py t_v24c.py t_v27.py t_v26.py t_v29.py t_v30.py t_v31.py t_v33.py t_v35.py t_v36.py t_v36b.py t_v37.py t_v38.py t_v39.py t_v40a.py t_v41.py t_v42.py t_v44.py t_v45.py t_v46.py t_v47.py t_v48.py t_v49.py t_v51.py t_v52.py t_v53.py t_v54.py t_probe.py t_persist.py t_fuzz.py reg/*.py; do
  sed -i "s#appimage/ffrec\.v[0-9.]*\.py#appimage/ffrec.$V.py#" $f 2>/dev/null
done
cp $APP v24mod/ffrec.py
LOGS="$WORK/logs"; mkdir -p "$LOGS"
isolate "$WORK/iso"
PY="$ISO xvfb-run -a -s '-screen 0 1600x1100x24' /usr/bin/python3.12"
pass=0; fail=0
run() { # name command...
  name=$1; shift
  if [ "$ONLY" != "  " ] && [[ "$ONLY" != *" $name "* ]]; then return; fi
  rm -rf /tmp/nonexistent_profiles.json /tmp/ffrec_prest_*
  out=$(eval "$PY $*" 2>&1); rc=$?
  echo "$out" > "$LOGS/$name.log"
  tb=$(echo "$out" | grep -c "Traceback")
  extra=""
  case $name in
    persist) echo "$out" | grep -q "PERSISTENCE PASSED" || extra="persistence failed";;
    reopen) echo "$out" | grep -q "LOST\|DIFFERENT" && extra="lost settings";;
    fuzz*) echo "$out" | tail -1 | grep -q "bad: 0 | exceptions: 0" || extra="fuzz found bad state";;
    v37) echo "$out" | grep -q "overlaps at extremes: [1-9]" && extra="inset overlap";;
    v41) echo "$out" | python3 -c "
import sys,re
bad=0; n=0
for l in sys.stdin:
    m=re.search(r'(running preview frame|after enlarging|after shrinking): (\(\d+, \d+\)|None) \| expected (\(\d+, \d+\))',l)
    if m:
        n+=1; bad+= m.group(2)!=m.group(3)
sys.exit(1 if bad or n<3 else 0)" || extra="preview did not follow the window size";;
    v54) echo "$out" | grep -q "ALL V54 PASSED" || extra="v54 checks failed";;
    v49) echo "$out" | grep -q "ALL V49 PASSED" || extra="v49 checks failed";;
    v48) echo "$out" | grep -q "ALL V48 PASSED" || extra="v48 checks failed";;
    v47) echo "$out" | grep -q "ALL V47 PASSED" || extra="v47 checks failed";;
    v46) echo "$out" | grep -q "ALL V46 PASSED" || extra="v46 checks failed";;
    v45) echo "$out" | grep -q "ALL V45 PASSED" || extra="v45 checks failed";;
    v44) echo "$out" | grep -q "ALL V44 PASSED" || extra="v44 checks failed";;
    v42) echo "$out" | grep -q "ALL V42 PASSED" || extra="v42 checks failed";;
    v39) echo "$out" | grep -q "all kept: True" || extra="positions changed";;
  esac
  # a test that never started, crashed or printed nothing has not passed
  if [ $rc -ne 0 ]; then extra="exit code $rc${extra:+, $extra}"; elif [ -z "$out" ]; then extra="no output"; fi
  if [ "$tb" = 0 ] && [ -z "$extra" ]; then pass=$((pass+1)); echo "PASS  $name"; else fail=$((fail+1)); echo "FAIL  $name ($tb tracebacks) $extra"; echo "$out" | grep -A6 Traceback | head -10; [ "$tb" = 0 ] && echo "$out" | tail -4 | sed 's/^/      /'; fi
}
run v24 t_v24.py; run v24b t_v24b.py; run v24c t_v24c.py; run v27 t_v27.py; run v26 t_v26.py; run v29 t_v29.py; run v30 t_v30.py; run v31 t_v31.py; run v33 t_v33.py
run v35 t_v35.py; run v36 t_v36.py; run v36b t_v36b.py; run v37 t_v37.py; run v39 t_v39.py
run reopen t_v40a.py; run v41 t_v41.py; run v42 t_v42.py; run v44 t_v44.py; run v45 t_v45.py; run v46 t_v46.py; run v47 t_v47.py; run v48 t_v48.py; run v49 t_v49.py; run v51 t_v51.py; run v52 t_v52.py; run v53 t_v53.py; run v54 t_v54.py; run probe t_probe.py; run persist t_persist.py
for s in 1 2 3 4 5; do run fuzz$s t_fuzz.py $s; done
for t in flip aud af img pan hwpan h resel; do run reg_$t reg/t_$t.py; done
for m in feeder stall manual x11kill tray; do run lost_$m reg/t_lost.py $m; done
echo "=== $pass passed, $fail failed   (logs: $LOGS)"
[ $fail -eq 0 ] && [ $pass -gt 0 ]

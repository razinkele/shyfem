#!/bin/bash
#------------------------------------------------------------------------
# weutro/EUTRO eco testcase gate — Phase 0.4 of
# docs/plans/2026-06-03-weutro-eco-fixes-plan.md
#
# Runs the 2D and 3D eco cases and asserts:
#   1. the run completes (shyfem exit 0)
#   2. no NaN/Inf/'***' in the .inf log
#   3. every pelagic state variable (701..709) stays >= -TOL  (positivity)
#   4. dissolved oxygen (706) stays within a physical range [0, 25] mg/L
# Prints a baseline min/aver/max summary per variable.
# The values come from `shyelab -write`, which must end with exit 0 (a
# shyelab that stops part way, SIGFPE on a NaN for example, has not
# shown the later records); NaN, Inf and '***' are found in its text,
# before awk turns a value into a number (gawk reads "NaN" and
# "Infinity" as 0).
#
# Requires shyfem + shyelab on PATH and an ECOLOGICAL=EUTRO build.
#   make fem ECOLOGICAL=EUTRO   (from repo root)
# Usage:  ./check_eco.sh [FILE.eutro.shy ...]
#   with files: checks 3 and 4 on these files only (no model run)
#------------------------------------------------------------------------
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"
# file arguments are made absolute before the cd
FILES=()
for f in "$@"; do case "$f" in /*) FILES+=("$f") ;; *) FILES+=("$PWD/$f") ;; esac; done
cd "$HERE"
BIN="${SHYFEM_BIN:-$HERE/../../../bin}"   # SHYFEM_BIN=<bin dir> to use another build
export PATH="$BIN:/usr/bin:$PATH"

# clean_case NAME...: delete every output of these cases before the run, so the
# gate cannot pass on a file an earlier run (another build) left behind. Inputs
# (STR, GRID/, INPUT/) are never touched. need FILE...: the run must have written them.
clean_case() { local n; for n in "$@"; do
  rm -f "$n".{eutro,hydro,fvl,lcz,merc}.shy "$n".{inf,run.log,rst,ext,flx}; done; }
need() { local f; for f in "$@"; do [ -s "$f" ] || {
  echo "FAIL: $f was not written by this run (no stale output is accepted; is the ecology module linked?)"; exit 1; }; done; }
TOL=0.0           # strict positivity: Phase 1 added a cmin=1e-5 floor in euler()
DO_MAX=25.0
rc=0

run_case() {
  local str="$1" tag="$2"
  echo "=================================================================="
  echo "CASE: $tag  ($str)"
  echo "=================================================================="
  clean_case "${str%.str}"; rm -f "${tag}.run.log"
  if ! timeout 600 shyfem "$str" > "${tag}.run.log" 2>&1; then
    echo "FAIL[$tag]: shyfem did not complete (see ${tag}.run.log)"; rc=1; return
  fi
  local inf="${str%.str}.inf"
  if grep -qiE "nan|infinity|\*\*\*\*" "$inf" 2>/dev/null; then
    echo "FAIL[$tag]: NaN/Inf/**** found in $inf"; rc=1
  fi
  local shy="${str%.str}.eutro.shy"
  if [ ! -f "$shy" ]; then echo "FAIL[$tag]: no bio output $shy"; rc=1; return; fi
  check_shy "$shy" "$tag"
  echo "PASS-checks[$tag] complete"
}

# check_shy SHY TAG: checks 3 and 4 on the records of one .eutro.shy file
check_shy() {
  local shy="$1" tag="$2" wlog wrc nrec
  wlog="$(mktemp)" || { echo "FAIL[$tag]: mktemp"; rc=1; return; }
  shyelab -write "$shy" > "$wlog" 2>&1
  wrc=$?
  if [ "$wrc" -ne 0 ]; then
    echo "FAIL[$tag]: shyelab -write $shy ended with exit $wrc after $(grep -c "l,ivar,min,aver,max" "$wlog") records"
    rm -f "$wlog"; rc=1; return
  fi

  nrec=$(grep -c "l,ivar,min,aver,max" "$wlog")
  if [ "${nrec:-0}" -lt 1 ]; then echo "FAIL[$tag]: shyelab produced no bio records"; rm -f "$wlog"; rc=1; return; fi

  grep "l,ivar,min,aver,max" "$wlog" \
    | awk -v tol="$TOL" -v domax="$DO_MAX" -v tag="$tag" '
      { seen++; l=$3; ivar=$4;
        # the text first: as numbers NaN and Infinity are 0
        if (($5 " " $6 " " $7) ~ /[Nn][Aa][Nn]|[Ii][Nn][Ff]|[*][*][*]/) {
          print "FAIL["tag"]: NaN, Inf or *** var "ivar" layer "l": "$5" "$6" "$7; bad=1; next }
        mn=$5+0; av=$6+0; mx=$7+0;
        if (ivar>=701 && ivar<=709 && mn < -tol) {printf "FAIL[%s]: negative var %d layer %d min=%g\n",tag,ivar,l,mn; bad=1}
        if (ivar==706 && (mx > domax)) {printf "FAIL[%s]: DO out of range var706 layer %d max=%g\n",tag,l,mx; bad=1}
      }
      END{ if(seen==0){print "FAIL: no records parsed"; exit 1}; if(bad) exit 1 }' || rc=1

  echo "--- baseline final-record summary (layer 1) ---"
  grep "l,ivar,min,aver,max" "$wlog" \
    | awk '$3==1 && $4>=701 && $4<=709 {printf "  var %d  min=%-12s aver=%-12s max=%-12s\n",$4,$5,$6,$7}' \
    | tail -9
  rm -f "$wlog"
}

if [ "${#FILES[@]}" -ge 1 ]; then
  for f in "${FILES[@]}"; do
    echo "=================================================================="
    echo "FILE: $f"
    if [ -f "$f" ]; then check_shy "$f" "$(basename "$f")"; else echo "FAIL: no file $f"; rc=1; fi
  done
  echo "=================================================================="
  if [ "$rc" -eq 0 ]; then echo "ECO GATE: PASS"; else echo "ECO GATE: FAIL"; fi
  exit $rc
fi

run_case eco_2d.str 2D
run_case eco_3d.str 3D

echo "=================================================================="
if [ "$rc" -eq 0 ]; then echo "ECO GATE: PASS"; else echo "ECO GATE: FAIL"; fi
exit $rc

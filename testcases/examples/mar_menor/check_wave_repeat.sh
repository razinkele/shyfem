#!/bin/bash
#------------------------------------------------------------------------
# The parametric wind wave model (iwave = 1) gives the same results in
# two runs of the same build (#536).
#
# The fetch of each element follows a line against the wind through the
# mesh (intersect, src/shyfem/waves_admin.f90).  When that line hit a node
# exactly, the start point was moved by up to 5 m in x and y with
# random_number, whose seed differs in each run: two identical runs gave
# wave heights differing by up to 0.03-0.1 m and mean periods by up to
# 0.3-1 s.  The offset is now a fixed function of the element and of the
# number of node hits, with no saved state (the fetch of each element is
# an OpenMP task).
#
# Usage:  ./check_wave_repeat.sh
#
# Every run is a copy of mm_hyd_41.str (3D, GOTM, wind from
# INPUT/wind09.txt) named for the run, one hour long, without its tilt
# lines, with a $waves section (iwave = 1, idtwav = '30m': two records)
# added before $extra.  The copies are made in this folder and removed
# with their outputs at the end; the logs go to a folder made with mktemp
# under ${TMPDIR:-/tmp}, removed when every row passed, kept and printed
# when one failed.  A run has ended only if it exits with 0 and its log
# has "simulation end".
#
#   1. one process, one OpenMP thread (nomp = 1), two runs: both end, each
#      says "parametric wave model initialized" once, its .wave.shy has
#      both records (shyelab -split writes 2 records of wheight, wper and
#      wdir), and every output file of the first run (.wave.shy, .ext
#      and .inf: idtout = '3h' writes no hydro record in an hour) equals
#      the one of the second byte for byte.  On the build before the fix
#      the .wave.shy files differ.
#   2. the same with four OpenMP threads (nomp = 4, OMP_NUM_THREADS =
#      OMP_THREAD_LIMIT = 4, OMP_DYNAMIC = false):
#      the fetch walks run as concurrent tasks.  Skipped (a line "SKIP
#      row 2: ...") when the log says the build cannot run in OpenMP
#      parallel mode, or the first run ends without saying it used four
#      threads (the build compiles with -fopenmp also with OMP=false, so
#      the row runs as a rule); a first run that does not end fails.
#
# Needs shyfem and shyelab on PATH and `make init` done.
# Exit code 0 (WAVE REPEAT CHECK: PASS) or 1 (WAVE REPEAT CHECK: FAIL).
#------------------------------------------------------------------------
set -u
[ "$#" = 0 ] || { echo "usage: $0"; exit 2; }
HERE="$(cd "$(dirname "$0")" && pwd)" || exit 1
cd "$HERE" || exit 1
rc=0
fail() { echo "WAVE REPEAT CHECK FAIL: $*"; rc=1; }
for t in shyfem shyelab; do
  command -v "$t" > /dev/null 2>&1 || { echo "WAVE REPEAT CHECK FAIL: $t is not on PATH"; exit 1; }
done
[ -f GRID/MM_coarse.bas ] || { echo "WAVE REPEAT CHECK FAIL: GRID/MM_coarse.bas is missing: run 'make init'"; exit 1; }
SCR="$(mktemp -d "${TMPDIR:-/tmp}/waverepeat.XXXXXX")" || exit 1
TAG="wrp$$"
cleanup() {
  local f
  for f in "$HERE/${TAG}_"*; do [ -e "$f" ] && rm -f "$f"; done
}
trap cleanup EXIT
trap 'cleanup; exit 130' INT TERM

WAVINI="parametric wave model initialized"
WAV='s/^\$extra[[:space:]]*$/$waves\n        iwave = 1\n        idtwav = '"'"'30m'"'"'\n$end\n\n&/'
NOMP='s/^\$para[[:space:]]*$/&\n        nomp = NOMP/'

# mkstr NAME NOMP: NAME.str, the copy of mm_hyd_41.str named NAME, one
# hour long, without the tilt lines, with nomp = NOMP and the $waves section
mkstr() {
  local name="$1" nomp="$2"
  sed -e "s/^        mm_hyd_41\$/        $name/" \
      -e "s/itend = '[^']*'/itend = '2009-01-01::01:00:00'/" \
      -e '/^[[:space:]]*ztilt[[:space:]]*=/d' -e '/^[[:space:]]*ktilt[[:space:]]*=/d' \
      -e '/^[[:space:]]*nomp[[:space:]]*=/d' \
      mm_hyd_41.str > "$name.str" || { fail "cannot copy mm_hyd_41.str to $name.str"; return 1; }
  sed -i -e "$WAV" -e "${NOMP/NOMP/$nomp}" "$name.str"
  if [ "$(grep -c "^        $name\$" "$name.str")" = 1 ] \
     && [ "$(grep -c "itend = '2009-01-01::01:00:00'" "$name.str")" = 1 ] \
     && ! grep -q 'ztilt\|ktilt' "$name.str" \
     && [ "$(grep -c "^        iwave = 1\$" "$name.str")" = 1 ] \
     && [ "$(grep -c "^        nomp = $nomp\$" "$name.str")" = 1 ]; then
    return 0
  fi
  fail "cannot make $name.str from mm_hyd_41.str"; return 1
}
ended() { [ "$1" = 0 ] && grep -q "simulation end" "$2"; }
count() { grep -cF -- "$2" "$1"; }
# run NAME THREADS: run NAME.str on THREADS OpenMP threads, log $SCR/NAME.log;
# OMP_THREAD_LIMIT and OMP_DYNAMIC are set too, as an inherited limit
# would make the team smaller while the log still names the nomp asked for
run() {
  OMP_NUM_THREADS="$2" OMP_THREAD_LIMIT="$2" OMP_DYNAMIC=false \
    timeout 900 nice -n 10 shyfem "$1.str" > "$SCR/$1.log" 2>&1 < /dev/null
}
# pair ROW A B THREADS: run A and B with THREADS threads; both must end,
# run the wave model, and write the same output files byte for byte
pair() {
  local row="$1" a="$2" b="$3" th="$4" r x n nd=0 nf=0
  for x in "$a" "$b"; do
    run "$x" "$th"; r=$?
    if ! ended "$r" "$SCR/$x.log"; then
      tail -3 "$SCR/$x.log"; fail "row $row: $x did not end (exit $r)"; return 1
    fi
    n=$(count "$SCR/$x.log" "$WAVINI")
    [ "$n" = 1 ] || { fail "row $row: $x says '$WAVINI' $n times (expected 1)"; return 1; }
    [ -s "$x.wave.shy" ] || { fail "row $row: $x wrote no .wave.shy"; return 1; }
  done
  for x in "$a".*; do
    case "$x" in *.str) continue ;; esac
    nf=$((nf + 1))
    if [ ! -f "$b${x#"$a"}" ]; then
      nd=$((nd + 1)); echo "  ${x#"$a"}: missing in the second run"
    elif ! cmp -s "$x" "$b${x#"$a"}"; then
      nd=$((nd + 1)); echo "  ${x#"$a"}: differs"
    fi
  done
  for x in wave.shy ext inf; do
    [ -s "$a.$x" ] || { fail "row $row: $a wrote no .$x"; return 1; }
  done
  if [ "$nd" = 0 ]; then echo "  $nf output files, byte-identical"
  else fail "row $row: $nd of $nf output files differ between two runs"; fi
}

A="${TAG}_a"; B="${TAG}_b"
echo "=== 1. one process, one OpenMP thread, iwave = 1: two runs give the same files"
if mkstr "$A" 1 && mkstr "$B" 1; then
  # the two copies differ only in their names
  [ "$(diff <(sed "s/$A/X/" "$A.str") <(sed "s/$B/X/" "$B.str") | wc -l)" = 0 ] \
    || fail "row 1: the two STR copies differ beyond their names"
  pair 1 "$A" "$B" 1
  if [ -f "$A.wave.shy" ]; then
    # the wave file has both records and the three variables
    (mkdir -p "$SCR/split" && cd "$SCR/split" \
      && shyelab -split "$HERE/$A.wave.shy" > split.log 2>&1 < /dev/null)
    n=$(grep -c "^ *2  *time records written" "$SCR/split/split.log")
    [ "$n" = 1 ] || fail "row 1: shyelab -split did not write 2 time records of $A.wave.shy"
    for x in wheight wper wdir; do
      [ -s "$SCR/split/$x.shy" ] || fail "row 1: shyelab -split wrote no $x.shy"
    done
    [ "$rc" = 0 ] && echo "  $A.wave.shy: 2 records of wheight, wper and wdir"
  fi
fi

C="${TAG}_c"; D="${TAG}_d"
echo "=== 2. one process, four OpenMP threads, iwave = 1: two runs give the same files"
if mkstr "$C" 4 && mkstr "$D" 4; then
  # a probe run: does this build use four threads?  (pair runs it again)
  run "$C" 4; r=$?
  if grep -q "the program cannot run in OMP parallel mode" "$SCR/$C.log"; then
    echo "SKIP row 2: this build cannot run in OpenMP parallel mode"
  elif ! ended "$r" "$SCR/$C.log"; then
    tail -3 "$SCR/$C.log"; fail "row 2: the probe run $C did not end (exit $r)"
  elif ! grep -q "for simulation used OMP threads: *4\$" "$SCR/$C.log"; then
    echo "SKIP row 2: the run did not use four OpenMP threads ($(grep -o 'used OMP threads: *[0-9]*' "$SCR/$C.log" | head -1))"
  else
    pair 2 "$C" "$D" 4
  fi
fi

echo "=================================================================="
if [ "$rc" = 0 ]; then
  rm -rf "$SCR"
  echo "WAVE REPEAT CHECK: PASS"
else
  echo "logs kept in $SCR"
  echo "WAVE REPEAT CHECK: FAIL"
fi
exit "$rc"

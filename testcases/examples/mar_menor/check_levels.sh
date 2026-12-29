#!/bin/bash
#------------------------------------------------------------------------
# The layer set-ups of adjust_levels (src/shyfem/initialize.f90), issue
# #408: the set-ups its header lists as valid, against twins that give
# the same levels in a $levels section.
#
# Usage:  ./check_levels.sh            (NP=4 ./check_levels.sh: 4 processes)
#
# Each run is a 30-minute copy of mm_hyd_41.str (deepest point 74.62 m;
# without the tilt lines, outputs every 300 s) in a folder of its own
# under a folder made with mktemp under ${TMPDIR:-/tmp} (removed when
# every row passed, kept and named when one failed), all with the same
# run name, so that the output files of two runs can be compared byte for
# byte.  A run has ended only if shyfem exits with 0, its log has
# "simulation end" and no "STOP" line.  A row passes when the set-up and
# its twin both end and their .hydro.shy, .ts.shy and .ext files are
# equal (cmp): the files carry the levels in their header and every value
# of the run.
#
#   1. only dzreg (dzreg = 5): regular zeta levels 5 ... 75; the twin
#      gives them in $levels.  Before #408 the levels made stopped at 70
#      (the estimate of the number of levels had no level for the part
#      of the depth below the last multiple of dzreg): "adjust_levels:
#      not enough layers".
#   2. nsigma, dzreg and hsigma (5, 5, 1): sigma levels to 1 m, zeta
#      levels 6 ... 76 below; the twin gives -0.2 ... -1 6 ... 76 in
#      $levels with hsigma = 1 (sigma and zeta levels and hsigma).
#      Before #408 the zeta levels stopped at 71: not enough layers.
#   3. sigma levels in $levels (-0.2 ... -1), dzreg and hsigma (5, 1):
#      the levels of row 2, and its twin.  Before #408: as row 2.
#   4. zeta levels in $levels (those of mm_hyd_41.str, 1 ... 80), nsigma
#      and hsigma (5, 1): sigma levels to 1 m on top of the zeta levels;
#      the twin gives -0.2 ... -1 2 3 ... 80 with hsigma = 1.  Before
#      #408 the copy that moves the zeta levels down overwrote what it
#      had still to copy (it went upwards): the levels were -0.2 -0.4
#      -0.6 -0.8 1 2 3 4 1 2 3 4 ... (not enough layers).
#   5. set-ups that ran before #408, with their twins: row 2 with
#      dzreg = 2 (its zeta levels reached the bottom: 3 ... 75); only
#      dzreg with the deepest point a multiple of it (dzreg = 74.6232452
#      and 37.3116226: one and two levels); and zeta levels 1 80 (fewer
#      than nsigma = 5, so the copy of row 4 does not overlap) with
#      nsigma and hsigma (5, 1).
#   6. only dzreg = 0.22751, a step at which the deepest point lies just
#      below a multiple of dzreg: 328 levels would reach 74.62324 by
#      their sum in exact numbers, but make_zeta_levels sums them in
#      real and the 328th is 74.62305, 0.0002 short of the deepest
#      point.  The run must end (no twin: the levels are those sums).
#      With one level more than the multiples (int(hmax/dzreg) + 1 in
#      estimate_nlv) it stops with "not enough layers"; #408 gives two.
#
# hsigma is 1, the least depth of the basin (hmin = 1): an element whose
# depth is less than hsigma must have one depth at each of its nodes
# (set_hkv_and_hev: "depth not unique"), which this basin has nowhere;
# with hsigma = 2 the twins of rows 2 and 3 stop there also before #408.
# Row 5 needs the deepest point to be 74.6232452 ("maximum depth:" of the
# first run; checked).
#
# Needs shyfem on PATH (and mpirun for NP > 1) and `make init` done.
# Exit code 0 (LEVELS CHECK: PASS) or 1 (LEVELS CHECK: FAIL).
#------------------------------------------------------------------------
set -u
HERE="$(cd "$(dirname "$0")" && pwd)" || exit 1
cd "$HERE" || exit 1
NP="${NP:-1}"
rc=0
fail() { echo "LEVELS CHECK FAIL: $*"; rc=1; }

command -v shyfem > /dev/null 2>&1 || { echo "LEVELS CHECK FAIL: shyfem is not on PATH"; exit 1; }
if [ "$NP" -gt 1 ]; then
  command -v mpirun > /dev/null 2>&1 || { echo "LEVELS CHECK FAIL: NP=$NP and mpirun is not on PATH"; exit 1; }
fi
[ -f GRID/MM_coarse_smooth.bas ] || { echo "LEVELS CHECK FAIL: GRID/MM_coarse_smooth.bas is missing: run 'make init'"; exit 1; }
[ "$(grep -c '^        1 2 3 4 5 6 7 8 9 10 12 15 20 30 40 50 60 70 80$' mm_hyd_41.str)" = 1 ] \
  || { echo "LEVELS CHECK FAIL: cannot find the \$levels line of mm_hyd_41.str"; exit 1; }

SCR="$(mktemp -d "${TMPDIR:-/tmp}/levels.XXXXXX")" || exit 1
RUN=lv

# mkrun NAME PARA LEVELS: $SCR/NAME/$RUN.str from mm_hyd_41.str, with the
# line PARA added to $para (none if empty) and the $levels section given
# the values LEVELS (none if "-": no $levels section)
mkrun() {
  local d="$SCR/$1" para="$2" levels="$3" body
  mkdir "$d" || { fail "cannot make $d"; return 1; }
  ln -s "$HERE/GRID" "$d/GRID" && ln -s "$HERE/INPUT" "$d/INPUT" || { fail "cannot link GRID and INPUT in $d"; return 1; }
  if [ "$levels" = - ]; then
    body=""
  else
    body=$(echo "$levels" | fold -s -w 60 | sed 's/^/        /')
  fi
  awk -v para="$para" -v body="$body" -v run="$RUN" '
    /^[[:space:]]*ztilt[[:space:]]*=/ || /^[[:space:]]*ktilt[[:space:]]*=/ { next }
    /^        mm_hyd_41$/ { print "        " run; next }
    /^\$levels$/ { inlev = 1; if (body != "") { print; print body }; next }
    inlev && /^\$end$/ { inlev = 0; if (body != "") print; next }
    inlev { next }
    /^        iturb = 1 / { print; if (para != "") print "        " para; next }
    { print }' mm_hyd_41.str \
  | sed -e "s/itend = '[^']*'/itend = '2009-01-01::00:30:00'/" \
        -e "s/idtout = '[^']*'/idtout = '300s'/" \
        -e "s/idtcon = '[^']*'/idtcon = '300s'/" > "$d/$RUN.str"
  if [ -n "$para" ] && [ "$(grep -cF "        $para" "$d/$RUN.str")" != 1 ]; then
    fail "$1: the line '$para' did not go into \$para"; return 1
  fi
  if [ "$(grep -c "itend = '2009-01-01::00:30:00'" "$d/$RUN.str")" != 1 ] \
     || [ "$(grep -c "idtout = '300s'" "$d/$RUN.str")" != 1 ] \
     || [ "$(grep -c 'tilt' "$d/$RUN.str")" != 0 ]; then
    fail "$1: an edit of mm_hyd_41.str did not apply"; return 1
  fi
  return 0
}

# runit NAME: shyfem (or mpirun -np NP shyfem) in $SCR/NAME; 0 if it ended
runit() {
  local d="$SCR/$1" r
  if [ "$NP" -gt 1 ]; then
    ( cd "$d" && timeout 900 nice -n 10 mpirun --oversubscribe -np "$NP" shyfem "$RUN.str" > run.log 2>&1 < /dev/null ); r=$?
  else
    ( cd "$d" && timeout 900 nice -n 10 shyfem "$RUN.str" > run.log 2>&1 < /dev/null ); r=$?
  fi
  if [ "$r" = 0 ] && grep -q "simulation end" "$d/run.log" && ! grep -q "STOP" "$d/run.log"; then
    return 0
  fi
  echo "    $1: exit $r; $(grep -h 'STOP\|nlv,hlv(nlv),hmax\|error stop' "$d/run.log" | head -2 | tr -s ' ' | tr '\n' ' ')"
  return 1
}

# levels NAME: the hlv values the run printed (adjust_levels); not on
# several processes, whose lines mix in the log
levels() {
  [ "$NP" -gt 1 ] && return 0
  awk '/^ *hlv: / { on = 1; sub(/^ *hlv: */, "") } /^ *hldv: / { if (on) exit } on { printf "%s ", $0 }' \
    "$SCR/$1/run.log" | tr -s ' ' | sed 's/ $//'
}

# twin ROW NAME TWIN: both ended and their output files are equal
twin() {
  local row="$1" a="$2" b="$3" f bad="" ok=1
  runit "$a" || ok=0
  runit "$b" || ok=0
  if [ "$ok" = 0 ]; then
    fail "row $row: $a or its twin $b did not end (logs in $SCR/$a, $SCR/$b)"; return 1
  fi
  for f in "$RUN.hydro.shy" "$RUN.ts.shy" "$RUN.ext"; do
    if [ ! -s "$SCR/$a/$f" ]; then bad="$bad $f (missing)"; continue; fi
    cmp -s "$SCR/$a/$f" "$SCR/$b/$f" || bad="$bad $f"
  done
  if [ -n "$bad" ]; then
    fail "row $row: $a and its twin $b differ:$bad (levels: '$(levels "$a")' and '$(levels "$b")')"; return 1
  fi
  if [ "$NP" -gt 1 ]; then
    echo "  $a = $b: the outputs equal"
  else
    echo "  $a = $b: $(levels "$a" | wc -w) levels, the outputs equal"
  fi
}

SIG="-0.2 -0.4 -0.6 -0.8 -1"
seqs() { seq "$1" "$2" "$3" | tr '\n' ' ' | sed 's/ $//'; }

echo "=== processes: $NP"
echo "=== 1. only dzreg"
mkrun dz "dzreg = 5." - && mkrun dzt "" "$(seqs 5 5 75)" && twin 1 dz dzt

echo "=== 2. nsigma, dzreg and hsigma"
mkrun hy "nsigma = 5  hsigma = 1.  dzreg = 5." - \
  && mkrun hyt "hsigma = 1." "$SIG $(seqs 6 5 76)" && twin 2 hy hyt

echo "=== 3. sigma levels, dzreg and hsigma"
mkrun sg "hsigma = 1.  dzreg = 5." "$SIG" && twin 3 sg hyt

echo "=== 4. zeta levels, nsigma and hsigma"
mkrun zs "nsigma = 5  hsigma = 1." "1 2 3 4 5 6 7 8 9 10 12 15 20 30 40 50 60 70 80" \
  && mkrun zst "hsigma = 1." "$SIG 2 3 4 5 6 7 8 9 10 12 15 20 30 40 50 60 70 80" \
  && twin 4 zs zst

echo "=== 5. set-ups that ran before #408"
mkrun hy2 "nsigma = 5  hsigma = 1.  dzreg = 2." - \
  && mkrun hy2t "hsigma = 1." "$SIG $(seqs 3 2 75)" && twin 5 hy2 hy2t
hmax=$(awk '$1 == "maximum" && $2 == "depth:" { print $3; exit }' "$SCR/dzt/run.log" 2> /dev/null)
if [ "$hmax" != 74.6232452 ]; then
  fail "row 5: the deepest point is '${hmax:-unknown}', not 74.6232452 (log of dzt)"
else
  mkrun dzx "dzreg = 74.6232452" - && mkrun dzxt "" "74.6232452" && twin 5 dzx dzxt
  mkrun dz2x "dzreg = 37.3116226" - && mkrun dz2xt "" "37.3116226 74.6232452" && twin 5 dz2x dz2xt
fi
mkrun zs2 "nsigma = 5  hsigma = 1." "1 80" \
  && mkrun zs2t "hsigma = 1." "$SIG 80" && twin 5 zs2 zs2t

echo "=== 6. only dzreg, the deepest point just below a multiple of it"
if mkrun dzr "dzreg = 0.22751" - && runit dzr; then
  if [ "$NP" -gt 1 ]; then
    echo "  dzr ended"
  else
    echo "  dzr ended: $(levels dzr | wc -w) levels, the last $(levels dzr | awk '{ print $NF }')"
  fi
else
  fail "row 6: only dzreg = 0.22751 did not end (log in $SCR/dzr)"
fi

if [ "$rc" = 0 ]; then
  echo "LEVELS CHECK: PASS"
  rm -rf "$SCR"
else
  echo "LEVELS CHECK: FAIL (logs in $SCR)"
fi
exit "$rc"

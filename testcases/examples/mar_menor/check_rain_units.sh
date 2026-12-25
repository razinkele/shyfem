#!/bin/bash
#------------------------------------------------------------------------
# Rain units: the rain factor rfact is a real number, and the meteo
# output file writes the rain in mm/day.
#
# Usage:  ./check_rain_units.sh
#
# Each row runs a scratch copy of mm_hyd_41.str for two hours (run name of
# its own, made by sed in this folder, its outputs removed at the end; the
# logs go to a folder made with mktemp under ${TMPDIR:-/tmp}, removed when
# every row passed, kept and named when one failed): without the tilt
# lines, hydro output every 1800 s, a constant rain of 10 mm/day (a rain
# file of its own with two records, 10.0 each) and the rain written to the
# meteo file every 1800 s (imetout = 100, idtmet = '1800s').  A run has
# ended only if it exits with 0, its log has "simulation end" and no
# "STOP" line.  The rain is read at node 868 with shyelab -node (three
# decimals, series rain.2d.1, four records); TOL is 0.002 mm/day.
#
#   1. rfact left out (default 1.): the rain is 10.000 at every record.
#   2. rfact = 0.25: 2.500.  It was read with nint, so 0.25 became 0 and
#      the rain was silently zero (any factor below 0.5 did that).
#   3. rfact = 2.4: 24.000 (nint gave 2, so 20.000).
#
# Before the output fix every row wrote 0.000: the meteo output turned
# the rain from m/s back to mm/day with 86400/1000 in place of
# 86400*1000, a value a million times too small (upstream BUGZCONV).
#
# Needs shyfem and shyelab on PATH and `make init` done.
# Exit code 0 (RAIN UNITS CHECK: PASS) or 1 (RAIN UNITS CHECK: FAIL).
#------------------------------------------------------------------------
set -u
HERE="$(cd "$(dirname "$0")" && pwd)" || exit 1
cd "$HERE" || exit 1
rc=0
fail() { echo "RAIN UNITS CHECK FAIL: $*"; rc=1; }

NODE=868			# external node ("center of lagoon" in $extra)
TOL=0.002			# mm/day, three decimals of shyelab -node

for t in shyfem shyelab; do
  command -v "$t" > /dev/null 2>&1 || { echo "RAIN UNITS CHECK FAIL: $t is not on PATH"; exit 1; }
done
[ -f GRID/MM_coarse_smooth.bas ] || { echo "RAIN UNITS CHECK FAIL: GRID/MM_coarse_smooth.bas is missing: run 'make init'"; exit 1; }

SCR="$(mktemp -d "${TMPDIR:-/tmp}/rainunits.XXXXXX")" || exit 1
TAG="ru$$_"			# the _ ends the PID: the cleanup glob of PID 123 misses PID 1234
cleanup() {
  local f
  for f in "$HERE/${TAG}"*; do [ -e "$f" ] && rm -f "$f"; done
}
trap cleanup EXIT
trap 'cleanup; exit 130' INT TERM

[ "$(grep -c '^        mm_hyd_41$' mm_hyd_41.str)" = 1 ] \
  && [ "$(grep -c "^        rain='INPUT/rain09.txt'\$" mm_hyd_41.str)" = 1 ] \
  || { echo "RAIN UNITS CHECK FAIL: cannot find the run name or rain line of mm_hyd_41.str"; exit 1; }

printf '%s\n' "2009-01-01::00:00:00   10.0" "2009-01-02::00:00:00   10.0" > "${TAG}rain.txt"

# make_str NAME [RFACT]: the scratch copy NAME.str of mm_hyd_41.str, two
# hours, constant rain, rain in the meteo file (and rfact = RFACT)
make_str() {
  local extra="        imetout = 100      idtmet = '1800s'"
  [ -n "${2:-}" ] && extra="$extra      rfact = $2"
  sed -e '/^[[:space:]]*ztilt[[:space:]]*=/d' -e '/^[[:space:]]*ktilt[[:space:]]*=/d' \
      -e "s/^        mm_hyd_41\$/        $1/" \
      -e "s/itanf = '[^']*'/itanf = '2009-01-01'/" \
      -e "s/itend = '[^']*'/itend = '2009-01-01::02:00:00'/" \
      -e "s/idtout = '[^']*'/idtout = '1800s'/" \
      -e "s#^        rain='INPUT/rain09.txt'\$#        rain='${TAG}rain.txt'#" \
      -e "s/^\(        iturb = 1      ievap = 1       hmin = 1\.    aapar = 0\.\)\$/\1\n$extra/" \
      mm_hyd_41.str > "$1.str"
  [ "$(grep -c "^$extra\$" "$1.str")" = 1 ] \
    && [ "$(grep -c "^        rain='${TAG}rain.txt'\$" "$1.str")" = 1 ] \
    && [ "$(grep -c "idtout = '1800s'" "$1.str")" = 1 ] \
    || { echo "RAIN UNITS CHECK FAIL: a sed expression did not apply to $1.str"; exit 1; }
}

# row N RUN EXPECTED [RFACT]: run RUN, read the rain at NODE, compare
row() {
  local n="$1" run="$2" want="$3" r d bad nrec
  make_str "$run" "${4:-}"
  timeout 600 nice -n 10 shyfem "$run.str" > "$SCR/$run.log" 2>&1; r=$?
  if [ "$r" != 0 ] || ! grep -q "simulation end" "$SCR/$run.log" || grep -q "STOP" "$SCR/$run.log"; then
    grep "STOP\|error stop" "$SCR/$run.log" | head -3
    fail "row $n: the run $run did not end (exit $r)"; return
  fi
  d="$SCR/$run"
  mkdir "$d" || { fail "row $n: cannot make $d"; return; }
  ( cd "$d" && shyelab -node "$NODE" "$HERE/$run.meteo.shy" > shyelab.log 2>&1 ); r=$?
  [ "$r" = 0 ] || { fail "row $n: shyelab -node $NODE on $run.meteo.shy exit $r"; return; }
  nrec=$(grep -vc '^#' "$d/rain.2d.1" 2> /dev/null)
  [ "${nrec:-0}" = 4 ] || { fail "row $n: rain.2d.1 of $run has ${nrec:-no} records, not 4"; return; }
  bad=$(awk -v w="$want" -v t="$TOL" '$1 !~ /^#/ && ($2-w > t || w-$2 > t) { printf "%s %s; ", $1, $2 }' "$d/rain.2d.1")
  echo "  row $n (rfact ${4:-left out}): rain $(awk '$1 !~ /^#/ { printf "%s ", $2 }' "$d/rain.2d.1")(expected $want)"
  [ -z "$bad" ] || fail "row $n: rain not $want mm/day at: $bad"
}

row 1 "${TAG}a" 10.000
row 2 "${TAG}b" 2.500 0.25
row 3 "${TAG}c" 24.000 2.4

if [ "$rc" -eq 0 ]; then
  rm -rf "$SCR"
  echo "RAIN UNITS CHECK: PASS"
else
  echo "RAIN UNITS CHECK: FAIL (logs kept in $SCR)"
fi
exit "$rc"

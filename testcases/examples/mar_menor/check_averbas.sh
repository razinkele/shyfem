#!/bin/bash
#------------------------------------------------------------------------
# shyelab -averbas (the basin average, the web UI's Basin Average),
# issues #380, #382 and #386.
#
# Usage:  ./check_averbas.sh
#
# One serial run of a scratch copy of mm_hyd_41.str for two hours (run
# name of its own, made by sed in this folder, its outputs removed at the
# end; the logs and the shyelab folders go to a folder made with mktemp
# under ${TMPDIR:-/tmp}, removed when every row passed, kept and named
# when one failed): without the tilt lines, the hydro, T/S and meteo
# files written every 1800 s (four records each; the meteo file with the
# wind, imetout = 1: the components wxv, wyv with the same id 21, the
# speed and the pressure).  A run has ended only if its launcher exits
# with 0, its log has "simulation end" and no "STOP" line.  shyelab must
# exit with 0 and print no "file already open" and no "error stop".
# Values are read from the .0d.0 files (min, average or percentile, max,
# std, total; three decimals); TOL is 0.002.
#
#   1. the meteo file: the series wind-x, wind-y, windspeed and airp,
#      four records each.  The wind of INPUT/wind09.txt is one point, the
#      same over the basin: at 01:00:00 (1.39 m/s from 270 degrees)
#      minimum, average and maximum are 1.390 for wind-x and windspeed and
#      0.000 for wind-y; the pressure is the standard 101325.000 Pa.
#      Before #380 the two wind components opened the same file: shyelab
#      stopped with "file already open: wind.0d.0" (exit code 0), and the
#      average was Infinity.
#   2. the T/S file: salt and temp, four records each; at every record
#      the average is a number between minimum and maximum, and for salt
#      (the river freshens a corner: minimum 8 to 24, average about 35)
#      the average is more than 1 above the minimum.  Before #380 the
#      average was Infinity: the flag of the percentile was never set
#      without -percentile, the build sets logicals to true
#      (-finit-logical=true), and with the default perc = -1 the
#      "percentile" of index nint(-n/100), before the array, replaced the
#      average.  With only the index limited to 1..n the
#      average would be the minimum: the gap catches that.  (The total is
#      not checked: shy_write_aver writes it as average times volume.)
#   3. the hydro file: zeta, vel-x, vel-y and curspeed (the current
#      speed, id 6), four records each, averages between minimum and
#      maximum; the zeta average (make_aver_2d, the only series that
#      takes it; salt takes make_aver_3d) more than 0.005 above the
#      minimum (the smallest gap of the run is 0.010).  Before #380 the u
#      and v of the hydro branch (both id 2) opened the same file: shyelab
#      stopped with "file already open: vel.0d.0" (exit code 0).  Before
#      #386 the zeta values of this row and of row 6 were not the water
#      level's (row 7): this row passed on them all the same.
#   4. -percentile on the T/S file: with 100 the percentile column is the
#      maximum, with 0.001 (an index nint(n*p/100) of 0) the minimum, at
#      every record of salt and temp.  Before #380 the index was not
#      limited to 1..n: 0.001 gave index 0, the element before the array.
#
# Rows 5 and 6 use -areas with a polygon over the east part of the
# lagoon (written by this script; 841 of the 1402 nodes): it leaves out
# the river (node 218, on the west side).  Most of the open boundary (on
# the east side) is inside it.  With -areas only the nodes inside count;
# the minimum and maximum written are the area's (#382).
#   5. the T/S file with -areas: first the polygon must leave out the
#      corner the river freshens (at every record the salt minimum of the
#      area more than 1 above the basin's of row 2); then -percentile 100
#      gives the area maximum and 0.001 the area minimum, salt and temp.
#      Before #382 make_aver_3d put every layer of every node into the
#      percentile: the basin's percentile, salt 0.001 (8.352 to 24.298)
#      below the area minimum (35.000).  Only that check tells the builds
#      apart: the salt maximum and both ends of temp are the same in the
#      area and in the basin.
#   6. the hydro file with -areas: the same for zeta (make_aver_2d) and
#      curspeed (make_aver_3d; its ends are the same in the area and in
#      the basin).  Before #382 make_aver_2d sorted all the entries of
#      its percentile array, also those of the nodes outside the area,
#      never set: what the memory held (-percentile 100 gave 0.095 where
#      the area maximum was -0.014).  That RED depends on the memory; the
#      stable RED of #382 is row 5.
#   7. the water level of the hydro file, which has more than one layer
#      (19; the row fails if the file has one): minimum, average, maximum
#      and std of zeta.0d.0 are those of shyelab -averbas on the zeta.shy
#      that shyelab -split writes (one layer).  Before #386
#      shy_make_basin_aver passed the layers of the file, not 1, as the
#      first dimension of the water level: make_aver_2d read every 19th
#      value and then past the end of the array (an average of -0.005 and
#      a maximum of 0.006 where the water level had -0.033 and -0.028).
# Not checked: an -areas line around no node.
#
# Needs shyfem and shyelab on PATH and `make init` done.
# Exit code 0 (AVERBAS CHECK: PASS) or 1 (AVERBAS CHECK: FAIL).
#------------------------------------------------------------------------
set -u
HERE="$(cd "$(dirname "$0")" && pwd)" || exit 1
cd "$HERE" || exit 1
rc=0
fail() { echo "AVERBAS CHECK FAIL: $*"; rc=1; }

TOL=0.002

for t in shyfem shyelab; do
  command -v "$t" > /dev/null 2>&1 || { echo "AVERBAS CHECK FAIL: $t is not on PATH"; exit 1; }
done
[ -f GRID/MM_coarse_smooth.bas ] || { echo "AVERBAS CHECK FAIL: GRID/MM_coarse_smooth.bas is missing: run 'make init'"; exit 1; }

SCR="$(mktemp -d "${TMPDIR:-/tmp}/averbas.XXXXXX")" || exit 1
TAG="ab$$_"			# the _ ends the PID: the cleanup glob of PID 123 misses PID 1234
cleanup() {
  local f
  for f in "$HERE/${TAG}"*; do [ -e "$f" ] && rm -f "$f"; done
}
trap cleanup EXIT
trap 'cleanup; exit 130' INT TERM

[ "$(grep -c '^        mm_hyd_41$' mm_hyd_41.str)" = 1 ] \
  || { echo "AVERBAS CHECK FAIL: cannot find the run name line of mm_hyd_41.str"; exit 1; }
RUN="${TAG}r"
extra="        imetout = 1      idtmet = '1800s'"
sed -e '/^[[:space:]]*ztilt[[:space:]]*=/d' -e '/^[[:space:]]*ktilt[[:space:]]*=/d' \
    -e "s/^        mm_hyd_41\$/        $RUN/" \
    -e "s/itanf = '[^']*'/itanf = '2009-01-01'/" \
    -e "s/itend = '[^']*'/itend = '2009-01-01::02:00:00'/" \
    -e "s/idtout = '[^']*'/idtout = '1800s'/" \
    -e "s/idtcon = '[^']*'/idtcon = '1800s'/" \
    -e "s/^\(        iturb = 1      ievap = 1       hmin = 1\.    aapar = 0\.\)\$/\1\n$extra/" \
    mm_hyd_41.str > "$RUN.str"
[ "$(grep -c "^$extra\$" "$RUN.str")" = 1 ] && [ "$(grep -c "idtout = '1800s'" "$RUN.str")" = 1 ] \
  && [ "$(grep -c "idtcon = '1800s'" "$RUN.str")" = 1 ] \
  || { echo "AVERBAS CHECK FAIL: a sed expression did not apply to $RUN.str"; exit 1; }

timeout 600 nice -n 10 shyfem "$RUN.str" > "$SCR/run.log" 2>&1; r=$?
if [ "$r" = 0 ] && grep -q "simulation end" "$SCR/run.log" && ! grep -q "STOP" "$SCR/run.log"; then
  echo "  $RUN ended"
else
  grep "STOP" "$SCR/run.log" | head -3; tail -2 "$SCR/run.log"
  echo "AVERBAS CHECK FAIL: the run did not end (exit $r)"; echo "AVERBAS CHECK: FAIL (logs in $SCR)"; exit 1
fi

# averbas ROW NAME FILE [OPTIONS...]: shyelab -averbas OPTIONS FILE in
# $SCR/NAME (FILE of this folder, or an absolute path); 0 if it exited 0
# without "file already open"/"error stop"
averbas() {
  local row="$1" d="$SCR/$2" f="$3" r
  shift 3
  mkdir "$d" || { fail "row $row: cannot make $d"; return 1; }
  case "$f" in /*) ;; *) f="$HERE/$f" ;; esac
  ( cd "$d" && shyelab -averbas "$@" "$f" > shyelab.log 2>&1 ); r=$?
  if [ "$r" != 0 ] || grep -q "file already open\|error stop" "$d/shyelab.log"; then
    grep "file already open\|error stop" "$d/shyelab.log" | head -2
    fail "row $row: shyelab -averbas $* on $f failed (exit $r)"; return 1
  fi
  return 0
}

# records ROW NAME SERIES...: each series of $SCR/NAME has four records
records() {
  local row="$1" d="$SCR/$2" s n bad=0
  shift 2
  for s in "$@"; do
    n=$(grep -vc '^#' "$d/$s.0d.0" 2> /dev/null)
    [ "${n:-0}" = 4 ] || { fail "row $row: $s.0d.0 has ${n:-no} records, not 4 (files: $(cd "$d" && ls | tr '\n' ' '))"; bad=1; }
  done
  return $bad
}

# at NAME SERIES TIME COL: column COL (2 = min, 3 = average, 4 = max) of
# SERIES at TIME
at() { awk -v t="$3" -v c="$4" '$1 == t { print $c; exit }' "$SCR/$1/$2.0d.0" 2> /dev/null; }

# near A B: |A - B| <= TOL, both numbers
near() {
  awk -v a="$1" -v b="$2" -v t="$TOL" 'BEGIN {
    if (a !~ /^-?[0-9]+(\.[0-9]*)?$/ || b !~ /^-?[0-9]+(\.[0-9]*)?$/) exit 1
    exit !(a-b <= t && b-a <= t) }'
}

# inside ROW NAME SERIES GAP: at every record the average is a number
# between min and max and more than GAP above min (GAP 0: no gap asked)
inside() {
  local bad gap
  bad=$(awk -v g="$4" -v tol="$TOL" '
    /^#/ { next }
    { num = "^-?[0-9]+(\\.[0-9]*)?$"
      if ($3 !~ num || $2 !~ num || $4 !~ num) { printf "%s: average %s; ", $1, $3; next }
      if ($3 < $2 - tol || $3 > $4 + tol) { printf "%s: average %s not in [%s, %s]; ", $1, $3, $2, $4; next }
      if (g > 0 && $3 - $2 <= g) printf "%s: average %s not more than %s above min %s; ", $1, $3, g, $2 }' \
    "$SCR/$2/$3.0d.0")
  gap=$(awk '!/^#/ { d = $3 - $2; if (n++ == 0 || d < m) m = d } END { printf "%.3f", m }' "$SCR/$2/$3.0d.0")
  if [ "$4" = 0 ]; then
    echo "  $2 $3: ${bad:-average inside [min, max] at every record}"
  else
    echo "  $2 $3: ${bad:-average inside [min, max] and more than $4 above min at every record (smallest: $gap)}"
  fi
  [ -z "$bad" ] || fail "row $1: $3 of $2 (records above)"
}

# ends ROW D100 D0 SERIES: at every record the percentile of $SCR/D100
# (-percentile 100) is its maximum and the one of $SCR/D0 (-percentile
# 0.001) its minimum
ends() {
  local bad
  bad=$(paste "$SCR/$2/$4.0d.0" "$SCR/$3/$4.0d.0" | awk -v t="$TOL" '
    /^#/ { next }
    { num = "^-?[0-9]+(\\.[0-9]*)?$"
      if ($3 !~ num || $9 !~ num) { printf "%s: percentile %s / %s; ", $1, $3, $9; next }
      if ($4 !~ num || $8 !~ num) { printf "%s: max %s, min %s; ", $1, $4, $8; next }
      if ($3 - $4 > t || $4 - $3 > t) printf "%s: percentile 100 = %s, max %s; ", $1, $3, $4
      if ($9 - $8 > t || $8 - $9 > t) printf "%s: percentile 0.001 = %s, min %s; ", $7, $9, $8 }')
  echo "  $2/$3 $4: ${bad:-percentile 100 = max and percentile 0.001 = min at every record}"
  [ -z "$bad" ] || fail "row $1: $4 (records above)"
}

echo "=== 1. the meteo file: wind-x, wind-y, windspeed, airp"
if averbas 1 meteo "$RUN.meteo.shy" && records 1 meteo wind-x wind-y windspeed airp; then
  for c in 2 3 4; do
    for sv in wind-x:1.390 wind-y:0.000 windspeed:1.390 airp:101325.000; do
      s=${sv%%:*}; v=${sv#*:}; x=$(at meteo "$s" 2009-01-01::01:00:00 $c)
      near "$x" "$v" || fail "row 1: $s at 01:00:00, column $c, is '$x', not $v"
    done
  done
  echo "  01:00:00: wind-x, wind-y, windspeed, airp (min, average, max) compared with 1.390, 0.000, 1.390, 101325.000"
fi

echo "=== 2. the T/S file: salt, temp"
if averbas 2 ts "$RUN.ts.shy" && records 2 ts salt temp; then
  inside 2 ts salt 1
  inside 2 ts temp 0
fi

echo "=== 3. the hydro file: zeta, vel-x, vel-y, curspeed"
if averbas 3 hydro "$RUN.hydro.shy" && records 3 hydro zeta vel-x vel-y curspeed; then
  inside 3 hydro zeta 0.005
  for s in vel-x vel-y curspeed; do inside 3 hydro "$s" 0; done
fi

echo "=== 4. -percentile 100 and 0.001 on the T/S file: the maximum and the minimum"
if averbas 4 p100 "$RUN.ts.shy" -percentile 100 && averbas 4 p0 "$RUN.ts.shy" -percentile 0.001 \
   && records 4 p100 salt temp && records 4 p0 salt temp; then
  for s in salt temp; do ends 4 p100 p0 "$s"; done
fi

# the polygon of rows 5 and 6 (UTM, as GRID/MM_coarse_smooth.grd)
AREA="$SCR/east.grd"
cat > "$AREA" << 'EOF'
1 1 0 698000. 4169500.
1 2 0 711000. 4169500.
1 3 0 711000. 4194000.
1 4 0 698000. 4194000.

3 1 0 5
1 2 3 4 1
EOF

echo "=== 5. -areas on the T/S file: -percentile 100 and 0.001 are the area's maximum and minimum"
if averbas 5 ats "$RUN.ts.shy" -areas "$AREA" && averbas 5 ap100 "$RUN.ts.shy" -areas "$AREA" -percentile 100 \
   && averbas 5 ap0 "$RUN.ts.shy" -areas "$AREA" -percentile 0.001 \
   && records 5 ts salt && records 5 ats salt && records 5 ap100 salt temp && records 5 ap0 salt temp; then
  bad=$(paste "$SCR/ts/salt.0d.0" "$SCR/ats/salt.0d.0" | awk '
    /^#/ { next }
    { if (!($8 - $2 > 1)) printf "%s: area min %s, basin min %s; ", $1, $8, $2 }')
  echo "  ats salt: ${bad:-the area minimum more than 1 above the basin minimum at every record}"
  [ -z "$bad" ] || fail "row 5: the polygon does not leave out the river corner (records above)"
  for s in salt temp; do ends 5 ap100 ap0 "$s"; done
fi

echo "=== 6. -areas on the hydro file: the same for zeta (2D path) and curspeed (3D path)"
if averbas 6 ah100 "$RUN.hydro.shy" -areas "$AREA" -percentile 100 \
   && averbas 6 ah0 "$RUN.hydro.shy" -areas "$AREA" -percentile 0.001 \
   && records 6 ah100 zeta curspeed && records 6 ah0 zeta curspeed; then
  for s in zeta curspeed; do ends 6 ah100 ah0 "$s"; done
fi

echo "=== 7. the water level of the hydro file (more than one layer) is the one of the -split zeta.shy"
nlv=$(awk '$1 == "nlv:" { print $2; exit }' "$SCR/hydro/shyelab.log" 2> /dev/null)
if ! [ "${nlv:-0}" -gt 1 ] 2> /dev/null; then
  fail "row 7: the hydro file has '${nlv:-no}' layers in $SCR/hydro/shyelab.log, more than 1 needed"
elif mkdir "$SCR/split" && ( cd "$SCR/split" && shyelab -split "$HERE/$RUN.hydro.shy" > shyelab.log 2>&1 ) \
     && [ -s "$SCR/split/zeta.shy" ]; then
  if records 7 hydro zeta && averbas 7 zsplit "$SCR/split/zeta.shy" && records 7 zsplit zeta; then
    bad=$(paste "$SCR/hydro/zeta.0d.0" "$SCR/zsplit/zeta.0d.0" | awk -v t="$TOL" '
      /^#/ { next }
      { num = "^-?[0-9]+(\\.[0-9]*)?$"
        for (c = 2; c <= 5; c++) {
          a = $c; b = $(c+6)
          if (a !~ num || b !~ num || a - b > t || b - a > t) { printf "%s: column %d is %s, of zeta.shy %s; ", $1, c, a, b } } }')
    echo "  hydro zeta ($nlv layers): ${bad:-minimum, average, maximum and std as of the -split zeta.shy at every record}"
    [ -z "$bad" ] || fail "row 7: zeta of the hydro file (records above)"
  fi
else
  fail "row 7: shyelab -split on $RUN.hydro.shy failed or wrote no zeta.shy (log in $SCR/split)"
fi

if [ "$rc" = 0 ]; then
  echo "AVERBAS CHECK: PASS"
  rm -rf "$SCR"
else
  echo "AVERBAS CHECK: FAIL (logs in $SCR)"
fi
exit "$rc"

#!/bin/bash
#------------------------------------------------------------------------
# Wind given as wind stress (iwtype = 2), issue #376, and the time series
# of the wind components with shyelab -node, issue #377.
#
# Usage:  ./check_stress_wind.sh [NP]     (processes of row 4, default 4)
#
# Each row runs a scratch copy of mm_hyd_41.str for two hours (run name of
# its own, made by sed in this folder, its outputs removed at the end; the
# logs go to a folder made with mktemp under ${TMPDIR:-/tmp}, removed when
# every row passed, kept and named when one failed): without the tilt
# lines, hydro output every 1800 s, and the wind written to the meteo file
# every 1800 s (imetout = 1, idtmet = '1800s': wind components wxv, wyv,
# both with variable id 21, the speed metws and the pressure).  A run has
# ended only if its launcher exits with 0, its log has "simulation end"
# and no "STOP" line.  The time series are read at node 868 with
# shyelab -node (three decimals); TOL is 0.002 m/s.
#
#   1. iwtype = 3 (INPUT/wind09.txt, speed and direction): the run ends,
#      and shyelab -node 868 on its meteo file exits with 0, prints no
#      "file already open" and writes the time series wind-x.2d.1,
#      wind-y.2d.1 and windspeed.2d.1 with four records each.  At
#      01:00:00, a record of the wind file (1.39 m/s from 270 degrees,
#      i.e. blowing to the east), wind-x is 1.390, wind-y 0.000 and the
#      speed 1.390.  Before #377 both components were written to the same
#      file name, wind.2d.1: shyelab stopped at the second one with "file
#      already open: wind.2d.1" (exit code 0) and wrote no other series.
#   2. iwtype = 2: the file ${TAG}_ws.txt is made from INPUT/wind09.txt
#      with tau = rho_air * dragco * W * (u,v), rho_air = roluft = 1.225
#      and dragco = 2.5e-3 of mm_hyd_41 (the model turns the stress back
#      into the wind speed W = sqrt(|tau|/(dragco*rho_air))).  At every
#      record the size of the wind vector, sqrt(wind-x**2 + wind-y**2),
#      is the wind speed; and at the records of the wind file (01:00:00
#      and 02:00:00) wind-x, wind-y and the speed are those of row 1.
#      Before #376 wxv/wyv held the wind times rho_air/rho_water (about
#      0.002 m/s at 1.39 m/s), while the speed was right.
#   3. the wind limit wslim = 4 m/s with a constant wind of 6 m/s from
#      225 degrees, given once as speed and direction (iwtype = 3) and
#      once as the equivalent stress (iwtype = 2): in both runs the wind
#      speed and the size of the wind vector are 4.000 at every record,
#      and the two hydro files agree (zeta within ZTOL m, the transports
#      within UTOL m**2/s, read with shy_maxdiff.py): the limited stress
#      is rho_air/rho_water * dragco * wslim**2 in both.  Before #376 the
#      stress run rebuilt the limited stress from the wrong wind vector
#      with 1/rho_water in place of rho_air/rho_water, a stress about a
#      thousand times too small, so its zeta and transports differ (and
#      with only the wind vector fixed, the stress was rebuilt without
#      rho_air, 18 % too small: zeta differs by 4e-3 m, the transports by
#      7e-2 m**2/s).
#   4. the run of row 2 on NP processes ends, and its three wind series at
#      node 868 are those of row 2, byte for byte.
#
# Needs shyfem, shyelab, mpirun (an OpenMPI build) and python3 (with
# numpy) on PATH and `make init` done.  Exit code 0 (STRESS WIND CHECK: PASS) or 1 (STRESS WIND CHECK:
# FAIL).
#------------------------------------------------------------------------
set -u
NP="${1:-4}"
case "$NP" in ''|*[!0-9]*) echo "usage: $0 [NP]  (NP > 1)"; exit 2 ;; esac
[ "$NP" -gt 1 ] || { echo "usage: $0 [NP]  (NP > 1)"; exit 2; }
HERE="$(cd "$(dirname "$0")" && pwd)" || exit 1
cd "$HERE" || exit 1
rc=0
fail() { echo "STRESS WIND CHECK FAIL: $*"; rc=1; }

NODE=868			# external node ("center of lagoon" in $extra)
TOL=0.002			# m/s, three decimals of shyelab -node
ZTOL=1e-5			# m, row 3
UTOL=1e-3			# m**2/s, row 3

for t in shyfem shyelab mpirun python3; do
  command -v "$t" > /dev/null 2>&1 || { echo "STRESS WIND CHECK FAIL: $t is not on PATH"; exit 1; }
done
[ -f GRID/MM_coarse_smooth.bas ] || { echo "STRESS WIND CHECK FAIL: GRID/MM_coarse_smooth.bas is missing: run 'make init'"; exit 1; }
[ -f "$HERE/shy_maxdiff.py" ] || { echo "STRESS WIND CHECK FAIL: missing $HERE/shy_maxdiff.py"; exit 1; }

SCR="$(mktemp -d "${TMPDIR:-/tmp}/stresswind.XXXXXX")" || exit 1
TAG="sw$$_"			# the _ ends the PID: the cleanup glob of PID 123 misses PID 1234
cleanup() {
  local f
  for f in "$HERE/${TAG}"*; do [ -e "$f" ] && rm -f "$f"; done
}
trap cleanup EXIT
trap 'cleanup; exit 130' INT TERM

[ "$(grep -c '^        mm_hyd_41$' mm_hyd_41.str)" = 1 ] \
  || { echo "STRESS WIND CHECK FAIL: cannot find the run name line of mm_hyd_41.str"; exit 1; }

# make_str NAME IWTYPE WINDFILE [WSLIM]: the scratch copy NAME.str of
# mm_hyd_41.str, two hours, wind of WINDFILE given as IWTYPE
make_str() {
  local extra="        imetout = 1      idtmet = '1800s'"
  [ -n "${4:-}" ] && extra="$extra      wslim = $4"
  sed -e '/^[[:space:]]*ztilt[[:space:]]*=/d' -e '/^[[:space:]]*ktilt[[:space:]]*=/d' \
      -e "s/^        mm_hyd_41\$/        $1/" \
      -e "s/itanf = '[^']*'/itanf = '2009-01-01'/" \
      -e "s/itend = '[^']*'/itend = '2009-01-01::02:00:00'/" \
      -e "s/idtout = '[^']*'/idtout = '1800s'/" \
      -e "s/^        iwtype = 3     dragco = 2\.5e-3\$/        iwtype = $2     dragco = 2.5e-3/" \
      -e "s#^        wind='INPUT/wind09.txt'\$#        wind='$3'#" \
      -e "s/^\(        iturb = 1      ievap = 1       hmin = 1\.    aapar = 0\.\)\$/\1\n$extra/" \
      mm_hyd_41.str > "$1.str"
  [ "$(grep -c "^$extra\$" "$1.str")" = 1 ] \
    && [ "$(grep -c "^        iwtype = $2     dragco = 2\.5e-3\$" "$1.str")" = 1 ] \
    && [ "$(grep -c "^        wind='$3'\$" "$1.str")" = 1 ] \
    && [ "$(grep -c "idtout = '1800s'" "$1.str")" = 1 ] \
    || { echo "STRESS WIND CHECK FAIL: a sed expression did not apply to $1.str"; exit 1; }
}

# to_stress IN OUT: a wind file of speed and direction (where the wind
# blows from) as the stress rho_air * dragco * W * (u,v)
to_stress() {
  awk -v rho=1.225 -v cd=2.5e-3 'BEGIN { pi = atan2(0, -1) }
    NF >= 3 { w = $2; d = (270 - $3) * pi / 180
              printf "%s %.9e %.9e\n", $1, rho*cd*w*w*cos(d), rho*cd*w*w*sin(d) }' "$1" > "$2"
  [ "$(wc -l < "$2")" = "$(wc -l < "$1")" ] \
    || { echo "STRESS WIND CHECK FAIL: cannot make the wind stress file $2"; exit 1; }
}

printf '%s\n' "2009-01-01::00:00:00   6.0   225.0" "2009-01-02::00:00:00   6.0   225.0" > "${TAG}_wc.txt"
to_stress INPUT/wind09.txt "${TAG}_ws.txt"
to_stress "${TAG}_wc.txt" "${TAG}_wcs.txt"
make_str "${TAG}a" 3 INPUT/wind09.txt
make_str "${TAG}b" 2 "${TAG}_ws.txt"
make_str "${TAG}c" 3 "${TAG}_wc.txt" 4.
make_str "${TAG}d" 2 "${TAG}_wcs.txt" 4.
make_str "${TAG}e" 2 "${TAG}_ws.txt"

ended() { [ "$1" = 0 ] && grep -q "simulation end" "$2" && ! grep -q "STOP" "$2"; }

# run ROW RUN [NP]: runs RUN.str serially (on NP processes); 0 if it ended
run() {
  local r
  if [ -n "${3:-}" ]; then
    timeout 600 nice -n 10 mpirun --oversubscribe -np "$3" shyfem "$2.str" > "$SCR/$2.log" 2>&1; r=$?
  else
    timeout 600 nice -n 10 shyfem "$2.str" > "$SCR/$2.log" 2>&1; r=$?
  fi
  if ended "$r" "$SCR/$2.log"; then echo "  $2 ended"; return 0; fi
  grep "STOP\|error stop" "$SCR/$2.log" | head -3; tail -2 "$SCR/$2.log"
  fail "row $1: the run $2 did not end${3:+ on $3 processes} (exit $r)"; return 1
}

# nodes ROW RUN: shyelab -node NODE on RUN.meteo.shy in $SCR/RUN; 0 if
# it wrote the three wind series
nodes() {
  local d="$SCR/$2" r f n
  mkdir "$d" || { fail "row $1: cannot make $d"; return 1; }
  ( cd "$d" && shyelab -node "$NODE" "$HERE/$2.meteo.shy" > shyelab.log 2>&1 ); r=$?
  if [ "$r" != 0 ] || grep -q "file already open" "$d/shyelab.log"; then
    grep "file already open\|error stop" "$d/shyelab.log" | head -2
    fail "row $1: shyelab -node $NODE on $2.meteo.shy failed (exit $r)"; return 1
  fi
  for f in wind-x wind-y windspeed; do
    n=$(grep -vc '^#' "$d/$f.2d.1" 2> /dev/null)
    [ "${n:-0}" = 4 ] || { fail "row $1: $f.2d.1 of $2 has ${n:-no} records, not 4"; return 1; }
  done
  return 0
}

# value RUN SERIES TIME: the value of SERIES at TIME (empty if none)
value() { awk -v t="$3" '$1 == t { print $2; exit }' "$SCR/$1/$2.2d.1" 2> /dev/null; }

# near A B: |A - B| <= TOL
near() { awk -v a="$1" -v b="$2" -v t="$TOL" 'BEGIN { exit !(a != "" && b != "" && a-b <= t && b-a <= t) }'; }

# sizes ROW RUN [SPEED]: at every record the size of (wind-x, wind-y) is
# the wind speed (and SPEED, if given)
sizes() {
  local bad
  bad=$(paste "$SCR/$2/wind-x.2d.1" "$SCR/$2/wind-y.2d.1" "$SCR/$2/windspeed.2d.1" | awk -v t="$TOL" -v s="${3:-}" '
    $1 ~ /^#/ { next }
    { w = sqrt($2*$2 + $4*$4)
      if (w - $6 > t || $6 - w > t || (s != "" && (w - s > t || s - w > t)))
        printf "%s: wind-x %s wind-y %s size %.3f speed %s; ", $1, $2, $4, w, $6 }')
  echo "  $2: size of the wind vector against the speed${3:+ and $3}: ${bad:-equal at every record}"
  [ -z "$bad" ] || fail "row $1: the size of the wind vector of $2 is not the wind speed${3:+ $3} (records above)"
}

echo "=== 1. iwtype = 3 (speed and direction): shyelab -node on the meteo file"
if run 1 "${TAG}a" && nodes 1 "${TAG}a"; then
  x=$(value "${TAG}a" wind-x 2009-01-01::01:00:00)
  y=$(value "${TAG}a" wind-y 2009-01-01::01:00:00)
  s=$(value "${TAG}a" windspeed 2009-01-01::01:00:00)
  echo "  01:00:00: wind-x $x, wind-y $y, speed $s (expected 1.390, 0.000, 1.390)"
  near "$x" 1.390 && near "$y" 0.000 && near "$s" 1.390 \
    || fail "row 1: the wind at 01:00:00 is $x, $y, speed $s, not 1.390, 0.000, 1.390"
  sizes 1 "${TAG}a"
fi

echo "=== 2. iwtype = 2 (stress made from the same wind)"
if run 2 "${TAG}b" && nodes 2 "${TAG}b"; then
  sizes 2 "${TAG}b"
  if [ -d "$SCR/${TAG}a" ]; then
    for t in 2009-01-01::01:00:00 2009-01-01::02:00:00; do
      for f in wind-x wind-y windspeed; do
        a=$(value "${TAG}a" "$f" "$t"); b=$(value "${TAG}b" "$f" "$t")
        near "$a" "$b" || fail "row 2: $f at $t is $b with the stress, $a with speed and direction"
      done
    done
    echo "  at the records of the wind file: compared with row 1"
  else
    fail "row 2: no time series of row 1 to compare with"
  fi
fi

echo "=== 3. wslim = 4 m/s, constant wind of 6 m/s: speed and direction against stress"
ok3=1
run 3 "${TAG}c" && nodes 3 "${TAG}c" && sizes 3 "${TAG}c" 4.000 || ok3=0
run 3 "${TAG}d" && nodes 3 "${TAG}d" && sizes 3 "${TAG}d" 4.000 || ok3=0
if [ -f "${TAG}c.hydro.shy" ] && [ -f "${TAG}d.hydro.shy" ]; then
  python3 -B "$HERE/shy_maxdiff.py" --first 0.5 "${TAG}c.hydro.shy" "${TAG}d.hydro.shy" > "$SCR/maxdiff3.log" 2>&1
  sum=$(grep '^SUMMARY' "$SCR/maxdiff3.log")
  echo "  ${sum:-no SUMMARY line (see $SCR/maxdiff3.log)}"
  echo "$sum" | awk -v zt="$ZTOL" -v ut="$UTOL" '
    { n = 0; i = index($0, "max|d| "); if (!i) exit 1
      m = split(substr($0, i + 7), a, " ")
      for (j = 1; j <= m; j++) {
        split(a[j], b, "[=@]"); n++
        if (b[2] !~ /^[0-9]+(\.[0-9]*)?([eE][-+]?[0-9]+)?$/) exit 1	# inf, nan
        v = b[2] + 0
        if (b[1] == "zeta" && v > zt) exit 1
        if (b[1] != "zeta" && v > ut) exit 1 }
      exit (n == 0) }' \
    || fail "row 3: the hydro of the stress run differs from that of the speed run (zeta > $ZTOL m or transports > $UTOL m**2/s)"
  grep -q "unmatched 0 " "$SCR/maxdiff3.log" || fail "row 3: the two hydro files have unmatched records"
else
  [ "$ok3" = 0 ] || fail "row 3: no hydro file to compare"
fi

echo "=== 4. $NP processes: the run of row 2"
if run 4 "${TAG}e" "$NP" && nodes 4 "${TAG}e"; then
  if [ -d "$SCR/${TAG}b" ]; then
    for f in wind-x wind-y windspeed; do
      cmp -s "$SCR/${TAG}b/$f.2d.1" "$SCR/${TAG}e/$f.2d.1" \
        || fail "row 4: $f.2d.1 at node $NODE on $NP processes differs from the serial one"
    done
    echo "  the wind series at node $NODE: compared with row 2"
  else
    fail "row 4: no time series of row 2 to compare with"
  fi
fi

if [ "$rc" = 0 ]; then
  echo "STRESS WIND CHECK: PASS"
  rm -rf "$SCR"
else
  echo "STRESS WIND CHECK: FAIL (logs in $SCR)"
fi
exit "$rc"

#!/bin/bash
#------------------------------------------------------------------------
# shyelab -averbas (the basin average, the web UI's Basin Average),
# issues #380, #382 and #386; the closing lists of -averbas and -node,
# issues #384 and #423 (rows 8, 9 and 13); the line file formats of
# -areas, issue #527 (row 11); and no trace lines from shyelab, issue
# #423 (row 12); the NetCDF file of -silent, issue #562 (row 14).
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
#   8. the closing list of -averbas ("output written to following
#      files", then the names under "what is one of the following:")
#      names the series written: in the folders of rows 1, 2 and 3 the
#      names listed, each with .0d.0, are the files of the folder, each
#      once.  Before #384 the list gave the names of the variables of
#      the input file: for the hydro file zeta, zeta, transp, transp
#      where the files are zeta, vel-x, vel-y, curspeed; for the meteo
#      file wind twice where the files are wind-x and wind-y.
#   9. the same for -node 100,200 (kept in this script because it has
#      the three files).  Each list of the log against files: the names
#      without _p and _s are the names of the files NAME.2d.1 of the
#      first node, each once; the _s names are those of the files
#      NAME_s.2d.0 (the surface values of all the nodes; a hydro file
#      has none and lists none); the _p names are those of the files
#      NAME_p.3d.1, and a file with one layer (the meteo file), which
#      has no such files, lists none (#423; before, its list named them,
#      the names of the first kind with _p).  The header of each
#      NAME_s.2d.0 names its own variable, as the header of NAME.2d.1
#      does (#423; before, all of them named the last variable of the
#      file).  The list names all_scal_nodes.2d.txt and
#      all_scal_nodes.3d.txt where they are written, and not where they
#      are not (.3d.txt with one layer) (#423; before, it named neither
#      and gave a pattern what.dim.txt that matches no file).
#      On the meteo file (before #384: wind twice), on the T/S and the
#      hydro file (right before #384 too: the row must not fail on a
#      right list), and on the hydro file with -split added: with an
#      option that writes another output beside the node files shyelab
#      printed, before #384, a second list in front of that one, with
#      the names of the input's variables (zeta, zeta, transp, transp).
#  10. a 2D variable (one layer per record) in a file of more than one
#      layer: the 3D weutro file of weutro_box (12 layers; 742, the ulva
#      nitrogen quota, is 2D: 35.0 on a patch of 8 nodes, 0 elsewhere;
#      weutrop_001 is 3D).  No output of the default build is such a file
#      (2D outputs go to files of one layer), so the row needs a run of
#      an ECOLOGICAL=EUTRO build (weutro_box/check_light.sh writes
#      eco_3d_light.eutro.shy) and prints a SKIP line without it.
#      WEUTRO_3D_SHY names another copy (a path from the caller's
#      directory; the row fails if it names no readable file), WEUTRO_GRD
#      its grid if that is not weutro_box/GRID/MM_coarse.grd.  The 742
#      average at the first record, and its total / volume to 0.0005, are
#      the area-weighted mean of its surface values (shyelab -outformat gis
#      of the -split 742.shy; the area of a node a third of each element
#      around it in the grid, 0.1812; the oracle must match every node's
#      place and the total area of volume_and_area.0d.0); and
#      shyelab -node 340,628,241 (10, 8 and 1 layers) writes a
#      "vertically averaged" 742.2d.<j> equal to the surface series
#      742_s.2d.<j> at every record.  Before the fix both took the zero
#      fill of layers 2..n: 742 average 0.019 at every record (surface
#      value times top-layer volume over column volume), 742.2d.1 1.538
#      where the field is 35.000.
#  11. -areas with the polygon of rows 5 and 6 as a .bnd file (x y flag,
#      the flag 1 on the first point of a line) and as an .xy file (x y):
#      on the T/S file the files written are those of row 5 with the
#      .grd (folder ats), the same names, byte for byte.  Before #527
#      is_bnd_file and is_xy_file read the first line list-directed into
#      a character variable, which keeps only its first number: neither
#      format was recognised and shyelab stopped with "cannot determine
#      file format" (exit 7).  And a .bnd file whose first line is 300
#      characters long (its flag after column 256, the buffer of the
#      two tests) is refused: exit 7, "cannot determine file format".
#      With the first fix of #527 the tests judged the first 256
#      characters, two numbers, and took the .bnd file for an .xy file,
#      which joins its separate lines into one.
#  12. no shyelab call of this script prints a "trace_point:" line, and
#      no folder of its calls has a fort.999 (#423).  The -split call of
#      row 9 writes .shy files: before #423 it printed 40 such lines and
#      left them in fort.999 (shy_write_output_record traced each record;
#      the trace was on unless set_trace_point turned it off, which only
#      the model calls).
#  13. a call that elaborates no record (-tmin 2010-01-01, after the
#      run): -averbas on the hydro file and -node 100,200 on the T/S
#      file exit with 0, say "0 time records elaborated", write no file
#      and print no list (#423; before, both printed their lists).
#  14. -outformat nc on the T/S file, with and without -silent (SKIP
#      without NetCDF): the record count in the header of out.nc is 4 in
#      both (#562; before, 0 with -silent, which returned before the file
#      was closed).  With -split, which writes shy files whatever
#      -outformat says, there is no nc file to close: exit 0, no out.nc.
# Not checked: an -areas line around no node; in row 9 the pattern line
# what.dim.point of the list.
#
# Needs shyfem and shyelab on PATH and `make init` done.
# Exit code 0 (AVERBAS CHECK: PASS) or 1 (AVERBAS CHECK: FAIL).
#------------------------------------------------------------------------
set -u
HERE="$(cd "$(dirname "$0")" && pwd)" || exit 1
rc=0
fail() { echo "AVERBAS CHECK FAIL: $*"; rc=1; }

# row 10's inputs, made absolute from the caller's directory before the cd
# below: WEUTRO_3D_SHY (set: it must name a readable file, else row 10
# fails) and WEUTRO_GRD, the grid of the oracle
abspath() { case "$1" in /*) echo "$1" ;; *) echo "$PWD/$1" ;; esac; }
if [ -n "${WEUTRO_3D_SHY:-}" ]; then
  ECO=$(abspath "$WEUTRO_3D_SHY"); ECOSET=1
else
  ECO="$HERE/../weutro_box/eco_3d_light.eutro.shy"; ECOSET=0
fi
ECOGRD=$(abspath "${WEUTRO_GRD:-$HERE/../weutro_box/GRID/MM_coarse.grd}")

cd "$HERE" || exit 1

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

# listed LOG: the names of the closing lists of LOG, one a line: the
# first word of every line from "what is one of the following:" to the
# "dim is" line that ends a list
listed() {
  awk '/what is one of the following:/ { on = 1; next }
       /^ *dim is / { on = 0 }
       on { print $1 }' "$1"
}
# one_line: the lines of stdin, sorted, on one line
one_line() { LC_ALL=C sort | tr '\n' ' '; }

echo "=== 8. the closing list of -averbas names the series written"
for d in meteo ts hydro; do
  log="$SCR/$d/shyelab.log"
  if [ ! -s "$log" ]; then fail "row 8: $d: no log of shyelab (the row that makes it failed)"; continue; fi
  want=$(cd "$SCR/$d" && ls | sed -n 's/\.0d\.0$//p' | one_line)
  got=$(listed "$log" | one_line)
  if [ -n "$want" ] && [ "$got" = "$want" ]; then
    echo "  $d: listed and written: $got"
  else
    fail "row 8: $d: the list names '$got', the files written are '$want'"
  fi
done

# nodelist NAME FILE [OPTIONS...]: shyelab -node 100,200 OPTIONS FILE in
# $SCR/NAME, then the names of its closing lists against the files written
# (the three kinds of the header, row 9)
nodelist() {
  local d="$SCR/$1" f="$HERE/$2" r nlv base want got
  shift 2
  mkdir "$d" || { fail "row 9: cannot make $d"; return 1; }
  ( cd "$d" && shyelab -node 100,200 "$@" "$f" > shyelab.log 2>&1 ); r=$?
  if [ "$r" != 0 ] || grep -q "file already open\|error stop" "$d/shyelab.log"; then
    grep "file already open\|error stop" "$d/shyelab.log" | head -2
    fail "row 9: shyelab -node 100,200 $* on $f failed (exit $r)"; return 1
  fi
  nlv=$(awk '$1 == "nlv:" { print $2; exit }' "$d/shyelab.log")
  [ "${nlv:-0}" -ge 1 ] 2> /dev/null \
    || { fail "row 9: ${d##*/}: no number of layers in the log ('${nlv:-}')"; return 1; }
  base=$(cd "$d" && ls | sed -n 's/\.2d\.1$//p' | grep -v '_[ps]$' | one_line)
  got=$(listed "$d/shyelab.log" | grep -v '_[ps]$' | one_line)
  if [ -z "$base" ] || [ "$got" != "$base" ]; then
    fail "row 9: ${d##*/}: the list names '$got', the files of the first node are '$base'"; return 1
  fi
  want=$(cd "$d" && ls | sed -n 's/_s\.2d\.0$//p' | one_line)
  got=$(listed "$d/shyelab.log" | sed -n 's/_s$//p' | one_line)
  [ "$got" = "$want" ] \
    || { fail "row 9: ${d##*/}: the _s names of the list are '$got', the files NAME_s.2d.0 are '$want'"; return 1; }
  if [ "$nlv" -gt 1 ]; then want=$(cd "$d" && ls | sed -n 's/_p\.3d\.1$//p' | one_line); else want=""; fi
  got=$(listed "$d/shyelab.log" | sed -n 's/_p$//p' | one_line)
  [ "$got" = "$want" ] \
    || { fail "row 9: ${d##*/}: the _p names of the list are '$got', expected ($nlv layer(s)) '$want'"; return 1; }
  local s h0 h1 bad=""
  for s in $(cd "$d" && ls | sed -n 's/_s\.2d\.0$//p'); do
    h0=$(head -1 "$d/${s}_s.2d.0" | sed 's/ (surface layer - all nodes)$//')
    h1=$(head -1 "$d/$s.2d.1" | sed 's/ (vertically averaged)$//')
    [ -n "$h1" ] && [ "$h0" = "$h1" ] || bad="$bad $s ('$h0' vs '$h1')"
  done
  [ -z "$bad" ] \
    || { fail "row 9: ${d##*/}: the header of NAME_s.2d.0 is not that of NAME.2d.1:$bad"; return 1; }
  for s in all_scal_nodes.2d.txt all_scal_nodes.3d.txt; do
    if [ -e "$d/$s" ]; then h0=written; else h0="not written"; fi
    if grep -q "^ *$s " "$d/shyelab.log"; then h1=listed; else h1="not listed"; fi
    [ "$h0 $h1" = "written listed" ] || [ "$h0 $h1" = "not written not listed" ] \
      || { fail "row 9: ${d##*/}: $s $h0, $h1"; return 1; }
  done
  echo "  ${d##*/}: listed and written for the first node: $base; with _p: $got"
}

echo "=== 9. the closing list of -node names the series written"
nodelist nmeteo "$RUN.meteo.shy"
nodelist nts "$RUN.ts.shy"
nodelist nhydro "$RUN.hydro.shy"
nodelist nsplit "$RUN.hydro.shy" -split

# row 10: the 3D weutro file ECO and its grid ECOGRD (set at the top)
echo "=== 10. a 2D variable in a file of more than one layer (weutro: 742 2D, weutrop_001 3D)"
if [ "$ECOSET" = 0 ] && [ ! -s "$ECO" ]; then
  echo "  SKIP row 10: no $ECO (an ECOLOGICAL=EUTRO build writes it: weutro_box/check_light.sh)"
elif ! [ -r "$ECO" ] || ! [ -s "$ECO" ]; then
  fail "row 10: WEUTRO_3D_SHY='${WEUTRO_3D_SHY:-}': $ECO is no readable file"
elif ! [ -r "$ECOGRD" ] || ! [ -s "$ECOGRD" ]; then
  fail "row 10: no grid $ECOGRD for the oracle (WEUTRO_GRD names the GRD of $ECO)"
elif averbas 10 eco "$ECO"; then
  nlv=$(awk '$1 == "nlv:" { print $2; exit }' "$SCR/eco/shyelab.log")
  t1=; o=
  if ! [ "${nlv:-0}" -gt 1 ] 2> /dev/null; then
    fail "row 10: $ECO has '${nlv:-no}' layers, more than 1 needed"
  elif ! { mkdir "$SCR/esplit" "$SCR/egis" \
           && ( cd "$SCR/esplit" && shyelab -split "$ECO" > shyelab.log 2>&1 ) \
           && ( cd "$SCR/egis" && shyelab -outformat gis -rmax 1 "$SCR/esplit/742.shy" > shyelab.log 2>&1 ); }; then
    fail "row 10: shyelab -split or -outformat gis failed (logs in $SCR/esplit, $SCR/egis)"
  else
    gis=$(ls "$SCR/egis"/extract__*.gis 2> /dev/null | head -1)
    t1=$(awk '$2 == "date:" { print $3; exit }' "${gis:-/dev/null}")
    # the oracle: area-weighted mean of layer 1 at the first record, the
    # area of a node a third of each element around it (GRD); prints
    # mean, total area, nodes matched, nodes whose coordinates differ
    o=$(awk 'FNR == NR {
          if ($1 == 1) { x[$2] = $4; y[$2] = $5 }
          else if ($1 == 2 && $4 == 3) { n++; e1[n] = $5; e2[n] = $6; e3[n] = $7 }
          next }
        FNR == 1 { for (i = 1; i <= n; i++) {
            a = ((x[e2[i]]-x[e1[i]])*(y[e3[i]]-y[e1[i]]) - (x[e3[i]]-x[e1[i]])*(y[e2[i]]-y[e1[i]])) / 2
            if (a < 0) a = -a
            ar[e1[i]] += a/3; ar[e2[i]] += a/3; ar[e3[i]] += a/3 } }
        /^#/ || NF < 5 { next }
        { k = $1; dx = $2 - x[k]; dy = $3 - y[k]
          if (!(k in x) || dx*dx + dy*dy > 100) { bad++; next }
          num += ar[k] * $5; den += ar[k]; m++ }
        END { if (den > 0) printf "%.6f %.6e %d %d\n", num/den, den, m, bad + 0 }' "$ECOGRD" "${gis:-/dev/null}")
  fi
  if [ -n "$t1" ] && [ -n "$o" ]; then
    set -- $o
    ref=$1; vol=$(at eco volume_and_area "$t1" 2); area=$(at eco volume_and_area "$t1" 3)
    avg=$(at eco 742 "$t1" 3); tot=$(at eco 742 "$t1" 6)
    if [ "$4" != 0 ] || ! awk -v a="$2" -v b="${area:-0}" 'BEGIN { exit !(b > 0 && (a-b)/b < 0.001 && (b-a)/b < 0.001) }'; then
      fail "row 10: the oracle does not fit the file: $4 nodes of $gis not at their GRD place, area $2 against ${area:-none}"
    else
      echo "  eco 742 at $t1: oracle (area-weighted layer 1, $3 nodes) $ref"
      near "$avg" "$ref" || fail "row 10: 742 average at $t1 is '$avg', the area-weighted surface value $ref"
      awk -v t="${tot:-x}" -v v="${vol:-0}" -v r="$ref" 'BEGIN { if (v <= 0 || t !~ /^[0-9.]+E[-+][0-9]+$/) exit 1
        d = t/v - r; exit !(d < 0.0005 && d > -0.0005) }' \
        || fail "row 10: 742 total / volume at $t1 is ${tot:-none} / ${vol:-none}, not the oracle $ref"
      echo "  eco 742: average $avg, total / volume $(awk -v t="${tot:-0}" -v v="${vol:-1}" 'BEGIN { printf "%.4f", t/v }')"
    fi
  else
    fail "row 10: no oracle (gis extract '${gis:-none}', first time '${t1:-none}')"
  fi
  inside 10 eco weutrop_001 0
  # -node: the "vertically averaged" series of a 2D variable is its value
  # (the surface series) at every record; nodes of the 742 patch with 10,
  # 8 and 1 layers
  if mkdir "$SCR/enode" && ( cd "$SCR/enode" && shyelab -node 340,628,241 "$SCR/esplit/742.shy" > shyelab.log 2>&1 ); then
    nl1=$(awk '!/^#/ { print NF - 1; exit }' "$SCR/enode/742.3d.1" 2> /dev/null)
    [ "${nl1:-0}" -gt 1 ] 2> /dev/null || fail "row 10: node 340 has '${nl1:-no}' layers in 742.3d.1, more than 1 needed"
    for j in 1 2 3; do
      bad=$(paste "$SCR/enode/742.2d.$j" "$SCR/enode/742_s.2d.$j" 2> /dev/null | awk '
        /^#/ { next }
        { n++; if ($2 != $4) printf "%s: %s, surface %s; ", $1, $2, $4 }
        END { if (n == 0) print "no records" }')
      echo "  enode 742.2d.$j: ${bad:-the vertical average is the surface value at every record}"
      [ -z "$bad" ] || fail "row 10: 742.2d.$j (records above)"
    done
  else
    fail "row 10: shyelab -node 340,628,241 failed (log in $SCR/enode)"
  fi
fi

echo "=== 11. -areas with the polygon of row 5 as a .bnd and an .xy file: the files of the .grd"
cat > "$SCR/east.bnd" << 'EOF'
698000. 4169500. 1
711000. 4169500. 0
711000. 4194000. 0
698000. 4194000. 0
698000. 4169500. 0
EOF
awk '{ print $1, $2 }' "$SCR/east.bnd" > "$SCR/east.xy"
want=$(cd "$SCR/ats" 2> /dev/null && ls | grep -v '^shyelab\.log$' | tr '\n' ' ')
if [ -z "$want" ]; then
  fail "row 11: row 5 wrote no files in ats to compare with"
else
  for e in bnd xy; do
    averbas 11 "a$e" "$RUN.ts.shy" -areas "$SCR/east.$e" || continue
    got=$(cd "$SCR/a$e" && ls | grep -v '^shyelab\.log$' | tr '\n' ' ')
    if [ "$got" != "$want" ]; then
      fail "row 11: the .$e area wrote '$got', the .grd of row 5 '$want'"
      continue
    fi
    bad=""
    for f in $want; do cmp -s "$SCR/ats/$f" "$SCR/a$e/$f" || bad="$bad $f"; done
    if [ -n "$bad" ]; then
      fail "row 11: with the .$e area these files differ from row 5's:$bad"
    else
      echo "  .$e: the files of the .grd, byte for byte: $want"
    fi
  done
fi
printf '%s%284s\n' '698000. 4169500.' 1 > "$SCR/long.bnd"
tail -n +2 "$SCR/east.bnd" >> "$SCR/long.bnd"
d="$SCR/along"
if mkdir "$d"; then
  ( cd "$d" && shyelab -averbas -areas "$SCR/long.bnd" "$HERE/$RUN.ts.shy" > shyelab.log 2>&1 ); r=$?
  if [ "$r" = 7 ] && grep -q "cannot determine file format" "$d/shyelab.log"; then
    echo "  .bnd with a first line of $(head -1 "$SCR/long.bnd" | wc -L) characters: refused (exit 7, cannot determine file format)"
  else
    fail "row 11: a .bnd with a first line of 300 characters gave exit $r, not 7 with \"cannot determine file format\" (log in $d)"
  fi
else
  fail "row 11: cannot make $d"
fi

echo "=== 12. no trace lines and no fort.999 from shyelab"
shys=$(cd "$SCR/nsplit" 2> /dev/null && ls | grep -c '\.shy$')
if [ "${shys:-0}" -lt 1 ]; then
  fail "row 12: the -split call of row 9 wrote no .shy file to look at"
else
  traced=$(grep -l "trace_point:" "$SCR"/*/shyelab.log 2> /dev/null | sed "s|^$SCR/||" | tr '\n' ' ')
  left=$(cd "$SCR" && ls -d */fort.999 2> /dev/null | tr '\n' ' ')
  if [ -z "$traced" ] && [ -z "$left" ]; then
    echo "  $(ls -d "$SCR"/*/shyelab.log | wc -l) logs without trace_point lines (the -split call wrote $shys .shy files); no fort.999"
  else
    fail "row 12: trace_point lines in: ${traced:-none}; fort.999 in: ${left:-none}"
  fi
fi

echo "=== 13. a call that elaborates no record prints no list"
for c in "averbas $RUN.hydro.shy" "node $RUN.ts.shy"; do
  set -- $c
  d="$SCR/empty$1"
  mkdir "$d" || { fail "row 13: cannot make $d"; continue; }
  if [ "$1" = averbas ]; then o=-averbas; else o="-node 100,200"; fi
  ( cd "$d" && shyelab $o -tmin 2010-01-01 "$HERE/$2" > shyelab.log 2>&1 ); r=$?
  files=$(cd "$d" && ls | grep -v '^shyelab\.log$' | tr '\n' ' ')
  if [ "$r" != 0 ] || ! grep -q "^ *0 *time records elaborated" "$d/shyelab.log"; then
    fail "row 13: shyelab $o -tmin 2010-01-01 $2: exit $r, or not 0 records elaborated"
  elif [ -n "$files" ]; then
    fail "row 13: shyelab $o -tmin 2010-01-01 $2 wrote files: $files"
  elif grep -q "what is one of the following:\|output written to following files\|output has been written" "$d/shyelab.log"; then
    fail "row 13: shyelab $o -tmin 2010-01-01 $2 elaborated no record and printed a list"
  else
    echo "  $o: 0 records elaborated, no file, no list"
  fi
done

# ncrecords FILE: the record count in the header of a NetCDF file of the
# classic formats (CDF1 and CDF2: 4 bytes, the first the highest, after
# the 4 bytes of the format)
ncrecords() {
  [ "$(head -c 3 "$1" 2> /dev/null)" = CDF ] || { echo "no classic NetCDF file"; return; }
  od -An -tu1 -j4 -N4 "$1" | awk '{ print (($1*256 + $2)*256 + $3)*256 + $4 }'
}

echo "=== 14. -outformat nc: the records are in the header, with -silent too"
for o in "" -silent; do
  d="$SCR/nc$o"
  mkdir "$d" || { fail "row 14: cannot make $d"; continue; }
  ( cd "$d" && shyelab $o -outformat nc "$HERE/$RUN.ts.shy" > shyelab.log 2>&1 ); r=$?
  if grep -q "no netcdf support" "$d/shyelab.log"; then
    echo "  SKIP row 14: this shyelab has no NetCDF (a NETCDF=false build)"; break
  fi
  n=$(ncrecords "$d/out.nc")
  if [ "$r" = 0 ] && [ "$n" = 4 ]; then
    echo "  shyelab $o -outformat nc: 4 records"
  else
    fail "row 14: shyelab $o -outformat nc: exit $r, records in out.nc: $n, not 4"
  fi
done
d="$SCR/ncsplit"
if mkdir "$d"; then
  ( cd "$d" && shyelab -split -outformat nc "$HERE/$RUN.ts.shy" > shyelab.log 2>&1 ); r=$?
  if [ "$r" = 0 ] && [ -s "$d/salt.shy" ] && [ ! -e "$d/out.nc" ]; then
    echo "  shyelab -split -outformat nc: exit 0, .shy files, no out.nc"
  else
    fail "row 14: shyelab -split -outformat nc: exit $r (files: $(cd "$d" && ls | tr '\n' ' '))"
  fi
else
  fail "row 14: cannot make $d"
fi

if [ "$rc" = 0 ]; then
  echo "AVERBAS CHECK: PASS"
  rm -rf "$SCR"
else
  echo "AVERBAS CHECK: FAIL (logs in $SCR)"
fi
exit "$rc"

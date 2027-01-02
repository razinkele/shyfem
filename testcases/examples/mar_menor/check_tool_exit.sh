#!/bin/bash
#------------------------------------------------------------------------
# Tool exit status gate (#336): the SHYFEM tools that shyfem-ui runs
# (shypre, shybas, shyparts, shyelab, shyplot, shyadj, lgrelab) exit 7 on
# a missing or wrong input file.
#
# Before #336 every one of these rows ended on an error message with exit
# status 0 (a bare stop, "STOP error stop ..." on stderr, or in shyelab a
# written line and a normal end), so a script or the UI could not tell a
# failed run from a good one. They now end through error_stop of
# mod_error_stop: exit 7 and "error stop ROUTINE: TEXT" on stdout.
#
# It works in a mktemp -d folder with the binaries found on PATH (it does
# not put this tree's bin first: with another build first on PATH it
# checks that build) and asserts:
#   1. error rows, exit 7 and the message on stdout:
#        shypre    missing.grd, wrong.grd       (grd.f90)
#        shybas    missing.bas, wrong.bas       (shybas.f)
#        shyparts  missing.grd, wrong.grd       (no -np: shyparts.f90)
#        shyparts  -np 2 missing.grd, -np 2 wrong.grd (grd.f90, shyparts)
#        shyelab   missing.shy, wrong.shy       (shyelab.f90)
#        shyplot   missing.shy, wrong.shy       (plotutil.f90)
#        shyadj    missing.grd, wrong.grd       (grd.f90)
#        shyadj    square.grd, zero.grd         (adjgrd.f90, adjvar.f90, #338)
#        lgrelab   missing.lgr, wrong.lgr       (shy_util2.f)
#        extelab   missing.ext                  (extelab1.f90, #355)
#        flxelab   missing.flx                  (flxelab1.f90, #355)
#      a wrong file is "junk line" / "1 2 3"; and the clo.f90 messages:
#        shyelab -  and  shyelab - FILE   (no option name after "-")
#        shyplot -tmin <1100 characters> FILE (value too long for option)
#        shyelab -node <291 characters> FILE (longer than its variable,
#          character*256: it was cut, 89 nodes, the last one wrong, exit 0;
#          254 characters give 88 nodes, exit 0)
#        shyelab <a path of over 300 characters> (longer than its file name
#          variable: it was cut, "file does not exist")
#      a file that starts with a negative record length (int32 -12345, then
#      2996 bytes 0x01) given to shybas, shyparts -np 2, shyelab, shyplot,
#      femelab, lgrelab, extelab and flxelab: exit 7 within 20 s (their
#      file type probes read it unformatted, and that read never returned;
#      femelab ended with exit 0 on a file that is not FEM); and a valid
#      grid whose title starts with a letter outside ASCII (its first 4
#      bytes are 30 20 c4 84, a negative integer): shybas and shyparts
#      -np 2 exit 0 within 20 s, as on the same grid with an ASCII title
#      (they never ended)
#        shyelab   option and output errors     (shyelab_*.f90, elabutil.f90, ... #338)
#        femelab, femadd, femdate, femcombine, shyproj  input and option
#          errors, also through tselab and shyelab (#338); and all the
#          records in out.fem of femadd and femdate (#566); and a FEM file
#          with NaN, also read by shyplot: a message and exit 7 (#579; the
#          routine that removed NaN trapped on it, exit 136)
#        shyplot   a variable, layer or record that is not there, FEM files
#          and basins that do not fit, parameter files it cannot use; and
#          -info without a variable, exit 0 (#338); vertical sections of a
#          .shy file, also at rest (#583)
#        a .shy file in degrees is not taken as one in metres (#585): the
#          area, the vorticity and the map; isphe given to shyplot; the
#          points on a map with a legend; lgrelab -lgdens -reg on both
#          kinds of grid (#450)
#        shybas    options on a basin, a bathymetry or an index file that they
#          cannot use, and output files that cannot be opened (#338)
#        shypre    grids and partitions that it cannot use, also as the
#          basin of a model run (#338)
#        shyelab   and shyplot on .shy, .ext and particle files that are cut
#          or have a wrong header (#338)
#        convert_error_stop.py --check: no bare error stop is left in the
#          libraries generic, shyutil, shyutilmpi, modules and shympi, and
#          in 37 files of src/shyfem (#338)
#        femelab   with a month 13, with -1 layers in a record (#338)
#        shyelab -diff: each pair of files in both orders, with the same
#          verdict, and the verdict checked against what shyelab elaborates
#          from each file with the same options: 99 ("files are identical")
#          for a file and itself and when the files differ only outside
#          -tmin/-tmax (also -inclusive) or -rmin/-rmax; 1 when one file has
#          more records (the second longer gave 99, the first longer exit
#          7), when the record times differ (the file with its date moved a
#          day gave 99) and for each changed file inside the window; the
#          verdict follows the records shyelab elaborates also when times
#          are not in order (it skips a record not later than those before
#          it, and with -catmode -1 one not later than the record before
#          it); 7 in both orders for a file cut inside a record, also right
#          after a record header (99 or 1)
#        shyplot   noelem.grd (3 nodes and a line, no element): exit 33 with
#                  "basin contains no nodes or elements" (shympi_init stops
#                  through shympi_stop; shyplot linked supmpi.f90's empty
#                  MPI_ABORT, so the stop returned and shyplot went on to a
#                  bare STOP in levels_init_2d with exit 0; shybas: exit 33)
#        shyfem    ibio = 1 and imerc = 1 on a build without that module: exit 33
#                  (#338; a probe run that reaches the end of the simulation means the
#                  build links the module: skipped; any other probe result fails)
#   2. exit 0 for -h (with "Usage: TOOL") and for no argument (the usage,
#      #332 kept it at 0) of each of the seven tools
#   3. exit 0, and no "error stop" in the output, for a good run of each:
#        shypre -noopti MM_geo.grd, shybas MM_coarse.bas,
#        shyparts -np 2 MM_coarse.grd, shyadj MM_coarse.grd,
#        shyelab mm_lgr.hydro.shy, shyplot -varid 1 mm_lgr.hydro.shy,
#        lgrelab -lgmean mm_lgr.lgr.shy
#      (the .shy files come from mm_lgr.str run for 6 hours with shyfem)
#      and the same three tools on a path of over 80 characters (#343:
#      shy_util2.f cut the file name at 80, and the tools stopped with
#      "file not existing" for a file that exists): shyelab, shyplot -varid 1
#      and lgrelab -lgmean on the .shy files in a folder nested 5 deep, with
#      100 characters of folder names added to the mktemp -d path
#      and shyelab -split on an .ext and a .flx file, on a short and on that
#      long path (#355: extelab1.f90 and flxelab1.f90 kept the name in
#      character*80, ifileo failed and the first read segfaulted on unit -1
#      at over 80 characters; the files come from a 6 hour run of mm_ef.str,
#      written by this script: 4 extra nodes and one flux section)
#      and shyproj -proj UTM on GRID/MM_coarse.grd, under its short name and
#      on that long path (#402: shyproj.f90 kept the name in character(50)
#      and stopped with "cannot open file"); both must write the same proj.grd
#   4. #372, three calls of shyelab that ended with SIGFPE (status 136):
#        -rfreq 0 and -rfreq -1 of shyelab, -rfreq 0 of femelab: exit 7
#          (the record number was taken modulo it); -rfreq 2 runs and
#          takes fewer records than the file has; -rfreq 0 of extelab and
#          flxelab, which read the option and do not use it (#398): exit 7
#        -smooth on a hydro file (values on elements): exit 7 and no
#          out.shy; with -info, which smooths nothing: exit 0; on zeta.shy,
#          a node file that -split makes of it: exit 0 (a control: the
#          smoothed values are not compared)
#        -proj on the geographic basin of mm_lgr (UTM and LCC) and on the
#          UTM basin of mm_ef (UTM): exit 0, and every node of the gis
#          output has, to the digits printed, the coordinates of the grid
#          that basin was made of (GRID/MM_coarse.grd), of GRID/MM_geo.grd
#          (the UTM basin), and of what shyproj writes for the grid (LCC)
#   5. #397, option values that ended with SIGFPE (status 136): exit 7
#        -reg with a step of 0 (shyelab, lgrelab) or with more grid points
#          than an integer counts; -reg 0.01 runs and writes out.fem
#        -rfreq, -rmin and -rmax with a number beyond the integer range,
#          or with nan (shyelab, lgrelab); the largest and the smallest
#          integer run
#        shyelab -proj LCC with parameters for which the set-up of the
#          projection (lcc_init) ends with a floating point exception:
#          one or two parameters, the parallels 0,0  90,90  95,96  95,95
#          90,30  30,-30  -10,350  52,412  1e-300,1e-300, the origin 90
#          with -37,-37 and 100 with 37,38; and with one of the first six
#          parameters not a number. With three parameters it runs as
#          before
#        shyproj -proj LCC with four parameters for which the set-up ends
#          with such an exception (90,90 and 0,0). With fewer than four,
#          or one that is not a number, it ends as before with the bare
#          stop "missing parameters" and status 0: no row (#338)
#        -proj EC with a central latitude at or next to 90 on a cartesian
#          basin: the result is not longitude and latitude. Also refused
#          with -quiet, which ran to the end before
#   6. TOOL-3, one of the program's own options after the file names,
#      which was taken for a file name and ignored (exit 0): exit 7 and
#      "option after the file names: -X" on stdout, for shyelab -split,
#      shyplot -varid 1, shyparts -np 2, shypre -noopti (the no form of
#      the flag opti) and shyfem -quiet; and shyfem still runs with
#      -skip_petscrc after the STR file (exit 0), which the UI passes to
#      shyfem-petsc there for PETSc: an option the program does not know
#      is left alone
#
# Needs shyfem, extelab, flxelab, femelab, tselab, shyproj and the seven
# tools on PATH; od, dd, python3 and (for no core dumps) prlimit.
# Leaves nothing in this folder.
# Usage:  ./check_tool_exit.sh
#         PATH=<other bin>:$PATH ./check_tool_exit.sh   (checks that build)
#------------------------------------------------------------------------
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"
TOOLS="shypre shybas shyparts shyelab shyplot shyadj lgrelab"
verdict() { echo "=================================================================="
  if [ "$1" -eq 0 ]; then echo "TOOL EXIT: PASS"; else echo "TOOL EXIT: FAIL"; fi; }

for t in shyfem extelab flxelab femelab tselab shyproj python3 $TOOLS; do
  command -v "$t" > /dev/null || { echo "FAIL: $t not on PATH"; verdict 1; exit 1; }
done
echo "binaries: $(dirname "$(command -v shypre)")"

TMP="$(mktemp -d "${TMPDIR:-/tmp}/check_tool_exit.XXXXXX")" || exit 1
# the unwritable-folder rows run with a-w on a folder: restore u+w before rm
trap 'chmod -R u+w "$TMP" 2> /dev/null; rm -rf "$TMP"' EXIT
cd "$TMP" || exit 1
rc=0
n=0
nfail=0

# row WANT PATTERN CMD...: CMD exits WANT; PATTERN ("" for none) is a fixed
# string that its stdout must contain. A good row (WANT 0) must also print
# no "error stop" on stdout or stderr. CMD runs under timeout ROW_TIMEOUT
# (300 s; a row that must end at once sets it lower) and, where prlimit is
# found, with a core file limit of 1 byte: a crash leaves no core dump
# (systemd-coredump keeps one even with ulimit -c 0).
ROW_TIMEOUT=300
NOCORE=""
command -v prlimit > /dev/null && NOCORE="prlimit --core=1:1"
row() {
  local want=$1 pat=$2; shift 2
  n=$((n + 1))
  timeout "$ROW_TIMEOUT" $NOCORE "$@" > "$TMP/out.$n" 2> "$TMP/err.$n"
  local st=$? why=""
  [ "$st" -eq "$want" ] || why="exit $st, want $want"
  [ "$st" -eq 124 ] && [ "$want" -ne 124 ] && why="no end within $ROW_TIMEOUT s (timeout), want exit $want"
  if [ -z "$why" ] && [ -n "$pat" ] && ! grep -qF -- "$pat" "$TMP/out.$n"; then
    why="no \"$pat\" on stdout"
  fi
  if [ -z "$why" ] && [ "$want" -eq 0 ] && grep -qi "error stop" "$TMP/out.$n" "$TMP/err.$n"; then
    why="\"$(grep -hi -m1 "error stop" "$TMP/out.$n" "$TMP/err.$n" | sed 's/^ *//')\""
  fi
  local cmd="$*"
  [ "${#cmd}" -gt 60 ] && cmd="${cmd:0:57}..."
  if [ -z "$why" ]; then
    printf 'ok   %-60s exit %s\n' "$cmd" "$st"
  else
    printf 'FAIL %-60s %s\n' "$cmd" "$why"
    local f last
    for f in out err; do
      last=$(grep -v '^ *$' "$TMP/$f.$n" | tail -1 | sed 's/^ *//; s/ *$//' | cut -c1-100)
      [ -n "$last" ] && echo "       last line on std$f: $last"
    done
    rc=1; nfail=$((nfail + 1))
  fi
}

# coords WHAT GRD TOLX TOLY: every node of the first gis record file in
# this folder (written by shyelab -outformat gis: node, x, y, ...) has the
# x and y of the node of that number in the grid file GRD, within TOLX and
# TOLY. Prints the largest differences. Not counted as a row.
coords() {
  local what=$1 grd=$2 tolx=$3 toly=$4 gis res
  gis=$(ls extract_*.gis 2> /dev/null | head -1)
  if [ -z "$gis" ]; then
    echo "FAIL $what: no gis record file"; rc=1; nfail=$((nfail + 1)); return
  fi
  res=$(awk -v tx="$tolx" -v ty="$toly" '
      NR == FNR { if ($1 == 1) { x[$2] = $4; y[$2] = $5; ng++ }; next }
      /^#/ { next }
      { nn++
        if (!($1 in x)) { bad++; next }
        dx = $2 - x[$1]; if (dx < 0) dx = -dx
        dy = $3 - y[$1]; if (dy < 0) dy = -dy
        if (dx > mx) mx = dx
        if (dy > my) my = dy
        if (!(dx <= tx && dy <= ty)) bad++ }
      END { printf "%d %d %d %g %g\n", ng, nn, bad, mx, my }' "$grd" "$gis")
  set -- $res
  if [ "$#" = 5 ] && [ "$1" -gt 0 ] && [ "$1" = "$2" ] && [ "$3" = 0 ]; then
    echo "ok   $what: $2 nodes, largest difference $4 in x, $5 in y"
  else
    echo "FAIL $what: grid nodes, gis nodes, nodes off, largest dx, dy: $res (tolerance $tolx, $toly)"
    rc=1; nfail=$((nfail + 1))
  fi
}

#------------------------------------------------------------------------
# inputs
#------------------------------------------------------------------------

mkdir GRID INPUT good || exit 1
cp "$HERE/GRID/MM_coarse.grd" "$HERE/GRID/MM_coarse.bas" "$HERE/GRID/MM_geo.grd" GRID/ \
  && cp "$HERE/INPUT/wind_scir.txt" INPUT/ \
  && cp "$HERE/release_areas.txt" "$HERE/mm_lgr.str" . \
  || { echo "FAIL: cannot copy the inputs"; verdict 1; exit 1; }
for e in grd bas shy lgr; do printf 'junk line\n1 2 3\n' > "wrong.$e"; done
rm -f missing.grd missing.bas missing.shy missing.lgr
# le32 N: the 4 bytes of the integer N (little endian) as printf escapes
le32() { local h; h=$(printf '%08x' $(( $1 & 0xffffffff )))
  printf '\\x%s\\x%s\\x%s\\x%s' "${h:6:2}" "${h:4:2}" "${h:2:2}" "${h:0:2}"; }
# a file that starts with a negative record length (int32 -12345, then 2996
# bytes 0x01): an unformatted read of it never returned
{ printf "$(le32 -12345)"; head -c 2996 /dev/zero | tr '\0' '\1'; } > neg.bin
[ "$(od -A n -t d4 -N 4 neg.bin | tr -d ' ')" = -12345 ] && [ "$(wc -c < neg.bin)" -eq 3000 ] \
  || { echo "FAIL: cannot write neg.bin"; verdict 1; exit 1; }
for e in grd bas shy lgr fem ext flx; do cp neg.bin "neg.$e"; done
# a valid grid of 4 triangles whose title starts with a letter outside ASCII
# (UTF-8 c4 84, A with ogonek: the first 4 bytes of the file are 30 20 c4
# 84, the 4th above 7f, so they read as a negative integer), and the same
# grid with an ASCII title
grd5='1 1 0 0.0 0.0\n1 2 0 1000.0 0.0\n1 3 0 1000.0 1000.0\n1 4 0 0.0 1000.0\n1 5 0 500.0 500.0\n2 1 0 3 1 2 5 5.0\n2 2 0 3 2 3 5 5.0\n2 3 0 3 3 4 5 5.0\n2 4 0 3 4 1 5 5.0\n'
printf "0 \xc4\x84\xc5\xbeuolas test grid\n$grd5" > nonascii.grd
printf "0 Azuolas test grid\n$grd5" > ascii.grd
[ "$(od -A n -t d4 -N 4 nonascii.grd | tr -d ' ')" -lt 0 ] \
  || { echo "FAIL: the first 4 bytes of nonascii.grd are not a negative integer"; verdict 1; exit 1; }
# two grids shyadj cannot adjust (#338): a square of two triangles (too few
# nodes, the grades do not add up: "element layout") and MM_coarse.grd with
# node 3 of element 100 moved onto node 1 of it (an element of zero area)
printf '1 1 0 0.0 0.0\n1 2 0 1000.0 0.0\n1 3 0 1000.0 1000.0\n1 4 0 0.0 1000.0\n2 1 0 3 1 2 3 5.0\n2 2 0 3 1 3 4 5.0\n' > square.grd
# a grid shyplot reads but cannot plot: 3 nodes and a line, no element
printf '1 1 0 0.0 0.0 1.0\n1 2 0 1000.0 0.0 1.0\n1 3 0 0.0 1000.0 1.0\n\n3 1 0 3\n 1 2 3\n' > noelem.grd
awk 'NR == FNR { if ($1 == 1) { x[$2] = $4; y[$2] = $5 }
                 if ($1 == 2 && $2 == 100) { a = $5; c = $7 }; next }
     $1 == 1 && $2 == c { print $1, $2, $3, x[a], y[a]; next }
     { print }' "$HERE/GRID/MM_coarse.grd" "$HERE/GRID/MM_coarse.grd" > zero.grd

echo "=== good runs (exit 0)"
cd GRID || exit 1
row 0 "" shypre -noopti MM_geo.grd
cd .. || exit 1
[ -s GRID/MM_geo.bas ] || { echo "FAIL: shypre made no GRID/MM_geo.bas"; rc=1; nfail=$((nfail + 1)); }
sed -i "s/itend = '2009-01-05'/itend = '2009-01-01::06:00:00'/" mm_lgr.str
grep -q "itend = '2009-01-01::06:00:00'" mm_lgr.str \
  || { echo "FAIL: cannot shorten mm_lgr.str"; verdict 1; exit 1; }
timeout 600 shyfem mm_lgr.str > shyfem.log 2>&1 \
  || { echo "FAIL: shyfem mm_lgr.str did not complete"; tail -3 shyfem.log; verdict 1; exit 1; }
for f in mm_lgr.hydro.shy mm_lgr.lgr.shy; do
  [ -s "$f" ] || { echo "FAIL: shyfem made no $f"; verdict 1; exit 1; }
done
# a second short run for the .ext and .flx files (no lagrangian part): four
# extra nodes, and one flux section of two adjacent nodes (two vertices of
# element 1 of GRID/MM_coarse.grd)
cat > mm_ef.str <<'EOF_STR' || { echo "FAIL: cannot write mm_ef.str"; verdict 1; exit 1; }
$title
        2D sim for Mar Menor - ext and flx for the tool gate
        mm_ef
        GRID/MM_coarse
$end

$para
        itanf = '2009-01-01'    itend = '2009-01-01::06:00:00'
        idt = '300s'
        idtext = '300s'
        idtflx = '300s'
        idtout = '3h'

        date = 20090101

        ilin = 1
$end

$extra
        128     'sea boundary'
        58      'inlet'
        868     'center of lagoon'
        441     'border of lagoon'
$end

$flux
        334 828 'r1'
$end
EOF_STR
timeout 600 shyfem mm_ef.str > shyfem_ef.log 2>&1 \
  || { echo "FAIL: shyfem mm_ef.str did not complete"; tail -3 shyfem_ef.log; verdict 1; exit 1; }
for f in mm_ef.ext mm_ef.flx mm_ef.hydro.shy; do
  [ -s "$f" ] || { echo "FAIL: shyfem made no $f"; verdict 1; exit 1; }
done
cd good || exit 1
row 0 "" shybas ../GRID/MM_coarse.bas
row 0 "domain successfully partitioned" shyparts -np 2 ../GRID/MM_coarse.grd
row 0 "Successful completion" shyadj ../GRID/MM_coarse.grd
row 0 "time records read" shyelab ../mm_lgr.hydro.shy
row 0 "total number of plots" shyplot -varid 1 ../mm_lgr.hydro.shy
row 0 "time records read" lgrelab -lgmean ../mm_lgr.lgr.shy
row 0 "time records elaborated" shyelab -split ../mm_ef.ext
row 0 "time records elaborated" shyelab -split ../mm_ef.flx

# the same runs on a path over 80 characters, whatever the length of TMPDIR
LONGDIR="$TMP"
for i in 1 2 3 4 5; do LONGDIR="$LONGDIR/long_path_segment_$i"; done
mkdir -p "$LONGDIR" && ln -s "$TMP/mm_lgr.hydro.shy" "$TMP/mm_lgr.lgr.shy" \
  "$TMP/mm_ef.ext" "$TMP/mm_ef.flx" "$LONGDIR/" \
  || { echo "FAIL: cannot make the long path"; verdict 1; exit 1; }
[ "${#LONGDIR}" -gt 80 ] || { echo "FAIL: long path is not over 80 characters"; verdict 1; exit 1; }
row 0 "time records read" shyelab "$LONGDIR/mm_lgr.hydro.shy"
row 0 "total number of plots" shyplot -varid 1 "$LONGDIR/mm_lgr.hydro.shy"
row 0 "time records read" lgrelab -lgmean "$LONGDIR/mm_lgr.lgr.shy"
row 0 "time records elaborated" shyelab -split "$LONGDIR/mm_ef.ext"
row 0 "time records elaborated" shyelab -split "$LONGDIR/mm_ef.flx"
# shyproj kept the name of the grid file in character(50) (#402). The same
# grid under a short name and on the long path must give the same proj.grd.
ln -s "$TMP/GRID/MM_coarse.grd" "$LONGDIR/" \
  || { echo "FAIL: cannot link the grid into the long path"; verdict 1; exit 1; }
row 0 "file has been written to" shyproj -proj UTM -param 30,-500000,0 ../GRID/MM_coarse.grd
mv proj.grd proj_short.grd 2> /dev/null
row 0 "file has been written to" shyproj -proj UTM -param 30,-500000,0 "$LONGDIR/MM_coarse.grd"
if [ ! -s proj_short.grd ]; then
  echo "FAIL: shyproj under the short name wrote no proj.grd to compare with"
  rc=1; nfail=$((nfail + 1))
elif ! cmp -s proj.grd proj_short.grd; then
  echo "FAIL: shyproj on the long path did not write the proj.grd of the short name"
  rc=1; nfail=$((nfail + 1))
fi
cd .. || exit 1

echo "=== help and usage (exit 0)"
for t in $TOOLS; do
  row 0 "Usage: $t" "$t" -h
  row 0 "Usage: $t" "$t"
done

echo "=== missing or wrong input file (exit 7, message on stdout)"
row 7 "error stop grd_internal_init: cannot open file"           shypre missing.grd
row 7 "error stop grd_read: error reading grd file"              shypre wrong.grd
row 7 "error stop read_command_line_file: no such file"          shybas missing.bas
row 7 "error stop read_command_line_file: unknown format"        shybas wrong.bas
row 7 "error stop shyparts_init: no np given"                    shyparts missing.grd
row 7 "error stop shyparts_init: no np given"                    shyparts wrong.grd
row 7 "error stop grd_internal_init: cannot open file"           shyparts -np 2 missing.grd
row 7 "error stop read_given_file: format not recognized"        shyparts -np 2 wrong.grd
row 7 "error stop shyelab: file does not exist"                  shyelab missing.shy
row 7 "error stop shyelab: unknown file type"                    shyelab wrong.shy
row 7 "error stop classify_files: file not existing: missing.shy" shyplot missing.shy
row 7 "error stop classify_files: cannot determine file type"    shyplot wrong.shy
row 7 "error stop grd_internal_init: cannot open file"           shyadj missing.grd
row 7 "error stop grd_read: error reading grd file"              shyadj wrong.grd
row 7 "error stop statgrd: element layout"                       shyadj square.grd
row 7 "error stop checkarea: non-positive area"                      shyadj zero.grd
row 7 "error stop shyelab: file not existing"                    lgrelab missing.lgr
row 7 "error stop shyelab: not a valid shy file"                 lgrelab wrong.lgr
row 7 "error stop extelab: cannot open file"                     extelab missing.ext
row 7 "error stop flxelab: cannot open file"                     flxelab missing.flx

echo "=== shyplot stops on a grid it cannot plot (exit 33, message on stdout)"
row 33 "basin contains no nodes or elements" shyplot noelem.grd

echo "=== a file that starts with a negative record length: exit 7 at once (the file type probes never ended)"
# the probes of basin.f90, io_shy.f90, io_ext.f90, io_flx.f90 and
# femfile.f90 read a file of unknown type unformatted, and libgfortran's
# read loops on a negative length without its continuation (no iostat, no
# end). Each tool ends in well under a second: 20 s is a hang.
ROW_TIMEOUT=20
row 7 "error stop read_command_line_file: unknown format"        shybas neg.bas
row 7 "error stop read_given_file: format not recognized"        shyparts -np 2 neg.grd
row 7 "error stop shyelab: unknown file type"                    shyelab neg.shy
row 7 "error stop nls_check_line_length: line too long"          shyplot neg.shy
row 7 "error stop femelab: not a valid fem file"                 femelab neg.fem
row 7 "error stop shyelab: not a valid shy file"                 lgrelab neg.lgr
row 7 "error stop extelab: not a valid ext file"                 extelab neg.ext
row 7 "error stop flxelab: not a valid flx file"                 flxelab neg.flx
# a valid grid: its title made the first 4 bytes a negative integer
mkdir grid_title && cd grid_title || exit 1
row 0 ""                                    shybas ../ascii.grd
row 0 ""                                    shybas ../nonascii.grd
row 0 "domain successfully partitioned"     shyparts -np 2 ../ascii.grd
row 0 "domain successfully partitioned"     shyparts -np 2 ../nonascii.grd
cd .. || exit 1
ROW_TIMEOUT=300

echo "=== shyelab option and output errors (exit 7, message on stdout; #338)"
H=mm_lgr.hydro.shy
printf '' > nodes_empty.txt
printf 'abc\n' > nodes_junk.txt
printf '99999\n' > nodes_none.txt
row 7 "error stop shyelab_init_output: outformat not recognized" shyelab -outformat foo $H
row 7 "error stop convert_to_internal_nodes: no such node"    shyelab -node 99999 $H
row 7 "error stop get_node_list: read error"                 shyelab -node abc $H
row 7 "error stop get_node_file: cannot open file"           shyelab -nodes missing.txt $H
row 7 "error stop get_node_file: no data"                    shyelab -nodes nodes_empty.txt $H
row 7 "error stop get_node_file: read error"                 shyelab -nodes nodes_junk.txt $H
row 7 "error stop convert_to_internal_nodes: no such node"    shyelab -nodes nodes_none.txt $H
row 7 "error stop get_closest_node: need 2 values"           shyelab -coord 1 $H
row 7 "error stop get_closest_node: internal error (1)"      shyelab -coord a,b $H
row 7 "error stop parse_extract_range: error in parsing"     shyelab -extract abc $H
row 7 "error stop initialize_extract: error in record list"  shyelab -extract 0 $H
row 7 "error stop shy_proj: unknown projection"              shyelab -proj foo $H
row 7 "error stop shy_proj: no parameters"                   shyelab -proj GB $H
row 7 "error stop elabtime_set_minmax: cannot parse"         shyelab -tmin garbage $H
row 7 "error stop shyelab: need 2 files"                     shyelab -diff $H
row 7 "error stop handle_smooth_option: cannot parse"        shyelab -smooth abc $H
row 7 "error stop elabutil_set_averaging: incompatible options" shyelab -aver -sum $H
row 7 "error stop shyelab1: vorticity output format"         shyelab -vorticity -out -outformat gis $H
row 7 "error stop fem_regular_parse: string"                 shyelab -lgdens -reg abc mm_lgr.lgr.shy
row 7 "error stop shyelab_init_output: regular output"       shyelab -reg 100 -resample 1 $H
row 7 "error stop handle_area: area file"                    shyelab -areas GRID/MM_coarse.grd $H
# output into a folder that cannot be written (not as root: root can write there)
mkdir ro && ln -s ../$H ro/h.shy && chmod a-w ro
if touch ro/probe 2> /dev/null; then
  rm -f ro/probe
  echo "skip shyelab rows for an unwritable folder (the folder is writable, root?)"
else
  cd ro || exit 1
  row 7 "error stop shy_split_internal: cannot open file"      shyelab -split h.shy
  row 7 "error stop shyelab_init_output: opening file"         shyelab -out h.shy
  row 7 "error stop gis_write_connect: cannot open file"       shyelab -out -outformat gis h.shy
  cd .. || exit 1
fi
chmod u+w ro

echo "=== shyelab -diff: 99 identical, 1 different, also in the number of records, the record times and in a window"
mkdir diff && cd diff || exit 1
# setdate FILE OLD NEW: the date of the header of a SHY file (the int32 OLD
# in its first 200 bytes) set to NEW, so every record time moves with it
setdate() { local off
  off=$(od -A d -t d4 -v -w4 -N 200 "$1" | awk -v d="$2" '$2 == d { print $1 + 0; exit }')
  [ -n "$off" ] && printf "$(le32 "$3")" | dd of="$1" bs=1 seek="$off" conv=notrunc 2> /dev/null \
    && [ "$(od -A n -t d4 -j "$off" -N 4 "$1" | tr -d ' ')" = "$3" ]; }
# setlast FILE: the last value of a SHY file (the float before the closing
# record length) set to 1000.0
setlast() { local sz; sz=$(wc -c < "$1")
  printf '\x00\x00\x7a\x44' | dd of="$1" bs=1 seek=$((sz - 8)) conv=notrunc 2> /dev/null \
    && [ "$(od -A n -t x1 -j $((sz - 8)) -N 4 "$1" | tr -d ' ')" = 00007a44 ]; }
# elab DIR FILE OPTS...: shyelab OPTS -out FILE in DIR (new); prints the
# number of time records it elaborates (out.shy holds them)
elab() { local d=$1 f=$2; shift 2
  rm -rf "$d"; mkdir "$d" || return
  (cd "$d" && timeout 60 $NOCORE shyelab "$@" -out "../$f" > log.txt 2>&1)
  awk '/time records elaborated/ { print $1 }' "$d/log.txt"; }
# shypy MODE FILE...: a reader of SHY files of its own, not shyelab
# (Fortran unformatted records: the 22 header records shy_write_header
# writes, then per variable a record dtime,ivar,n,m,lmax and one of values;
# a time record ends with its nvar-th variable whose ivar is not -1)
#   shypy cmp A B       99 when A and B hold the same time records (absolute
#                       time, the variable headers but dtime, the values byte
#                       by byte, in order), else 1
#   shypy settime F K S the time of time record K of F set to S seconds
#   shypy offset F K    the byte offset where time record K of F starts
shypy() { python3 -I - "$@" <<'PY'
import struct, sys, datetime
def timerecs(path):
    b = open(path, 'rb').read()
    recs, p = [], 0
    while p < len(b):
        (l,) = struct.unpack_from('<i', b, p)
        if l < 0 or p + 8 + l > len(b) or struct.unpack_from('<i', b, p + 4 + l)[0] != l:
            sys.exit('%s: no whole record at byte %d' % (path, p))
        recs.append((p, b[p + 4:p + 4 + l]))
        p += 8 + l
    nvar = struct.unpack('<5i', recs[2][1][:20])[4]
    date, time = struct.unpack('<2i', recs[4][1][:8])
    trs, cur, nv = [], None, 0
    for i in range(22, len(recs), 2):
        hp, h = recs[i]
        if len(h) != 24 or i + 1 >= len(recs):
            sys.exit('%s: no variable header at byte %d' % (path, hp))
        dtime, ivar, n, m, lmax = struct.unpack('<d4i', h)
        if cur is None:
            cur, nv = {'dtime': dtime, 'pos': [], 'vars': []}, 0
        cur['pos'].append(hp)
        cur['vars'].append((ivar, n, m, lmax, recs[i + 1][1]))
        nv += ivar != -1
        if nv == nvar:
            trs.append(cur)
            cur = None
    if cur is not None:
        sys.exit('%s: last time record not whole' % path)
    return b, date, time, trs
def abstime(date, time, dtime):
    if date <= 0:
        return dtime
    t0 = datetime.datetime(date // 10000, date // 100 % 100, date % 100,
                           time // 10000, time // 100 % 100, time % 100)
    return (t0 - datetime.datetime(1970, 1, 1)).total_seconds() + dtime
mode = sys.argv[1]
if mode == 'cmp':
    series = []
    for f in sys.argv[2:4]:
        _, date, time, trs = timerecs(f)
        series.append([(abstime(date, time, t['dtime']), t['vars']) for t in trs])
    print(99 if series[0] == series[1] else 1)
elif mode == 'settime':
    f, k, sec = sys.argv[2], int(sys.argv[3]), float(sys.argv[4])
    b, _, _, trs = timerecs(f)
    b = bytearray(b)
    for hp in trs[k - 1]['pos']:
        struct.pack_into('<d', b, hp + 4, sec)
    open(f, 'wb').write(b)
elif mode == 'offset':
    _, _, _, trs = timerecs(sys.argv[2])
    print(trs[int(sys.argv[3]) - 1]['pos'][0])
PY
}
# diff2 WANT A B [OPTS...]: shyelab -diff OPTS A B and shyelab -diff OPTS B A
# both exit WANT (99 identical, 1 different; two rows). The verdict must be
# what shyelab elaborates from each file with OPTS (shyelab OPTS -out),
# compared by shypy cmp, not by -diff (a check of its own, not a row)
diff2() { local want=$1 a=$2 b=$3 pat na nb ov; shift 3
  pat="files are identical"; [ "$want" -eq 1 ] && pat="files are different"
  echo "  -diff $* $a $b, both orders:"
  row "$want" "$pat" shyelab -diff "$@" "$a" "$b"
  row "$want" "$pat" shyelab -diff "$@" "$b" "$a"
  na=$(elab ea "$a" "$@"); nb=$(elab eb "$b" "$@")
  ov=$(shypy cmp ea/out.shy eb/out.shy 2>&1)
  if [ "$ov" = "$want" ]; then
    echo "ok   elaborated with $*: $na and $nb records, the same: $ov"
  else
    echo "FAIL elaborated with $*: $na and $nb records, the same: $ov, want $want"
    rc=1; nfail=$((nfail + 1))
  fi; }
# diff2err A B: a damaged file (the records of a file cut) stops -diff with
# exit 7 in both orders; it never says identical (99) or different (1)
diff2err() {
  echo "  -diff $1 $2, both orders:"
  row 7 "error stop shyelab:" shyelab -diff "$1" "$2"
  row 7 "error stop shyelab:" shyelab -diff "$2" "$1"; }
# the hydro file has 2 records: short.shy is the first (time t1), rec2.shy
# the second (time t2), cut.shy the file cut with -tmax t1; date.shy is the
# hydro file a day later (every value the same); four.shy the hydro file
# and date.shy: 4 records at t1, t2 and a day later (d2 03:00, 06:00)
row 0 "time records elaborated" shyelab -rmax 1 -out ../$H
mv out.shy short.shy 2> /dev/null
row 0 "time records elaborated" shyelab -rmin 2 -out ../$H
mv out.shy rec2.shy 2> /dev/null
t1=$(timeout 60 $NOCORE shyelab short.shy 2> /dev/null | awk '/last time record/ { print $NF }')
t2=$(timeout 60 $NOCORE shyelab rec2.shy 2> /dev/null | awk '/first time record/ { print $NF }')
row 0 "time records elaborated" shyelab -tmax "$t1" -out ../$H
mv out.shy cut.shy 2> /dev/null
# a record of short.shy or rec2.shy with its last value 1000 (val1, val2) or
# its time a day earlier (time1) or later (time2): the hydro file with one
# record changed before t2 (before_*) or after t1 (after_*); after_time.shy
# is also records 1 and 4 of four.shy; four_v1 and four_v4 are four.shy
# with the last value of record 1 or 4 changed
cp ../$H date.shy; cp short.shy val1.shy; cp short.shy time1.shy; cp rec2.shy val2.shy; cp rec2.shy time2.shy
if setdate date.shy 20090101 20090102 && setlast val1.shy && setdate time1.shy 20090101 20081231 \
   && setlast val2.shy && setdate time2.shy 20090101 20090102 && cp date.shy date_v.shy && setlast date_v.shy; then
  row 0 "time records elaborated" shyelab -out val1.shy rec2.shy;   mv out.shy before_val.shy 2> /dev/null
  row 0 "time records elaborated" shyelab -out time1.shy rec2.shy;  mv out.shy before_time.shy 2> /dev/null
  row 0 "time records elaborated" shyelab -out short.shy val2.shy;  mv out.shy after_val.shy 2> /dev/null
  row 0 "time records elaborated" shyelab -out short.shy time2.shy; mv out.shy after_time.shy 2> /dev/null
  row 0 "time records elaborated" shyelab -out time1.shy short.shy; mv out.shy early.shy 2> /dev/null
  row 0 "time records elaborated" shyelab -out ../$H date.shy;      mv out.shy four.shy 2> /dev/null
  row 0 "time records elaborated" shyelab -out before_val.shy date.shy; mv out.shy four_v1.shy 2> /dev/null
  row 0 "time records elaborated" shyelab -out ../$H date_v.shy;    mv out.shy four_v4.shy 2> /dev/null
  row 0 "time records elaborated" shyelab -out short.shy date.shy;  mv out.shy four_134.shy 2> /dev/null
  # four.shy with times not in order (shyelab skips a record whose time is
  # not later than every time before it): nm.shy with record 1 at d2 06:00
  # (records 2 to 4 skipped; nm_1.shy is that record alone), rep2 and rep3
  # with record 2 at the time of
  # record 1 or record 3 at that of record 2 (skipped); four.shy cut inside
  # the variable header of time record 3 (cut_head), inside the length of
  # its first record (cut_len) and right after that header, before its
  # values (cut_vals)
  cp four.shy nm.shy; cp short.shy nm_1.shy; cp four.shy rep2.shy; cp four.shy rep3.shy
  shypy settime nm.shy 1 108000 && shypy settime nm_1.shy 1 108000 \
    && shypy settime rep2.shy 2 10800 && shypy settime rep3.shy 3 21600 \
    || { echo "FAIL: cannot write nm.shy, nm_1.shy, rep2.shy, rep3.shy"; rc=1; nfail=$((nfail + 1)); }
  off3=$(shypy offset four.shy 3)
  head -c $((off3 + 14)) four.shy > cut_head.shy; head -c $((off3 + 3)) four.shy > cut_len.shy
  head -c $((off3 + 32)) four.shy > cut_vals.shy
  diff2 99 ../$H ../$H
  # the loop followed the first file: a longer second file was "identical"
  # (99), a longer first file an error (7, "no record in diffing")
  row 1 "the second file has more records than the first"      shyelab -diff short.shy ../$H
  row 1 "the first file has more records than the second"      shyelab -diff ../$H short.shy
  diff2 99 short.shy ../$H -tmax "$t1"
  # the record times were not compared (the check was commented out)
  row 1 "record times differ"                                  shyelab -diff ../$H date.shy
  diff2 1 ../$H date.shy
  # with a window -diff compares the records shyelab elaborates from each
  # file: outside -tmin/-tmax and -rmin/-rmax nothing is compared (the
  # record of the first file past -tmax was still compared, exit 1)
  diff2 99 ../$H cut.shy -tmax "$t1"
  diff2 99 ../$H cut.shy -rmax 1
  row 1 "record differing"                                     shyelab -diff ../$H after_val.shy
  diff2 1 ../$H after_val.shy
  diff2 99 ../$H after_val.shy -tmax "$t1"
  diff2 1 ../$H after_val.shy -tmin "$t2"
  diff2 1 ../$H after_time.shy
  diff2 99 ../$H after_time.shy -tmax "$t1"
  diff2 1 ../$H before_val.shy
  diff2 99 ../$H before_val.shy -tmin "$t2"
  diff2 99 ../$H before_val.shy -rmin 2
  diff2 1 ../$H before_time.shy
  diff2 99 ../$H before_time.shy -tmin "$t2"
  diff2 1 ../$H before_time.shy -tmax "$t1"
  diff2 1 ../$H early.shy -tmin "$t2"
  # records 1 and 4 against all 4, -tmin d1 12:00 -tmax d2 04:00: only
  # four.shy has a record inside (d2 03:00). With records 1 and 4 first,
  # its record 4 is past -tmax and ends the loop: the records left in the
  # second file were not looked at (99; the other order 1)
  diff2 1 after_time.shy four.shy -tmin 2009-01-01::12:00:00 -tmax 2009-01-02::04:00:00
  # -tmin d1 12:00 -tmax d1 18:00 holds no record; with -inclusive
  # shyelab takes the record before it (t2, the next is after -tmin) and
  # the one after it (d2 03:00): four.shy has both, the hydro file and
  # short.shy none (their last record has no next one), records 1 and 4
  # two others. Records of the second file were tested without -inclusive
  # (99 in one order, 1 in the other)
  diff2 99 ../$H four.shy -tmin 2009-01-01::12:00:00 -tmax 2009-01-01::18:00:00
  diff2 1 ../$H four.shy -tmin 2009-01-01::12:00:00 -tmax 2009-01-01::18:00:00 -inclusive
  diff2 1 short.shy four.shy -tmin 2009-01-01::12:00:00 -tmax 2009-01-01::18:00:00 -inclusive
  diff2 1 after_time.shy four.shy -tmin 2009-01-01::12:00:00 -tmax 2009-01-01::18:00:00 -inclusive
  diff2 1 four.shy four_v1.shy
  diff2 99 four.shy four_v1.shy -tmin 2009-01-01::12:00:00 -tmax 2009-01-01::18:00:00 -inclusive
  diff2 99 four.shy four_v4.shy -tmin 2009-01-01::12:00:00 -tmax 2009-01-01::18:00:00 -inclusive
  # -rmin/-rmax count the records of each file: the loop ends at -rmax or
  # at the end of the shorter file, the records left in the other are
  # counted from there
  diff2 99 ../$H four.shy -rmax 2
  diff2 1 ../$H four.shy -rmax 3
  diff2 1 ../$H four.shy -rmin 3
  diff2 99 four.shy four_v4.shy -rmax 3
  diff2 1 four.shy four_v4.shy -rmax 4
  diff2 99 four.shy four_v1.shy -rmin 2
  diff2 99 four.shy four_v4.shy -tmax 2009-01-02::04:00:00
  diff2 1 after_time.shy four.shy -tmin 2009-01-01::12:00:00 -rmax 3
  # times not in order: compared are the records shyelab elaborates (it
  # skips the record), not the records in their order
  diff2 1 nm.shy four.shy
  diff2 1 nm.shy four.shy -rmin 2
  diff2 99 nm.shy nm_1.shy
  diff2 99 rep2.shy four_134.shy
  diff2 1 rep2.shy four.shy
  diff2 1 rep3.shy four.shy -tmin 2009-01-01::12:00:00 -inclusive
  diff2 99 rep3.shy time2.shy -tmin 2009-01-01::12:00:00 -inclusive
  # -catmode -1 leaves out a record not later than the one before it
  # before it is counted for -rmin/-rmax, in both files (the second file
  # counted it: rep2.shy with itself was different)
  diff2 99 rep2.shy rep2.shy -catmode -1 -rmax 2
  diff2 99 rep2.shy four_134.shy -catmode -1 -rmax 2
  diff2 1 rep2.shy four.shy -catmode -1 -rmax 2
  # a file cut in a record: its record could not be read (the read of the
  # record that follows a record went on as at the end of the file)
  diff2err ../$H cut_head.shy
  diff2err four.shy cut_head.shy
  diff2err ../$H cut_len.shy
  diff2err four.shy cut_len.shy
  # a record header without its values: read_records gives the end of the
  # file (identical or different, 99 or 1); shyelab alone still ends there
  diff2err ../$H cut_vals.shy
  diff2err four.shy cut_vals.shy
  row 0 "2  time records elaborated"        shyelab cut_vals.shy
  # -rfreq (and -extract) do not narrow the comparison: every record in
  # the window is compared, also one shyelab does not elaborate
  row 1 "record differing"                     shyelab -diff -rfreq 2 ../$H after_val.shy
else
  echo "FAIL: cannot write the changed copies (date 20090101 not found in a header, or a value not written)"; rc=1; nfail=$((nfail + 1))
fi
cd .. || exit 1

echo "=== shyelab -rfreq, -smooth and -proj (#372: each ended with SIGFPE, status 136)"
mkdir o372 && cd o372 || exit 1
# -rfreq below 1 is refused where the option is read: shyelab and femelab
# took the record number modulo it. -rfreq 2 runs, and takes fewer records
# than the file has (a build that did not use the option would take all).
row 7 "error stop elabutil_get_options: rfreq must be at least 1" shyelab -rfreq 0 ../$H
row 7 "error stop elabutil_get_options: rfreq must be at least 1" shyelab -rfreq -1 ../$H
row 0 "time records elaborated" shyelab -rfreq 2 ../$H
nread=$(awk '/time records read/ { print $1 }' "$TMP/out.$n")
nelab=$(awk '/time records elaborated/ { print $1 }' "$TMP/out.$n")
if [ "${nread:-0}" -ge 2 ] && [ "${nelab:-0}" -ge 1 ] && [ "$nelab" -lt "$nread" ]; then
  echo "     -rfreq 2 elaborated $nelab of $nread records"
else
  echo "FAIL: -rfreq 2 elaborated '$nelab' of '$nread' records, want fewer than read and at least 1"; rc=1; nfail=$((nfail + 1))
fi
# The option is read by every elab tool, also by those that do not use it
# (extelab, flxelab, tselab, lgrelab): a value below 1 is refused there too.
row 7 "error stop elabutil_get_options: rfreq must be at least 1" extelab -rfreq 0 ../mm_ef.ext
row 7 "error stop elabutil_get_options: rfreq must be at least 1" flxelab -rfreq 0 ../mm_ef.flx
# -smooth averages each element's three nodes: it is for values on nodes.
# A hydro file holds values on elements and is refused before any output
# is opened; the node files that -split makes of it are smoothed.
row 7 "error stop shyelab1: smooth needs values on nodes" shyelab -smooth 0.1,3 -out ../$H
[ ! -e out.shy ] || { echo "FAIL: the refused -smooth wrote out.shy"; rc=1; nfail=$((nfail + 1)); }
# -info only prints the header and smooths nothing: it is not refused
row 0 "total number of available variables" shyelab -smooth 0.1,3 -info ../$H
row 0 "time records elaborated" shyelab -split ../$H
row 0 "smoothing with alpha" shyelab -smooth 0.1,3 -out zeta.shy
[ -s out.shy ] || { echo "FAIL: -smooth of zeta.shy wrote no out.shy"; rc=1; nfail=$((nfail + 1)); }
row 0 "time records elaborated" shyelab -outformat fem zeta.shy
[ -s out.fem ] || { echo "FAIL: -outformat fem of zeta.shy wrote no out.fem"; rc=1; nfail=$((nfail + 1)); }
row 7 "error stop elabutil_get_options: rfreq must be at least 1" femelab -rfreq 0 out.fem
# -proj of a geographic basin (to cartesian) read the coordinates from an
# array that was never set. mm_lgr runs on GRID/MM_geo, which shyproj made
# of GRID/MM_coarse.grd with UTM 30,-500000,0, so the same projection must
# give the coordinates of MM_coarse.grd back (a gis file prints 6 digits:
# 1 m in x, 10 m in y). The other way, which worked, on the hydro file of
# mm_ef (GRID/MM_coarse): it must give the coordinates of MM_geo.grd.
row 0 "projecting from spherical to cartesian" shyelab -proj UTM,30,-500000,0 -outformat gis ../$H
coords "-proj of the geographic basin gives MM_coarse.grd" ../GRID/MM_coarse.grd 2 10
rm -f ./*.gis
row 0 "projecting from cartesian to spherical" shyelab -proj UTM,30,-500000,0 -outformat gis ../mm_ef.hydro.shy
coords "-proj of the UTM basin gives MM_geo.grd" ../GRID/MM_geo.grd 0.000002 0.0002
# LCC from geographic to cartesian: convert_coords (projection.f90) took
# the cartesian array for its source, which shyelab is the first caller to
# show (shyproj passes the same arrays for both sides). The reference is
# shyproj on MM_geo.grd, told by a (FEM-SPHER) line that it is geographic.
rm -f ./*.gis
{ printf '0 (FEM-SPHER) 1\n'; cat ../GRID/MM_geo.grd; } > geo_flag.grd
row 0 "converting from geographical to cartesian" shyproj -proj LCC -param -0.8,37.7,37,38 geo_flag.grd
row 0 "projecting from spherical to cartesian" shyelab -proj LCC,-0.8,37.7,37,38 -outformat gis ../$H
coords "-proj LCC of the geographic basin gives what shyproj gives" proj.grd 0.2 0.2
cd .. || exit 1

echo "=== option values that ended with SIGFPE (#397)"
mkdir o397 && cd o397 || exit 1
Z=../o372/zeta.shy
# -reg: the step was divided by, and the number of grid points was taken
# as an integer. A step of 0 and a grid of more points than an integer
# counts are refused where the string is parsed (shyelab and lgrelab get
# there). A step that fits runs.
row 7 "error stop fem_regular_parse: step is 0" shyelab -reg 0 -outformat fem $Z
row 7 "error stop fem_regular_parse: step is 0" shyelab -reg 0.01,0 -outformat fem $Z
row 7 "error stop fem_regular_parse: step is 0" shyelab -reg 0,0.01 -outformat fem $Z
row 7 "error stop fem_regular_parse: step is 0" shyelab -reg 0.01,0,-0.9,37.6,-0.6,37.9 -outformat fem $Z
row 7 "error stop fem_regular_parse: step is 0" lgrelab -lgdens -reg 0 ../mm_lgr.lgr.shy
row 7 "error stop fem_regular_parse: too many grid points" shyelab -reg 1e-9 -outformat fem $Z
row 7 "error stop fem_regular_parse: too many grid points" shyelab -reg 1e-40 -outformat fem $Z
row 0 "time records elaborated" shyelab -reg 0.01 -outformat fem $Z
[ -s out.fem ] || { echo "FAIL: -reg 0.01 of zeta.shy wrote no out.fem"; rc=1; nfail=$((nfail + 1)); }
# An option read as an integer: a number that does not fit one was
# converted all the same. The largest integer is taken.
row 7 "error stop clo_error: value does not fit an integer: rfreq" shyelab -rfreq 1e10 ../$H
row 7 "error stop clo_error: value does not fit an integer: rmin" shyelab -rmin 1e10 ../$H
row 7 "error stop clo_error: value does not fit an integer: rmax" shyelab -rmax -1e10 ../$H
row 7 "error stop clo_error: value does not fit an integer: rfreq" shyelab -rfreq nan ../$H
row 7 "error stop clo_error: value does not fit an integer: rmin" shyelab -rmin 2147483648 ../$H
row 7 "error stop clo_error: value does not fit an integer: rfreq" lgrelab -rfreq 1e10 ../mm_lgr.lgr.shy
row 0 "time records elaborated" shyelab -rfreq 2147483647 ../$H
row 0 "time records elaborated" shyelab -rmax -2147483648 ../$H
# -proj LCC: with these parameters lcc_init ends with a floating point
# exception (a logarithm of 0 or of a number below 0, a division by 0, a
# number below 0 to a power that is not whole, an overflow). With one or
# two parameters the standard parallels are 0. Three parameters run, as
# before. The rows hold for a gfortran build: which sets raise an
# exception follows the arithmetic of the build. With gfortran and glibc
# the two logarithms lcc_init divides by the difference of are equal for
# 52,412, though the parallels differ; the module compiled by ifx takes
# that set, and with -xHost also 95,96  90,90 and 90,30.
row 7 "error stop shy_proj: LCC parameters" shyelab -proj LCC,-0.8 -outformat gis ../$H
row 7 "error stop shy_proj: LCC parameters" shyelab -proj LCC,-0.8,37.7 -outformat gis ../mm_ef.hydro.shy
row 7 "error stop shy_proj: LCC parameters" shyelab -proj LCC,-0.8,0,0,0 -outformat gis ../mm_ef.hydro.shy
row 7 "error stop shy_proj: LCC parameters" shyelab -proj LCC,-0.8,37.7,90,90 -outformat gis ../mm_ef.hydro.shy
row 7 "error stop shy_proj: LCC parameters" shyelab -proj LCC,-0.8,37.7,30,-30 -outformat gis ../$H
row 7 "error stop shy_proj: LCC parameters" shyelab -proj LCC,-0.8,37.7,95,96 -outformat gis ../mm_ef.hydro.shy
row 7 "error stop shy_proj: LCC parameters" shyelab -proj LCC,-0.8,37.7,90,30 -outformat gis ../mm_ef.hydro.shy
row 7 "error stop shy_proj: LCC parameters" shyelab -proj LCC,-0.8,37.7,95,95 -outformat gis ../mm_ef.hydro.shy
row 7 "error stop shy_proj: LCC parameters" shyelab -proj LCC,-0.8,37.7,-10,350 -outformat gis ../$H
row 7 "error stop shy_proj: LCC parameters" shyelab -proj LCC,-0.8,37.7,52,412 -outformat gis ../$H
row 7 "error stop shy_proj: LCC parameters" shyelab -proj LCC,-0.8,37.7,1e-300,1e-300 -outformat gis ../$H
row 7 "cannot be read as a number" shyelab -proj LCC,-0.8,37.7,abc,38 -outformat gis ../$H
row 7 "cannot be read as a number" shyelab -proj LCC,-0.8,37.7,37,38,abc -outformat gis ../$H
row 7 "error stop shy_proj: LCC parameters" shyelab -proj LCC,-0.8,90,-37,-37 -outformat gis ../$H
row 7 "error stop shy_proj: LCC parameters" shyelab -proj LCC,-0.8,100,37,38 -outformat gis ../$H
row 0 "projecting from spherical to cartesian" shyelab -proj LCC,-0.8,37.7,37 -outformat gis ../$H
row 7 "error stop set_projection: LCC parameters" shyproj -proj LCC -param -0.8,37.7,90,90 ../o372/geo_flag.grd
row 7 "error stop set_projection: LCC parameters" shyproj -proj LCC -param -0.8,0,0,0 ../o372/geo_flag.grd
# -proj EC from cartesian: at a central latitude of 90, and next to it,
# the result is not longitude and latitude. That was refused only when
# the basin info was printed (not with -quiet), and at 90 the geometry
# set-up came first and ended with SIGFPE.
row 7 "error stop bas_check_spherical: coordinates are not spherical" shyelab -proj EC,90,-0.8,37.7 -outformat gis ../mm_ef.hydro.shy
row 7 "error stop bas_check_spherical: coordinates are not spherical" shyelab -proj EC,89.9999999,-0.8,37.7 -outformat gis ../mm_ef.hydro.shy
row 7 "error stop bas_check_spherical: coordinates are not spherical" shyelab -quiet -proj EC,89.9999,-0.8,37.7 -outformat gis ../mm_ef.hydro.shy
row 0 "projecting from cartesian to spherical" shyelab -proj EC,37.7,-0.8,0 -outformat gis ../mm_ef.hydro.shy
cd .. || exit 1

echo "=== extelab, flxelab, lgrelab and tselab input and option errors (exit 7, message on stdout; #338)"
: > empty.ext
: > empty.flx
printf 'junk\n' > wrong.ext
head -c 300 mm_ef.ext > trunc.ext
head -c 300 mm_ef.flx > trunc.flx
printf '2009-01-01::00:00:00 1.0\n2009-01-01::01:00:00 2.0\n' > good.ts
printf 'junk line\n1 2 3\n' > wrong.ts
for h in 0 1 2 3 4 5; do printf '2009-01-01::0%s:00:00 %s.0\n' $h $h; done > late_bad.ts
printf '2009-01-01::07:00:00 abc\n' >> late_bad.ts
row 0 "" tselab good.ts
row 7 "error stop extelab: not a valid ext file"           extelab empty.ext
row 7 "error stop extelab: not a valid ext file"           extelab wrong.ext
row 7 "error stop extelab: empty header"                  extelab trunc.ext
row 7 "error stop flxelab: not a valid flx file"          flxelab empty.flx
row 7 "error stop flxelab: not a valid flx file"          flxelab wrong.ext
row 7 "error stop flxelab: error in header"               flxelab trunc.flx
row 7 "error stop lgrelab: -lg2d output"                  lgrelab -lg2d mm_lgr.lgr.shy
row 7 "error stop tselab: not a valid time series file"   tselab missing.ts
row 7 "error stop tselab: not a valid time series file"   tselab wrong.ts
row 7 "error stop tsinf: error reading record"            tselab late_bad.ts

echo "=== femelab, femadd, femdate, femcombine and shyproj input and option errors (exit 7, message on stdout; #338)"
mkdir femtools && cd femtools || exit 1
# femfile NX "NAME ..." "TIME ...": a formatted FEM file on stdout, one
# layer, a regular grid of NX x 2 points, the variables NAME at every TIME
femfile() {
  local nx=$1 names=$2 times=$3 t v k np
  np=$((2 * nx)); set -- $names
  for t in $times; do
    printf '%s 3 957839 %s 1 %s 11\n20090101 0\n%s. 2. 0. 0. 1000. 1000. -999.\n' "$t" "$np" "$#" "$nx"
    for v in "$@"; do
      printf '%s\n%s 1\n' "$v" "$np"
      for ((k = 1; k <= np; k++)); do printf '%s.5 ' "$k"; done
      echo
    done
  done
}
femfile 3 "salinity" "0 3600 7200"                 > one.fem
femfile 3 "salinity temperature" "0 3600 7200"     > two.fem
femfile 2 "salinity" "0 3600 7200"                 > small.fem
femfile 3 "salinity" "100 3700 7300"               > late.fem
{ femfile 3 "salinity temperature" 0; femfile 3 "salinity" 3600; }             > nvar.fem
{ femfile 3 "salinity temperature" 0; femfile 3 "temperature salinity" 3600; } > strings.fem
# the same as one.fem without the regular grid (type 1, no grid line)
sed -e 's/ 1 1 11$/ 1 1 1/' -e '/^3\. 2\. /d' one.fem  > noreg.fem
head -n 7 one.fem                                  > cuthdr.fem	# one record, then a cut header
head -n 11 one.fem                                 > cutdat.fem	# one record, then no values
# good rows: the inputs are valid
row 0 "time records read" femelab one.fem
row 0 "time records read" femelab two.fem
row 0 "" femelab -out one.fem
row 0 "" femdate -date0 2010-01-01 one.fem
row 0 "" femcombine one.fem one.fem
row 0 "" femadd -textend 2008-12-31,2009-01-02 one.fem
row 0 "time records read" femelab noreg.fem
row 0 "" tselab -facts 2 -offset 1 ../good.ts
row 0 "time records read" shyelab one.fem
row 0 "" shyproj -proj UTM -param 30 ../GRID/MM_geo.grd
row 7 "error stop femelab: cannot peek into header of file"    femelab cuthdr.fem
row 7 "error stop femelab: cannot read data record of file"    femelab -out cutdat.fem
row 7 "error stop femelab: cannot change number of variables or type" femelab nvar.fem
row 7 "error stop femelab: strings"                            femelab -out strings.fem
row 7 "error stop handle_extract: cannot extract"              femelab -nodei 1 -coord 1,1 one.fem
row 7 "error stop handle_extract: need 1 or 2 values"          femelab -nodei 1,2,3 one.fem
row 7 "error stop handle_extract: need 2 values"               femelab -coord 1 one.fem
row 7 "error stop handle_extract: iextract out of range"       femelab -nodei 99 one.fem
row 7 "error stop handle_extract: out of range"                femelab -nodei 9,9 one.fem
row 7 "error stop handle_extract: need regular file"           femelab -coord 1,1 noreg.fem
row 7 "error stop femelab: can only resample regular data"     femelab -resample 0,0,1,1 noreg.fem
row 7 "error stop femelab: for bgrd grid must be regular"      femelab -grd noreg.fem
row 7 "error stop set_facts: nvar"                             femelab -facts 1,2 one.fem
row 7 "error stop set_facts: nvar"                             tselab -facts 1,2 ../good.ts
row 7 "error stop set_facts: nvar"                             tselab -offset 1,2 ../good.ts
row 7 "error stop femelab: cannot peek into header of file"    shyelab cuthdr.fem
row 7 "error stop wind_convert: cannot convert"                femelab -convwindxy one.fem
row 7 "error stop femadd: nothing to add"                      femadd one.fem
row 7 "error stop femadd: opening error"                       femadd one.fem missing.fem
row 7 "error stop femadd: not compatible"                      femadd one.fem small.fem
row 7 "error stop femadd: time error"                          femadd one.fem late.fem
row 7 "error stop femadd: option textend needs two values"     femadd -textend 2009-01-01 one.fem
row 7 "error stop time_extend: error converting time"          femadd -textend abc,def one.fem
row 7 "error stop femdate: no date/time given"                 femdate one.fem
row 7 "error stop femdate: too many files"                     femdate -date0 2010-01-01 one.fem two.fem
row 7 "error stop femdate: opening error"                      femdate -date0 2010-01-01 missing.fem
row 7 "error stop femdate: read error"                         femdate -date0 2010-01-01 cutdat.fem
row 7 "error stop time_change: error converting time"          femdate -date0 abc one.fem
row 7 "error stop femcombine: nothing to combine"              femcombine one.fem
row 7 "error stop femcombine: opening error"                   femcombine one.fem missing.fem
row 7 "error stop femcombine: not compatible"                  femcombine one.fem small.fem
row 7 "error stop femcombine: time error"                      femcombine one.fem late.fem
row 7 "error stop femcombine: read error"                      femcombine cutdat.fem cutdat.fem
# a value that is NaN (#579): in the last record, in the first, in layer 2
sed '$s/2\.5/NaN/' one.fem                          > nan.fem
sed '0,/2\.5/s//NaN/' one.fem                       > nan1.fem
printf '%s\n' "0 3 957839 2 2 1 1" "20090101 0" "1. 2." "salinity" "2 2" \
  "2 5. 1. 2." "2 5. 3. NaN"                       > nan3.fem
sed 's/NaN/4./' nan3.fem                           > good3.fem
[ "$(grep -c NaN nan.fem)$(grep -c NaN nan1.fem)$(grep -c NaN nan3.fem)$(grep -c NaN good3.fem)" = 1110 ] || row 0 "NaN in the inputs" false
row 0 "time records read" femelab nan.fem
row 0 "time records read" femelab -write good3.fem
row 0 "total number of plots" shyplot -varnum 1 one.fem ../GRID/MM_coarse.bas
row 7 "error reading data record: value is NaN"                femelab -out nan.fem
row 7 "error reading data record: value is NaN"                femelab -write nan3.fem
row 7 "error stop femelab: cannot read data record of file"    femelab -out nan1.fem
row 7 "error stop femadd: read error"                          femadd nan.fem nan.fem
row 7 "error stop femdate: read error"                         femdate -date0 2010-01-01 nan.fem
row 7 "error stop femcombine: read error"                      femcombine one.fem nan.fem
row 7 "error stop plot_fem_file: cannot read data record of file" shyplot -varnum 1 nan1.fem ../GRID/MM_coarse.bas
row 7 "error stop set_projection: unknown projection"          shyproj ../GRID/MM_geo.grd
row 7 "error stop set_projection: unknown projection"          shyproj -proj foo ../GRID/MM_geo.grd
row 7 "error stop set_projection: missing parameters"          shyproj -proj GB ../GRID/MM_geo.grd
# every record is in out.fem, with the right time and first value (#566): femadd
# without -textend ended with SIGFPE, "none" in -textend with an error, and
# femadd and femdate wrote 5 records at most, exit 0
femfile 3 "salinity" "0 3600 7200 10800 14400 18000 21600 25200" > eight.fem
# recs FILE: "DATE+SECONDS=FIRST VALUE" of each record; SECONDS is the
# offset of the header line plus the time of day (hhmmss) of the date line
# (femdate writes the time there, with an offset of 0)
recs() {
  awk '$3 == 957839 { t = $1; h = NR }
       h && NR == h + 1 { d = $1; c = $2; t += int(c/10000)*3600 + int(c%10000/100)*60 + c%100 }
       h && NR == h + 5 { printf "%s%d+%d=%g", s, d, t, $1; s = " " }' "$1"
}
# series DATE VALUE: what recs gives for the records of eight.fem
series() { local t o=""; for t in 0 3600 7200 10800 14400 18000 21600 25200; do o="$o $1+$t=$2"; done; echo "${o# }"; }
# records WANT PROGRAM...: exit 0 and the records WANT in out.fem
records() {
  local want=$1 got; shift
  rm -f out.fem
  row 0 "total number of records treated" "$@"
  got=$(recs out.fem 2> /dev/null)
  [ "$got" = "$want" ] || { echo "FAIL $*: records of out.fem: ${got:-none}"; echo "       want: $want"; rc=1; nfail=$((nfail + 1)); }
}
E8=$(series 20090101 1.5); [ "$(recs eight.fem)" = "$E8" ] || { echo "FAIL: eight.fem is not as intended"; rc=1; nfail=$((nfail + 1)); }
SUM=$(series 20090101 3)
records "$SUM"                                femadd eight.fem eight.fem
records "20081231+0=3 $SUM 20090102+0=3"      femadd -textend 2008-12-31,2009-01-02 eight.fem eight.fem
records "$SUM 20090102+0=3"                   femadd -textend none,2009-01-02 eight.fem eight.fem
records "20081231+0=3 $SUM"                   femadd -textend 2008-12-31,none eight.fem eight.fem
records "$(series 20100101 1.5)"              femdate -date0 2010-01-01 eight.fem
# out.fem is a folder: the output file cannot be opened (also as root)
mkdir blocked blocked/out.fem || exit 1
cd blocked || exit 1
row 7 "error stop femelab: cannot open out.fem"                femelab -out ../one.fem
cd ../.. || exit 1

echo "=== shyplot stops on input it cannot plot (exit 7, #338)"
# a variable, layer or record that is not there, files that do not fit
# together, a parameter file it cannot use: exit 0 before, some of them
# after a part of the plots was written
mkdir plot && cd plot || exit 1
HY=../mm_lgr.hydro.shy LG=../mm_lgr.lgr.shy BA=../GRID/MM_coarse.bas FE=../femtools
# par NAME SECTION LINE: the parameter file NAME.str with one section
par() { printf '$%s\n %s\n$end\n' "$2" "$3" > "$1.str"; }
par good    para   "x0 = 0.1 x1 = 0.9"
par badsec  foobar "x = 1"
par colors  color  "color = 0.1 0.2 0.3
 isoval = 1. 2. 3. 4."
par okcol   color  "color = 0.1 0.2 0.3
 isoval = 0.5 1.0"
par colmin  color  "colmin = 0.5 colmax = 0.5"
par onecol  color  "color = 0.5"
par niso    color  "niso = 100000"
par coltab  color  "icolor = 99"
par collog  color  "valmin = -1. valmax = 1. ipllog = 1"
par colmap  color  "colfil = 'missing.dat' coltab = 'Blue'"
par legnum  legend "12 34"
par legend  legend "foo 1 2"
par idate   legvar "idate = 9"
par ioverl  para   "ioverl = 9"
par obsmis  para   "obspnt = 'missing.obs'"
par obsbad  para   "obspnt = 'junk.obs'"
echo "abc def" > junk.obs
printf '$title\nplot\nsim\nbas\nextra\n$end\n' > title.str
femfile 3 "a a a" 0 | sed 's/^a$/wind velocity - x/' > wind3.fem
row 0 "total number of plots:            2" shyplot -varid 1 $HY good.str
row 0 "total number of plots:            2" shyplot -varid 2 $HY okcol.str
row 0 "total number of plots:            6" shyplot $LG good.str
row 0 "total number of plots:            3" shyplot -varnum 2 $FE/two.fem $BA
row 0 "plotting element code" shyplot $BA okcol.str
# -info lists the variables, also when none is given
row 0 "total number of available variables" shyplot -info $HY
row 0 "variable to be plotted" shyplot -info -varid 1 $HY
row 0 "temperature" shyplot -info $FE/two.fem
row 7 "error stop choose_var: no variable given"               shyplot $HY
row 7 "error stop choose_var: no variable given"               shyplot $FE/two.fem $BA
row 7 "error stop choose_var: varnum too big"                  shyplot -varnum 99 $HY
row 7 "error stop choose_var: no such variable in file"        shyplot -varid 12 $HY
row 7 "error stop choose_var: no such variable in file"        shyplot -info -varid 12 $HY
row 7 "error stop choose_var: no such layer"                   shyplot -varid 1 -layer 99 $HY
row 7 "error stop directional_init: error in variables"        shyplot -varid 21 wind3.fem $BA
row 7 "error stop plot_lgr_file: varnam error"                 shyplot -varid 99 $LG
row 7 "error stop plot_fem_file: cannot read header of file"   shyplot $FE/cuthdr.fem $BA
row 7 "error stop plot_fem_file: cannot change number of variables" shyplot -varnum 1 $FE/nvar.fem $BA
row 7 "error stop plot_fem_file: strings"                      shyplot -varnum 1 $FE/strings.fem $BA
row 7 "error stop plot_fem_file: basin"                        shyplot $FE/noreg.fem $BA
row 7 "error stop plot_fem_file: need basin"                   shyplot $FE/noreg.fem
row 7 "error stop rdtita: error in section"                    shyplot $BA title.str
row 7 "error stop nlsa: section not recognized"                shyplot $BA badsec.str
row 7 "error stop colchk: need one more color than isovalue"   shyplot $BA colors.str
row 7 "error stop colsetup: colmin/max"                        shyplot $BA colmin.str
row 7 "error stop colsetup: niso"                              shyplot $BA onecol.str
row 7 "error stop colsetup: nisomx"                            shyplot $BA niso.str
row 7 "error stop qsetc: no such color table"                  shyplot $BA coltab.str
row 7 "error stop mkval: amin <= 0"                            shyplot $BA collog.str
row 7 "error stop admin_color_table: reading colormap"         shyplot $BA colmap.str
row 7 "error stop legrd: no keyword found"                     shyplot $BA legnum.str
row 7 "error stop newleg: read error"                          shyplot $BA legend.str
row 7 "error stop legdate: impossible value for idate"         shyplot $BA idate.str
row 7 "error stop plo2vel: value not allowed for ioverl"       shyplot -varid 2 $HY ioverl.str
row 7 "error stop plot_obs_points: file"                       shyplot $BA obsmis.str
row 7 "error stop plot_obs_points: read error"                 shyplot $BA obsbad.str
# a vertical section of a .shy file (#583): it ended with a segmentation
# fault; the first record of mm_rest is at rest: a division by a velocity of 0;
# 334, 828, 58 are nodes of GRID/MM_coarse.grd, the first two adjacent
printf '334\n828\n0\n' > pair.txt
printf '334\n0\n' > one.txt
printf '0\n' > none.txt
printf '334\n828\n334\n0\n' > back.txt
printf '334\n58\n0\n' > far.txt
# mm_ef.str for 10 minutes, with a record of the initial state
sed -e "s/idtout = '3h'/idtout = '10m'  itmout = '2009-01-01'/" \
  -e "s/2009-01-01::06:00:00/2009-01-01::00:10:00/" \
  -e 's/^ *mm_ef$/        mm_rest/' ../mm_ef.str > ../mm_rest.str
(cd .. && timeout 300 shyfem mm_rest.str > mm_rest.log 2>&1) && [ -s ../mm_rest.hydro.shy ] \
  || { echo "FAIL: shyfem made no mm_rest.hydro.shy"; rc=1; nfail=$((nfail + 1)); }
for v in pair one none back far missing; do par "s_$v" sect "vsect = '$v.txt'"; done
row 0 "total number of plots:            2" shyplot -varid 1 $HY s_pair.str
row 0 "total number of plots:            2" shyplot -varid 2 $HY s_pair.str
row 0 "total number of plots:            2" shyplot -varid 2 ../mm_rest.hydro.shy s_pair.str
# the length of the section [m], from the grid files: 551.98 on MM_coarse
# (metres; read as degrees it was 1.e5 times too long), 551.80 on MM_geo
row 0 "    2      551.98" shyplot -varid 1 ../mm_ef.hydro.shy s_pair.str
row 0 "    2      551.80" shyplot -varid 1 $HY s_pair.str
row 7 "error stop line_read_nodes: no such file"               shyplot -varid 1 $HY s_missing.str
row 7 "error stop line_read_nodes: need at least two nodes"    shyplot -varid 1 $HY s_one.str
row 7 "error stop line_read_nodes: need at least two nodes"    shyplot -varid 1 $HY s_none.str
row 7 "error stop make_proj_dir: no direction of section"      shyplot -varid 1 $HY s_back.str
row 7 "error stop line_find_elements: cannot find elements"    shyplot -varid 1 $HY s_far.str

# the basin of a .shy file in degrees was taken as one in metres (#585).
# Area: 339313504 m2 (shybas on MM_geo.bas; it was 0.0346). Vorticity,
# total over the basin (last column): it was -1.54
row 0 "0.339313E+09" sh -c "shyelab -averbas $HY && cat volume_and_area.0d.0"
row 0 "-0.158853E+06" sh -c "shyelab -vorticity -out $HY > v.log && shyelab -averbas out.shy > v.log && tail -1 vorticity.0d.0"
row 0 "Using factor for spherical coordinates:   0.79" shyplot -debug -varid 1 $HY
par isphe0 para "isphe = 0"; par isphe1 para "isphe = 1"
row 0 "Using factor for coordinates:    1.0" shyplot -debug -varid 1 $HY isphe0.str
row 7 "error stop bas_check_spherical: coordinates are not spherical" shyplot -varid 1 ../mm_ef.hydro.shy isphe1.str
printf '1 2 -0.75 37.75\n' > obs.txt
par legobs para "x0leg=-0.68 y0leg=37.80 x1leg=-0.64 y1leg=37.83
 obspnt='obs.txt'"
row 0 "PsComment: plotting obs points" sh -c "shyplot ../GRID/MM_geo.bas legobs.str && cat plot.ps"
# particles on the grid in metres; -lgdens -reg divided by an area of 0
# on both grids (#450); a cell outside keeps the flag -999
sed -e 's#GRID/MM_geo#GRID/MM_coarse#; s/^ *mm_lgr$/        mm_lgm/' \
  -e '/lgrlin/d' -e "s/2009-01-01::06:00:00/2009-01-01::02:00:00/" ../mm_lgr.str > ../mm_lgm.str
(cd .. && timeout 300 shyfem mm_lgm.str > mm_lgm.log 2>&1) && [ -s ../mm_lgm.lgr.shy ] \
  || { echo "FAIL: shyfem made no mm_lgm.lgr.shy"; rc=1; nfail=$((nfail + 1)); }
row 0 "  -999.000 " sh -c "lgrelab -lgdens -reg 0.01 -outformat fem $LG && cat out.fem"
row 0 "  -999.000 " sh -c "lgrelab -lgdens -reg 1000 -outformat fem ../mm_lgm.lgr.shy && cat out.fem"
cd .. || exit 1

echo "=== option errors of clo.f90 (exit 7, message on stdout)"
long=$(printf '%01100d' 0)
row 7 'error stop clo_parse_options: no option name after "-"'   shyelab -
row 7 'error stop clo_parse_options: no option name after "-"'   shyelab - mm_lgr.hydro.shy
row 7 "error stop clo_parse_options: value too long for option: tmin" \
  shyplot -tmin "$long" mm_lgr.hydro.shy
# a value longer than the program's variable (character*256 for -node)
# was cut in it: 291 characters gave 89 nodes, the 89th node 8, exit 0.
# 254 characters fit: 88 nodes.
mkdir clo_len && cd clo_len || exit 1
row 7 "error stop clo_error: value longer than 256 characters for option: node" \
  shyelab -node "$(seq -s, 1 100)" ../mm_lgr.hydro.shy
row 0 "Nodes to be extracted" shyelab -node "$(seq -s, 1 88)" ../mm_lgr.hydro.shy
nn=$(awk '/Nodes to be extracted/ { print $NF }' "$TMP/out.$n")
[ "$nn" = 88 ] || { echo "FAIL: -node with 88 nodes extracted '$nn' nodes"; rc=1; nfail=$((nfail + 1)); }
# a file name longer than the program's variable (shyelab: 256) was cut:
# "file does not exist" for a file that exists
LONG300="$TMP"
while [ "${#LONG300}" -le 300 ]; do LONG300="$LONG300/segment_of_a_path_over_300_characters"; done
mkdir -p "$LONG300" && ln -s "$TMP/mm_lgr.hydro.shy" "$LONG300/" \
  || { echo "FAIL: cannot make the path of over 300 characters"; verdict 1; exit 1; }
row 7 "error stop clo_get_argument: file name too long" shyelab "$LONG300/mm_lgr.hydro.shy"
cd .. || exit 1

echo "=== shybas options on a basin they cannot use (exit 7, #338)"
# exit 0 before. A mesh of four elements, two squares of 1000 m; and the
# same options on a basin that fits, exit 0
mkdir bas4 && cd bas4 || exit 1
mesh4() {   # NAME NODE-DEPTH ELEMENT-DEPTH TYPE TYPE TYPE TYPE
  local f=$1.grd nd=$2 ed=$3 i=0 c; shift 3
  for c in "0 0" "1000 0" "2000 0" "0 1000" "1000 1000" "2000 1000"; do
    i=$((i + 1)); echo "1 $i 0 $c $nd"
  done > "$f"
  printf '2 1 %s 3 1 2 4 %s\n2 2 %s 3 2 5 4 %s\n2 3 %s 3 2 3 5 %s\n2 4 %s 3 3 6 5 %s\n' \
    "$1" "$ed" "$2" "$ed" "$3" "$ed" "$4" "$ed" >> "$f"
}
mesh4 two 5 "" 1 1 2 2; mesh4 hole 5 "" 1 1 3 3; mesh4 zero 5 "" 0 0 0 0
mesh4 nod "" "" 0 0 0 0; mesh4 ele "" 5 0 0 0 0; mesh4 both 5 5 0 0 0 0
for f in two hole zero; do
  shypre -noopti $f.grd > $f.log 2>&1 && [ -s $f.bas ] \
    || { echo "FAIL: shypre made no $f.bas"; rc=1; nfail=$((nfail + 1)); }
done
row 0 "the index is in file boxes.txt"                          shybas -box two.bas
row 0 "The sections have been written to index_sections.grd"    shybas -boxgrd boxes.txt two.bas
row 0 "min/max resolution"                                      shybas -resol two.bas
row 0 "finished interpolation"                                  shybas -bfile two.grd nod.grd
row 0 "areas and volumes of layers"                             shybas -layers 1,9 two.bas
row 7 "error stop basbathy: interpolating bas file not ready"   shybas -bfile two.grd two.bas
row 7 "error stop basbathy: nhk>0 and element interpolation"    shybas -bfile two.grd two.grd
row 7 "error stop basbathy: nhe>0 and nodal interpolation"      shybas -bfile two.grd -node ele.grd
row 7 "error stop basbathy: nhe>0 and nhk>0"                    shybas -bfile two.grd both.grd
row 7 "error stop basbathy: incompatible parameters"            shybas -bfile two.grd -node -bmode 2 nod.grd
row 7 "error stop basbathy: wrong mode of interpolation"        shybas -bfile two.grd -bmode 9 nod.grd
row 7 "error stop make_auto_corr: ufact"                        shybas -bfile two.grd -bmode 3 -usfact 0 nod.grd
row 7 "error stop check_box_connection: area numbers have holes" shybas -box hole.bas
row 7 "error stop color_box_area: iarv"                         shybas -box zero.bas
row 7 "error stop hsigma: depth values not on nodes"            shybas -hsigma 3 ../GRID/MM_coarse.bas
row 7 "error stop create_levels: not enough levels"             shybas -layers 1,2 two.bas
row 7 "error stop bas_partition: no such file"                  shybas -part missing.grd two.bas
row 7 "error stop smooth_bathy: cannot yet smooth on nodes"     shybas -asmooth 0.5 -iter 2 two.bas
row 7 "error stop bas_resolution: need a bas file"              shybas -resol two.grd
row 7 "error stop basboxgrd: need a bas file"                   shybas -boxgrd boxes.txt two.grd
row 7 "error stop basboxgrd: no such index file"                shybas -boxgrd missing.txt two.bas
# index files that are not good: version, number of elements, area, section
sed '1s/9 .*/9 7/' boxes.txt > ver.txt; sed '2s/4/5/' boxes.txt > nel.txt
sed '3s/1$/99/' boxes.txt > area.txt
row 7 "error stop boxes_read_header: cannot read version"       shybas -boxgrd ver.txt two.bas
row 7 "error stop boxes_read_header: nel/=nelbox"               shybas -boxgrd nel.txt two.bas
row 7 "error stop boxes_read_boxes: erroneous area code"        shybas -boxgrd area.txt two.bas
# an output file that cannot be opened: a folder has its name (also as root)
mkdir blocked blocked/boxes.txt blocked/histo.txt blocked/bas.gr3 blocked/bas.msh && cd blocked || exit 1
row 7 "error stop basbox: cannot open file"                     shybas -box ../two.bas
row 7 "error stop make_histo: cannot open file"                 shybas -resol ../two.bas
row 7 "error stop gr3_write_grid: cannot open file"             shybas -gr3 ../two.bas
row 7 "error stop msh_write_grid: cannot open file"             shybas -msh ../two.bas
cd ../.. || exit 1

echo "=== shypre on a grid it cannot use (exit 7, #338)"
# exit 0 before, so a script went on without a basin. two.grd (above) is
# good; each other grid has one fault added to it
cd bas4 || exit 1
grid_plus() { cp two.grd "$1.grd" || exit 1; printf '%b' "$2" >> "$1.grd"; }
grid_plus unused '1 7 0 500 5000 5\n'
grid_plus dupel  '2 4 0 3 1 2 5\n'
grid_plus samel  '2 5 0 3 1 2 4\n'
grid_plus pinch  '1 7 0 -900 0 5\n1 8 0 0 -900 5\n2 5 0 3 7 8 1\n'
grid_plus split  '1 7 0 9000 0 5\n1 8 0 9900 0 5\n1 9 0 9000 900 5\n2 5 0 3 7 8 9\n'
grep '^1' two.grd > nodes.grd
sed 's/^\(1 3 .*\) 5$/\1/' two.grd > nodep.grd
sed 's/$/ 5/' nod.grd | sed 's/^\(1 [23] .*\) 5$/\1/; s/^\(2 [234] .*\) 5$/\1/' > somedep.grd
sed 's/^1 1 0/1 1 -1/; s/^1 2 0/1 2 3/' two.grd > negpart.grd
sed '/^1 6 /d; /^2 4 /d' two.grd > less.grd
row 0 "" shypre two.grd
row 0 "" shypre -opti two.grd
row 0 "" shypre -info two.grd
row 0 "using area code as partitioning"                         shypre -nepart two.grd
row 7 "error stop shypre: no nodes or elements in basin"        shypre nodes.grd
row 7 "(18) error: not used nodes present"                      shypre unused.grd
row 7 "error stop handle_numbering: error"                      shypre unused.grd
row 7 "(10) error: no unique definition of elements"            shypre dupel.grd
row 7 "(40) error: generic error"                               shypre samel.grd
row 7 "error stop handle_depth: error"                          shypre nodep.grd
row 7 "error stop grd_to_basin: depth incomplete"               shypre somedep.grd
# the same check of the depths in the other tools that read a .grd
row 7 "error stop grd_to_basin: depth incomplete"               shybas somedep.grd
row 7 "error stop grd_to_basin: depth incomplete"               shyparts -np 2 somedep.grd
row 7 "error stop grd_to_basin: depth incomplete"               shyplot somedep.grd
row 7 "error stop grd_to_basin: depth incomplete"               shyadj somedep.grd
row 7 "error stop handle_optimization: (35)"                    shypre pinch.grd
row 7 "error stop optest: pointers"                             shypre -opti split.grd
row 7 "error stop handle_partition: options"                    shypre -nepart -partition two.grd two.grd
row 7 "error stop handle_partition: incompatibility"            shypre -partition less.grd two.grd
row 7 "error stop renumber_partition: nmin,nmax"                shypre -partition negpart.grd two.grd
# the output file cannot be opened: a folder has its name (also as root)
mkdir noout noout/two.bas && cp two.grd noout/ && cd noout || exit 1
row 7 "error stop shypre: error opening output file"            shypre two.grd
cd ../.. || exit 1
# the model reads a .grd as basin through the same routines
cp bas4/unused.grd . || exit 1
sed 's#^ *GRID/MM_geo *$#        unused.grd#' mm_lgr.str > mm_grd.str
grep -q '^ *unused.grd' mm_grd.str || { echo "FAIL: no unused.grd in mm_grd.str"; rc=1; nfail=$((nfail + 1)); }
row 7 "error stop handle_numbering: error"                      shyfem mm_grd.str

# an error of src/utils/shyutil in the model, after MPI is initialized: the
# output file of icust = 26 cannot be opened (a folder has its name). It
# exited 0 on one process and 1 on several (from mpirun)
sed -e '0,/^\$para/s//$para\n        icust = 26/' -e 's/^ *mm_lgr *$/        mm_cust/' mm_lgr.str > mm_cust.str
grep -q '^        icust = 26' mm_cust.str && grep -q '^        mm_cust$' mm_cust.str \
  || { echo "FAIL: cannot set icust and the name in mm_cust.str"; rc=1; nfail=$((nfail + 1)); }
mkdir mm_cust.o3d || exit 1
row 7 "error stop ifemopa: cannot open file" shyfem mm_cust.str
row 7 "error stop ifemopa: cannot open file" mpirun --oversubscribe -np 2 shyfem mm_cust.str
rmdir mm_cust.o3d

echo "=== output files that are cut or have a wrong header (exit 7, #338)"
# errors of src/utils/shyutil, exit 0 before. The third record of a .shy
# file has nkn, nel, npr, nlv (bytes 32 to 47), the first of an .ext file
# has its magic number and its version (bytes 4 to 11)
mkdir hdr && cd hdr || exit 1
patched() {   # FROM TO OFFSET INTEGER
  cp "$1" "$2" && printf "$(le32 "$4")" | dd of="$2" bs=1 seek="$3" conv=notrunc 2> /dev/null \
    || { echo "FAIL: cannot make $2"; rc=1; nfail=$((nfail + 1)); }
}
patched ../mm_lgr.hydro.shy nkn0.shy 32 0
patched ../mm_lgr.hydro.shy nlv0.shy 44 0
patched ../mm_ef.ext ver0.ext 8 0
patched ../mm_ef.ext ver99.ext 8 99999
head -c $(( $(wc -c < ../mm_lgr.lgr.shy) - 8 )) ../mm_lgr.lgr.shy > cut.lgr.shy
row 7 "error stop levels_init_2d: incompatible params"           shyelab nkn0.shy
row 7 "error stop compute_sigma_info: nlv<1"                     shyelab nlv0.shy
row 7 "error stop ext_check_new_header: internal error (1)"      shyelab ver0.ext
row 7 "error stop ext_peek_record: internal error (1)"           shyelab ver99.ext
row 7 "error stop lgr_peek_block_header: error reading record"   shyelab cut.lgr.shy
row 7 "error stop lgr_peek_block_header: error reading record"   shyplot -varnum 1 cut.lgr.shy
cd .. || exit 1

# a model run that asks for an ecology module the build does not link (#338,
# ecological_dummy.f90, mercury_dummy.f90) must stop with exit 33 (shympi_abort_internal),
# not 0: ibio = 1 and imerc = 1 in an otherwise good STR. A probe run decides:
# its output has the "not linked" message -> the row is checked; it ran to the end
# (exit 0 and "cpu time (total)" in the log) -> the build links the module, skip;
# anything else (killed, crashed, the message reworded) -> FAIL, never a skip.
echo "=== ecology module not linked (exit 33, message on stdout)"
eco_row() {   # PARAM LINKED-MSG MESSAGE
  local par=$1 notlinked=$2 msg=$3 st
  sed "0,/^\$para/s//\$para\n        $par = 1/" mm_lgr.str > mm_eco.str
  grep -q "^        $par = 1" mm_eco.str || { echo "FAIL: cannot set $par in mm_eco.str"; rc=1; nfail=$((nfail + 1)); return; }
  timeout 300 shyfem mm_eco.str > eco_probe.out 2>&1
  st=$?
  if grep -qF -- "$notlinked" eco_probe.out; then
    row 33 "$msg" shyfem mm_eco.str
  elif [ "$st" -eq 0 ] && grep -qF "cpu time (total)" eco_probe.out; then
    echo "skip $par = 1 row (this build links the module: probe exit 0, ran to the end)"
  else
    echo "FAIL $par = 1 probe: exit $st, no \"$notlinked\" and no end of simulation"
    echo "       last line: $(grep -v '^ *$' eco_probe.out | tail -1 | sed 's/^ *//' | cut -c1-100)"
    rc=1; nfail=$((nfail + 1))
  fi
}
eco_row ibio "No ecological module has been linked" "error stop ecological_module: ibio"
eco_row imerc "you will have to set MERCURY = true" "error stop mercury_init: mercury module is not linked"

echo "=== an option after the file names (exit 7, TOOL-3)"
row 7 "option after the file names: -split" shyelab mm_lgr.hydro.shy -split
row 7 "option after the file names: -varid" shyplot mm_lgr.hydro.shy -varid 1
row 7 "option after the file names: -np" shyparts GRID/MM_coarse.grd -np 2
row 7 "option after the file names: -noopti" shypre GRID/MM_geo.grd -noopti
row 7 "option after the file names: -quiet" shyfem mm_lgr.str -quiet
ROW_TIMEOUT=600    # a full mm_lgr.str run, as the first one above
row 0 "" shyfem mm_lgr.str -skip_petscrc
ROW_TIMEOUT=300

echo "=== errors of src/utils/generic (exit 7, #338; exit 0 before)"
printf '%s\n' "0 3 957839 4 1 1 11" "20090101 0" "2 2 0. 0. 1. 1. -999." \
  "salinity" "4 1" "1. 2. 3. 4." "3600 3 957839 4 1 1 11" "20090101 0" \
  "2 2 0. 0. 1. 1. -999." "salinity" "4 -1" "1. 2. 3. 4."  > gen_lmax.fem
sed 's/^4 -1$/4 1/' gen_lmax.fem                    > gen_good.fem
row 0 "time records read" femelab -tmin 2009-01-01 gen_good.fem
row 7 "error stop date2j: month" femelab -tmin 2009-13-45 gen_good.fem
row 0 "" femelab -split gen_good.fem
row 7 "error stop fem_file_write_header: lmax < 1" femelab -split gen_lmax.fem

echo "=== no bare error stop in the libraries that were converted (#338)"
# a new  stop 'error stop ...'  there would exit 0 again: use error_stop of
# mod_error_stop in shyutil and generic, shympi_abort_internal in the
# others (errorstop.f90 holds the routine itself and its texts)
CES="$HERE/../../../bin/convert_error_stop.py"
UTL="$HERE/../../../src/utils"
none="total: 0 converted, 0 left for a decision, 0 other stops"
row 0 "$none" python3 "$CES" --check "$UTL"/shyutil/*.f90
gen=()
for f in "$UTL"/generic/*.f90; do
  [ "${f##*/}" = errorstop.f90 ] || gen+=("$f")
done
# 4 normal ends: clo_version, clo_usage, clo_fullusage, sub_test_compatibility
row 0 "total: 0 converted, 0 left for a decision, 4 other stops" python3 "$CES" --check "${gen[@]}"
row 0 "$none" python3 "$CES" --check --abort "$UTL"/shyutilmpi/*.f90
row 0 "$none" python3 "$CES" --check --abort "$UTL"/modules/*.f90
# in shympi 12 lines hold the text "error stop" and are right: calls of
# shympi_stop and of the error_stop of shympi (both exit 33) and the writes
# of these routines; a new stop changes one of the three numbers
row 1 "total: 0 converted, 12 left for a decision, 0 other stops" python3 "$CES" --check --abort "$UTL"/shympi/*.f90
# the files of src/shyfem done so far. Left there: two writes that hold the
# text (check_partition_quality, lgr_mpi_test_event and tvd_check_error,
# all exit 33) and
# four normal ends: three test routines that nothing calls (test_forcing,
# check_2id_elements, assert_values) and the end of the poisson case
mod=()
for f in amgx_c_wrapper_dummy \
        arrays baroclinic bcvel bnd_routines bnd_scalar bndo bndo_admin \
        boxes check closing concentration concentration_omp conz_admin \
        conz_common conz_util coo_matrix coo_util custom_admin \
        diffusion_admin discharge_flux elems_dealing explicit extra \
        floodfill flux flux_util flxm gotm_aux heat_admin heat_admin2 \
        heat_areg heat_coare heat_default heat_gill heat_gotm hydrodynamic \
        ice icemodel initialize intp_tst kepsilon lagrange_back \
        lagrange_connect lagrange_cont lagrange_data lagrange_decay \
        lagrange_dif lagrange_flux lagrange_init lagrange_inout \
        lagrange_larve lagrange_main lagrange_mpi lagrange_random \
        lagrange_sedim lagrange_stk lagrange_track lagrange_util \
        lagrange_util_tr lagrange_utils lagrange_vertical line_admin \
        lnkmpi meteo_forcing mkdistance mod_petsc_global mod_petsc_system \
        mpi_assert nohydro nudge \
        offline_data ous_admin poisson rd_ts residual sedim_admin \
        sedim_util shyfem_subs sigma_admin simple_sedi simsys_petsc \
        simsys_spkaux \
        stability suboi subset substress test_zeta tide_utils tidef \
        topological_admin toxical trace transforms tsfile_admin turbine \
        turbulence_util tvd_admin water_ren_time waves_admin wetdry; do
  mod+=("$UTL/../shyfem/$f.f90")
done
row 1 "total: 0 converted, 3 left for a decision, 3 other stops" python3 "$CES" --check --abort "${mod[@]}"

echo "$n rows, $nfail failed"
verdict $rc
exit $rc

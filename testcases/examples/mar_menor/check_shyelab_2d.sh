#!/bin/bash
#------------------------------------------------------------------------
# shyelab -2d: every output format writes the vertical average (#445).
#
# shyelab -2d averages each record of a file of more than one layer to
# one value per node and passes it on as a record of one layer.  The
# writers of the fem, gis and nc formats took it for a record of all the
# layers of the basin:
#   - fem and gis read it as an array of nlv layers: only node 1 was
#     right, the others had values of other nodes (exit 0);
#   - -reg interpolated it as nlv layers and wrote its fill past its end
#     (heap corruption, wrong values, exit 0);
#   - nc packed nlv layers into a buffer of one: Start+count exceeds
#     dimension bound, or a segmentation fault (exit 139); its level
#     coordinate said the depth of layer 1, not the whole column.
# A hydro file of more than one layer is averaged only into a shy file:
# the fem, gis and nc writers of a hydro record write its 3D values.
#
# It runs mm_hyd_41.str (19 layers) for 2 hours, output every 1800 s, the
# tilt lines out, and asserts:
#   1. the T/S file: shyelab -2d -outformat F [-reg 1000] writes the same
#      files, byte for byte, as shyelab -outformat F [-reg 1000] on the
#      one-layer file that shyelab -2d -out writes (the reference), for F
#      fem and gis; exit 0 for both
#   2. the same for F nc: the whole file as ncdump prints it, header
#      (but the time in the global attribute history), coordinates
#      (level 10000, the whole column) and values (a build
#      without NetCDF, NETCDF=false the default of Rules.make and of CI,
#      cannot write nc: these rows print SKIP)
#   3. the hydro file: shyelab -2d -outformat F, F fem, gis and nc
#      (nc only with NetCDF), ends with exit 7, the message "error stop
#      shyelab1: 2d hydro output format" and no output file; shyelab -2d
#      -out of it exits 0 (the route the message names)
#   4. lgrelab, which writes nc through the same routine: -lgdens -lg2d
#      -outformat nc of a 6 hour run of mm_lgr_c.str (19 layers) has the
#      particle density, the age and the level of lgrelab -lgdens -lg2d
#      (shy) converted by shyelab -outformat nc (before, it ended with a
#      segmentation fault; nc only, SKIP without NetCDF); with -silent
#      the whole file is the same (#562: before, its header said 0
#      records); and without -lgdens, which opens no output file,
#      -outformat nc exits 0, writes no out.nc and lists none, with and
#      without -silent (#562: before, exit 1 without -silent, "Not a
#      valid ID")
#   5. sigma layers: the run of row 1 with 10 sigma layers, on the basin
#      with one depth per node (shybas -unique); -2d -outformat nc of its
#      T/S file is the same as -2d -out converted to nc, the level a
#      depth (10000), not a sigma coordinate (nc only, SKIP without
#      NetCDF)
#
# Requires the mar_menor basin (make init).
# Usage:  ./check_shyelab_2d.sh      (SHYFEM_BIN=<bin dir> for another build)
# Exit code 0 (SHYELAB 2D CHECK: PASS) or 1 (SHYELAB 2D CHECK: FAIL).
#------------------------------------------------------------------------
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"
BIN="${SHYFEM_BIN:-$HERE/../../../bin}"
export PATH="$BIN:/usr/bin:$PATH"
TMP="$(mktemp -d "${TMPDIR:-/tmp}/check_shyelab_2d.XXXXXX")" || exit 1
trap 'rm -rf "$TMP"' EXIT
rc=0
fail() { echo "FAIL $*"; rc=1; }
verdict() {
  echo "=================================================================="
  if [ "$rc" -eq 0 ]; then echo "SHYELAB 2D CHECK: PASS"; else echo "SHYELAB 2D CHECK: FAIL"; fi
  exit "$rc"
}

[ -f "$HERE/GRID/MM_coarse_smooth.bas" ] || { echo "FAIL: GRID/MM_coarse_smooth.bas missing (make init)"; rc=1; verdict; }
mkdir "$TMP/run" && cd "$TMP/run" || exit 1
cp -r "$HERE/GRID" "$HERE/INPUT" . || exit 1
sed -e '/^[[:space:]]*ztilt[[:space:]]*=/d' -e '/^[[:space:]]*ktilt[[:space:]]*=/d' \
    -e "s/itend = '[^']*'/itend = '2009-01-01::02:00:00'/" \
    -e "s/idtout = '[^']*'/idtout = '1800s'/" \
    -e "s/idtcon = '[^']*'/idtcon = '1800s'/" "$HERE/mm_hyd_41.str" > mm_hyd_41.str
[ "$(grep -c "idtout = '1800s'" mm_hyd_41.str)" = 1 ] && [ "$(grep -c "idtcon = '1800s'" mm_hyd_41.str)" = 1 ] \
  || { fail "a sed expression did not apply to mm_hyd_41.str"; verdict; }
timeout 600 shyfem mm_hyd_41.str > run.log 2>&1 < /dev/null; r=$?
if [ "$r" != 0 ] || ! grep -q "simulation end" run.log || grep -q "STOP" run.log; then
  fail "shyfem did not complete (exit $r)"; tail -3 run.log; verdict
fi
TS="$TMP/run/mm_hyd_41.ts.shy"
HY="$TMP/run/mm_hyd_41.hydro.shy"

# elab DIR FILE OPTION...: shyelab OPTION... FILE in the new folder DIR,
# stdout and stderr to DIR/log; returns shyelab's exit status. No core
# dump, and no output file over 200 MB (a broken nc writer can write
# without bound)
NOLIMIT=""
command -v prlimit > /dev/null && NOLIMIT="prlimit --core=1:1 --fsize=200000000"
elab() {
  local d="$1" f="$2"; shift 2
  mkdir "$TMP/$d" || return 99
  ( cd "$TMP/$d" && timeout 300 $NOLIMIT shyelab "$@" "$f" > log 2>&1 < /dev/null )
}
# outputs DIR: the files shyelab wrote in DIR (all but log)
outputs() { ( cd "$TMP/$1" && ls | grep -v '^log$' ); }

elab ref "$TS" -2d -out || { fail "shyelab -2d -out on the T/S file"; tail -3 "$TMP/ref/log"; verdict; }
[ -s "$TMP/ref/out.shy" ] || { fail "shyelab -2d -out wrote no out.shy"; verdict; }

# same_files LABEL REFDIR GOTDIR: every file of REFDIR is in GOTDIR, not
# empty and byte for byte the same, and GOTDIR has no other
same_files() {
  local label="$1" a="$2" b="$3" n=0 m=0 x
  for x in $(outputs "$a"); do
    n=$((n + 1))
    [ -s "$TMP/$a/$x" ] && [ -s "$TMP/$b/$x" ] && cmp -s "$TMP/$a/$x" "$TMP/$b/$x" || m=$((m + 1))
  done
  if [ "$n" -gt 0 ] && [ "$m" = 0 ] && [ "$(outputs "$a")" = "$(outputs "$b")" ]; then
    echo "ok   $label: $n files, the same"
  else
    fail "$label: $m of $n files differ from the reference (files: $(outputs "$b" | wc -l))"
  fi
}

echo "=== 1. the T/S file (19 layers): fem and gis as the reference"
for reg in "" "-reg 1000"; do
  for fmt in fem gis; do
    tag="$fmt${reg:+-reg}"
    elab "ref-$tag" "$TMP/ref/out.shy" $reg -outformat "$fmt"; ra=$?
    elab "got-$tag" "$TS" -2d${reg:+ $reg} -outformat "$fmt"; rb=$?
    if [ "$ra" != 0 ] || [ "$rb" != 0 ]; then
      fail "-2d${reg:+ $reg} -outformat $fmt: exit $rb, reference exit $ra"; continue
    fi
    same_files "-2d${reg:+ $reg} -outformat $fmt" "ref-$tag" "got-$tag"
  done
done

echo "=== 2. the T/S file: nc as the reference (SKIP without NetCDF)"
elab ref-nc "$TMP/ref/out.shy" -outformat nc; ra=$?
if grep -q "no netcdf support" "$TMP/ref-nc/log"; then
  echo "SKIP rows 2 and the nc row of 3: this shyelab has no NetCDF (a NETCDF=false build)"
  NC=""
else
  NC=nc
  command -v ncdump > /dev/null || { fail "ncdump not found"; verdict; }
  for reg in "" "-reg 1000"; do
    tag="nc${reg:+-reg}"
    [ -n "$reg" ] && { elab "ref-$tag" "$TMP/ref/out.shy" $reg -outformat nc; ra=$?; }
    elab "got-$tag" "$TS" -2d${reg:+ $reg} -outformat nc; rb=$?
    if [ "$ra" != 0 ] || [ "$rb" != 0 ]; then
      fail "-2d${reg:+ $reg} -outformat nc: exit $rb, reference exit $ra"
      grep -h -m1 -E "NetCDF|error stop" "$TMP/got-$tag/log"; continue
    fi
    # the whole file as ncdump prints it: header, coordinates, values;
    # not the global attribute history (the time the file was made)
    ncdump "$TMP/ref-$tag/out.nc" 2>&1 | grep -v '^[[:space:]]*:history = ' > "$TMP/ref-$tag/dump"
    ncdump "$TMP/got-$tag/out.nc" 2>&1 | grep -v '^[[:space:]]*:history = ' > "$TMP/got-$tag/dump"
    nd=$(diff "$TMP/ref-$tag/dump" "$TMP/got-$tag/dump" | grep -c '^[<>]')
    if [ "$nd" = 0 ] && [ "$(wc -l < "$TMP/ref-$tag/dump")" -gt 100 ]; then
      echo "ok   -2d${reg:+ $reg} -outformat nc: the same as the reference ($(wc -l < "$TMP/ref-$tag/dump") lines of ncdump)"
    else
      fail "-2d${reg:+ $reg} -outformat nc: $nd lines of ncdump differ from the reference"
      diff "$TMP/ref-$tag/dump" "$TMP/got-$tag/dump" | grep '^[<>]' | head -2 | cut -c1-100
    fi
  done
fi

echo "=== 3. the hydro file (19 layers): only shy output, exit 7 for the others"
for fmt in fem gis $NC; do
  elab "hy-$fmt" "$HY" -2d -outformat "$fmt"; r=$?
  out=$(outputs "hy-$fmt" | tr '\n' ' ')
  if [ "$r" = 7 ] && grep -qF "error stop shyelab1: 2d hydro output format" "$TMP/hy-$fmt/log" && [ -z "$out" ]; then
    echo "ok   hydro -2d -outformat $fmt: exit 7, no output file"
  else
    fail "hydro -2d -outformat $fmt: exit $r, want 7 with the message and no output (files: ${out:-none})"
  fi
done
elab hy-out "$HY" -2d -out; r=$?
if [ "$r" = 0 ] && [ -s "$TMP/hy-out/out.shy" ]; then
  echo "ok   hydro -2d -out: exit 0, out.shy written"
else
  fail "hydro -2d -out: exit $r"
fi

echo "=== 4. lgrelab -lgdens -lg2d -outformat nc of a 19-layer run: its shy output in nc (SKIP without NetCDF)"
if [ -z "$NC" ]; then
  echo "SKIP row 4: this build has no NetCDF"
else
  mkdir "$TMP/lgr" && cd "$TMP/lgr" || exit 1
  cp -r "$HERE/GRID" "$HERE/INPUT" "$HERE/release_areas.txt" . || exit 1
  sed -e "s/itend = '[^']*'/itend = '2009-01-01::06:00:00'/" "$HERE/mm_lgr_c.str" > mm_lgr_c.str
  grep -q "itend = '2009-01-01::06:00:00'" mm_lgr_c.str || { fail "cannot shorten mm_lgr_c.str"; verdict; }
  timeout 600 shyfem mm_lgr_c.str > run.log 2>&1 < /dev/null; r=$?
  if [ "$r" != 0 ] || ! grep -q "simulation end" run.log || [ ! -s mm_lgr_c.lgr.shy ]; then
    fail "shyfem mm_lgr_c.str did not complete (exit $r)"; tail -3 run.log; verdict
  fi
  # the density in shy (lgrelab writes one layer), then in nc by shyelab:
  # the reference; and lgrelab's own nc
  mkdir "$TMP/lg-shy" "$TMP/lg-nc" || exit 1
  ( cd "$TMP/lg-shy" && timeout 300 $NOLIMIT lgrelab -lgdens -lg2d "$TMP/lgr/mm_lgr_c.lgr.shy" > log 2>&1 < /dev/null ); ra=$?
  ( cd "$TMP/lg-nc" && timeout 300 $NOLIMIT lgrelab -lgdens -lg2d -outformat nc "$TMP/lgr/mm_lgr_c.lgr.shy" > log 2>&1 < /dev/null ); rb=$?
  elab lg-ref "$TMP/lg-shy/out.shy" -outformat nc; rr=$?
  if [ "$ra" != 0 ] || [ "$rb" != 0 ] || [ "$rr" != 0 ]; then
    fail "lgrelab -lgdens -lg2d -outformat nc: exit $rb (shy: $ra, its conversion: $rr)"
  else
    # the particle variables and the level (total_depth is taken from
    # different sources and is not compared)
    V=particle_density,particle_age,level
    ncdump -v "$V" "$TMP/lg-ref/out.nc" 2>&1 | grep -v '^[[:space:]]*:history = ' > "$TMP/lg-ref/dump"
    ncdump -v "$V" "$TMP/lg-nc/out.nc" 2>&1 | grep -v '^[[:space:]]*:history = ' > "$TMP/lg-nc/dump"
    nd=$(diff "$TMP/lg-ref/dump" "$TMP/lg-nc/dump" | grep -c '^[<>]')
    if [ "$nd" = 0 ] && [ "$(wc -l < "$TMP/lg-ref/dump")" -gt 1000 ]; then
      echo "ok   lgrelab -lgdens -lg2d -outformat nc: the same as its shy output in nc ($(wc -l < "$TMP/lg-ref/dump") lines of ncdump)"
    else
      fail "lgrelab -lgdens -lg2d -outformat nc: $nd lines of ncdump differ from its shy output in nc"
    fi
  fi
  mkdir "$TMP/lg-ncs" || exit 1
  ( cd "$TMP/lg-ncs" && timeout 300 $NOLIMIT lgrelab -silent -lgdens -lg2d -outformat nc "$TMP/lgr/mm_lgr_c.lgr.shy" > log 2>&1 < /dev/null ); r=$?
  for x in lg-nc lg-ncs; do
    ncdump "$TMP/$x/out.nc" 2>&1 | grep -v '^[[:space:]]*:history = ' > "$TMP/$x/all"
  done
  if [ "$r" = 0 ] && [ "$(wc -l < "$TMP/lg-nc/all")" -gt 1000 ] && cmp -s "$TMP/lg-nc/all" "$TMP/lg-ncs/all"; then
    echo "ok   lgrelab -silent -lgdens -lg2d -outformat nc: the same as without -silent"
  else
    fail "lgrelab -silent -lgdens -lg2d -outformat nc: exit $r, $(diff "$TMP/lg-nc/all" "$TMP/lg-ncs/all" | grep -c '^[<>]') lines of ncdump differ from the call without -silent"
  fi
  for o in "" -silent; do
    d="$TMP/lg-none$o"
    mkdir "$d" || exit 1
    ( cd "$d" && timeout 300 $NOLIMIT lgrelab $o -outformat nc "$TMP/lgr/mm_lgr_c.lgr.shy" > log 2>&1 < /dev/null ); r=$?
    if [ "$r" = 0 ] && [ ! -e "$d/out.nc" ] && ! grep -q "output written to following files" "$d/log"; then
      echo "ok   lgrelab $o -outformat nc without -lgdens: exit 0, no out.nc, none listed"
    else
      fail "lgrelab $o -outformat nc without -lgdens: exit $r (files: $(outputs "lg-none$o" | tr '\n' ' ')): $(grep -m1 -E 'NetCDF|output written' "$d/log")"
    fi
  done
fi

echo "=== 5. sigma layers: -2d -outformat nc of the T/S file of a 10 sigma layer run: its shy route in nc, level a depth (SKIP without NetCDF)"
if [ -z "$NC" ]; then
  echo "SKIP row 5: this build has no NetCDF"
else
  mkdir "$TMP/sig" && cd "$TMP/sig" || exit 1
  cp -r "$HERE/GRID" "$HERE/INPUT" . || exit 1
  # sigma layers need one depth per node: the basin with unique depths
  ( cd GRID && timeout 120 shybas -unique MM_coarse_smooth.bas > shybas.log 2>&1 < /dev/null \
      && mv basunique.grd MM_sig.grd && timeout 120 shypre MM_sig.grd > shypre.log 2>&1 < /dev/null )
  [ -s GRID/MM_sig.bas ] || { fail "cannot make the basin with depths on nodes (shybas -unique, shypre)"; verdict; }
  sed -e "s#GRID/MM_coarse_smooth#GRID/MM_sig#" -e "s/mm_hyd_41/mm_hyd_sig/" \
      -e "s/^\([[:space:]]*\)1 2 3 4 5 6 7 8 9 10 12 15 20 30 40 50 60 70 80[[:space:]]*$/\1-0.1 -0.2 -0.3 -0.4 -0.5 -0.6 -0.7 -0.8 -0.9 -1.0/" \
      "$TMP/run/mm_hyd_41.str" > mm_hyd_sig.str
  grep -q "GRID/MM_sig" mm_hyd_sig.str && grep -q -e "-0.1 -0.2 -0.3" mm_hyd_sig.str \
    || { fail "a sed expression did not apply to mm_hyd_sig.str"; verdict; }
  timeout 600 shyfem mm_hyd_sig.str > run.log 2>&1 < /dev/null; r=$?
  if [ "$r" != 0 ] || ! grep -q "simulation end" run.log || ! grep -q -E "nlv,nsigma,hsigma: +10 +10 " run.log \
     || [ ! -s mm_hyd_sig.ts.shy ]; then
    fail "shyfem mm_hyd_sig.str did not complete with 10 sigma layers (exit $r)"; tail -3 run.log; verdict
  fi
  elab sig-shy "$TMP/sig/mm_hyd_sig.ts.shy" -2d -out; ra=$?
  elab sig-ref "$TMP/sig-shy/out.shy" -outformat nc; rr=$?
  elab sig-nc "$TMP/sig/mm_hyd_sig.ts.shy" -2d -outformat nc; rb=$?
  if [ "$ra" != 0 ] || [ "$rr" != 0 ] || [ "$rb" != 0 ]; then
    fail "sigma -2d -outformat nc: exit $rb (-2d -out: $ra, its conversion: $rr)"
  else
    ncdump "$TMP/sig-ref/out.nc" 2>&1 | grep -v '^[[:space:]]*:history = ' > "$TMP/sig-ref/dump"
    ncdump "$TMP/sig-nc/out.nc" 2>&1 | grep -v '^[[:space:]]*:history = ' > "$TMP/sig-nc/dump"
    nd=$(diff "$TMP/sig-ref/dump" "$TMP/sig-nc/dump" | grep -c '^[<>]')
    if [ "$nd" = 0 ] && [ "$(wc -l < "$TMP/sig-ref/dump")" -gt 1000 ] \
       && grep -q 'level:standard_name = "depth"' "$TMP/sig-nc/dump"; then
      echo "ok   sigma -2d -outformat nc: the same as the shy route ($(wc -l < "$TMP/sig-ref/dump") lines of ncdump), level a depth"
    else
      fail "sigma -2d -outformat nc: $nd lines of ncdump differ from the shy route ($(grep 'level:standard_name' "$TMP/sig-nc/dump"))"
    fi
  fi
fi
verdict

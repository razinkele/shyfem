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

# same_files LABEL REFDIR GOTDIR: every file of REFDIR is in GOTDIR, byte
# for byte, and GOTDIR has no other
same_files() {
  local label="$1" a="$2" b="$3" n=0 m=0 x
  for x in $(outputs "$a"); do
    n=$((n + 1))
    cmp -s "$TMP/$a/$x" "$TMP/$b/$x" || m=$((m + 1))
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
verdict

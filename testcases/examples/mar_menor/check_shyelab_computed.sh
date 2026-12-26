#!/bin/bash
#------------------------------------------------------------------------
# shyelab -averdir, -sumvar and -influencemap: the map or the sum is
# written, or the run is refused with exit 7 (#449).
#
# Before:
#   - -averdir ended with a segmentation fault (exit 139) on every file
#     and in every format: the table it counts the records of each
#     direction class in (dir of module shyutil) was never allocated;
#     shyutil_init_dir, which allocates it, had no caller. A value that
#     is not a direction ended it with "STOP error stop: direction" and
#     exit 0.
#   - -sumvar wrote its sum only as shy: fem and gis called the writers
#     of a hydro record and ended with a floating point exception (exit
#     136) or, gis on some files, a Fortran runtime error (exit 2), nc
#     with "NetCDF: Index exceeds dimension bound" (exit 1).
#   - -sumvar and -influencemap of a hydro file wrote its hydro record
#     (fem and gis, exit 0), failed (nc, exit 1), wrote with -reg 1000 an
#     nc file that grew without bound, or wrote a shy file of one
#     variable that shyelab cannot read (-out, exit 0).
#
# It runs mm_hyd_41.str (19 layers) for 2 hours, output every 600 s (12
# records), the tilt lines out, splits its hydro file (dir.shy: the
# current direction in degrees, zeta.shy) and asserts:
#   1. -averdir of dir.shy with -out, -outformat gis, fem and nc (nc
#      only with NetCDF, NETCDF=false is the default of Rules.make and
#      of CI) exits 0 and writes its file; the gis result is, in every
#      layer of every node, the most frequent 22.5 degree class of the
#      12 records (the first of equal counts), as computed here from the
#      gis files of the records (cells with a record within 0.001 of a
#      class boundary are not compared: the printed value may round to
#      the other class); -averdir of zeta.shy (one layer) exits 0
#   2. -averdir -fact 10 of dir.shy (values up to 3600): exit 7, "error
#      stop shy_accum_dir: value is not a direction" (the output file is
#      open by then: it is not checked)
#   3. -sumvar of the T/S file: -out exits 0 and writes out.shy, which
#      -outformat fem converts (exit 0); -outformat fem, gis and nc end
#      with exit 7, "error stop shyelab1: sumvar output format", and
#      write no file
#   4. the hydro file: -sumvar -out and -sumvar -outformat nc end with
#      exit 7, "error stop shyelab1: sumvar of a hydro file";
#      -influencemap with -out, -outformat fem, gis, nc and -reg 1000
#      -outformat nc with exit 7, "error stop shyelab1: influencemap of
#      a hydro file"; -averdir with -outformat fem, gis, nc and -freq 1
#      -outformat fem with exit 7, "error stop shyelab1: averdir hydro
#      output format"; none writes a file; -averdir -out exits 0 and
#      writes out.shy
#   5. -influencemap -outformat fem of the T/S file (a file of
#      concentrations) exits 0 and writes out.fem
#   6. the other time averages of the hydro file: -aver, -sum, -min,
#      -max, -std, -rms and -threshold 0.01 with -outformat nc, -aver
#      with fem, gis and off, and -aver -freq 3 -outformat nc end with
#      exit 7, "error stop shyelab1: hydro average output format", and
#      write no file (#531: nc had only fill values, fem was empty, gis
#      had no record); with -reg 1000 the message says to give -reg to
#      the second step; -aver -out of it exits 0, and -outformat fem of
#      that out.shy too, also with -reg 1000 (the route the message
#      names); -aver -outformat fem of the T/S file exits 0 (a file of
#      concentrations)
# Every shyelab run has a limit of 50 MB per file and no core dump.
#
# Requires the mar_menor basin (make init) and python3.
# Usage:  ./check_shyelab_computed.sh   (SHYFEM_BIN=<bin dir> for another build)
# Exit code 0 (SHYELAB COMPUTED CHECK: PASS) or 1 (SHYELAB COMPUTED CHECK: FAIL).
#------------------------------------------------------------------------
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"
BIN="${SHYFEM_BIN:-$HERE/../../../bin}"
export PATH="$BIN:/usr/bin:$PATH"
TMP="$(mktemp -d "${TMPDIR:-/tmp}/check_shyelab_computed.XXXXXX")" || exit 1
trap 'rm -rf "$TMP"' EXIT
rc=0
fail() { echo "FAIL $*"; rc=1; }
verdict() {
  echo "=================================================================="
  if [ "$rc" -eq 0 ]; then echo "SHYELAB COMPUTED CHECK: PASS"; else echo "SHYELAB COMPUTED CHECK: FAIL"; fi
  exit "$rc"
}

command -v python3 > /dev/null || { fail "python3 not found"; verdict; }
[ -f "$HERE/GRID/MM_coarse_smooth.bas" ] || { fail "GRID/MM_coarse_smooth.bas missing (make init)"; verdict; }
mkdir "$TMP/run" && cd "$TMP/run" || exit 1
cp -r "$HERE/GRID" "$HERE/INPUT" . || exit 1
sed -e '/^[[:space:]]*ztilt[[:space:]]*=/d' -e '/^[[:space:]]*ktilt[[:space:]]*=/d' \
    -e "s/itend = '[^']*'/itend = '2009-01-01::02:00:00'/" \
    -e "s/idtout = '[^']*'/idtout = '600s'/" \
    -e "s/idtcon = '[^']*'/idtcon = '600s'/" "$HERE/mm_hyd_41.str" > mm_hyd_41.str
[ "$(grep -c "idtout = '600s'" mm_hyd_41.str)" = 1 ] && [ "$(grep -c "idtcon = '600s'" mm_hyd_41.str)" = 1 ] \
  || { fail "a sed expression did not apply to mm_hyd_41.str"; verdict; }
timeout 600 shyfem mm_hyd_41.str > run.log 2>&1 < /dev/null; r=$?
if [ "$r" != 0 ] || ! grep -q "simulation end" run.log || grep -q "STOP" run.log; then
  fail "shyfem did not complete (exit $r)"; tail -3 run.log; verdict
fi
TS="$TMP/run/mm_hyd_41.ts.shy"
HY="$TMP/run/mm_hyd_41.hydro.shy"
mkdir split && ( cd split && shyelab -split "$HY" > log 2>&1 < /dev/null ) \
  || { fail "shyelab -split of the hydro file"; tail -3 split/log; verdict; }
DIR="$TMP/run/split/dir.shy"
ZETA="$TMP/run/split/zeta.shy"
[ -s "$DIR" ] && [ -s "$ZETA" ] || { fail "shyelab -split wrote no dir.shy or zeta.shy"; verdict; }

# elab DIR FILE OPTION...: shyelab OPTION... FILE in the new folder DIR,
# stdout and stderr to DIR/log; returns shyelab's exit status
NOLIMIT=""
command -v prlimit > /dev/null && NOLIMIT="prlimit --core=1:1 --fsize=50000000"
elab() {
  local d="$1" f="$2"; shift 2
  mkdir "$TMP/$d" || return 99
  ( cd "$TMP/$d" && timeout 300 $NOLIMIT shyelab "$@" "$f" > log 2>&1 < /dev/null )
}
# outputs DIR: the files shyelab wrote in DIR (all but log)
outputs() { ( cd "$TMP/$1" && ls | grep -v '^log$' ); }
n=0
# runs WANT FILE OPTION...: shyelab exits 0 and writes WANT (a file name)
runs() {
  local want="$1" f="$2" r; shift 2
  n=$((n + 1))
  elab "r$n" "$f" "$@"; r=$?
  if [ "$r" = 0 ] && [ -s "$TMP/r$n/$want" ]; then
    echo "ok   shyelab $* ${f##*/}: exit 0, $want written"
  else
    fail "shyelab $* ${f##*/}: exit $r, want 0 and $want ($(grep -h -m1 -E 'error stop|NetCDF:|Program received' "$TMP/r$n/log" | sed 's/^ *//'))"
  fi
}
# refused MESSAGE FILE OPTION...: shyelab exits 7 with MESSAGE on stdout
# and writes no file
refused() {
  local msg="$1" f="$2" r out; shift 2
  n=$((n + 1))
  elab "r$n" "$f" "$@"; r=$?
  out=$(outputs "r$n" | tr '\n' ' ')
  if [ "$r" = 7 ] && grep -qF -- "$msg" "$TMP/r$n/log" && [ -z "$out" ]; then
    echo "ok   shyelab $* ${f##*/}: exit 7, refused, no file"
  else
    fail "shyelab $* ${f##*/}: exit $r, want 7, \"$msg\" and no file (files: ${out:-none})"
  fi
}

# NetCDF: a NETCDF=false build says so when asked for nc
NC=nc
elab ncprobe "$ZETA" -outformat nc
grep -q "no netcdf support" "$TMP/ncprobe/log" && NC=""

echo "=== 1. -averdir of the current direction (19 layers) and of a one-layer file"
runs out.shy "$DIR" -averdir -out
runs out.fem "$DIR" -averdir -outformat fem
[ -n "$NC" ] && runs out.nc "$DIR" -averdir -outformat nc
[ -z "$NC" ] && echo "SKIP -averdir -outformat nc: this shyelab has no NetCDF (a NETCDF=false build)"
runs out.shy "$ZETA" -averdir
# the gis result against the records
elab allgis "$DIR" -outformat gis || fail "shyelab -outformat gis of dir.shy"
elab adgis "$DIR" -averdir -outformat gis; r=$?
res=$(ls "$TMP/adgis" | grep '^extract_' | head -1)
if [ "$r" != 0 ] || [ -z "$res" ]; then
  fail "shyelab -averdir -outformat gis dir.shy: exit $r, gis file ${res:-missing}"
else
  # prints: records, cells compared, cells that differ, cells skipped,
  # and the nodes and layers missing or extra and the values not finite
  cmp=$(python3 -I - "$TMP/allgis" "$TMP/adgis/$res" <<'PY'
import math
import os
import sys

IDIR, ADIR = 16, 360.0 / 16


def read(path):
    out = {}
    with open(path) as f:
        for line in f:
            if line.startswith("#"):
                continue
            w = line.split()
            node, nl = int(w[0]), int(w[3])
            out[node] = [float(x) for x in w[4:4 + nl]]
    return out


folder, result = sys.argv[1], sys.argv[2]
names = sorted(n for n in os.listdir(folder) if n.startswith("extract_"))
records = [read(os.path.join(folder, n)) for n in names]
got = read(result)
ncell = ndiff = nskip = 0
# the map has the nodes and layers of the records, and only finite values
nbad = len(set(got) ^ set(records[0]))
nbad += sum(1 for node, vals in got.items()
            if node in records[0] and len(vals) != len(records[0][node]))
nbad += sum(1 for vals in got.values() for v in vals if not math.isfinite(v))
nbad += sum(1 for rec in records[1:] if set(rec) != set(records[0]))
for node, vals in got.items():
    if node not in records[0] or len(vals) != len(records[0][node]):
        continue
    for l, v in enumerate(vals):
        if not math.isfinite(v):
            continue
        counts = [0] * (IDIR + 1)
        near = False
        for rec in records:
            x = rec[node][l] / ADIR
            if abs(abs(x) - math.floor(abs(x)) - 0.5) < 0.001 / ADIR:
                near = True
            i = int(math.copysign(math.floor(abs(x) + 0.5), x))  # Fortran nint
            if i == 0:
                i = IDIR
            counts[i] += 1
        best, imax = 0, 0
        for i in range(1, IDIR + 1):  # the first class of the largest count
            if counts[i] > best:
                best, imax = counts[i], i
        if imax == IDIR:
            imax = 0
        if near:
            nskip += 1
            continue
        ncell += 1
        if abs(imax * ADIR - v) > 1e-3:
            ndiff += 1
print(len(records), ncell, ndiff, nskip, nbad)
PY
)
  set -- $cmp
  if [ "$#" = 5 ] && [ "$1" = 12 ] && [ "$2" -gt 10000 ] && [ "$3" = 0 ] && [ "$5" = 0 ]; then
    echo "ok   -averdir: $2 cells of the 12 records recomputed, none differs ($4 near a class boundary, not compared)"
  else
    fail "-averdir against the records (records, cells, differ, skipped, nodes or layers missing or extra and values not finite): ${cmp:-no result}"
  fi
fi

echo "=== 2. -averdir of values that are not directions"
# found while reading the records: the output file is open by then
n=$((n + 1))
elab "r$n" "$DIR" -averdir -fact 10 -out; r=$?
if [ "$r" = 7 ] && grep -qF "error stop shy_accum_dir: value is not a direction" "$TMP/r$n/log"; then
  echo "ok   shyelab -averdir -fact 10 -out dir.shy: exit 7, value is not a direction"
else
  fail "shyelab -averdir -fact 10 -out dir.shy: exit $r, want 7 and \"value is not a direction\""
fi

echo "=== 3. -sumvar of the T/S file: only shy"
runs out.shy "$TS" -sumvar -out
sumshy="$TMP/r$n/out.shy"
runs out.fem "$sumshy" -outformat fem
for fmt in fem gis nc; do
  refused "error stop shyelab1: sumvar output format" "$TS" -sumvar -outformat "$fmt"
done

echo "=== 4. the hydro file: -sumvar and -influencemap refused, -averdir only as shy"
refused "error stop shyelab1: sumvar of a hydro file" "$HY" -sumvar -out
refused "error stop shyelab1: sumvar of a hydro file" "$HY" -sumvar -outformat nc
refused "error stop shyelab1: influencemap of a hydro file" "$HY" -influencemap -out
for fmt in fem gis nc; do
  refused "error stop shyelab1: influencemap of a hydro file" "$HY" -influencemap -outformat "$fmt"
done
refused "error stop shyelab1: influencemap of a hydro file" "$HY" -influencemap -reg 1000 -outformat nc
for fmt in fem gis nc; do
  refused "error stop shyelab1: averdir hydro output format" "$HY" -averdir -outformat "$fmt"
done
refused "error stop shyelab1: averdir hydro output format" "$HY" -averdir -freq 1 -outformat fem
runs out.shy "$HY" -averdir -out

echo "=== 5. -influencemap of a file of concentrations"
runs out.fem "$TS" -influencemap -outformat fem

echo "=== 6. the other time averages of the hydro file: only shy (#531)"
for mode in -aver -sum -min -max -std -rms "-threshold 0.01"; do
  refused "error stop shyelab1: hydro average output format" "$HY" $mode -outformat nc
done
for fmt in fem gis off; do
  refused "error stop shyelab1: hydro average output format" "$HY" -aver -outformat "$fmt"
done
refused "error stop shyelab1: hydro average output format" "$HY" -aver -freq 3 -outformat nc
refused "with -reg: give -reg to the second step" "$HY" -aver -reg 1000 -outformat nc
runs out.shy "$HY" -aver -out
avershy="$TMP/r$n/out.shy"
runs out.fem "$avershy" -outformat fem
runs out.fem "$avershy" -reg 1000 -outformat fem
runs out.fem "$TS" -aver -outformat fem
verdict

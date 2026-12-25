#!/bin/bash
#------------------------------------------------------------------------
# Lagrangian connectivity (icnn > 0) runs on one process, on a cartesian
# and on a geographic basin.
#
# Connectivity releases particles at stations and counts which station
# they reach; each station receives in the elements whose centre is within
# radcnn of it (or, when no centre is, in the element that holds it).
# Before this check:
#   - every connectivity run that was tried stopped at its first step with
#     "error stop lagr_connect_count: no source" (exit 33): the element of
#     origin of a particle is stored negative until its release record is
#     written, and it was used as an index unchanged;
#   - the receiving circle always used the great-circle distance, so on a
#     cartesian basin the metre coordinates were taken for degrees: in the
#     case tried each station received in one element instead of 38 and
#     41;
#   - when no centre was in the circle, the element was read at index
#     nel+1 (the loop variable after the loop), one past the array;
#   - idtcnn = 0, the default, divides by zero at the first step.
#
# Usage:  ./check_lgr_connect.sh
#
# It works in a mktemp -d folder with the shyfem and shypre found on PATH
# (one process, no mpirun), with copies of GRID/MM_coarse.grd and .bas
# (UTM, metres), GRID/MM_geo.grd (the same grid in degrees; its .bas is
# made there with shypre -noopti) and INPUT/wind_scir.txt.  Each row is a
# one-day run in a folder of its own with two stations, at the centres of
# elements 821 and 524 (computed from the grid):
#   1. cart: MM_coarse, radcnn = 1300 m: exit 0, "simulation end", and the
#      elements each station receives in are those whose centre is within
#      1300 m (plane distance, computed here from the grid).
#   2. geo: MM_geo, radcnn = 1300 m: the same, with the great-circle
#      distance (radius 6372.8 km, as the model); these are the same
#      elements as in row 1.
#   3. fallback: MM_coarse, radcnn = 1 m, the stations 5 m east and 5 m
#      north of those centres (no centre within 1 m): exit 0, "simulation
#      end", each station receives in exactly the element that holds it.
#   4. idtcnn0: as row 1 with idtcnn = 0: the run is refused at start
#      ("error stop lagr_connect_read_params: idtcnn", exit not 0, no
#      "simulation end").
# A row whose expected elements lie within 2 m of the circle (the model
# works in single precision) fails as "margin": move the radius.
# The units of idtcnn (read as days) and ppscnn (read as seconds per
# particle) are not checked here.
#
# Needs shyfem, shypre, python3 and (for no core dumps) prlimit.
# Exit code 0 (LGR CONNECT CHECK: PASS) or 1 (LGR CONNECT CHECK: FAIL).
#------------------------------------------------------------------------
set -u
rc=0
fail() { echo "LGR CONNECT CHECK FAIL: $*"; rc=1; }

HERE="$(cd "$(dirname "$0")" && pwd)" || exit 1
for t in shyfem shypre python3; do
  command -v "$t" > /dev/null 2>&1 || { echo "LGR CONNECT CHECK FAIL: $t is not on PATH"; exit 1; }
done
NOCORE=""
command -v prlimit > /dev/null && NOCORE="prlimit --core=1:1"

SCR="$(mktemp -d "${TMPDIR:-/tmp}/lgrconnect.XXXXXX")" || exit 1
mkdir -p "$SCR/GRID" "$SCR/INPUT" || exit 1
cp "$HERE/GRID/MM_coarse.grd" "$HERE/GRID/MM_coarse.bas" "$HERE/GRID/MM_geo.grd" "$SCR/GRID/" \
  && cp "$HERE/INPUT/wind_scir.txt" "$SCR/INPUT/" \
  || { echo "LGR CONNECT CHECK FAIL: cannot copy the inputs"; exit 1; }
( cd "$SCR/GRID" && shypre -noopti MM_geo.grd > shypre_geo.log 2>&1 < /dev/null ) \
  && [ -s "$SCR/GRID/MM_geo.bas" ] \
  || { echo "LGR CONNECT CHECK FAIL: shypre -noopti MM_geo.grd (log $SCR/GRID/shypre_geo.log)"; exit 1; }

# the expected elements: expected_elems GRID MODE R DX DY E1 E2 writes the
# stations (centres of E1 E2, moved by DX DY) to stations.txt and prints
# one line per station: the external elements it must receive in, sorted
# (MODE cart: centre within R, plane distance; sph: great-circle distance;
# hold: the element holding the station)
expected_elems() {
  python3 - "$@" << 'PY'
import math, sys
grd, mode, r, dx, dy = sys.argv[1], sys.argv[2], float(sys.argv[3]), float(sys.argv[4]), float(sys.argv[5])
ids = [int(v) for v in sys.argv[6:]]
nodes, elems = {}, {}
for line in open(grd):
    f = line.split()
    if not f:
        continue
    if f[0] == "1":
        nodes[int(f[1])] = (float(f[3]), float(f[4]))
    elif f[0] == "2":
        elems[int(f[1])] = [int(v) for v in f[4:7]]
cen = {e: (sum(nodes[n][0] for n in ns) / 3, sum(nodes[n][1] for n in ns) / 3) for e, ns in elems.items()}
def hav(lat1, lon1, lat2, lon2):
    d = math.pi / 180
    a = math.sin((lat2 - lat1) * d / 2) ** 2 + math.cos(lat1 * d) * math.cos(lat2 * d) * math.sin((lon2 - lon1) * d / 2) ** 2
    return 6372.8 * 2 * math.asin(math.sqrt(a)) * 1000
def inside(e, x, y):
    (x1, y1), (x2, y2), (x3, y3) = (nodes[n] for n in elems[e])
    d = (y2 - y3) * (x1 - x3) + (x3 - x2) * (y1 - y3)
    a = ((y2 - y3) * (x - x3) + (x3 - x2) * (y - y3)) / d
    b = ((y3 - y1) * (x - x3) + (x1 - x3) * (y - y3)) / d
    return min(a, b, 1 - a - b)
with open("stations.txt", "w") as st:
    for e in ids:
        x, y = cen[e][0] + dx, cen[e][1] + dy
        st.write("%.6f %.6f\n" % (x, y))
        if mode == "hold":
            hold = [f for f in elems if inside(f, x, y) > 0.01]
            near = min(math.hypot(cx - x, cy - y) for cx, cy in cen.values())
            if len(hold) != 1 or near <= r + 2:
                print("margin")
            print(" ".join(map(str, hold)))
            continue
        got, margin = [], float("inf")
        for f, (cx, cy) in cen.items():
            d = hav(y, x, cy, cx) if mode == "sph" else math.hypot(cx - x, cy - y)
            margin = min(margin, abs(d - r))
            if d <= r:
                got.append(f)
        if margin < 2:
            print("margin")
        print(" ".join(map(str, sorted(got))))
PY
}

# the elements each station receives in, from the run's log
# ("mark_elem: IP IE IEEXT N" and "mark_elem staz only 1 elem IP IE IEEXT N")
marked() {
  python3 - "$1" << 'PY'
import collections, sys
m = collections.defaultdict(set)
for line in open(sys.argv[1], errors="replace"):
    f = line.split()
    if line.lstrip().startswith("mark_elem:"):
        m[int(f[1])].add(int(f[3]))
    elif "staz only 1 elem" in line:
        m[int(f[5])].add(int(f[7]))
for ip in (1, 2):
    print(" ".join(map(str, sorted(m[ip]))))
PY
}

# mkstr NAME GRID RADIUS IDTCNN
mkstr() {
  cat << STR
\$title
        connectivity check $1
        cnn
        GRID/$2
\$end

\$para
        itanf = '2009-01-01'    itend = '2009-01-02'
        idt = '300s'
        idtout = '3h'

        date = 20090101

        ilin = 1
        iwtype = 3     dragco = 2.5e-3
        ireib = 5      czdef = 2.5e-3
\$end

\$lagrg
        ilagr = 1
        nbdymax = 5000
        nbdy = 0
        idtl = 0
        idtlgr = '1h'
        rwhpar = 0.
\$end

\$connec
        icnn = 2
        radcnn = $3
        ppscnn = 600.
        pldcnn = 1.
        idtcnn = $4
        statcnn = 'stations.txt'
\$end

\$name
        wind = 'INPUT/wind_scir.txt'
\$end
STR
}

# row NAME GRID MODE RADIUS DXY IDTCNN: write the stations and the STR in
# folder NAME, run shyfem there; sets $ex and $dir
row() {
  local name="$1" grid="$2" mode="$3" r="$4" dxy="$5" idt="$6"
  dir="$SCR/$name"
  mkdir "$dir" && ln -s ../GRID "$dir/GRID" && ln -s ../INPUT "$dir/INPUT" \
    || { fail "$name: cannot make $dir"; ex=-1; return; }
  ( cd "$dir" && expected_elems "GRID/$grid.grd" "$mode" "$r" "$dxy" "$dxy" 821 524 > expected.txt ) \
    || { fail "$name: the expected elements were not computed"; ex=-1; return; }
  mkstr "$name" "$grid" "$r" "$idt" > "$dir/cnn.str"
  ( cd "$dir" && timeout 600 $NOCORE shyfem cnn.str > run.log 2>&1 < /dev/null )
  ex=$?
  echo "row $name: shyfem exit $ex"
}

# check_marked NAME: the run ended and each station received in the
# expected elements
check_marked() {
  local name="$1"
  [ "$ex" = 0 ] || fail "$name: shyfem exit $ex, expected 0 (log $dir/run.log)"
  grep -a -q 'simulation end' "$dir/run.log" || fail "$name: no 'simulation end' (log $dir/run.log)"
  if grep -a -q '^margin$' "$dir/expected.txt"; then
    fail "$name: an element centre lies within 2 m of the circle; move the radius"
    return
  fi
  marked "$dir/run.log" > "$dir/marked.txt"
  if cmp -s "$dir/expected.txt" "$dir/marked.txt"; then
    echo "row $name: stations receive in $(awk '{print NF}' "$dir/marked.txt" | paste -sd+) elements, as expected"
  else
    fail "$name: received elements differ from the expected ones (expected.txt, marked.txt in $dir)"
  fi
}

row cart MM_coarse cart 1300. 0 1.
check_marked cart

row geo MM_geo sph 1300. 0 1.
check_marked geo
cmp -s "$SCR/cart/expected.txt" "$SCR/geo/expected.txt" \
  || fail "geo: the expected elements differ from row cart's"

row fallback MM_coarse hold 1. 5 1.
check_marked fallback
n=$(grep -a -c 'staz only 1 elem' "$dir/run.log")
[ "$n" = 2 ] || fail "fallback: $n stations received in the element that holds them, expected 2"

row idtcnn0 MM_coarse cart 1300. 0 0.
[ "$ex" != 0 ] || fail "idtcnn0: shyfem exit 0, expected a refusal"
grep -a -q 'error stop lagr_connect_read_params: idtcnn' "$dir/run.log" \
  || fail "idtcnn0: no 'error stop lagr_connect_read_params: idtcnn' (log $dir/run.log)"
if grep -a -q 'simulation end' "$dir/run.log"; then
  fail "idtcnn0: the run ended"
fi

if [ "$rc" = 0 ]; then
  rm -rf "$SCR"
  echo "LGR CONNECT CHECK: PASS"
else
  echo "LGR CONNECT CHECK: FAIL (logs in $SCR)"
fi
exit "$rc"

#!/bin/bash
#------------------------------------------------------------------------
# shybas -part checks the connections of every domain it makes.
#
# shybas -part LINES GRID colours the nodes of GRID by the closed lines of
# LINES, writes bas_partition.grd, and then checks the connections of the
# basin and of each domain (the elements with at least one node of the
# domain): a node whose elements do not form one fan is an error.  That
# check called make_links, an empty stub, after set_geom, which built the
# connections of the whole basin from arrays that held the domain in
# their first elements: every partition of two domains or more that was
# tried stopped with "STOP error stop insert_item_in_list: n>ngr" (or
# "sort_ne_lists: inconsistency") and exit status 0, after
# bas_partition.grd was written.
#
# Usage:  ./check_shybas_part.sh
#
# It works in a mktemp -d folder with the shybas found on PATH, on a
# regular grid of 9 x 9 nodes 100 m apart that it writes there (node
# k = 9*j + i + 1 at x = 100*i, y = 100*j; each square split by the
# diagonal from its lower left to its upper right corner), each row in a
# folder of its own, and asserts for each row that shybas prints no
# "STOP" and writes bas_partition.grd:
#   1. two domains (x < 350 m and the rest): exit 0, "no problems found
#      in domains".
#   2. one domain (the whole grid): exit 0, "no problems found in
#      domains" (this row passed before too).
#   3. a C-shaped domain whose tips are on both sides of node 42
#      (x = 500, y = 400): node 42 is the only connection error, printed
#      with its coordinates, and shybas ends with exit 7 and "partition
#      has connection errors".
#
# Exit code 0 (SHYBAS PART CHECK: PASS) or 1 (SHYBAS PART CHECK: FAIL).
#------------------------------------------------------------------------
set -u
rc=0
fail() { echo "SHYBAS PART CHECK FAIL: $*"; rc=1; }

command -v shybas > /dev/null 2>&1 || { echo "SHYBAS PART CHECK FAIL: shybas is not on PATH"; exit 1; }

SCR="$(mktemp -d "${TMPDIR:-/tmp}/shybaspart.XXXXXX")" || exit 1

# the grid: 81 nodes, 128 elements, depth 5 m
mkgrid() {
  awk 'BEGIN {
    nx = 9; ny = 9; d = 100
    for (j = 0; j < ny; j++) for (i = 0; i < nx; i++)
      printf "1 %d 0 %.1f %.1f 5.0\n", j*nx + i + 1, i*d, j*d
    ie = 0
    for (j = 0; j < ny-1; j++) for (i = 0; i < nx-1; i++) {
      a = j*nx + i + 1; b = a + 1; c = a + nx + 1; e = a + nx
      printf "2 %d 0 3 %d %d %d\n", ++ie, a, b, c
      printf "2 %d 0 3 %d %d %d\n", ++ie, a, c, e
    }
  }'
}

# mklines X1 Y1 X2 Y2 ... : one closed line through these points
mklines() {
  local n=0
  while [ $# -ge 2 ]; do
    n=$((n + 1))
    printf '1 %d 0 %s %s\n' "$n" "$1" "$2"
    shift 2
  done
  printf '3 1 0 %d' $((n + 1))
  seq 1 "$n" | tr '\n' ' ' | sed 's/^/ /; s/ $//'
  printf ' 1\n'
}

# row NAME EXIT : run shybas -part in folder NAME (lines.grd already
# there) and check the exit status and the common assertions
row() {
  local name="$1" want="$2"
  local dir="$SCR/$name"
  ( cd "$dir" && mkgrid > grid.grd && shybas -part lines.grd grid.grd > part.log 2>&1 < /dev/null )
  local ex=$?
  [ "$ex" -eq "$want" ] || fail "$name: shybas -part exit $ex, expected $want (log $dir/part.log)"
  if grep -a -q 'STOP' "$dir/part.log"; then
    fail "$name: $(grep -a -m1 'STOP' "$dir/part.log")"
  fi
  [ -s "$dir/bas_partition.grd" ] || fail "$name: no bas_partition.grd"
  echo "row $name: shybas -part exit $ex"
}

for name in split one cshape; do
  mkdir "$SCR/$name" || { echo "SHYBAS PART CHECK FAIL: cannot make $SCR/$name"; exit 1; }
done
mklines -50 -50 350 -50 350 850 -50 850 > "$SCR/split/lines.grd"
mklines -50 -50 850 -50 850 850 -50 850 > "$SCR/one/lines.grd"
mklines 50 50 550 50 550 350 450 350 450 250 250 250 250 550 \
        450 550 450 450 550 450 550 650 50 650 > "$SCR/cshape/lines.grd"

row split 0
grep -a -q 'no problems found in domains' "$SCR/split/part.log" \
  || fail "split: no 'no problems found in domains'"

row one 0
grep -a -q 'no problems found in domains' "$SCR/one/part.log" \
  || fail "one: no 'no problems found in domains'"

row cshape 7
L="$SCR/cshape/part.log"
n=$(awk '/node \(ext\)/ {t=1; next} t && NF == 3 && $1 ~ /^[0-9]+$/ {n++} t && NF != 3 {t=0} END {print n+0}' "$L")
[ "$n" = 1 ] || fail "cshape: $n error nodes listed, expected 1"
grep -a -q -E '^ +42 +500\.000 +400\.000$' "$L" \
  || fail "cshape: node 42 (500, 400) is not listed as a connection error"
grep -a -q 'partition has connection errors' "$L" \
  || fail "cshape: no 'partition has connection errors'"

if [ "$rc" = 0 ]; then
  rm -rf "$SCR"
  echo "SHYBAS PART CHECK: PASS"
else
  echo "SHYBAS PART CHECK: FAIL (logs in $SCR)"
fi
exit "$rc"

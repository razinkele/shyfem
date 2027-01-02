#!/bin/bash
#------------------------------------------------------------------------
# The built-in test of the matrix solvers (ipoiss = 1 to 6 in $para,
# src/shyfem/poisson.f90) solves the Poisson equation in 2D and in 3D,
# writes the solution and ends; no simulation is run.
#
# It never came to its end (#624): it flushed a unit that was not open,
# wrote 6 values with a format for 5, and had no memory for the 3D matrix.
#
# Usage:  ./check_poisson.sh [NP]     (processes of row 4, 4)
#
# The grid is a channel of 9 x 25 nodes, 800 m x 2400 m, with 5 layers,
# made in a folder from mktemp under ${TMPDIR:-/tmp}.
#
#   1. ipoiss = 2 (10 at one end, 20 at the other end): exit code 0, and
#      the values on the axis x = 0 are on the line from 10 to 20, to
#      0.001, in 2D and in 3D (25 nodes each).
#   2. ipoiss = 5 (10 in the first, 20 in the last layer): exit code 0,
#      and the 3D values of the layers are 10, 12.5, 15, 17.5, 20, to 0.001.
#   3. mpirun -np 1, ipoiss = 2: as row 1.
#   4. NP processes, ipoiss = 2: stops at start-up with exit code 33 and
#      "the poisson test (ipoiss > 0) is not supported with MPI".
#   5. a grid of 2 x 3 nodes, ipoiss = 3, no $levels: exit code 0, and the
#      values are 10, 15, 20, to 0.001, in 2D and in 3D.
#   6. the same grid, a normal run of 2 hours with a rising water level at
#      two nodes: exit code 0 and "simulation end".
#      In rows 5 and 6 the solver finds the exact solution in half a step;
#      it took that for an error and stopped with exit code 33 (#629).
#
# Needs shyfem, shypre and mpirun on PATH (an OpenMPI build with the
# standard solver: the PETSc one has no 3D solution).
# Exit code 0 (POISSON CHECK: PASS) or 1 (POISSON CHECK: FAIL).
#------------------------------------------------------------------------
set -u
NP="${1:-4}"
case "$NP" in ''|*[!0-9]*) echo "usage: $0 [NP]  (NP > 1)"; exit 2 ;; esac
[ "$NP" -gt 1 ] || { echo "usage: $0 [NP]  (NP > 1)"; exit 2; }
rc=0
fail() { echo "POISSON CHECK FAIL: $*"; rc=1; }
for t in shyfem shypre mpirun; do
  command -v "$t" > /dev/null 2>&1 || { echo "POISSON CHECK FAIL: $t is not on PATH"; exit 1; }
done
SCR="$(mktemp -d "${TMPDIR:-/tmp}/poisson.XXXXXX")" || exit 1
cd "$SCR" || exit 1

# grid NAME NX NY: a channel of NX x NY nodes, 100 m apart, 10 m deep
grid() {
awk -v nx="$2" -v ny="$3" 'BEGIN{
  for(j=0;j<ny;j++) for(i=0;i<nx;i++) print 1, j*nx+i+1, 0, (i-(nx-1)/2)*100, j*100
  for(j=0;j<ny-1;j++) for(i=0;i<nx-1;i++) {
    a=j*nx+i+1; b=a+1; d=a+nx; c=d+1
    if( (i+j)%2 ) { print 2, ++e, 0, 3, a, b, c, 10; print 2, ++e, 0, 3, a, c, d, 10 }
    else          { print 2, ++e, 0, 3, a, b, d, 10; print 2, ++e, 0, 3, b, c, d, 10 }
  } }' > "$1.grd"
shypre -noopti "$1.grd" > shypre.log 2>&1 < /dev/null \
  || { tail -3 shypre.log; echo "POISSON CHECK FAIL: shypre stops on the grid $1"; exit 1; }
}
grid chan 9 25
grid tiny 2 3

# run NAME IPOISS COMMAND...: a run in the folder NAME, log NAME/log
run() {
  local d="$1" ip="$2"; shift 2
  mkdir "$d" && cp chan.bas "$d" || return 99
  cat > "$d/p.str" << EOS
\$title
 poisson test
 p
 chan
\$end
\$para
 itanf = 0  itend = 600  idt = 300
 date = 20090101
 ipoiss = $ip
\$end
\$levels
 2 4 6 8 10
\$end
EOS
  ( cd "$d" && timeout 300 "$@" p.str > log 2>&1 < /dev/null )
}
# line ROW FOLDER EXIT: the values at x = 0 are on the line from 10 to 20
line() {
  local w
  [ "$3" = 0 ] || { tail -3 "$2/log"; fail "row $1: exit code $3 (expected 0)"; return; }
  for w in 2d 3d; do
    awk -v w="$w" '{ n++; e=$2-10-$1/240; if(e<0) e=-e; if(e>m) m=e }
      END{ printf "  %s: %d nodes, largest error %.1e\n", w, n, m; exit !(n==25 && m<0.001) }' \
      "$2/poisson_${w}_x0.txt" || fail "row $1: the $w solution is not the line from 10 to 20"
  done
}

echo "=== 1. serial, ipoiss = 2: the line from 10 to 20"
run r1 2 shyfem; line 1 r1 $?

echo "=== 2. serial, ipoiss = 5: the line over the layers"
run r2 5 shyfem; r=$?
if [ "$r" = 0 ]; then
  awk '{ n++; for(i=2;i<=NF;i++) { k++; e=$i-10-2.5*($1-1); if(e<0) e=-e; if(e>m) m=e } }
    END{ printf "  %d layers, %d values, largest error %.1e\n", n, k, m; exit !(n==5 && k==25 && m<0.001) }' \
    r2/poisson_3d_layers.txt || fail "row 2: the 3D solution is not the line from 10 to 20"
else tail -3 r2/log; fail "row 2: exit code $r (expected 0)"; fi

echo "=== 3. mpirun -np 1, ipoiss = 2: as row 1"
run r3 2 mpirun -np 1 shyfem; line 3 r3 $?

echo "=== 4. $NP processes, ipoiss = 2: stops at start-up"
run r4 2 mpirun --oversubscribe -np "$NP" shyfem; r=$?
n=$(grep -cF "the poisson test (ipoiss > 0) is not supported with MPI" r4/log)
if [ "$r" = 33 ] && [ "$n" = 1 ]; then echo "  stopped as expected: exit $r"
else tail -3 r4/log; fail "row 4: exit code $r (expected 33), message seen $n times (expected 1)"; fi

echo "=== 5. serial, 2 x 3 nodes, ipoiss = 3: solved in half a step"
mkdir r5 && cp tiny.bas r5
cat > r5/p.str << 'EOS'
$title
 poisson test
 p
 tiny
$end
$para
 itanf = 0  itend = 600  idt = 300
 date = 20090101
 ipoiss = 3
$end
EOS
( cd r5 && timeout 300 shyfem p.str > log 2>&1 < /dev/null ); r=$?
if [ "$r" = 0 ]; then
  for w in 2d 3d; do
    awk -v w="$w" '{ n++; for(i=2;i<=NF;i++) { k++; e=$i-5-5*(i-1); if(e<0) e=-e; if(e>m) m=e } }
      END{ printf "  %s: %d values, largest error %.1e\n", w, k, m; exit !(n==1 && k==3 && m<0.001) }' \
      "r5/poisson_${w}_layers.txt" || fail "row 5: the $w solution is not 10, 15, 20"
  done
else tail -3 r5/log; fail "row 5: exit code $r (expected 0)"; fi

echo "=== 6. serial, 2 x 3 nodes, a normal run with a water level: ends"
mkdir r6 && cp tiny.bas r6
awk 'BEGIN{ for(t=0;t<=7200;t+=600) print t, 0.1*t/3600 }' > r6/z.txt
cat > r6/p.str << 'EOS'
$title
 tiny grid
 p
 tiny
$end
$para
 itanf = 0  itend = 7200  idt = 300
 date = 20090101
$end
$bound1
 kbound = 1 2
 ibtyp = 1
 boundn = 'z.txt'
$end
EOS
( cd r6 && timeout 300 shyfem p.str > log 2>&1 < /dev/null ); r=$?
if [ "$r" = 0 ] && grep -q "simulation end" r6/log; then echo "  ended"
else grep "error" r6/log | head -3; fail "row 6: the run did not end (exit $r)"; fi

echo "=================================================================="
if [ "$rc" = 0 ]; then
  cd / && rm -rf "$SCR"
  echo "POISSON CHECK: PASS"
else
  echo "logs kept in $SCR"
  echo "POISSON CHECK: FAIL"
fi
exit "$rc"

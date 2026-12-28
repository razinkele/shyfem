#!/bin/bash
#------------------------------------------------------------------------
# weutro/EUTRO OpenMP thread-safety gate — Phase 2 H1 of
# docs/plans/2026-06-03-weutro-eco-fixes-plan.md
#
# The bio advection must give identical results regardless of thread count.
# Before H1 the per-variable loop was an OMP PARALLEL DO calling scal_adv,
# whose scal_adv->scal3sh->conz3d chain uses serial-only SAVE scratch — so a
# multi-thread run RACED and crashed (SIGSEGV). This gate runs eco_2d with 1
# and 4 threads and requires (a) both complete, (b) the runs used 1 and 4
# threads (the model's log line "for simulation used OMP threads"), and
# (c) bit-identical bio output: shyelab -diff of the two .eutro.shy files
# (every record, every variable) gives 99. The table of the layer-1
# means of the last record is printed for reading.
#
# Requires an ECOLOGICAL=EUTRO build + shyfem/shyelab on PATH.
#------------------------------------------------------------------------
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"; cd "$HERE"
BIN="${SHYFEM_BIN:-$HERE/../../../bin}"   # SHYFEM_BIN=<bin dir> to use another build
export PATH="$BIN:/usr/bin:$PATH"

# clean_case NAME...: delete every output of these cases before the run, so the
# gate cannot pass on a file an earlier run (another build) left behind. Inputs
# (STR, GRID/, INPUT/) are never touched. need FILE...: the run must have written them.
clean_case() { local n; for n in "$@"; do
  rm -f "$n".{eutro,hydro,fvl,lcz,merc}.shy "$n".{inf,run.log,rst,ext,flx}; done; }
need() { local f; for f in "$@"; do [ -s "$f" ] || {
  echo "FAIL: $f was not written by this run (no stale output is accepted; is the ecology module linked?)"; exit 1; }; done; }
rc=0

clean_case eco_2d eco_2d_mt
OMP_NUM_THREADS=1 timeout 300 shyfem eco_2d.str    > eco_2d.run.log    2>&1 || { echo "FAIL: 1-thread run crashed"; exit 1; }
OMP_NUM_THREADS=4 timeout 300 shyfem eco_2d_mt.str > eco_2d_mt.run.log 2>&1 || { echo "FAIL: 4-thread run crashed (race?)"; exit 1; }

need eco_2d.eutro.shy eco_2d_mt.eutro.shy

# a 4-thread case that runs on one thread compares nothing
threads(){ grep -m1 'for simulation used OMP threads' "$1" | awk '{print $NF}'; }
t1=$(threads eco_2d.run.log); t4=$(threads eco_2d_mt.run.log)
echo "OpenMP threads used: eco_2d ${t1:-?}, eco_2d_mt ${t4:-?}"
[ "$t1" = 1 ] || { echo "FAIL: eco_2d used ${t1:-an unknown number of} threads, not 1"; exit 1; }
[ "$t4" = 4 ] || { echo "FAIL: eco_2d_mt used ${t4:-an unknown number of} threads, not 4 (nomp = 4 in eco_2d_mt.str)"; exit 1; }

fr(){ shyelab -write "$1" 2>/dev/null | grep "l,ivar,min,aver,max" \
        | awk '$3==1 && $4>=701 && $4<=709 {print $4,$6}' | tail -9; }

echo "=== OMP thread-safety: 1-thread vs 4-thread final bio ==="
join <(fr eco_2d.eutro.shy) <(fr eco_2d_mt.eutro.shy) \
  | awk '{seen++; d=$2-$3; ad=(d<0?-d:d);
          if(ad>1e-6){fail=1; tag="  <-- DIFF"} else tag="";
          printf "var %d  1thr=%-13s 4thr=%-13s |diff|=%g%s\n",$1,$2,$3,ad,tag}
         END{if(seen<9){print "FAIL: only "seen" vars compared (expected 9)"; exit 1}; exit fail}' || rc=1

echo "=== bit-identical: shyelab -diff eco_2d.eutro.shy eco_2d_mt.eutro.shy ==="
shyelab -diff eco_2d.eutro.shy eco_2d_mt.eutro.shy > eco_2d_omp.diff.log 2>&1
d=$?
if [ "$d" -eq 99 ]; then echo "identical (exit 99)"
else echo "FAIL: the files differ or cannot be compared (exit $d): $(tail -1 eco_2d_omp.diff.log)"; rc=1; fi

echo "=================================================================="
if [ "$rc" -eq 0 ]; then echo "OMP GATE: PASS"; else echo "OMP GATE: FAIL"; fi
exit $rc

#!/bin/bash
#------------------------------------------------------------------------
# mercury on several MPI processes with several OpenMP threads, against
# the run on one process (PHYS-1 of the 2026-12-15 review).
#
# mercury3d transports its state variables in an OpenMP loop over the
# variables; each iteration calls scal_adv, which makes MPI calls (the
# halo exchange, the maximum of the stability index, sums).  MPI is
# initialised MPI_THREAD_FUNNELED: only the master thread may call it.
# Before the fix, with nomp /= 0 on several processes, the threads of one
# process made these calls at once: the stability index came back as
# garbage and the run stopped with SIGFPE (exit 136) in
# scalar_stability (`istot = 1 + rindex`), six runs out of six on two
# processes with four threads.  The loops (mercury, AQUABC, toxi) now
# run on one thread when there are several processes.
#
# Cases: merc_2d.str with nomp = -1 (all of OMP_NUM_THREADS), run on one
# process and on each NP of NPS (default "2 4"), each with THREADS
# threads (default 4: OMP_NUM_THREADS and OMP_THREAD_LIMIT, OMP_DYNAMIC
# false; the model's log must say it uses them).  Every run
# must end ("simulation end" in its log, exit 0) and its merc_2d.merc.shy
# must be identical to the run on one process (shyelab -diff: 99).
#
# Works in a mktemp -d folder (the grid, INPUT/ and the STR are copied;
# nothing is written here).  Needs a build with MERCURY=true and
# ECOLOGICAL=EUTRO: shyfem, shypre and shyelab of SHYFEM_BIN (default
# this tree's bin/) and mpirun on PATH.  KEEP=1 keeps the folder.
#
# Usage:  [SHYFEM_BIN=DIR] [THREADS=4] [KEEP=1] ./check_mercury_mpi.sh [NP...]
# Prints "MERCURY MPI CHECK: PASS" (exit 0) or "MERCURY MPI CHECK: FAIL"
# (exit 1).  Takes about 15 s.
#------------------------------------------------------------------------
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"
BIN="${SHYFEM_BIN:-$HERE/../../../bin}"
case "$BIN" in /*) ;; *) BIN="$PWD/$BIN" ;; esac
export PATH="$BIN:/usr/bin:$PATH"
THREADS="${THREADS:-4}"
NPS="${*:-2 4}"
set -- $NPS
[ "$#" -ge 1 ] || { echo "MERCURY MPI CHECK: FAIL (no process count given)"; exit 1; }

for t in shyfem shypre shyelab mpirun; do
  command -v "$t" > /dev/null || { echo "MERCURY MPI CHECK: FAIL ($t not on PATH)"; exit 1; }
done
case "$THREADS" in ''|*[!0-9]*|0|1) echo "MERCURY MPI CHECK: FAIL (THREADS must be 2 or more)"; exit 1 ;; esac
for np in $NPS; do
  case "$np" in ''|*[!0-9]*|0|1) echo "MERCURY MPI CHECK: FAIL (NP must be 2 or more: $np)"; exit 1 ;; esac
done

WORK="$(mktemp -d)"
if [ "${KEEP:-0}" = 1 ]; then echo "work folder: $WORK"; else trap 'rm -rf "$WORK"' EXIT; fi

mkdir -p "$WORK/GRID"
cp "$HERE/GRID/MM_coarse.grd" "$WORK/GRID/"
cp -r "$HERE/INPUT" "$WORK/"
# nomp = -1: the number of threads comes from OMP_NUM_THREADS (the
# default nomp = 0 runs one thread, which would hide the fault)
sed 's/^\([[:space:]]*imerc = 1\)$/\1\n        nomp = -1/' "$HERE/merc_2d.str" > "$WORK/merc_2d.str"
grep -q 'nomp = -1' "$WORK/merc_2d.str" || { echo "MERCURY MPI CHECK: FAIL (could not set nomp in merc_2d.str)"; exit 1; }

cd "$WORK/GRID" && shypre MM_coarse.grd > shypre.log 2>&1 \
  || { echo "MERCURY MPI CHECK: FAIL (shypre: see $WORK/GRID/shypre.log)"; KEEP=1; trap - EXIT; exit 1; }
cd "$WORK"

# OMP_DYNAMIC=false: the runtime may not give a parallel region fewer
# threads than asked; OMP_MAX_ACTIVE_LEVELS=1: the mercury loop is a
# top-level parallel region (ecological_module is called outside the
# main loop's region), and an inherited 0 would run it on one thread
# while the model's log still gives the number set
export OMP_NUM_THREADS="$THREADS" OMP_THREAD_LIMIT="$THREADS" OMP_DYNAMIC=false
export OMP_MAX_ACTIVE_LEVELS=1
export HWLOC_COMPONENTS="${HWLOC_COMPONENTS:--opencl}"

rc=0
# runcase NP: run merc_2d.str on NP processes into folder npNP
runcase() {
  local np="$1" d="np$1" ec
  mkdir -p "$d" && ln -s ../GRID "$d/GRID" && ln -s ../INPUT "$d/INPUT" && cp merc_2d.str "$d/"
  ( cd "$d" && timeout 300 mpirun --oversubscribe -np "$np" shyfem merc_2d.str > run.log 2>&1 )
  ec=$?
  if grep -q 'mercury module is not linked' "$d/run.log"; then
    echo "MERCURY MPI CHECK: FAIL (shyfem has no mercury module: build with MERCURY=true ECOLOGICAL=EUTRO)"; exit 1
  fi
  if [ "$ec" -ne 0 ] || ! grep -q 'simulation end' "$d/run.log" || [ ! -s "$d/merc_2d.merc.shy" ]; then
    echo "FAIL np=$np: the run did not end (exit $ec; $(grep -m1 -E 'Program received signal|error stop' "$d/run.log" | tr -s ' '))"
    rc=1; return 1
  fi
  local used
  # the model's own line (it prints the number it sets, which with
  # OMP_THREAD_LIMIT equal to OMP_NUM_THREADS is the number used)
  used=$(grep -m1 'for simulation used OMP threads' "$d/run.log" | awk '{print $NF}')
  if [ "$used" != "$THREADS" ]; then
    echo "FAIL np=$np: the run used ${used:-an unknown number of} OpenMP threads, not $THREADS"
    rc=1; return 1
  fi
  echo "ok   np=$np: the run ended (exit 0), OMP threads used: $used"
}

runcase 1 || { echo "MERCURY MPI CHECK: FAIL (the run on one process failed)"; exit 1; }
for np in $NPS; do
  runcase "$np" || continue
  shyelab -diff np1/merc_2d.merc.shy "np$np/merc_2d.merc.shy" > "diff_np$np.log" 2>&1
  d=$?
  if [ "$d" -eq 99 ]; then
    echo "ok   np=$np: merc_2d.merc.shy identical to the run on one process"
  else
    echo "FAIL np=$np: merc_2d.merc.shy differs from the run on one process (shyelab -diff exit $d: $(tail -1 "diff_np$np.log" | tr -s ' '))"
    rc=1
  fi
done

if [ "$rc" -eq 0 ]; then echo "MERCURY MPI CHECK: PASS"; else echo "MERCURY MPI CHECK: FAIL"; fi
exit $rc

#!/bin/bash
#------------------------------------------------------------------------
# Tests of the exit-status handling of the gate drivers check_lgr_serial.sh,
# check_lgr_mpi.sh, check_lgr_bounds.sh and check_flux_sections_mpi.sh.  A
# gate must never print PASS
# for a run that failed to launch, timed out or exited with an error code,
# also when the run's log has "simulation end".
#
# Usage:  ./test_lgr_drivers.sh [SRC_DIR]
#   SRC_DIR  the folder that holds the drivers and the tools under test
#            (default: this folder; an export of an older commit shows which
#            tests its drivers fail)
#
# No model runs: fake shyfem, mpirun, timeout and shypre (written into a
# folder made with mktemp under ${TMPDIR:-/tmp}, removed at the end) stand
# in for the real ones, and every driver runs in a fresh copy of its own
# (the drivers cd to their own folder and remove outputs there).  The fake
# shyfem copies a small synthetic particle file to NAME.lgr.shy, writes
# NAME.hydro.shy and NAME.inf, prints "simulation end" and exits with
# FAKE_RC (for an STR file with a $flux section it also prints the
# "nsect,kfluxm" line with the number of sections and writes NAME.flx: 7
# header records and FAKE_FLX_NDATA data records, default 576, one fewer
# under the fake mpirun with FAKE_FLX_SHORT=1); the fake mpirun runs its
# program once with FAKE_RC set to
# FAKE_MPI_RC and FAKE_NP to its -np value, and the fake shyfem then
# prints "shympi initialized: ID NP" once for each rank 0 to NP-1 when NP
# is above 1, as the ranks of a real parallel run do (not with
# FAKE_NO_RANKS=1: serial copies); the fake timeout runs its command and
# then returns 124 (the
# exit code of GNU timeout at its limit) when FAKE_TIMEOUT names the kind
# of run (mpi, serial or all).  check_lgr_bounds.sh is run in a throwaway git
# repository whose Makefile target fem "builds" by copying the fakes (the
# build log carries the -fcheck=bounds flag).  Each driver also gets a run in
# which everything succeeds, which must PASS (so that a FAIL elsewhere is not
# a broken fixture).  A few seconds in all.  check_mpi.sh runs this test
# (check 41), and so does CI: a driver that gets a new helper script or a new
# option needs it here too (#606).
# Prints one line per test and "LGR DRIVER TEST: PASS" or "FAIL"; exits 0 or 1.
#------------------------------------------------------------------------
set -u
here="$(cd "$(dirname "$0")" && pwd)" || exit 1
src="$(cd "${1:-$here}" && pwd)" || { echo "LGR DRIVER TEST: FAIL (no folder ${1:-})"; exit 1; }
tmp="$(mktemp -d "${TMPDIR:-/tmp}/lgrdrv.XXXXXX")" || exit 1
[ -n "$tmp" ] && [ -d "$tmp" ] || exit 1
trap 'rm -rf "$tmp"' EXIT
fail=0
export TMPDIR="$tmp"		# the drivers' own scratch folders go in here

#--- fakes -------------------------------------------------------------------
mkdir "$tmp/fake" || exit 1
cat > "$tmp/fake/shyfem" <<'EOF'
#!/bin/bash
# fake shyfem STR (see test_lgr_drivers.sh)
name="$(basename "${1%.str}")"; name="${name%%.lgrdbg.*}"
# under the fake mpirun with -np N > 1: the line every rank of a real
# parallel run prints (shympi_setup), once per rank, unless FAKE_NO_RANKS=1
if [ "${FAKE_UNDER_MPI:-0}" = 1 ] && [ "${FAKE_NP:-1}" -gt 1 ] && [ "${FAKE_NO_RANKS:-0}" != 1 ]; then
  for ((i = 0; i < FAKE_NP; i++)); do echo " shympi initialized:            $i           $FAKE_NP           0"; done
fi
if [ "${FAKE_UNDER_MPI:-0}" = 1 ] && [ "${FAKE_STOPS:-0}" = 1 ]; then
  opt="${name#stops_}"; opt="${opt%_*}"
  case "$opt" in
    ilagr3) lab="ilagr = 3" ;; ilagr4) lab="ilagr = 4" ;;
    ilagrm1) lab="ilagr = -1" ;; rwhpar) lab="rwhpar < 0" ;;
    ipvert) lab="ipvert < -1" ;; *) lab="$opt" ;;
  esac
  echo " Lagrangian option $lab is not supported with MPI"
  echo " run on one process, or remove $lab"
  exit "${FAKE_RC:-0}"
fi
if grep -q '^\$flux' "$1" 2> /dev/null; then
  ns="$(sed -n '/^\$flux/,/^\$end/p' "$1" | grep -c "'r[0-9]*'")"
  echo " nsect,kfluxm  $ns  $((2 * ns))"
  nd="${FAKE_FLX_NDATA:-576}"
  if [ "${FAKE_UNDER_MPI:-0}" = 1 ] && [ "${FAKE_FLX_SHORT:-0}" = 1 ]; then nd=$((nd - 1)); fi
  python3 - "$name.flx" "$nd" <<'PY' || exit 99
import struct, sys
def rec(p):
    n = struct.pack('<i', len(p))
    return n + p + n
out = b''.join(rec(b'H' * k) for k in (8, 20, 12, 16, 8, 24, 28))
out += b''.join(rec(struct.pack('<d', 300.0 * (i + 1)) + b'D' * 32) for i in range(int(sys.argv[2])))
open(sys.argv[1], 'wb').write(out)
PY
fi
cp "$FAKE_LGR" "$name.lgr.shy" || exit 99
echo "fake hydro" > "$name.hydro.shy"
echo "fake inf" > "$name.inf"
if [ "${FAKE_RUNTIME:-0}" = 1 ]; then
  echo "At line 1 of file fake.f90"
  echo "Fortran runtime error: Index '0' of dimension 1 of array 'x' below lower bound of 1"
  exit 2
fi
[ "${FAKE_END:-1}" = 1 ] && echo "      simulation end"
exit "${FAKE_RC:-0}"
EOF
cat > "$tmp/fake/mpirun" <<'EOF'
#!/bin/bash
# fake mpirun [options] PROG ARGS: PROG ARGS once, FAKE_RC = FAKE_MPI_RC,
# FAKE_NP = the -np value
np=1
while [ $# -gt 0 ]; do
  case "$1" in
    -np|-n) np="$2"; shift 2 ;;
    -x) shift 2 ;;
    -*) shift ;;
    *) break ;;
  esac
done
export FAKE_UNDER_MPI=1 FAKE_RC="${FAKE_MPI_RC:-0}" FAKE_NP="$np"
exec "$@"
EOF
cat > "$tmp/fake/timeout" <<'EOF'
#!/bin/bash
# fake timeout DURATION CMD...: CMD without a limit, then 124 if FAKE_TIMEOUT
# is all, or mpi and CMD runs mpirun, or serial and it does not
shift
"$@"; rc=$?
case " $* " in *" mpirun "*) kind=mpi ;; *) kind=serial ;; esac
case "${FAKE_TIMEOUT:-}" in all|"$kind") exit 124 ;; esac
exit "$rc"
EOF
cat > "$tmp/fake/shypre" <<'EOF'
#!/bin/bash
# fake shypre [options] NAME.grd: writes the stub basin NAME.bas, or exits
# with FAKE_SHYPRE_RC without writing it
[ "${FAKE_SHYPRE_RC:-0}" = 0 ] || exit "$FAKE_SHYPRE_RC"
echo "fake basin" > "${!#%.grd}.bas"
EOF
chmod +x "$tmp/fake"/* || exit 1
mkdir "$tmp/ref" && ln -s "$tmp/fake/shyfem" "$tmp/ref/shyfem" || exit 1
export PATH="$tmp/fake:$PATH"

# the synthetic particle file: a header record, ncust = 1, two output
# times with two active particles each (the format of lgr_compare.py)
python3 - "$tmp/fixture.lgr.shy" <<'PY' || { echo "LGR DRIVER TEST: FAIL (fixture)"; exit 1; }
import struct, sys
def rec(p):
    n = struct.pack('<i', len(p))
    return n + p + n
out = rec(b'FAKEHDR1' * 3) + rec(struct.pack('<i', 1))
for dtime in (0.0, 3600.0):
    parts = [(1, 0.1, 0.2), (2, 0.3, 0.4)]
    out += rec(struct.pack('<dii', dtime, len(parts), 0))
    for pid, x, y in parts:
        out += rec(struct.pack('<iidfi', pid, 1, 100.0, 0.5, 3))
        out += rec(struct.pack('<fffif', x, y, -1.5, 1, 0.25))
        out += rec(struct.pack('<f', 0.5))
    out += rec(struct.pack('<dii', dtime, 0, -1)) + rec(struct.pack('<dii', dtime, 0, 1))
with open(sys.argv[1], 'wb') as f:
    f.write(out)
PY
export FAKE_LGR="$tmp/fixture.lgr.shy"

#--- helpers -------------------------------------------------------------------
# expect DESC WANT_EXIT REGEX CMD...: CMD must exit with WANT_EXIT and its
# output (read as one string: .* spans lines) must match the extended
# regular expression REGEX
expect() {
  local desc="$1" want="$2" rx="$3" got; shift 3
  "$@" > "$tmp/out.txt" 2>&1
  got=$?
  if [ "$got" -ne "$want" ]; then
    echo "FAIL: $desc: exit $got, expected $want"; tail -12 "$tmp/out.txt" | sed 's/^/    /'; fail=1; return
  fi
  if [ -n "$rx" ] && ! grep -Ezq -- "$rx" "$tmp/out.txt"; then
    echo "FAIL: $desc: output lacks /$rx/"; tail -12 "$tmp/out.txt" | sed 's/^/    /'; fail=1; return
  fi
  echo "ok: $desc"
}

# newdir NAME: a fresh folder $tmp/NAME/mar_menor with the drivers, the
# tools, the STR file of case A, stub STR files and stub basins
newdir() {
  local d="$tmp/$1/mar_menor" c
  mkdir -p "$d/GRID" || return 1
  cp "$src/check_lgr_serial.sh" "$src/check_lgr_mpi.sh" "$src/lgr_compare.py" \
     "$src/lgr_inf_compare.py" "$src/lgr_dbg_compare.py" "$src/mm_lgr_a.str" "$d/" || return 1
  # called by both drivers since #280 (not in an export of an older commit)
  if [ -f "$src/check_geo_bas.sh" ]; then cp "$src/check_geo_bas.sh" "$d/" || return 1; fi
  : > "$d/GRID/MM_geo.grd"; : > "$d/GRID/MM_coarse.bas"
  echo "fake basin" > "$d/GRID/MM_geo.bas"		# what the fake shypre writes
  for c in mm_lgr_b mm_lgr_c mm_lgr_e mm_lgr_w mm_lgr; do printf '$para\n$end\n' > "$d/$c.str"; done
  echo "$d"
}

#--- check_lgr_serial.sh -----------------------------------------------------------
d=$(newdir s1) || exit 1
expect "serial repro: every run succeeds" 0 "REPRO: PASS" \
  bash "$d/check_lgr_serial.sh" repro
d=$(newdir s2) || exit 1
expect "serial repro: shyfem exits 1 after 'simulation end'" 1 "REPRO: FAIL" \
  env FAKE_RC=1 bash "$d/check_lgr_serial.sh" repro
d=$(newdir s3) || exit 1
expect "serial guard: every run succeeds" 0 "SERIAL GUARD: PASS \(1 check skipped\)" \
  bash "$d/check_lgr_serial.sh" "$tmp/ref"
d=$(newdir s4) || exit 1
expect "serial guard: shyfem exits 1 after 'simulation end'" 1 "current serial run did not end.*SERIAL GUARD: FAIL" \
  env FAKE_RC=1 bash "$d/check_lgr_serial.sh" "$tmp/ref"
d=$(newdir s5) || exit 1
expect "serial guard: mpirun -np 1 exits 1 after 'simulation end'" 1 "mpirun -np 1 run did not end.*SERIAL GUARD: FAIL" \
  env FAKE_MPI_RC=1 bash "$d/check_lgr_serial.sh" "$tmp/ref"
d=$(newdir s6) || exit 1
expect "serial guard: shypre fails on the geographic grid" 1 "SERIAL GUARD FAIL: shypre -noopti failed" \
  env FAKE_SHYPRE_RC=1 bash "$d/check_lgr_serial.sh" "$tmp/ref"

#--- check_lgr_mpi.sh ----------------------------------------------------------------
d=$(newdir m1) || exit 1
expect "mpi pos: every run succeeds" 0 "LGR GATE: PASS" \
  bash "$d/check_lgr_mpi.sh" mm_lgr_a 1 pos
d=$(newdir m2) || exit 1
expect "mpi pos: the serial reference exits 1 after 'simulation end'" 1 "did not end serially \(exit code 1\).*LGR GATE: FAIL" \
  env FAKE_RC=1 bash "$d/check_lgr_mpi.sh" mm_lgr_a 1 pos
d=$(newdir m3) || exit 1
expect "mpi pos: the MPI run exits 1 after 'simulation end'" 1 "LGR GATE: FAIL" \
  env FAKE_MPI_RC=1 bash "$d/check_lgr_mpi.sh" mm_lgr_a 1 pos
# a run on NP > 1 processes must show its NP ranks ("shympi initialized:
# ID NP" once per rank): NP serial copies would pass pos and ids
d=$(newdir m8) || exit 1
expect "mpi pos on 2 processes: every run succeeds, both ranks report" 0 "LGR GATE: PASS" \
  bash "$d/check_lgr_mpi.sh" mm_lgr_a 2 pos
d=$(newdir m9) || exit 1
expect "mpi pos on 2 processes: no rank reports (serial copies)" 1 "does not show 2 MPI processes \(0 'shympi initialized:' lines.*LGR GATE: FAIL" \
  env FAKE_NO_RANKS=1 bash "$d/check_lgr_mpi.sh" mm_lgr_a 2 pos
d=$(newdir m10) || exit 1
expect "mpi ids on 2 processes: no rank reports (serial copies)" 1 "does not show 2 MPI processes.*LGR GATE: FAIL" \
  env FAKE_NO_RANKS=1 bash "$d/check_lgr_mpi.sh" mm_lgr_a 2 ids
# the stop on several processes is shympi_abort_internal's MPI_ABORT with
# code 33, which Open MPI's mpirun returns: only 33 passes
d=$(newdir m4) || exit 1
expect "mpi stops: every row stops as expected (exit 33)" 0 "LGR GATE: PASS" \
  env FAKE_STOPS=1 FAKE_MPI_RC=33 bash "$d/check_lgr_mpi.sh" mm_lgr_a 2 stops
d=$(newdir m5) || exit 1
expect "mpi stops: the MPI runs time out after printing both lines" 1 "timed out after 600 s.*LGR GATE: FAIL" \
  env FAKE_STOPS=1 FAKE_MPI_RC=33 FAKE_TIMEOUT=mpi bash "$d/check_lgr_mpi.sh" mm_lgr_a 2 stops
d=$(newdir m6) || exit 1
expect "mpi stops: the serial runs time out" 1 "serial: timed out after 600 s.*LGR GATE: FAIL" \
  env FAKE_STOPS=1 FAKE_MPI_RC=33 FAKE_TIMEOUT=serial bash "$d/check_lgr_mpi.sh" mm_lgr_a 2 stops
d=$(newdir m7) || exit 1
expect "mpi stops: both lines printed, then exit 1 instead of 33" 1 "exit code 1 \(expected 33.*LGR GATE: FAIL" \
  env FAKE_STOPS=1 FAKE_MPI_RC=1 bash "$d/check_lgr_mpi.sh" mm_lgr_a 2 stops
d=$(newdir m11) || exit 1
expect "mpi stops: exit 33 and both lines, but no rank reports" 1 "does not show 2 MPI processes.*LGR GATE: FAIL" \
  env FAKE_STOPS=1 FAKE_MPI_RC=33 FAKE_NO_RANKS=1 bash "$d/check_lgr_mpi.sh" mm_lgr_a 2 stops

d=$(newdir m12) || exit 1
expect "mpi pos: shypre fails on the geographic grid" 1 "LGR GATE FAIL: shypre -noopti failed" \
  env FAKE_SHYPRE_RC=1 bash "$d/check_lgr_mpi.sh" mm_lgr_a 1 pos

#--- check_flux_sections_mpi.sh ------------------------------------------------------
# newdir_flx NAME: a fresh folder with the driver, the real mm_lgr_b.str (the
# driver edits it into its scratch STR) and a stub basin
newdir_flx() {
  local d="$tmp/$1/mar_menor"
  mkdir -p "$d/GRID" || return 1
  cp "$src/check_flux_sections_mpi.sh" "$src/mm_lgr_b.str" "$d/" || return 1
  : > "$d/GRID/MM_coarse.bas"
  echo "$d"
}
if [ ! -f "$src/check_flux_sections_mpi.sh" ]; then
  # an export of a commit before the driver existed: one FAIL line, then on
  echo "FAIL: flux sections: $src has no check_flux_sections_mpi.sh (its rows are not run)"; fail=1
else
d=$(newdir_flx f1) || exit 1
expect "flux sections on 2 processes: every run succeeds, both ranks report" 0 "FLUX SECTIONS: PASS" \
  bash "$d/check_flux_sections_mpi.sh" 2
# a launcher that starts shyfem once (or the mpirun of another MPI): serial
# copies that write the serial flux file, so cmp alone would pass
d=$(newdir_flx f2) || exit 1
expect "flux sections on 2 processes: no rank reports (serial copies)" 1 "does not show 2 MPI processes \(0 'shympi initialized:' lines.*FLUX SECTIONS: FAIL" \
  env FAKE_NO_RANKS=1 bash "$d/check_flux_sections_mpi.sh" 2
d=$(newdir_flx f3) || exit 1
expect "flux sections: the MPI run exits 1 after 'simulation end'" 1 "did not end \(exit code 1\).*FLUX SECTIONS: FAIL" \
  env FAKE_MPI_RC=1 bash "$d/check_flux_sections_mpi.sh" 2
d=$(newdir_flx f4) || exit 1
expect "flux sections: the MPI run times out after 'simulation end'" 1 "timed out after 600 s.*FLUX SECTIONS: FAIL" \
  env FAKE_TIMEOUT=mpi bash "$d/check_flux_sections_mpi.sh" 2
d=$(newdir_flx f5) || exit 1
expect "flux sections: the MPI flux file lacks a record" 1 "has records \(all, data\) '582 575', the serial one 583 576.*FLUX SECTIONS: FAIL" \
  env FAKE_FLX_SHORT=1 bash "$d/check_flux_sections_mpi.sh" 2
d=$(newdir_flx f6) || exit 1
expect "flux sections: the flux files hold a header and no time series" 1 "serial flux file has '1' data records, expected 576.*FLUX SECTIONS: FAIL" \
  env FAKE_FLX_NDATA=0 bash "$d/check_flux_sections_mpi.sh" 2
fi

#--- check_lgr_bounds.sh in a throwaway repository --------------------------------
repo="$tmp/repo"
mm="$repo/testcases/examples/mar_menor"
mkdir -p "$mm/GRID" "$repo/fakes" || exit 1
cp "$src/check_lgr_bounds.sh" "$mm/" || exit 1
cp "$tmp/fake/shyfem" "$tmp/fake/mpirun" "$tmp/fake/timeout" "$tmp/fake/shypre" "$repo/fakes/" || exit 1
for c in mm_lgr_a mm_lgr_b mm_lgr_c mm_lgr_e mm_lgr; do printf '$para\n$end\n' > "$mm/$c.str"; done
: > "$mm/GRID/MM_geo.grd"
printf 'fem:\n\t@echo "gfortran $(FGNU_BOUNDS) -c fake.f90"\n\tmkdir -p src/shyfem bin\n\tcp fakes/shyfem src/shyfem/shyfem\n\tln -sf ../src/shyfem/shyfem bin/shyfem\n\tcp fakes/mpirun fakes/timeout fakes/shypre bin/\n' > "$repo/Makefile"
( cd "$repo" && git init -q && git add -A && \
  git -c user.name=test -c user.email=test@example.invalid commit -q -m fixture ) \
  || { echo "LGR DRIVER TEST: FAIL (fixture repository)"; exit 1; }
expect "bounds: every run ends" 0 "BOUNDS GATE: PASS" \
  bash "$mm/check_lgr_bounds.sh"
expect "bounds: a runtime message is a finding" 1 "RUNTIME MESSAGE.*BOUNDS GATE: FAIL" \
  env FAKE_RUNTIME=1 bash "$mm/check_lgr_bounds.sh"
expect "bounds: runs that exit 1 without 'simulation end'" 1 "did not end \(exit code 1\).*BOUNDS GATE: FAIL \([0-9]+ runs did not end" \
  env FAKE_END=0 FAKE_RC=1 FAKE_MPI_RC=1 bash "$mm/check_lgr_bounds.sh"
expect "bounds: runs that exit 1 after 'simulation end'" 1 "exited with code 1.*BOUNDS GATE: FAIL \([0-9]+ runs did not end" \
  env FAKE_RC=1 FAKE_MPI_RC=1 bash "$mm/check_lgr_bounds.sh"
expect "bounds: runs that time out after 'simulation end'" 1 "TIMED OUT.*BOUNDS GATE: FAIL \([0-9]+ runs did not end" \
  env FAKE_TIMEOUT=all bash "$mm/check_lgr_bounds.sh"

if [ "$fail" -eq 0 ]; then echo "LGR DRIVER TEST: PASS"; exit 0; fi
echo "LGR DRIVER TEST: FAIL"; exit 1

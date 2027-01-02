#!/bin/bash
#------------------------------------------------------------------------
# The sediment transport model (isedi > 0), the parametric wind wave
# model (iwave = 1) and the non-hydrostatic model (inohyd = 1) run only on
# one process: on more than one process the run stops at start-up (serial_only_check, src/shyfem/mpi_assert.f90).
#
# The first two ran on several processes and gave results that depend on
# the partition: in a Mar Menor run with tide and wind the hydro output
# was byte-identical between 1 and 4 processes, while the sediment output
# differed at every ghost node (no exchange of the slope gradients or of
# the state the module keeps per node), and so did wave height and period
# (the fetch walk takes a side cut by the partition for an open boundary).
# The third stopped with an internal error of coo_init_new (#612).
#
# Usage:  ./check_serial_only.sh [NP]     (processes of the MPI rows, 4)
#
# Every row runs a copy of mm_hyd_41.str (3D, GOTM, wind from
# INPUT/wind09.txt) named for the row, 30 minutes long, without its tilt
# lines (tilting stops on several processes), with a $sedtr section
# (isedi = 1, sedgrs = 0.1 0.2), a $waves section (iwave = 1), or both,
# added before $extra.  The copies are made in this folder and removed
# with their outputs at the end; the logs go to a folder made with mktemp
# under ${TMPDIR:-/tmp}, removed when every row passed, kept and printed
# when one failed.  A run has ended only if its launcher exits with 0 and
# its log has "simulation end".
#
#   1. NP processes, isedi = 1: stops at start-up with exit code 33 (the
#      code shympi_abort_internal passes to MPI_ABORT; the project requires
#      Open MPI, whose mpirun returns it), the lines "the sediment
#      transport model (isedi > 0) is not supported with MPI" and "run on
#      one process, or set isedi = 0" once each, no line of the wave model,
#      no SIGFPE, SIGSEGV or "Fortran runtime" line, no "simulation end",
#      and neither "Sediment model initialized" nor "parametric wave model
#      initialized" (both are written on the first time step: a stop after
#      it is not a start-up stop).
#   2. NP processes, iwave = 1: the same with "the parametric wind wave
#      model (iwave = 1) is not supported with MPI" and "run on one
#      process, or set iwave = 0", and no line of the sediment model.
#   3. NP processes, both: exit code 33 and the four lines once each.
#   4. serial, both: the run ends, neither message appears, and the log
#      says "Sediment model initialized" and "parametric wave model
#      initialized" once each: the two modules run on one process.
#   5. mpirun -np 1, both: the run ends and neither message appears (one
#      process is not refused).
#   6. NP processes, isedi = 0 and iwave = 0 in their sections: the run
#      ends and neither message appears (a guard row: the check is for the
#      modules switched on).
#   7. NP processes, inohyd = 1 in a $nonhyd section: exit code 33, "the
#      non-hydrostatic model (inohyd = 1) is not supported with MPI" and
#      "run on one process, or set inohyd = 0" once each, no line of the
#      other models.
#   8. serial, inohyd = 1, on a channel of 3 x 8 nodes with 5 layers and a
#      rising water level: the run ends and the message does not appear
#      (mm_hyd_41 itself does not end with inohyd = 1).
#   9. NP processes, the same channel, inohyd = 0: the run ends and the
#      message does not appear.
#
# Needs shyfem, shypre and mpirun on PATH (an OpenMPI build) and `make init` done.
# Exit code 0 (SERIAL ONLY CHECK: PASS) or 1 (SERIAL ONLY CHECK: FAIL).
#------------------------------------------------------------------------
set -u
NP="${1:-4}"
case "$NP" in ''|*[!0-9]*) echo "usage: $0 [NP]  (NP > 1)"; exit 2 ;; esac
[ "$NP" -gt 1 ] || { echo "usage: $0 [NP]  (NP > 1)"; exit 2; }
HERE="$(cd "$(dirname "$0")" && pwd)" || exit 1
cd "$HERE" || exit 1
rc=0
fail() { echo "SERIAL ONLY CHECK FAIL: $*"; rc=1; }
for t in shyfem shypre mpirun; do
  command -v "$t" > /dev/null 2>&1 || { echo "SERIAL ONLY CHECK FAIL: $t is not on PATH"; exit 1; }
done
[ -f GRID/MM_coarse.bas ] || { echo "SERIAL ONLY CHECK FAIL: GRID/MM_coarse.bas is missing: run 'make init'"; exit 1; }
SCR="$(mktemp -d "${TMPDIR:-/tmp}/serialonly.XXXXXX")" || exit 1
TAG="sol$$"
cleanup() {
  local f
  for f in "$HERE/${TAG}_"*; do [ -e "$f" ] && rm -f "$f"; done
}
trap cleanup EXIT
trap 'cleanup; exit 130' INT TERM

SEDMSG="the sediment transport model (isedi > 0) is not supported with MPI"
SEDADV="run on one process, or set isedi = 0"
WAVMSG="the parametric wind wave model (iwave = 1) is not supported with MPI"
WAVADV="run on one process, or set iwave = 0"
NHYMSG="the non-hydrostatic model (inohyd = 1) is not supported with MPI"
NHYADV="run on one process, or set inohyd = 0"
SEDINI="Sediment model initialized"
WAVINI="parametric wave model initialized"
SED='s/^\$extra[[:space:]]*$/$sedtr\n        isedi = ISEDI\n        sedgrs = 0.1 0.2\n$end\n\n&/'
WAV='s/^\$extra[[:space:]]*$/$waves\n        iwave = IWAVE\n$end\n\n&/'

# mkstr NAME ISEDI IWAVE: NAME.str, the copy of mm_hyd_41.str named NAME,
# 30 minutes long, without the tilt lines, with a $sedtr section when
# ISEDI is not "-" and a $waves section when IWAVE is not "-"
mkstr() {
  local name="$1" is="$2" iw="$3"
  sed -e "s/^        mm_hyd_41\$/        $name/" \
      -e "s/itend = '[^']*'/itend = '2009-01-01::00:30:00'/" \
      -e '/^[[:space:]]*ztilt[[:space:]]*=/d' -e '/^[[:space:]]*ktilt[[:space:]]*=/d' \
      mm_hyd_41.str > "$name.str" || { fail "cannot copy mm_hyd_41.str to $name.str"; return 1; }
  [ "$is" = - ] || sed -i -e "${SED/ISEDI/$is}" "$name.str"
  [ "$iw" = - ] || sed -i -e "${WAV/IWAVE/$iw}" "$name.str"
  local nsed=0 nwav=0
  [ "$is" = - ] || nsed=1
  [ "$iw" = - ] || nwav=1
  if [ "$(grep -c "^        $name\$" "$name.str")" = 1 ] \
     && [ "$(grep -c "itend = '2009-01-01::00:30:00'" "$name.str")" = 1 ] \
     && ! grep -q 'ztilt\|ktilt' "$name.str" \
     && [ "$(grep -c "^        isedi = $is\$" "$name.str")" = "$nsed" ] \
     && [ "$(grep -c "^        iwave = $iw\$" "$name.str")" = "$nwav" ]; then
    return 0
  fi
  fail "cannot make $name.str from mm_hyd_41.str"; return 1
}
ended() { [ "$1" = 0 ] && grep -q "simulation end" "$2"; }
count() { grep -cF -- "$2" "$1"; }
# stopcheck ROW LOG EXIT SED(0/1) WAV(0/1): a start-up stop with exit code
# 33, the sediment lines SED times and the wave lines WAV times each, no
# signal or runtime-error line, no "simulation end", no model initialized
stopcheck() {
  local row="$1" log="$2" r="$3" ns="$4" nw="$5" ok=1 n s
  [ "$r" = 33 ] || { ok=0; echo "  exit code $r (expected 33)"; }
  for s in "$SEDMSG" "$SEDADV"; do
    n=$(count "$log" "$s"); [ "$n" = "$ns" ] || { ok=0; echo "  '$s' seen $n times (expected $ns)"; }
  done
  for s in "$WAVMSG" "$WAVADV"; do
    n=$(count "$log" "$s"); [ "$n" = "$nw" ] || { ok=0; echo "  '$s' seen $n times (expected $nw)"; }
  done
  for s in "$SEDINI" "$WAVINI"; do
    n=$(count "$log" "$s"); [ "$n" = 0 ] || { ok=0; echo "  '$s' seen $n times (expected 0: no time step)"; }
  done
  n=$(grep -c 'SIGFPE\|SIGSEGV\|Fortran runtime' "$log")
  [ "$n" = 0 ] || { ok=0; echo "  $n SIGFPE/SIGSEGV/Fortran runtime lines"; }
  ! grep -q "simulation end" "$log" || { ok=0; echo "  the run ended"; }
  if [ "$ok" = 1 ]; then echo "  stopped as expected: exit $r"
  else tail -3 "$log"; fail "row $row: no clean start-up stop"; fi
}
# nomsg ROW LOG: neither message appears
nomsg() {
  local n
  n=$(( $(count "$2" "$SEDMSG") + $(count "$2" "$WAVMSG") ))
  [ "$n" = 0 ] || fail "row $1: $n refusal lines in a run that must not be refused"
}
mpi() {  # NAME NP: run NAME.str on NP processes, log $SCR/NAME.log
  timeout 900 nice -n 10 mpirun --oversubscribe -np "$2" shyfem "$1.str" \
    > "$SCR/$1.log" 2>&1 < /dev/null
}

R="${TAG}_sed"
echo "=== 1. $NP processes, isedi = 1: stops at start-up"
if mkstr "$R" 1 -; then mpi "$R" "$NP"; stopcheck 1 "$SCR/$R.log" $? 1 0; fi

R="${TAG}_wav"
echo "=== 2. $NP processes, iwave = 1: stops at start-up"
if mkstr "$R" - 1; then mpi "$R" "$NP"; stopcheck 2 "$SCR/$R.log" $? 0 1; fi

R="${TAG}_both"
echo "=== 3. $NP processes, isedi = 1 and iwave = 1: stops at start-up, both named"
if mkstr "$R" 1 1; then mpi "$R" "$NP"; stopcheck 3 "$SCR/$R.log" $? 1 1; fi

R="${TAG}_ser"
echo "=== 4. serial, isedi = 1 and iwave = 1: the run ends, both modules run"
if mkstr "$R" 1 1; then
  timeout 900 nice -n 10 shyfem "$R.str" > "$SCR/$R.log" 2>&1 < /dev/null; r=$?
  if ended "$r" "$SCR/$R.log"; then
    echo "  ended"
    nomsg 4 "$SCR/$R.log"
    [ "$(count "$SCR/$R.log" "$SEDINI")" = 1 ] \
      || fail "row 4: the log does not say '$SEDINI' once"
    [ "$(count "$SCR/$R.log" "$WAVINI")" = 1 ] \
      || fail "row 4: the log does not say '$WAVINI' once"
  else tail -3 "$SCR/$R.log"; fail "row 4: the serial run did not end (exit $r)"; fi
fi

R="${TAG}_np1"
echo "=== 5. mpirun -np 1, isedi = 1 and iwave = 1: the run ends"
if mkstr "$R" 1 1; then
  mpi "$R" 1; r=$?
  if ended "$r" "$SCR/$R.log"; then echo "  ended"; nomsg 5 "$SCR/$R.log"
  else tail -3 "$SCR/$R.log"; fail "row 5: the run on one process did not end (exit $r)"; fi
fi

R="${TAG}_off"
echo "=== 6. $NP processes, isedi = 0 and iwave = 0: the run ends"
if mkstr "$R" 0 0; then
  mpi "$R" "$NP"; r=$?
  if ended "$r" "$SCR/$R.log"; then echo "  ended"; nomsg 6 "$SCR/$R.log"
  else tail -3 "$SCR/$R.log"; fail "row 6: the run on $NP processes did not end (exit $r)"; fi
fi

R="${TAG}_nhy"
echo "=== 7. $NP processes, inohyd = 1: stops at start-up"
if mkstr "$R" - -; then
  sed -i 's/^\$extra[[:space:]]*$/$nonhyd\n        inohyd = 1\n$end\n\n&/' "$R.str"
  if [ "$(grep -c '^        inohyd = 1$' "$R.str")" = 1 ]; then
    mpi "$R" "$NP"; stopcheck 7 "$SCR/$R.log" $? 0 0
    for s in "$NHYMSG" "$NHYADV"; do
      n=$(count "$SCR/$R.log" "$s"); [ "$n" = 1 ] || fail "row 7: '$s' seen $n times (expected 1)"
    done
  else fail "row 7: cannot add \$nonhyd to $R.str"; fi
fi

# channel NAME INOHYD: NAME.str and its files in $SCR/NAME
channel() {
  mkdir "$SCR/$1" && cd "$SCR/$1" || return 1
  awk 'BEGIN{ nx=3; ny=8
    for(j=0;j<ny;j++) for(i=0;i<nx;i++) print 1, j*nx+i+1, 0, i*100, j*100
    for(j=0;j<ny-1;j++) for(i=0;i<nx-1;i++) { a=j*nx+i+1; d=a+nx
      print 2, ++e, 0, 3, a, a+1, d+1, 10; print 2, ++e, 0, 3, a, d+1, d, 10 } }' > chan.grd
  awk 'BEGIN{ for(t=0;t<=1800;t+=300) print t, 0.1*t/1800 }' > z.txt
  cat > "$1.str" << EOS
\$title
 non-hydrostatic test
 $1
 chan
\$end
\$para
 itanf = 0  itend = 1800  idt = 10
 date = 20090101
\$end
\$levels
 2 4 6 8 10
\$end
\$nonhyd
 inohyd = $2
\$end
\$bound1
 kbound = 1 2 3
 ibtyp = 1
 boundn = 'z.txt'
\$end
EOS
  shypre -noopti chan.grd > shypre.log 2>&1 < /dev/null
}

R="${TAG}_nhs"
echo "=== 8. serial, a channel, inohyd = 1: the run ends"
if channel "$R" 1; then
  timeout 300 shyfem "$R.str" > "$SCR/$R.log" 2>&1 < /dev/null; r=$?
  if ended "$r" "$SCR/$R.log"; then echo "  ended"
  else tail -3 "$SCR/$R.log"; fail "row 8: the serial run did not end (exit $r)"; fi
  [ "$(count "$SCR/$R.log" "$NHYMSG")" = 0 ] || fail "row 8: a run on one process is refused"
else fail "row 8: cannot make the channel"; fi

R="${TAG}_nho"
echo "=== 9. $NP processes, the channel, inohyd = 0: the run ends"
if channel "$R" 0; then
  mpi "$R" "$NP"; r=$?
  if ended "$r" "$SCR/$R.log"; then echo "  ended"
  else tail -3 "$SCR/$R.log"; fail "row 9: the run on $NP processes did not end (exit $r)"; fi
  [ "$(count "$SCR/$R.log" "$NHYMSG")" = 0 ] || fail "row 9: inohyd = 0 is refused"
else fail "row 9: cannot make the channel"; fi
cd "$HERE" || exit 1

echo "=================================================================="
if [ "$rc" = 0 ]; then
  rm -rf "$SCR"
  echo "SERIAL ONLY CHECK: PASS"
else
  echo "logs kept in $SCR"
  echo "SERIAL ONLY CHECK: FAIL"
fi
exit "$rc"

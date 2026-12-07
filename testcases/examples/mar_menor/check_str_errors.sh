#!/bin/bash
#------------------------------------------------------------------------
# An STR file the reader cannot read ends shyfem with exit status 7,
# issue #378.
#
# Usage:  ./check_str_errors.sh [NP]        (NP: processes of row 6, 4)
#
# Before #378 the STR reader (src/utils/generic/nls.f90) ended on every
# error with a bare  stop 'error stop ...': the message, then exit status
# 0 and no simulation.  A script that looks at the exit status took a
# mistyped parameter for a good run.  (The web UI did not: it looks for
# the stop line and for "simulation end".)  The reader now ends through
# error_stop of mod_error_stop: "error stop ROUTINE: TEXT" on stdout and
# exit status 7, the status of the tools, which read their files with the
# same reader.
#
# Each row is a scratch copy of mm_hyd_41.str made by sed in this folder
# (run name of its own, 30 minutes long, removed at the end with anything
# a run of that name wrote), with one line made unreadable.  The copy must
# hold the bad line (the sed applied).  The run, under timeout, must
#   - exit with 7 (row 6: not 0, and not the 124 of timeout),
#   - print the reader's line that names the parameter,
#   - print "error stop ROUTINE: TEXT" on stdout,
#   - print no "simulation end".
#
#   1. idtout = 300s            a text without quotes where a number is read
#   2. idtout = '300s           no closing quote
#   3. idtout  '300s'           no "="
#   4. nosuchpar = 3            a name that is no parameter
#   5. ilin = abc               a name where a value is read
#   6. row 1 on NP processes (mpirun): every process reads the STR and
#      stops; mpirun must end (no hang) with a status that is not 0.  The
#      status seen is printed (7 with Open MPI 4).
#
# Needs shyfem and mpirun on PATH and `make init` done.
# Exit code 0 (STR ERRORS CHECK: PASS) or 1 (STR ERRORS CHECK: FAIL).
#------------------------------------------------------------------------
set -u
HERE="$(cd "$(dirname "$0")" && pwd)" || exit 1
cd "$HERE" || exit 1
NP="${1:-4}"
rc=0
fail() { echo "STR ERRORS CHECK FAIL: $*"; rc=1; }

for t in shyfem mpirun; do
  command -v "$t" > /dev/null 2>&1 || { echo "STR ERRORS CHECK FAIL: $t is not on PATH"; exit 1; }
done
[ -f GRID/MM_coarse_smooth.bas ] || { echo "STR ERRORS CHECK FAIL: GRID/MM_coarse_smooth.bas is missing: run 'make init'"; exit 1; }
[ "$(grep -c '^        mm_hyd_41$' mm_hyd_41.str)" = 1 ] \
  || { echo "STR ERRORS CHECK FAIL: cannot find the run name line of mm_hyd_41.str"; exit 1; }

SCR="$(mktemp -d "${TMPDIR:-/tmp}/strerr.XXXXXX")" || exit 1
TAG="se$$_"			# the _ ends the PID: the cleanup glob of PID 123 misses PID 1234
cleanup() {
  local f
  for f in "$HERE/${TAG}"*; do [ -e "$f" ] && rm -f "$f"; done
}
trap cleanup EXIT
trap 'cleanup; exit 130' INT TERM

# bad ROW SED BADLINE NAMES MESSAGE [mpi]: the copy of mm_hyd_41.str with
# the sed expression SED must hold BADLINE once; its run must exit with 7
# (mpi: not 0, not 124) and print NAMES (the reader's line that names the
# parameter) and MESSAGE on stdout, and no "simulation end"
bad() {
  local row="$1" sedex="$2" badline="$3" names="$4" msg="$5" mode="${6:-serial}"
  local run="${TAG}r$row" log="$SCR/row$row.log" err="$SCR/row$row.err" st why=""
  sed -e "s/^        mm_hyd_41\$/        $run/" \
      -e "s/itend = '[^']*'/itend = '2009-01-01::00:30:00'/" \
      -e "$sedex" mm_hyd_41.str > "$run.str"
  if [ "$(grep -cF -- "$badline" "$run.str")" != 1 ] || [ "$(grep -c "^        $run\$" "$run.str")" != 1 ]; then
    fail "row $row: the sed expressions did not apply to $run.str"; return
  fi
  if [ "$mode" = mpi ]; then
    timeout 300 mpirun --oversubscribe -np "$NP" shyfem "$run.str" > "$log" 2> "$err"; st=$?
    [ "$st" != 0 ] && [ "$st" != 124 ] || why="exit $st, want a status that is neither 0 nor 124 (killed by timeout)"
  else
    timeout 300 shyfem "$run.str" > "$log" 2> "$err"; st=$?
    [ "$st" = 7 ] || why="exit $st, want 7"
  fi
  [ -n "$why" ] || grep -qF -- "$names" "$log" || why="no \"$names\" on stdout"
  [ -n "$why" ] || grep -qF -- "$msg" "$log" || why="no \"$msg\" on stdout"
  [ -n "$why" ] || ! grep -q "simulation end" "$log" || why="the run printed \"simulation end\""
  if [ -z "$why" ]; then
    printf '  ok   row %s: %-22s exit %s, %s\n' "$row" "$badline" "$st" "$msg"
  else
    printf '  FAIL row %s: %-22s %s\n' "$row" "$badline" "$why"
    echo "       last line on stdout: $(grep -v '^ *$' "$log" | tail -1 | sed 's/^ *//; s/ *$//' | cut -c1-100)"
    echo "       last line on stderr: $(grep -v '^ *$' "$err" | tail -1 | sed 's/^ *//; s/ *$//' | cut -c1-100)"
    fail "row $row ($badline)"
  fi
}

echo "=== 1 to 5. an unreadable line in \$para: exit 7 and the message, no simulation"
bad 1 "s/idtout = '[^']*'/idtout = 300s/" "idtout = 300s" \
      "Cannot read value for parameter idtout" "error stop nls_read_number: error reading value"
bad 2 "s/idtout = '[^']*'/idtout = '300s/" "idtout = '300s" \
      "Cannot find text for parameter idtout" "error stop nls_read_text: error reading value"
bad 3 "s/idtout = '[^']*'/idtout  '300s'/" "idtout  '300s'" \
      "cannot find assignment for parameter: idtout" "error stop nls_read_assignment: no assignement"
bad 4 "s/idtout = '[^']*'/idtout = '300s'  nosuchpar = 3/" "nosuchpar = 3" \
      "name: nosuchpar" "error stop nls_insert_variable: no parameter"
bad 5 "s/idtout = '[^']*'/idtout = '300s'  ilin = abc/" "ilin = abc" \
      "looking for value of parameter ilin" "error stop nls_next_item: no value found"

echo "=== 6. row 1 on $NP processes: mpirun ends with a status that is not 0"
bad 6 "s/idtout = '[^']*'/idtout = 300s/" "idtout = 300s" \
      "Cannot read value for parameter idtout" "error stop nls_read_number: error reading value" mpi

if [ "$rc" = 0 ]; then
  echo "STR ERRORS CHECK: PASS"
  rm -rf "$SCR"
else
  echo "STR ERRORS CHECK: FAIL (logs in $SCR)"
fi
exit "$rc"

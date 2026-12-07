#!/bin/bash
#------------------------------------------------------------------------
# An STR that shyfem cannot read ends it with an exit status that is not 0:
# 7 where the reader cannot read a line (#378), 33 where the model's
# reading pass refuses a section (#388, #392).
#
# Usage:  ./check_str_errors.sh [NP]   (NP: processes of rows 0, 6, 22, 23; 4)
#
# Before #378 the STR reader (src/utils/generic/nls.f90) ended on every
# error with a bare  stop 'error stop ...': the message, then exit status
# 0 and no simulation.  A script that looks at the exit status took a
# mistyped parameter for a good run.  (The web UI did not: it looks for
# the stop line and for "simulation end".)  The reader now ends through
# error_stop of mod_error_stop: "error stop ROUTINE: TEXT" on stdout and
# exit status 7, the status the tools use for their errors (of the tools
# only shyplot reads with this reader, its parameter file).
#
# The model's own reading pass (nlsh2d and the routines it calls:
# src/shyfem/iostr.f90, rdexta of extra.f90, rdbnds of bnd_admin.f90) had
# the same bare stops for what the reader cannot see: a section that does
# not exist, a $title that is not complete, a section given twice (#388).
# So had ckexta, the check of the $extra nodes against the basin.
# They now end through shympi_abort_internal, as a missing STR or basin
# does (#333): "error stop ROUTINE: TEXT" on stdout and exit status 33.
# The reader keeps its 7: it sits in the generic library, which makes no
# call into the MPI layer (shyadj links that library without it), and it
# also reads shyplot's parameter file, where 7 is the tools' status.  So 7
# says "the reader cannot read this line", 33 "the model refuses this
# set-up".
# The reader of $sedtr (readsed of sedim_admin.f90) took a section that
# switches the sediment module on and gives no grain size: sedgrs has the
# default 0, and the first time step divided by it (SIGFPE in THRESH of
# sedim_util.f90, exit 136, no message that names sedgrs; #392).  It now
# refuses a grain size that is not above 0 when isedi is above 0, with 33.
#
# Each row is a scratch copy of mm_hyd_41.str made by sed in this folder
# (run name of its own, 30 minutes long, without the tilt lines of the
# boundary, which no run on several processes takes; removed at the end
# with anything a run of that name wrote).
#
#   0. the control: the copy as it is, on NP processes (mpirun), exits
#      with 0 and prints "simulation end".  So in the other rows it is the
#      fault that ends the run, and a build that took the fault would run
#      to the end and fail its row.
#
# In every other row but 26 and 27 one fault is put into the copy.  The row first checks
# that its sed applied: the copy holds the changed line once, or differs
# from the control by the lines taken out (or put in) and by nothing else,
# or is the control cut off after a given line.
# The run, under timeout, must
#   - exit with 7 (rows 1 to 5) or 33 (rows 7 to 21, 24 and 25); rows 6,
#     22 and 23: not 0, and not the 124 of timeout,
#   - print the line that names what is wrong,
#   - print "error stop ROUTINE: TEXT" on stdout,
#   - print no "simulation end".
#
# A line the reader cannot read (7):
#   1. idtout = 300s            a text without quotes where a number is read
#   2. idtout = '300s           no closing quote
#   3. idtout  '300s'           no "="
#   4. nosuchpar = 3            a name that is no parameter
#   5. ilin = abc               a name where a value is read
#   6. row 1 on NP processes (mpirun).  shyfem reads the STR before MPI
#      starts: each process reads it itself and stops, and mpirun ends
#      the job at the first one (so not every process gets to print).
#      mpirun must end (no hang) with a status that is not 0.  The status
#      seen is printed (7 with Open MPI 4).
#
# A section the model refuses (33), one stop each:
#   7. $title without its $end                    rdtitl
#   8. $title without the basin line              rdtitl
#   9. $title with one line only                  rdtitl
#  10. $title with no line                        rdtitl
#  11. the file ends after the lines of $title    rdtitl
#  12. a section before $title                    nlsh2d
#  13. a second $end after $para                  nlsh2d
#  14. a section that does not exist ($foo)       nlsh2d
#  15. a section that was removed ($wind)         section_deleted
#  16. $name given twice                          count_sections
#  17. a third item on a line of $extra           rdexta
#  18. $bound1 given twice                        rdbnds
#  19. two texts for boundn                       rdbnds
#  20. $bound without a number                    chkibc
#  21. a node of $extra that is not in the basin  ckexta (the check after
#      the reading, when MPI runs)
#  22. row 14 on NP processes (mpirun), as row 6: every process stops
#      before MPI starts (33 with Open MPI 4).
#  23. row 21 on NP processes (mpirun): the stop comes when MPI runs, so
#      the first process to reach it ends the job (MPI_Abort; 33 with
#      Open MPI 4).  Here the status does not tell the builds apart (the
#      bare stop gave a status that is not 0 either); the message on
#      stdout does.
#
# The sediment module ($sedtr, readsed; #392):
#  24. isedi = 1 and no sedgrs (the default 0)    33, and the line that
#      says how to give the sizes (a quoted list, as the manual had it,
#      is not read as grain sizes and ends here too)
#  25. isedi = 1 and sedgrs = 0.1 0               33: every class is
#      checked, not the first only
#  26. isedi = 1 and sedgrs = 0.1 0.2             runs to the end (exit 0,
#      "simulation end"): the check does not refuse a good section
#  27. isedi = 0 and no sedgrs                    runs to the end: the
#      check is for the module switched on
#
# A run that ends in MPI_Abort (rows 21 and 23) leaves two small
# pmix-gds-shmem files of Open MPI in $TMPDIR, as any such run does.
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

# copy RUN [SED]: RUN.str, the copy of mm_hyd_41.str named RUN, 30 minutes
# long, without the tilt lines (kept as $SCR/RUN.control), then with the
# sed expression SED if given; 1 if the name, the end time or the tilt
# lines of the control are not as wanted
copy() {
  sed -e "s/^        mm_hyd_41\$/        $1/" \
      -e "s/itend = '[^']*'/itend = '2009-01-01::00:30:00'/" \
      -e '/^[[:space:]]*ztilt[[:space:]]*=/d' -e '/^[[:space:]]*ktilt[[:space:]]*=/d' \
      mm_hyd_41.str > "$1.str"
  [ "$(grep -c "^        $1\$" "$1.str")" = 1 ] && [ "$(grep -c "itend = '2009-01-01::00:30:00'" "$1.str")" = 1 ] \
    && ! grep -q 'ztilt\|ktilt' "$1.str" || return 1
  cp "$1.str" "$SCR/$1.control" || return 1
  [ -z "${2:-}" ] || sed -i -e "$2" "$1.str"
}

# proved RUN PROOF: the sed expression of the row applied to RUN.str.
# PROOF is a text that the copy must hold once (and the copy differs from
# the control), or -N:LABEL (N lines of the control are gone, none is
# new), or +N:LABEL (N lines are new, none is gone), or end:TEXT (the
# copy is the control cut off after the line that holds TEXT)
proved() {
  local gone new n="${2%%:*}"
  gone="$(diff "$SCR/$1.control" "$1.str" | grep -c '^<')"
  new="$(diff "$SCR/$1.control" "$1.str" | grep -c '^>')"
  case "$2" in
    -[0-9]*:*) [ "$gone" = "${n#-}" ] && [ "$new" = 0 ] ;;
    +[0-9]*:*) [ "$gone" = 0 ] && [ "$new" = "${n#+}" ] ;;
    end:*)     [ "$gone" -gt 0 ] && [ "$new" = 0 ] && tail -n 1 "$1.str" | grep -qF -- "${2#end:}" \
                 && cmp -s "$1.str" <(head -n "$(wc -l < "$1.str")" "$SCR/$1.control") ;;
    *)         [ "$(grep -cF -- "$2" "$1.str")" = 1 ] && [ "$gone$new" != 00 ] ;;
  esac
}

# bad ROW SED PROOF NAMES MESSAGE [STATUS|mpi]: the copy with the sed
# expression SED must pass proved() with PROOF; its run must exit with
# STATUS (7 if not given; mpi: on NP processes, not 0, not 124) and print
# NAMES (the line that names what is wrong) and MESSAGE on stdout, and no
# "simulation end"
bad() {
  local row="$1" sedex="$2" proof="$3" names="$4" msg="$5" want="${6:-7}"
  local run="${TAG}r$row" log="$SCR/row$row.log" err="$SCR/row$row.err" st why="" badline
  case "$proof" in
    [-+][0-9]*:*) badline="${proof#*:}" ;;
    end:*)        badline="ends at ${proof#end:}" ;;
    *)            badline="$proof" ;;
  esac
  if ! copy "$run" "$sedex" || ! proved "$run" "$proof"; then
    fail "row $row: the sed expressions did not apply to $run.str"; return
  fi
  if [ "$want" = mpi ]; then
    timeout 300 mpirun --oversubscribe -np "$NP" shyfem "$run.str" > "$log" 2> "$err"; st=$?
    [ "$st" != 0 ] && [ "$st" != 124 ] || why="exit $st, want a status that is neither 0 nor 124 (killed by timeout)"
  else
    timeout 300 shyfem "$run.str" > "$log" 2> "$err"; st=$?
    [ "$st" = "$want" ] || why="exit $st, want $want"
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

# good ROW SED PROOF: the copy with the sed expression SED must pass
# proved() with PROOF; its run must exit with 0 and print "simulation end"
good() {
  local row="$1" sedex="$2" proof="$3"
  local run="${TAG}r$row" log="$SCR/row$row.log" err="$SCR/row$row.err" st what
  case "$proof" in
    [-+][0-9]*:*) what="${proof#*:}" ;;
    *)            what="$proof" ;;
  esac
  if ! copy "$run" "$sedex" || ! proved "$run" "$proof"; then
    fail "row $row: the sed expressions did not apply to $run.str"; return
  fi
  timeout 600 shyfem "$run.str" > "$log" 2> "$err"; st=$?
  if [ "$st" = 0 ] && grep -q "simulation end" "$log"; then
    printf '  ok   row %s: %-22s exit 0 and "simulation end"\n' "$row" "$what"
  else
    printf '  FAIL row %s: %-22s exit %s, "simulation end" lines: %s\n' "$row" "$what" "$st" "$(grep -c "simulation end" "$log")"
    echo "       last line on stdout: $(grep -v '^ *$' "$log" | tail -1 | sed 's/^ *//; s/ *$//' | cut -c1-100)"
    echo "       last line on stderr: $(grep -v '^ *$' "$err" | tail -1 | sed 's/^ *//; s/ *$//' | cut -c1-100)"
    fail "row $row ($what)"
  fi
}

echo "=== 0. the control: the copy without a bad line runs to the end on $NP processes"
run="${TAG}r0"
if ! copy "$run"; then
  fail "row 0: the sed expressions did not apply to $run.str"
else
  timeout 600 mpirun --oversubscribe -np "$NP" shyfem "$run.str" > "$SCR/row0.log" 2> "$SCR/row0.err"; st=$?
  if [ "$st" = 0 ] && grep -q "simulation end" "$SCR/row0.log"; then
    echo "  ok   row 0: exit 0 and \"simulation end\""
  else
    echo "  FAIL row 0: exit $st, \"simulation end\" lines: $(grep -c "simulation end" "$SCR/row0.log")"
    echo "       last line on stdout: $(grep -v '^ *$' "$SCR/row0.log" | tail -1 | sed 's/^ *//; s/ *$//' | cut -c1-100)"
    echo "       last line on stderr: $(grep -v '^ *$' "$SCR/row0.err" | tail -1 | sed 's/^ *//; s/ *$//' | cut -c1-100)"
    fail "row 0 (the control run)"
  fi
fi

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

echo "=== 7 to 11. a \$title section that is not complete: exit 33 and the message, no simulation"
T='error in section $title'
bad 7  '/^\$title/,/^\$end/{/^\$end/d}' '-1:$title without $end' \
       "$T" "error stop rdtitl: no end found" 33
bad 8  '/^[[:space:]]*GRID\/MM_coarse_smooth[[:space:]]*$/d' '-1:$title without basin' \
       "$T" "error stop rdtitl: no basin name" 33
bad 9  '/^[[:space:]]*2D sim for Mar Menor[[:space:]]*$/d; /^[[:space:]]*GRID\/MM_coarse_smooth[[:space:]]*$/d' \
       '-2:$title with one line' "$T" "error stop rdtitl: no run name" 33
bad 10 '/^\$title/,/^\$end/{/^\$/!d}' '-3:$title with no line' \
       "$T" "error stop rdtitl: no title" 33
bad 11 '/^[[:space:]]*GRID\/MM_coarse_smooth[[:space:]]*$/q' 'end:GRID/MM_coarse_smooth' \
       "$T" "error stop rdtitl: no section after the title" 33

echo "=== 12 to 16. a section out of place, unknown, removed or given twice: exit 33"
bad 12 's/^\$title/$proj\n$end\n\n$title/' '$proj' \
       'section $title must be first section' "error stop nlsh2d: title is not the first section" 33
bad 13 '/^\$para/,/^\$end/{s/^\$end/$end\n$end/}' '+1:a second $end' \
       'section $end is not allowed on its own' "error stop nlsh2d: end without a section" 33
bad 14 's/^\$para/$foo\n$end\n\n$para/' '$foo' \
       "Cannot handle section : foo" "error stop nlsh2d: no such section" 33
bad 15 's/^\$para/$wind\n$end\n\n$para/' '$wind' \
       "a compatible solution could be: use wind file" "error stop section_deleted: section has been removed" 33
bad 16 's/^\$extra/$name\n$end\n\n$extra/' '+3:$name given twice' \
       "section name - count =" "error stop count_sections: not unique sections" 33

echo "=== 17 to 20. a line of \$extra and a \$bound section the reading pass refuses: exit 33"
bad 17 "s/^\\([[:space:]]*128[[:space:]]*'sea boundary'\\)[[:space:]]*\$/\\1 junk/" "'sea boundary' junk" \
       'read error in section $extra' "error stop rdexta: read error in section extra" 33
bad 18 's/^\$bound2.*/$bound1    ----twice--/' '$bound1    ----twice--' \
       "ibc =" "error stop rdbnds: boundary defined twice" 33
bad 19 "s/^\\([[:space:]]*boundn = 'INPUT\\/river.txt'\\)[[:space:]]*\$/\\1 'x'/" "boundn = 'INPUT/river.txt' 'x'" \
       "Variable not allowed in vector context : boundn" "error stop rdbnds: variable not allowed in vector context" 33
bad 20 's/^\$bound2.*/$bound     ----no number--/' '$bound     ----no number--' \
       "ibc, nbc :" "error stop bnd: ibc out of bounds" 33

echo "=== 21. a node of \$extra that is not in the basin: exit 33"
X="s/^[[:space:]]*128[[:space:]]*'sea boundary'[[:space:]]*\$/        999999  'sea boundary'/"
bad 21 "$X" "999999  'sea boundary'" \
       "section EXTRA : node not found" "error stop ckexta: node not found" 33

echo "=== 22, 23. rows 14 and 21 on $NP processes: mpirun ends with a status that is not 0"
bad 22 's/^\$para/$foo\n$end\n\n$para/' '$foo' \
       "Cannot handle section : foo" "error stop nlsh2d: no such section" mpi
bad 23 "$X" "999999  'sea boundary'" \
       "section EXTRA : node not found" "error stop ckexta: node not found" mpi

echo "=== 24 to 27. \$sedtr: the sediment module on needs grain sizes above 0 (exit 33); with them, or off, the run ends"
bad 24 's/^\$extra/$sedtr\n        isedi = 1\n$end\n\n$extra/' '+4:$sedtr, isedi = 1, no sedgrs' \
       "Give the sizes as numbers without quotes" "error stop readsed: grain size not above 0" 33
bad 25 's/^\$extra/$sedtr\n        isedi = 1\n        sedgrs = 0.1 0\n$end\n\n$extra/' 'sedgrs = 0.1 0' \
       "sedgrs [mm]:" "error stop readsed: grain size not above 0" 33
good 26 's/^\$extra/$sedtr\n        isedi = 1\n        sedgrs = 0.1 0.2\n$end\n\n$extra/' 'sedgrs = 0.1 0.2'
good 27 's/^\$extra/$sedtr\n        isedi = 0\n$end\n\n$extra/' '+4:$sedtr, isedi = 0, no sedgrs'

if [ "$rc" = 0 ]; then
  echo "STR ERRORS CHECK: PASS"
  rm -rf "$SCR"
else
  echo "STR ERRORS CHECK: FAIL (logs in $SCR)"
fi
exit "$rc"

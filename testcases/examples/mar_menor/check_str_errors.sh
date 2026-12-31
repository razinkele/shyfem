#!/bin/bash
#------------------------------------------------------------------------
# An STR that shyfem cannot read ends it with an exit status that is not 0:
# 7 where the reader cannot read a line (#378), 33 where the model's
# reading pass refuses a section (#388, #392) or the set-up that follows
# refuses what the STR asks for (#388).
#
# Usage:  ./check_str_errors.sh [NP]   (NP: processes of rows 0, 6, 22, 23,
#                                       60, 61, 76, 80 and 87; 4)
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
# or is the control cut off after a given line, or differs from the
# control by a given number of lines gone and new, with given texts on the
# new lines.
# The run, under timeout, must
#   - exit with 7 (rows 1 to 5) or 33 (rows 7 to 21, 24, 25, 28 to 59 and
#     62 to 72);
#     rows 6, 22, 23, 60 and 61: not 0, and not the 124 of timeout,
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
# A set-up the model refuses after it has read the STR (33; #388).  These
# checks had the same bare stop: exit status 0, and 1 on several processes
# where MPI was running.  Rows 28 to 54 stop when MPI runs (init_vertical,
# barocl and sp111 come after shympi_init), rows 55 to 59 in the reading
# pass, before it.  One stop each; where two rows show the same lines,
# they are two stops of the routine with one text.  The rows of such stops
# (hsigma, dzreg, nsigma and hlv of adjust_levels; percbd of inibed, where
# the lines of row 71 are printed on the way to the stop of row 72 too)
# cannot tell which of them fired: that each row meets its own stop was
# shown by putting the bare stops back one at a time, not by this script.
#  The levels (adjust_levels but row 28; $levels of the copy: 1 2 3 ... 80):
#  28. $levels that do not ascend                 check_levels: level error
#  29. $levels 1 2 3, shallower than the basin    not enough layers
#  30. nsigma = 5 and no hsigma                   hsigma (zeta levels given)
#  31. nsigma = 1                                 nsigma = 1
#  32. dzreg = 1 with the levels given            dzreg (zeta levels given)
#  33. nsigma = 5, hsigma = 3 (first level is 1)  hsigma (first zeta level)
#  34. sigma levels (-0.2 ... -1) and nsigma = 5  nsigma (sigma levels given)
#  35. one level (100) and nsigma = 5             nlv = 1
#  36. no $levels, hsigma = 3                     dzreg = 0
#  37. no $levels, hsigma = 3, dzreg = 1          nsigma and hsigma
#  38. no $levels, nsigma = 5, dzreg = 1          bsigma and dzreg
#  39. sigma levels and hsigma = 3                dzreg (sigma levels given)
#  40. sigma and zeta levels (-0.5 -1 3 5 80) and nsigma = 5      nsigma
#  41. sigma and zeta levels and dzreg = 1                        dzreg
#  42. sigma and zeta levels and no hsigma                        hsigma
#  43. -0.2 -0.5 -0.8 and hsigma = 3 (no level ascends)           hlv
#  44. -0.5 -0.8 3 5 80 and hsigma = 4 (no -1, no level at hsigma) hlv
#  45. -0.5 -1 2 5 80 and hsigma = 3 (zeta level above hsigma)    hlv
#  46. ilytyp = 9                                 set_last_layer
#  47. hlvmin = 2                                 set_last_layer
#  Values and files:
#  48. ibarcl = 7                                 barocl
#  49. saltin names a file that does not exist    ts_open
#  50. iwtype = 9                                 meteo_set_wind_data
#  51. iwtype = 0 with a wind file                meteo_set_wind_data
#  52. ihtype = 9                                 meteo_set_heat_data
#  53. iheat = 99                                 qflux3d (in the first
#      time step)
#  54. a boundary of one node with ibtyp = 2      sp111
#  Sections ($close, $sedtr):
#  55. $close1 with a name that is none (foo)     rdclos
#  56. $close1 with two values for kref           rdclos
#  57. $close1 with a text for kref               rdclos
#  58. $sedtr with a first grain size of 200 mm   readsed
#  59. $sedtr with three percin for two classes   readsed
#  60. row 55 on NP processes (mpirun), as row 22: every process stops
#      before MPI starts.  (The bare stop gave mpirun the status 0 here.)
#  61. row 54 on NP processes (mpirun): only the process that holds the
#      boundary node meets the stop, when MPI runs, and it ends the job
#      (MPI_Abort; 33 with Open MPI 4).  As in row 23 the status does not
#      tell the builds apart (the bare stop gave 1); the message on
#      stdout does.
#  Found by the review of the first rows, each a stop of its own (62 in
#  the reading pass, 63 to 72 when MPI runs):
#  62. $close1 with two texts for cfile           rdclos (read error)
#  63. $atm with iatm = 1 and no wind file        meteo_set_wind_data (the
#      other stop with the text of row 50)
#  64. $atm with iatm = 1 (ievap is 1)            meteo_set_rain_data
#  65. ibarcl = 4 and no relaxation time for the nudging (no temptau or
#      salttau file, no temptaup or salttaup)     ts_nudge
#  66. isolp = 2                                  qflux3d
#  67. itdrag = 4 (iheat is 1)                    qflux3d
#  68. a wind file of one column                  meteo_set_wind_data
#  69. uvinit names a file that does not exist    init_file_uv
#  70. $close1 with a kin that is not in the basin   ckclos (the one
#      error it keeps, and only for the last section: #410)
#  71. $sedtr with percin = 0.9 0.9 (sum 1.8)     inibed
#  72. $sedtr with percin = 0.6 0.6 -0.2 (sum 1, one below 0)     inibed,
#      its second stop with that text, after the fractions are scaled
#  75. a wind file (FEM file) with a NaN: iff_read_data names the variable,
#      the point and the time (#579; before, a floating point exception, 136)
#  76. row 75 on NP processes (mpirun)
#  77. the wind file ends inside its second record   iff_read_data (0 before)
#  78. another variable in the second record         iff_read_data (0 before)
#  Files that are missing, wrong or cannot be opened (#391, #338; exit 0
#  before, 1 on several processes):
#  79. a wind file that does not exist            iff_init
#  80. row 79 on NP processes (mpirun)
#  81. a wind file that is no forcing file        iff_init
#  82. a boundary level file with four variables  iff_init
#  83. a wind file (FEM file) whose times go back     iff_read_and_interpolate
#  84. its second record has one variable, not two    iff_read_header
#  85. its last time is before the end of the run     iff_time_interpolate
#  86. the .hydro.shy file cannot be opened (a folder has its name)
#      shy_open_output_file
#  87. row 86 on NP processes (mpirun)
#  88. idtoff = -1 and a file that is no offline file   off_read_header
#  The files a stop leaves (#409), on one process:
#  73. the .inf and .ext files of row 53 (a stop in the first time step)
#      are not empty
#  74. the .inf file of row 54 (a stop of the set-up) is not empty
#  shympi_abort_internal ends the run with MPI_Abort, which does not do
#  the clean-up of a stop: what the buffers of the open files held was
#  lost, and both runs left their files empty (0 bytes).  The stop routine
#  now flushes the units of its process first (flush_open_units of
#  src/utils/shympi/mpi_node_internal.f90).  Rows 73 and 74 run nothing:
#  they read the files of rows 53 and 54, which stay until the end.  On
#  several processes only the process that stops flushes its own units: in
#  row 61 another process holds the .inf file, and it stays empty.
# Not covered here, among others: a gotmpa file that is missing (GOTM's own
# stop) still ends with 0, and 1 on several processes.  So do other stops of the model that no row reaches (#388).
#
# A run that ends in MPI_Abort (rows 21, 23, 28 to 54, 61, 63 to 72 and 75 to 88)
# leaves two small pmix-gds-shmem files of Open MPI in $TMPDIR, as any
# such run does.  The runs of this script get a TMPDIR inside its scratch
# folder, which is removed at the end if every row passed.
#
# The rows on NP processes that bad() runs (6, 22, 23, 60, 61, 76, 80 and 87) read the
# stdout of each process from a file of its own: mpirun starts
#   sh -c 'exec shyfem RUN.str > DIR/stdout.$$'
# In the joint stdout that mpirun writes, the output of the other
# processes can stand in the middle of a line.  Row 61, whose message only
# one process prints, failed that way on a right build (#428).  The shell
# makes the files and not an option of mpirun, so the rows do not depend
# on how a version of Open MPI names such files (4.1.6 with
# --output-filename: DIR/JOB/rank.N/stdout).  A process that mpirun stops
# loses what it has not flushed to its file, so the rows rely on the
# flush(6) that the stop routines do before they end the process
# (error_stop_2, shympi_abort_internal).  Row 0 reads the joint stdout.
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
# Open MPI leaves two small pmix-gds-shmem files in $TMPDIR for every run
# that ends in MPI_Abort: the runs get a TMPDIR inside the scratch folder
mkdir "$SCR/tmp" || exit 1
export TMPDIR="$SCR/tmp"
TAG="se$$_"			# the _ ends the PID: the cleanup glob of PID 123 misses PID 1234
cleanup() {
  local f
  for f in "$HERE/${TAG}"*; do
    if [ -d "$f" ]; then rmdir "$f"; elif [ -e "$f" ]; then rm -f "$f"; fi
  done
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
# copy is the control cut off after the line that holds TEXT), or
# G/N:TEXT[|TEXT...] (G lines of the control are gone, N are new, and each
# TEXT is on one new line and no more; a TEXT that ends with $ is the
# whole of that new line)
proved() {
  local gone new n="${2%%:*}" t rest
  gone="$(diff "$SCR/$1.control" "$1.str" | grep -c '^<')"
  new="$(diff "$SCR/$1.control" "$1.str" | grep -c '^>')"
  case "$2" in
    -[0-9]*:*) [ "$gone" = "${n#-}" ] && [ "$new" = 0 ] ;;
    +[0-9]*:*) [ "$gone" = 0 ] && [ "$new" = "${n#+}" ] ;;
    end:*)     [ "$gone" -gt 0 ] && [ "$new" = 0 ] && tail -n 1 "$1.str" | grep -qF -- "${2#end:}" \
                 && cmp -s "$1.str" <(head -n "$(wc -l < "$1.str")" "$SCR/$1.control") ;;
    [0-9]*/[0-9]*:*)
      [ "$gone/$new" = "$n" ] || return 1
      rest="${2#*:}|"
      while [ -n "$rest" ]; do
        t="${rest%%|*}"; rest="${rest#*|}"
        case "$t" in
          *'$') [ "$(diff "$SCR/$1.control" "$1.str" | grep -cxF -- "> ${t%?}")" = 1 ] || return 1 ;;
          *)    [ "$(diff "$SCR/$1.control" "$1.str" | grep '^> ' | grep -cF -- "$t")" = 1 ] || return 1 ;;
        esac
      done ;;
    *)         [ "$(grep -cF -- "$2" "$1.str")" = 1 ] && [ "$gone$new" != 00 ] ;;
  esac
}

# bad ROW SED PROOF NAMES MESSAGE [STATUS|mpi]: the copy with the sed
# expression SED must pass proved() with PROOF; its run must exit with
# STATUS (7 if not given; mpi: on NP processes, not 0, not 124) and print
# NAMES (the line that names what is wrong) and MESSAGE on stdout, and no
# "simulation end".  mpi: the stdout of each process is a file of its own
# (see the header), and the three texts are looked for in those files.
bad() {
  local row="$1" sedex="$2" proof="$3" names="$4" msg="$5" want="${6:-7}"
  local run="${TAG}r$row" log="$SCR/row$row.log" err="$SCR/row$row.err" st why="" badline
  local out="$SCR/row$row.out" f what
  local -a texts=()
  case "$proof" in
    [-+][0-9]*:*) badline="${proof#*:}" ;;
    [0-9]*/[0-9]*:*) badline="$(printf '%s' "${proof#*:}" | sed -e 's/\$|/|/g' -e 's/\$$//' -e 's/ *| */, /g' -e 's/^ *//')" ;;
    end:*)        badline="ends at ${proof#end:}" ;;
    *)            badline="$proof" ;;
  esac
  if ! copy "$run" "$sedex" || ! proved "$run" "$proof"; then
    fail "row $row: the sed expressions did not apply to $run.str"; return
  fi
  if [ "$want" = mpi ]; then
    mkdir "$out" || { fail "row $row: cannot make $out"; return; }
    # $log gets what mpirun itself writes to stdout; the processes write to $out
    timeout 300 mpirun --oversubscribe -np "$NP" \
      sh -c 'exec shyfem "$1" > "$2/stdout.$$"' sh "$run.str" "$out" > "$log" 2> "$err"; st=$?
    [ "$st" != 0 ] && [ "$st" != 124 ] || why="exit $st, want a status that is neither 0 nor 124 (killed by timeout)"
    for f in "$out"/stdout.*; do [ -f "$f" ] && texts+=("$f"); done
    # without a file the three searches below would have nothing to read (grep would take stdin)
    [ -n "$why" ] || [ "${#texts[@]}" -ge 1 ] || why="no process wrote a stdout file of its own in $out"
  else
    timeout 300 shyfem "$run.str" > "$log" 2> "$err"; st=$?
    [ "$st" = "$want" ] || why="exit $st, want $want"
    texts=("$log")
  fi
  [ -n "$why" ] || grep -qF -- "$names" "${texts[@]}" || why="no \"$names\" on stdout"
  [ -n "$why" ] || grep -qF -- "$msg" "${texts[@]}" || why="no \"$msg\" on stdout"
  [ -n "$why" ] || ! grep -q "simulation end" "${texts[@]}" || why="the run printed \"simulation end\""
  if [ -z "$why" ]; then
    printf '  ok   row %s: %-22s exit %s, %s\n' "$row" "$badline" "$st" "$msg"
  else
    printf '  FAIL row %s: %-22s %s\n' "$row" "$badline" "$why"
    for f in ${texts[@]+"${texts[@]}"}; do
      what="on stdout"; [ "$want" != mpi ] || what="of ${f##*/} ($(wc -c < "$f") bytes)"
      echo "       last line $what: $(grep -v '^ *$' "$f" | tail -1 | sed 's/^ *//; s/ *$//' | cut -c1-100)"
    done
    [ "$want" != mpi ] || [ ! -s "$log" ] || echo "       last line of mpirun's own stdout: $(grep -v '^ *$' "$log" | tail -1 | sed 's/^ *//; s/ *$//' | cut -c1-100)"
    echo "       last line on stderr: $(grep -v '^ *$' "$err" | tail -1 | sed 's/^ *//; s/ *$//' | cut -c1-100)"
    fail "row $row ($badline)"
  fi
}

# kept ROW FROM EXT...: the files RUN.EXT of row FROM (RUN is its run
# name) exist and are not empty; reported as row ROW
kept() {
  local row="$1" from="$2" ext f why="" sizes=""
  shift 2
  for ext in "$@"; do
    f="${TAG}r$from.$ext"
    if [ ! -f "$f" ]; then
      why="${why:+$why, }no .$ext file"
    elif [ ! -s "$f" ]; then
      why="${why:+$why, }.$ext is empty"
    else
      sizes="${sizes:+$sizes, }.$ext $(wc -c < "$f") bytes"
    fi
  done
  if [ -z "$why" ]; then
    printf '  ok   row %s: the files of row %s: %s\n' "$row" "$from" "$sizes"
  else
    printf '  FAIL row %s: the files of row %s: %s\n' "$row" "$from" "$why"
    fail "row $row (files of row $from)"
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

echo "=== 28 to 47. levels the set-up refuses (\$levels, nsigma, hsigma, dzreg, ilytyp, hlvmin): exit 33"
LV='^        1 2 3 4 5 6 7 8 9 10 12 15 20 30 40 50 60 70 80$'
NL='/^\$levels/,/^\$end/d'
A='error stop adjust_levels:'
bad 28 "s/$LV/        1 2 3 5 4 6 7 8 9 10 12 15 20 30 40 50 60 70 80/" "1 2 3 5 4 6" \
       "Error in level values for level" "error stop check_levels: level error" 33
bad 29 "s/$LV/        1 2 3/" '1/1:        1 2 3$' \
       "nlv,hlv(nlv),hmax:" "$A not enough layers" 33
bad 30 's/ilin = 1/ilin = 1  nsigma = 5/' "nsigma = 5" \
       "for hybrid levels hsigma must be set" "$A hsigma" 33
bad 31 's/ilin = 1/ilin = 1  nsigma = 1/' "nsigma = 1" \
       "nsigma must be > 1" "$A nsigma = 1" 33
bad 32 's/ilin = 1/ilin = 1  dzreg = 1/' "dzreg = 1" \
       "You cannot give both zeta levels and dzreg" "$A dzreg" 33
bad 33 's/ilin = 1/ilin = 1  nsigma = 5  hsigma = 3/' "nsigma = 5  hsigma = 3" \
       "for hybrid levels first zeta level must be hsigma" "$A hsigma" 33
bad 34 "s/$LV/        -0.2 -0.4 -0.6 -0.8 -1/; s/ilin = 1/ilin = 1  nsigma = 5/" '2/2:        -0.2 -0.4 -0.6 -0.8 -1$|nsigma = 5' \
       "You cannot give both sigma levels and nsigma" "$A nsigma" 33
bad 35 "s/$LV/        100/; s/ilin = 1/ilin = 1  nsigma = 5/" '2/2:        100$|nsigma = 5' \
       "cannot have sigma levels..." "$A nlv = 1" 33
bad 36 "$NL; s/ilin = 1/ilin = 1  hsigma = 3/" '4/1:hsigma = 3' \
       "for hybrid levels dzreg must be > 0" "$A dzreg = 0" 33
bad 37 "$NL; s/ilin = 1/ilin = 1  hsigma = 3  dzreg = 1/" '4/1:hsigma = 3  dzreg = 1' \
       "with hsigma set nsigma must be > 0" "$A nsigma and hsigma" 33
bad 38 "$NL; s/ilin = 1/ilin = 1  nsigma = 5  dzreg = 1/" '4/1:nsigma = 5  dzreg = 1' \
       "with pure sigma layers cannot give dzreg" "$A bsigma and dzreg" 33
bad 39 "s/$LV/        -0.2 -0.4 -0.6 -0.8 -1/; s/ilin = 1/ilin = 1  hsigma = 3/" '2/2:        -0.2 -0.4 -0.6 -0.8 -1$|hsigma = 3' \
       "for hybrid levels dzreg must be > 0" "$A dzreg" 33
bad 40 "s/$LV/        -0.5 -1 3 5 80/; s/ilin = 1/ilin = 1  nsigma = 5/" '2/2:        -0.5 -1 3 5 80$|nsigma = 5' \
       "You cannot give both sigma levels and nsigma" "$A nsigma" 33
bad 41 "s/$LV/        -0.5 -1 3 5 80/; s/ilin = 1/ilin = 1  dzreg = 1/" '2/2:        -0.5 -1 3 5 80$|dzreg = 1' \
       "You cannot give both zeta levels and dzreg" "$A dzreg" 33
bad 42 "s/$LV/        -0.5 -1 3 5 80/" '1/1:        -0.5 -1 3 5 80$' \
       "for hybrid levels hsigma must be set" "$A hsigma" 33
bad 43 "s/$LV/        -0.2 -0.5 -0.8/; s/ilin = 1/ilin = 1  hsigma = 3/" '2/2:        -0.2 -0.5 -0.8$|hsigma = 3' \
       "error in level structure" "$A hlv" 33
bad 44 "s/$LV/        -0.5 -0.8 3 5 80/; s/ilin = 1/ilin = 1  hsigma = 4/" '2/2:        -0.5 -0.8 3 5 80$|hsigma = 4' \
       "error in level structure" "$A hlv" 33
bad 45 "s/$LV/        -0.5 -1 2 5 80/; s/ilin = 1/ilin = 1  hsigma = 3/" '2/2:        -0.5 -1 2 5 80$|hsigma = 3' \
       "error in level structure" "$A hlv" 33
bad 46 's/ilin = 1/ilin = 1  ilytyp = 9/' "ilytyp = 9" \
       "ilytyp = " "error stop set_last_layer: internal error (9)" 33
bad 47 's/ilin = 1/ilin = 1  hlvmin = 2/' "hlvmin = 2" \
       "therefore:  0 <= hlvmin <= 1" "error stop set_last_layer: hlvmin" 33

echo "=== 48 to 54. values and files the set-up refuses: exit 33"
bad 48 's/ibarcl = 3/ibarcl = 7/' "ibarcl = 7" \
       "Value of ibarcl not allowed" "error stop barocl: ibarcl" 33
bad 49 "s/^\\\$name/\$name\n        saltin = 'INPUT\/no_such_salt.dat'/" '+1:saltin, no such file' \
       "file does not exisit: INPUT/no_such_salt.dat" "error stop ts_open: error opening file" 33
bad 50 's/iwtype = 3/iwtype = 9/' "iwtype = 9" \
       "not supported value for iwtype" "error stop meteo_set_wind_data: iwtype" 33
bad 51 's/iwtype = 3/iwtype = 0/' "iwtype = 0" \
       "wind file given but no wind type available" "error stop meteo_set_wind_data: no wind type" 33
bad 52 's/ilin = 1/ilin = 1  ihtype = 9/' "ihtype = 9" \
       "ihtype = " "error stop meteo_set_heat_data: erroneous ihtype" 33
bad 53 's/ilin = 1/ilin = 1  iheat = 99/' "iheat = 99" \
       "iheat = " "error stop qflux3d: value for iheat not allowed" 33
ONE='/^\$bound2/,/^\$end/{s/ibtyp = 3/ibtyp = 2/}'
bad 54 "$ONE" "ibtyp = 2" \
       "One node boundary not allowed" "error stop sp111: one node boundary not allowed" 33

echo "=== 55 to 59. \$close and \$sedtr sections the reading pass refuses: exit 33"
CL='s/^\$extra/$close1\n        kboc = 85\n        foo = 3\n$end\n\n$extra/'
bad 55 "$CL" 'foo = 3' \
       "Not recognized variable name : foo" "error stop rdclos: variable name not recognized" 33
bad 56 's/^\$extra/$close1\n        kboc = 85\n        kref = 1 2\n$end\n\n$extra/' 'kref = 1 2' \
       "Variable not allowed in this context : kref" "error stop rdclos: only kboc and itb take a list of values" 33
bad 57 "s/^\\\$extra/\$close1\n        kboc = 85\n        kref = 'x'\n\$end\n\n\$extra/" "kref = 'x'" \
       "Variable not allowed in this context : kref" "error stop rdclos: only cfile takes a text" 33
bad 58 's/^\$extra/$sedtr\n        isedi = 1\n        sedgrs = 200 300\n$end\n\n$extra/' 'sedgrs = 200 300' \
       "First grainsize class > 10 cm" "error stop readsed: first grain size class too large" 33
bad 59 's/^\$extra/$sedtr\n        isedi = 1\n        sedgrs = 0.1 0.2\n        percin = 0.5 0.3 0.2\n$end\n\n$extra/' 'percin = 0.5 0.3 0.2' \
       "Dimension error for percin" "error stop readsed: dimension error for percin" 33

echo "=== 60, 61. rows 55 and 54 on $NP processes: mpirun ends with a status that is not 0"
bad 60 "$CL" 'foo = 3' \
       "Not recognized variable name : foo" "error stop rdclos: variable name not recognized" mpi
bad 61 "$ONE" "ibtyp = 2" \
       "One node boundary not allowed" "error stop sp111: one node boundary not allowed" mpi

echo "=== 62 to 72. further refusals of the set-up (found by the review of rows 28 to 61): exit 33"
bad 62 "s/^\\\$extra/\$close1\n        kboc = 85\n        cfile = 'a' 'b'\n\$end\n\n\$extra/" "cfile = 'a' 'b'" \
       "Read error in closing section" "error stop rdclos: read error in closing section" 33
ATM='s/^\$extra/$atm\n        iatm = 1\n$end\n\n$extra/'
bad 63 "$ATM; /^[[:space:]]*wind='INPUT\/wind09.txt'[[:space:]]*\$/d" '1/4:        iatm = 1$' \
       "atmosphere-ocean coupling but no wind type" "error stop meteo_set_wind_data: iwtype" 33
bad 64 "$ATM" '+4:$atm with iatm = 1' \
       "but ievap=1 (compute evap internally)" "error stop meteo_set_rain_data: ievap" 33
bad 65 's/ibarcl = 3/ibarcl = 4/' "ibarcl = 4" \
       "nudging requested but no files found" "error stop ts_nudge: no files found for nudging" 33
bad 66 's/ilin = 1/ilin = 1  isolp = 2/' "isolp = 2" \
       "Erroneous value for isolp" "error stop qflux3d: isolp" 33
bad 67 's/ilin = 1/ilin = 1  itdrag = 4/' "itdrag = 4" \
       "Use itdrag = 4 only with iheat = 6 or 8" "error stop qflux3d: itdrag" 33
bad 68 "s/wind='INPUT\/wind09.txt'/wind='INPUT\/rain09.txt'/" "wind='INPUT/rain09.txt'" \
       "no support for nvar =" "error stop meteo_set_wind_data: wind" 33
bad 69 "s/^\\\$name/\$name\n        uvinit = 'INPUT\/no_such_uv.dat'/" '+1:uvinit, no such file' \
       "file name INPUT/no_such_uv.dat" "error stop init_file_uv: open or read" 33
bad 70 's/^\$extra/$close1\n        kboc = 85\n        kin = 999999\n$end\n\n$extra/' 'kin = 999999' \
       "cannot find node:" "error stop ckclos: error in closing section" 33
bad 71 's/^\$extra/$sedtr\n        isedi = 1\n        sedgrs = 0.1 0.2\n        percin = 0.9 0.9\n$end\n\n$extra/' 'percin = 0.9 0.9' \
       "Error in computing the sediment fraction:" "error stop inibed: percbd" 33
bad 72 's/^\$extra/$sedtr\n        isedi = 1\n        sedgrs = 0.1 0.2 0.3\n        percin = 0.6 0.6 -0.2\n$end\n\n$extra/' 'percin = 0.6 0.6 -0.2' \
       "inibed: percentage scaled:" "error stop inibed: percbd" 33

echo "=== 73, 74. the files rows 53 and 54 left are not empty (#409)"
kept 73 53 inf ext
kept 74 54 inf

echo "=== 75 to 78. a wind file with a NaN, cut, or with another variable in its second record (#579)"
for t in 0 3600 7200; do
  printf '%s 3 957839 4 1 2 11\n20090101 0\n2 2 680000. 4160000. 40000. 40000. -999.\n' "$t"
  v=3.; [ "$t" != 3600 ] || v=NaN
  printf 'wind speed [m/s]\n4 1\n3. 3. 3. %s\nwind direction [deg]\n4 1\n270. 270. 270. 270.\n' "$v"
done > "${TAG}w.fem"
WNAN="s/wind='INPUT\/wind09.txt'/wind='${TAG}w.fem'/"
bad 75 "$WNAN" "wind='${TAG}w.fem'" \
       "error reading data record: value is NaN" "error stop iff_read_data: error reading data" 33
bad 76 "$WNAN" "wind='${TAG}w.fem'" \
       "error reading data record: value is NaN" "error stop iff_read_data: error reading data" mpi
sed 's/NaN/3./' "${TAG}w.fem" | head -n 15 > "${TAG}c.fem"
bad 77 "s/wind='INPUT\/wind09.txt'/wind='${TAG}c.fem'/" "wind='${TAG}c.fem'" \
       "error reading data:" "error stop iff_read_data: error reading data" 33
sed -e 's/NaN/3./' -e '13s/.*/salinity/' "${TAG}w.fem" > "${TAG}v.fem"
bad 78 "s/wind='INPUT\/wind09.txt'/wind='${TAG}v.fem'/" "wind='${TAG}v.fem'" \
       "string description has changed for var" "error stop iff_read_data: variable has changed" 33

echo "=== 79 to 88. a file that is missing, wrong or cannot be opened (#391, #338): exit 33"
WIND="s/wind='INPUT\/wind09.txt'/wind='"
bad 79 "${WIND}INPUT\/no_such_wind.dat'/" "wind='INPUT/no_such_wind.dat'" \
       "*** no such file: INPUT/no_such_wind.dat" "error stop iff_init: no such file" 33
bad 80 "${WIND}INPUT\/no_such_wind.dat'/" "wind='INPUT/no_such_wind.dat'" \
       "*** no such file: INPUT/no_such_wind.dat" "error stop iff_init: no such file" mpi
printf 'hello\nworld\n' > "${TAG}j.txt"
bad 81 "${WIND}${TAG}j.txt'/" "wind='${TAG}j.txt'" \
       "*** error in file: ${TAG}j.txt" "error stop iff_init: error in file" 33
bad 82 "s/boundn = 'INPUT\/level_Mar_Menor.dat'/boundn = 'INPUT\/qflux09.txt'/" "boundn = 'INPUT/qflux09.txt'" \
       "file does not contain correct number of variables" "error stop iff_init: wrong number of variables in file" 33
# the good wind file of row 75, with other times or a second record of one variable
sed 's/NaN/3./' "${TAG}w.fem" > "${TAG}g.fem"
sed -e 's/^3600 3 /600 3 /' -e 's/^7200 3 /300 3 /' "${TAG}g.fem" > "${TAG}b.fem"
bad 83 "${WIND}${TAG}b.fem'/" "wind='${TAG}b.fem'" \
       "time record not in increasing sequence" "error stop iff_read_and_interpolate: time not in increasing sequence" 33
{ head -n 9 "${TAG}g.fem"; printf '600 3 957839 4 1 1 11\n'; sed -n '11,15p' "${TAG}g.fem"; } > "${TAG}n.fem"
bad 84 "${WIND}${TAG}n.fem'/" "wind='${TAG}n.fem'" \
       "cannot change number of variables" "error stop iff_read_header: number of variables has changed" 33
sed 's/^3600 3 /600 3 /' "${TAG}g.fem" | head -n 18 > "${TAG}e.fem"
bad 85 "${WIND}${TAG}e.fem'/" "wind='${TAG}e.fem'" \
       "file does not contain needed time value" "error stop iff_time_interpolate: time out of range" 33
for n in 86 87; do
  mkdir "${TAG}r$n.hydro.shy" || fail "row $n: cannot make the folder ${TAG}r$n.hydro.shy"
  [ "$n" = 86 ] && want=33 || want=mpi
  bad $n "s/idtout = '[^']*'/idtout = '300s'/" "idtout = '300s'" \
         "file name: ${TAG}r$n.hydro.shy" "error stop shy_open_output_file: opening file" $want
done
bad 88 "s/ilin = 1/ilin = 1  idtoff = -1/; s/^\\\$name/\$name\n        offlin = '${TAG}j.txt'/" "offlin = '${TAG}j.txt'" \
       "reading offline from file: ${TAG}j.txt" "error stop off_read_header: error reading header" 33

if [ "$rc" = 0 ]; then
  echo "STR ERRORS CHECK: PASS"
  rm -rf "$SCR"
else
  echo "STR ERRORS CHECK: FAIL (logs in $SCR)"
fi
exit "$rc"

#!/bin/bash
#------------------------------------------------------------------------
# The trajectory file of the particles (lgrtrj in $lagrg: one point of
# release per line, yyyy-mm-dd::HH:MM:SS x y; src/shyfem/lagrange_init.f90).
#
# A missing file gave a SIGSEGV; an empty file or a line that cannot be
# read ended the list without a message, and the points after it were not
# released; a text in place of the date took the time of the line before
# (#605). Points of a good file were not released, without a message, if
# their time was later than that of the last line or not the time of a time
# step (#636).
#
# Usage:  ./check_lgr_traj.sh      (serial only: lgrtrj is refused with MPI)
#
# The grid is a channel of 5 x 21 nodes, made in a folder from mktemp under
# ${TMPDIR:-/tmp}; each run is 30 minutes with nbdy = 5 particles per point.
#
#   1. good files with 6 points (as usual; with blank lines, tabs, text
#      after the values and line ends of DOS; with commas and no end of the
#      last line; with a point after 1100 blanks; in a run without date,
#      date = 0, with the times in seconds): the run ends and there are 6
#      releases of 5 particles.
#   2. files that cannot be used: no file, an empty file, a header, a
#      comment at the end, and a third line that is text, has no y, has no x
#      (,,), has a date with slashes, or has a month 13, or in a run without
#      date a line without time (,210,1030): exit code 33, no
#      time step, no release, a message with the name of the file and, if a
#      line is wrong, its number.
#   3. as the text in the third line, but the particles start at 20 minutes
#      (itlanf): stops before the first time step too.
#   4. the steps in which the points are released (idt = 60): the first step
#      at or after the time of the point, in any order of the lines; a point
#      before the start of the particles (itlanf = 600) or after the end of
#      the run is not released.
#
# Needs shyfem and shypre on PATH.
# Exit code 0 (LGR TRAJ CHECK: PASS) or 1 (LGR TRAJ CHECK: FAIL).
#------------------------------------------------------------------------
set -u
rc=0
fail() { echo "LGR TRAJ CHECK FAIL: $*"; rc=1; }
for t in shyfem shypre; do
  command -v "$t" > /dev/null 2>&1 || { echo "LGR TRAJ CHECK FAIL: $t is not on PATH"; exit 1; }
done
SCR="$(mktemp -d "${TMPDIR:-/tmp}/lgrtraj.XXXXXX")" || exit 1
cd "$SCR" || exit 1

awk 'BEGIN{ nx=5; ny=21
  for(j=0;j<ny;j++) for(i=0;i<nx;i++) print 1, j*nx+i+1, 0, i*100, j*100
  for(j=0;j<ny-1;j++) for(i=0;i<nx-1;i++) { a=j*nx+i+1; d=a+nx
    print 2, ++e, 0, 3, a, a+1, d+1, 10; print 2, ++e, 0, 3, a, d+1, d, 10 } }' > chan.grd
shypre -noopti chan.grd > shypre.log 2>&1 < /dev/null \
  || { tail -3 shypre.log; echo "LGR TRAJ CHECK FAIL: shypre stops on the grid"; exit 1; }

for m in 00 05 10 15 20 25; do echo "2009-01-01::00:$m:00 210 1030"; done > good

# run NAME [STR LINE]: a run in the folder NAME with NAME/traj.txt; sets r
# (exit code), steps and rel (releases of 5 particles); date: $DATE
run() {
  cp chan.bas "$1" || return 1
  cat > "$1/t.str" << EOS
\$title
 trajectory file
 t
 chan
\$end
\$para
 itanf = 0  itend = 1800  idt = 60
 date = ${DATE:-20090101}
\$end
\$lagrg
 ilagr = 1
 nbdymax = 1000
 nbdy = 5
 idtl = -1
 lgrtrj = 'traj.txt'
 ${2:-}
\$end
EOS
  ( cd "$1" && timeout 60 shyfem t.str > log 2>&1 < /dev/null ); r=$?
  steps=$(grep -c ' %$' "$1/log")
  rel=$(grep -c 'new particles released: *5 at time' "$1/log")
  return 0
}

# good NAME: the file traj.txt is on stdin
good() {
  mkdir "$1" && cat > "$1/traj.txt" && run "$1" || { fail "$1: no run"; return; }
  if [ "$r" = 0 ] && grep -q "simulation end" "$1/log" && [ "$steps" -ge 30 ] && [ "$rel" = 6 ]
  then echo "  $1: ended, $rel releases"
  else tail -3 "$1/log"; fail "$1: exit $r, $steps lines of time steps (30 or more), $rel releases (6)"; fi
}

# stops NAME LINE [STR LINE]: LINE is the wrong line, 0 if none is named
stops() {
  run "$1" "${3:-}" || { fail "$1: no run"; return; }
  if [ "$r" != 33 ] || [ "$steps" != 0 ] || [ "$rel" != 0 ]; then
    fail "$1: exit $r (33), $steps time steps (0), $rel releases (0)"; return
  fi
  grep -q "trajectory file (lgrtrj): traj.txt" "$1/log" || { fail "$1: the file is not named"; return; }
  n=$(sed -n 's/^ line \([0-9]*\): .*/\1/p' "$1/log")
  [ "${n:-0}" = "$2" ] || { fail "$1: line '${n:-0}' is named, not $2"; return; }
  echo "  $1: stopped as expected$([ "$2" = 0 ] || echo ", line $2")"
}

# third NAME TEXT: the good file with TEXT as line 3
third() { mkdir "$1" && awk -v t="$2" 'NR==3{ print t; next } 1' good > "$1/traj.txt"; }

echo "=== 1. files with 6 points: 6 releases"
good usual < good
awk 'NR==2{ printf "\r\n \t\r\n" } { gsub(" ","\t"); printf "%s\tbuoy 7\r\n", $0 }' good > dos
good dos_tabs_text < dos
awk '{ gsub(" ",","); printf "%s%s", (NR>1 ? "\n" : ""), $0 }' good > commas
good commas_no_end < commas
awk 'NR==2{ printf "%1100s", "" } 1' good > long
good long_line < long
awk '{ print (NR-1)*300, $2, $3 }' good > sec
DATE=0; good seconds < sec; DATE=

echo "=== 2. files that cannot be used: exit 33 before the first time step"
mkdir missing;                                            stops missing 0
mkdir empty; : > empty/traj.txt;                          stops empty 0
mkdir header; { echo "time x y"; cat good; } > header/traj.txt;      stops header 1
mkdir footer; { cat good; echo "# the end"; } > footer/traj.txt;     stops footer 7
third text "bad line here";                               stops text 3
third no_y "2009-01-01::00:10:00 210";                    stops no_y 3
third no_x "2009-01-01::00:10:00,,1030";                  stops no_x 3
third slashes "2009/01/01 210 1030";                      stops slashes 3
third month_13 "2009-13-01::00:10:00 210 1030";           stops month_13 3

DATE=0; mkdir no_time; { cat sec; echo ',210,1030'; } > no_time/traj.txt; stops no_time 7; DATE=

echo "=== 3. the particles start at 20 minutes: stops before the first time step"
third late "bad line here";                               stops late 3 "itlanf = 1200"

# when NAME "TIMES" "STEPS" [STR LINE]: points at TIMES are released at STEPS
when() {
  mkdir "$1" && for t in $2; do echo "2009-01-01::$t 210 1030"; done > "$1/traj.txt" \
    && run "$1" "${4:-}" || { fail "$1: no run"; return; }
  got=$(sed -n 's/.*new particles released: *5 at time: *2009-01-01::\([0-9:]*\).*/\1/p' "$1/log" | xargs)
  if [ "$r" = 0 ] && grep -q "simulation end" "$1/log" && [ "$got" = "$3" ]
  then echo "  $1: released at $got"
  else fail "$1: exit $r, released at '$got', expected '$3'"; fi
}

echo "=== 4. the time steps of the releases"
when not_sorted "00:25:00 00:00:00 00:10:00" "00:00:00 00:10:00 00:25:00"
when off_step "00:00:00 00:10:03 00:10:40 00:29:30" "00:00:00 00:11:00 00:11:00 00:30:00"
when window "00:09:30 00:10:00 00:10:30 00:30:01" "00:10:00 00:11:00" "itlanf = 600"

echo "=================================================================="
if [ "$rc" = 0 ]; then rm -rf "$SCR"; echo "LGR TRAJ CHECK: PASS"
else echo "logs kept in $SCR"; echo "LGR TRAJ CHECK: FAIL"; fi
exit $rc

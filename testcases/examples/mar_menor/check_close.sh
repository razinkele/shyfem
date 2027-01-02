#!/bin/bash
#------------------------------------------------------------------------
# The times of a closing section ($close, list itb = time mode time mode
# ...; src/shyfem/closing.f90): what happens at the end of the list.
#
# A list whose last two entries were times never ended the time step in
# which the last time was reached (#598): the run hung. An entry with the
# time -999 (valid after the next closing or opening) was skipped if it was
# the last one after an entry with a time, or if the section closed in the
# time step in which a time was reached (#633): it never opened again.
#
# Usage:  ./check_close.sh      (serial only: $close is refused with MPI)
#
# The grid is a channel of 3 x 21 nodes, 200 m x 2000 m, made in a folder
# from mktemp under ${TMPDIR:-/tmp}. The water level at one end goes up and
# down with a period of 30 minutes; the section is in the middle. Each run
# is 1 hour in steps of 10 s and must end, with these messages "inlet 1
# closed at" (C) and "inlet 1 opened at" (O):
#
#   1. itb = 600 100 1200 1 (close, open):
#      C 00:10:00, O 00:20:00 and nothing after that.
#   2. itb = 600 100 1200 1 1800 100: C 00:10:00, O 00:20:00, C 00:30:00.
#   3. itb = 0 1 600 100 (open, close): C 00:10:00.
#   4. itb = 0 100 600 807 (close; then close or open by the water level):
#      the last mode stays in force: at least 4 messages, C and O in turn.
#   5. itb = 0 800 -999 7 -999 800 (-999: after the next closing or
#      opening): the last two entries are repeated, as they were before:
#      at least 4 messages, C and O in turn.
#   6. itb = 0 800 -999 7 (close, then open, by the water level): one C,
#      later one O, and nothing after that: the last mode stays in force.
#   7. itb = 600 100 -999 1 1800 100: C 00:10:00, O 00:10:10 (the next
#      step), C 00:30:00.
#   8. itb = 600 100 -999 1: C 00:10:00, O 00:10:10.
#
# Needs shyfem and shypre on PATH.
# Exit code 0 (CLOSE CHECK: PASS) or 1 (CLOSE CHECK: FAIL).
#------------------------------------------------------------------------
set -u
rc=0
fail() { echo "CLOSE CHECK FAIL: $*"; rc=1; }
for t in shyfem shypre; do
  command -v "$t" > /dev/null 2>&1 || { echo "CLOSE CHECK FAIL: $t is not on PATH"; exit 1; }
done
SCR="$(mktemp -d "${TMPDIR:-/tmp}/close.XXXXXX")" || exit 1
cd "$SCR" || exit 1

awk 'BEGIN{ nx=3; ny=21
  for(j=0;j<ny;j++) for(i=0;i<nx;i++) print 1, j*nx+i+1, 0, i*100, j*100
  for(j=0;j<ny-1;j++) for(i=0;i<nx-1;i++) { a=j*nx+i+1; d=a+nx
    print 2, ++e, 0, 3, a, a+1, d+1, 10; print 2, ++e, 0, 3, a, d+1, d, 10 } }' > chan.grd
shypre -noopti chan.grd > shypre.log 2>&1 < /dev/null \
  || { tail -3 shypre.log; echo "CLOSE CHECK FAIL: shypre stops on the grid"; exit 1; }
awk 'BEGIN{ for(t=0;t<=3600;t+=60) printf "%d %.5f\n", t, 0.2*sin(2*3.14159265*t/1800) }' > z.txt

# run ROW ITB: the events of the run in $ev ("C 00:10:00 O 00:20:00 ")
run() {
  local d="r$1" r
  ev=""
  mkdir "$d" && cp chan.bas z.txt "$d" || { fail "row $1: no folder"; return 1; }
  cat > "$d/c.str" << EOS
\$title
 closing test
 c
 chan
\$end
\$para
 itanf = 0  itend = 3600  idt = 10
 date = 20090101
 iclose = 1
\$end
\$bound1
 kbound = 1 2 3
 ibtyp = 1
 boundn = 'z.txt'
\$end
\$close1
 kboc = 31 32 33
 kref = 32  kin = 46  kout = 16
 zdate = 0.05
 dsoft = 0  dwait = 0
 itb = $2
\$end
EOS
  ( cd "$d" && timeout 60 shyfem c.str > log 2>&1 < /dev/null ); r=$?
  ev="$(awk '$1=="inlet" && $2==1 && $4=="at" { sub(/.*::/,"",$5)
        printf "%s %s ", ($3=="closed" ? "C" : "O"), $5 }' "$d/log")"
  if [ "$r" = 124 ]; then fail "row $1: the run hangs (stopped after 60 s), events: $ev"; return 1; fi
  if [ "$r" != 0 ] || ! grep -q "simulation end" "$d/log"; then
    tail -3 "$d/log"; fail "row $1: the run did not end (exit $r)"; return 1
  fi
}

# times ROW ITB EVENTS: the run ends and has exactly these events
times() {
  echo "=== $1. itb = $2"
  run "$1" "$2" || return
  if [ "$ev" = "$3 " ]; then echo "  ended: $ev"
  else fail "row $1: events '$ev', expected '$3'"; fi
}

# turns ROW ITB: the run ends and closes and opens in turn, 4 times or more
turns() {
  echo "=== $1. itb = $2"
  run "$1" "$2" || return
  if echo "$ev" | awk '{ n=NF/2; for(i=1;i<=n;i++) if( $(2*i-1) != (i%2 ? "C" : "O") ) exit 1
       printf "  ended: %d closings and openings in turn\n", n; exit !(n>=4) }'; then :
  else fail "row $1: not 4 or more closings and openings in turn: '$ev'"; fi
}

times 1 "600 100 1200 1"          "C 00:10:00 O 00:20:00"
times 2 "600 100 1200 1 1800 100" "C 00:10:00 O 00:20:00 C 00:30:00"
times 3 "0 1 600 100"             "C 00:10:00"
turns 4 "0 100 600 807"
turns 5 "0 800 -999 7 -999 800"
echo "=== 6. itb = 0 800 -999 7"
if run 6 "0 800 -999 7"; then
  if [ "$(echo "$ev" | awk '{ print NF, $1, $3 }')" = "4 C O" ]; then echo "  ended: $ev"
  else fail "row 6: events '$ev', expected one C and one O"; fi
fi
times 7 "600 100 -999 1 1800 100" "C 00:10:00 O 00:10:10 C 00:30:00"
times 8 "600 100 -999 1"          "C 00:10:00 O 00:10:10"

echo "=================================================================="
if [ "$rc" = 0 ]; then rm -rf "$SCR"; echo "CLOSE CHECK: PASS"
else echo "logs kept in $SCR"; echo "CLOSE CHECK: FAIL"; fi
exit $rc

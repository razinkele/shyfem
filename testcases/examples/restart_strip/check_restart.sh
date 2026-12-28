#!/bin/bash
#------------------------------------------------------------------------
# restart reader gate for a mesh with more nodes than elements
#
# strip.grd is a 2x3-node strip: nkn=6 > nel=4. rst_skip_record (used by
# rstinf and rst2shy) sized its 3d skip buffers (nlv+1)*nel, so the node
# records (saltv/tempv/rhov, wlnv) overran them on such a mesh.
#
#   write : 3d baroclinic run, writes strip_rst.rst (last record)
#   skip  : rstinf reads every record through rst_skip_record
#   diff  : rstinf of two files exits 0 when no record differs and 1 when
#           one does (#332; it exited 0 in both cases): the file against
#           a copy, and against a copy whose first level depth (hlv(1) =
#           2.0, at byte 76: the first value of the record after the 4
#           header records) has its low-order byte changed. The file
#           against itself twice (cat), in both orders, exits 1 with "file
#           N has more records" (it exited 0 with no difference), and an
#           empty file exits 7 (it stopped with SIGFPE, 136). rstinf with
#           an unknown option exits 7 (#332; it exited 0), with -h and
#           --help 0 and the help (--help was an unknown option)
#   conv  : rst2shy (restart + basin file) converts the restart file to
#           .hydro.shy and .ts.shy. rst2shy exits non-zero on an error
#           (#327; it exited 0 before). The gate removes any old
#           strip_rst.*.shy first (the write run makes strip_rst.hydro.shy
#           under the same name), then requires both files to exist and be
#           non-empty, no "error stop" in the log, and the same number of
#           records read as rstinf
#   err   : rst2shy given only the restart file (no basin file) must exit
#           7 with "rst_init: missing files" (it exited 0 before #327)
#   warm  : a second run restarts from the file
#
# The restart reader (RST-4, RST-6 to RST-9 of the 2026-12-15 review).
# These cases run on to the end and the gate fails after them if any did:
#   flgrst  : flgrst = 1000000001 (ids 1 and 10) wants hydro (id 1) and
#             not depth (id 2); read in single precision it became
#             1000000000 and hydro was not wanted (RST-4)
#   v21     : strip_rst.rst with its version set to 21 (bytes 8-11, in the
#             first header record): rstinf and rst2shy exit 7 and shyfem
#             stops with exit 33, all saying "unsupported restart file
#             version"; all read it as version 20 (RST-7). The same with
#             the version set to 2, below the oldest known (shyfem already
#             refused it). rst2shy of strip_rst.rst joined with the version
#             21 file reads that record with the model's reader: it stops
#             with exit 33 (it read it as version 20, exit 0)
#   checkval: rstinf -checkval exits 7; it checked nothing, exit 0 (RST-8)
#   ityrst2 : a file with records at 00:30 and 01:00 read with ityrst = 2
#             for 00:45: the log names 01:00, the record read, as the time
#             used (it named 00:45, RST-9), and the run ends as one that
#             asks for 01:00: rstinf of their restart files finds no
#             difference. Asked for 01:30, past the last record, the log
#             names 01:00, the last record (it named 01:30)
#   tracers : a run with iconz = 2 writes strip_tr2.rst. Read with iconz
#             = 1 it stops with exit 33 and "another number of tracers"
#             (it ended in a Fortran runtime error, a deallocate of
#             conz_aver, RST-6). Read with iconz = 0, with iconz = 1 and
#             flgrst = 111 (tracers not wanted), with iconz = 2, and
#             strip_rst.rst (no tracers) with iconz = 1: each restarts and
#             runs to the end. Files of two records joined with cat, whose
#             tracers change from one record to the next, so that the
#             tracer arrays are sized again: 1 then 2 tracers read with
#             iconz = 2, and 2 then none read with iconz = 1, restart and
#             run to the end (both ended in that runtime error); rst2shy
#             of the 1-then-2 file exits 7 with "another number of
#             tracers" (it ended in that runtime error too, and without
#             it wrote the second record's tracers wrong), and so does
#             rst2shy of a none-then-2 file (it ended with exit 0 and no
#             tracer output). strip_v5.rst is a version 5 record (no tracer
#             section) made of strip_rst.rst's Fortran records: rstinf
#             reads it as version 5 and rst2shy refuses it alone, as a 3d
#             file older than version 10; joined after strip_tr2.rst it
#             makes rst2shy exit 7 with "another number of tracers" (it
#             wrote the version 5 record with the first record's tracers)
#
# The overrun only faults reliably in a bounds-checked build:
#   PATH=/usr/bin:$PATH make fem BOUNDS=true
#------------------------------------------------------------------------
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"; cd "$HERE"
BIN="$(cd "$HERE/../../.." && pwd)/bin"
export PATH=$BIN:/usr/bin:$PATH

step() {  # name, log, command...
  local name=$1 log=$2; shift 2
  if timeout 300 "$@" > "$log" 2>&1 && ! grep -q "Fortran runtime error" "$log"; then
    echo "ok   $name"
  else
    echo "FAIL $name (see $log)"; grep -m1 "Fortran runtime error" "$log"; exit 1
  fi
}

step shypre  shypre.log  shypre strip.grd
step write   write.log   shyfem strip_rst.str
step rstinf  rstinf.log  rstinf strip_rst.rst
off=76
{ [ "$(od -An -tu4 -j72 -N4 strip_rst.rst | tr -d ' ')" = 12 ] \
  && [ "$(od -An -tx1 -j$off -N4 strip_rst.rst | tr -d ' ')" = 00000040 ]; } \
  || { echo "FAIL rstinf diff: strip_rst.rst has no hlv(1) = 2.0 at byte $off"; exit 1; }
rm -f strip_same.rst strip_diff.rst rstinf_same.log rstinf_diff.log
cp strip_rst.rst strip_same.rst && cp strip_rst.rst strip_diff.rst \
  && printf '\001' | dd of=strip_diff.rst bs=1 seek=$off count=1 conv=notrunc 2> /dev/null \
  || { echo "FAIL rstinf diff: cannot make the copies"; exit 1; }
timeout 300 rstinf strip_rst.rst strip_same.rst > rstinf_same.log 2>&1; rc=$?
{ [ "$rc" -eq 0 ] && grep -q 'Differences found: *0$' rstinf_same.log; } \
  || { echo "FAIL rstinf diff of a copy: exit $rc (want 0 + Differences found: 0)"; exit 1; }
timeout 300 rstinf strip_rst.rst strip_diff.rst > rstinf_diff.log 2>&1; rc=$?
{ [ "$rc" -eq 1 ] && grep -q 'records are different: hlv ' rstinf_diff.log \
  && grep -q 'Differences found: *1$' rstinf_diff.log; } \
  || { echo "FAIL rstinf diff of a changed copy: exit $rc (want 1 + hlv differs, Differences found: 1)"; exit 1; }
echo "ok   rstinf diff exits 0 for a copy, $rc for a copy with one byte changed"
rm -f strip_two.rst strip_empty.rst rstinf_more12.log rstinf_more21.log rstinf_empty.log
cat strip_rst.rst strip_rst.rst > strip_two.rst && : > strip_empty.rst \
  || { echo "FAIL rstinf diff: cannot make the two-record and empty files"; exit 1; }
for o in 12 21; do
  if [ $o = 12 ]; then a=strip_rst.rst; b=strip_two.rst; m='file 2 has more records than file 1'
  else a=strip_two.rst; b=strip_rst.rst; m='file 1 has more records than file 2'; fi
  timeout 300 rstinf $a $b > rstinf_more$o.log 2>&1; rc=$?
  { [ "$rc" -eq 1 ] && grep -q "$m" rstinf_more$o.log \
    && grep -q 'Differences found: *1$' rstinf_more$o.log; } \
    || { echo "FAIL rstinf $a $b: exit $rc (want 1 + '$m', Differences found: 1)"; exit 1; }
done
timeout 300 rstinf strip_empty.rst strip_rst.rst > rstinf_empty.log 2>&1; rc_e=$?
{ [ "$rc_e" -eq 7 ] && grep -q 'error stop rst_diff: no data in file' rstinf_empty.log; } \
  || { echo "FAIL rstinf of an empty file: exit $rc_e (want 7 + rst_diff: no data in file)"; exit 1; }
echo "ok   rstinf diff exits $rc for one record against two (both orders), $rc_e for an empty file"
rm -f rstinf_bogus.log rstinf_help.log
timeout 300 rstinf --bogus strip_rst.rst > rstinf_bogus.log 2>&1; rc=$?
{ [ "$rc" -eq 7 ] && grep -q -- 'no such option: -bogus' rstinf_bogus.log; } \
  || { echo "FAIL rstinf --bogus: exit $rc (want 7 + no such option: -bogus)"; exit 1; }
for h in -h --help; do
  timeout 300 rstinf $h > rstinf_help.log 2>&1; rc_h=$?
  { [ "$rc_h" -eq 0 ] && grep -q 'Usage: rstinf' rstinf_help.log \
    && ! grep -q 'no such option' rstinf_help.log; } \
    || { echo "FAIL rstinf $h: exit $rc_h (want 0 + Usage: rstinf, no 'no such option')"; exit 1; }
done
echo "ok   rstinf --bogus exits $rc, rstinf -h and --help exit $rc_h"
rm -f strip_rst.hydro.shy strip_rst.ts.shy
step rst2shy rst2shy.log rst2shy strip_rst.rst strip.bas
nrec() { sed -n 's/.*Number of records read: *\([0-9][0-9]*\).*/\1/p' "$1" | tail -1; }
! grep -qi "error stop" rst2shy.log \
  || { echo "FAIL rst2shy: $(grep -i -m1 'error stop' rst2shy.log)"; exit 1; }
for f in strip_rst.hydro.shy strip_rst.ts.shy; do
  [ -s "$f" ] || { echo "FAIL rst2shy: $f missing or empty (see rst2shy.log)"; exit 1; }
done
n_inf=$(nrec rstinf.log); n_shy=$(nrec rst2shy.log)
{ [ -n "$n_shy" ] && [ "$n_shy" -ge 1 ] && [ "$n_shy" = "$n_inf" ]; } \
  || { echo "FAIL rst2shy: records read ${n_shy:-none}, rstinf read ${n_inf:-none}"; exit 1; }
echo "ok   rst2shy converted $n_shy record(s) to .hydro.shy and .ts.shy"
rm -f rst2shy_err.log
timeout 300 rst2shy strip_rst.rst > rst2shy_err.log 2>&1; rc=$?
{ [ "$rc" -eq 7 ] && grep -q "rst_init: missing files" rst2shy_err.log; } \
  || { echo "FAIL rst2shy without a basin file: exit $rc (want 7 + rst_init: missing files)"; exit 1; }
echo "ok   rst2shy without a basin file exits $rc"
step warm    warm.log    shyfem strip_warm.str
grep -q "A restart has been performed" warm.log \
  || { echo "FAIL warm: no restart performed"; exit 1; }

rc=0
NOCORE=""
# no core files from the runs that are meant to fail; a hard core limit
# of 0 cannot be raised to 1, so the wrapper is used only where it works
if command -v prlimit > /dev/null && prlimit --core=1:1 true > /dev/null 2>&1; then
  NOCORE="prlimit --core=1:1"
fi
# expect NAME WANT PATTERN CMD...: CMD exits WANT, its output holds the
# fixed string PATTERN ("" for none), and no Fortran runtime error
expect() {
  local name=$1 want=$2 pat=$3 st why=""; shift 3
  timeout 300 $NOCORE "$@" > "$name.log" 2>&1; st=$?
  [ "$st" -eq "$want" ] || why="exit $st, want $want"
  if [ -z "$why" ] && [ -n "$pat" ] && ! grep -qF -- "$pat" "$name.log"; then
    why="no \"$pat\""
  fi
  if [ -z "$why" ] && grep -q "Fortran runtime error" "$name.log"; then
    why="$(grep -m1 "Fortran runtime error" "$name.log")"
  fi
  if [ -z "$why" ]; then
    echo "ok   $name: exit $st${pat:+, \"$pat\"}"
  else
    echo "FAIL $name: $why (see $name.log)"
    grep -m1 -E "Fortran runtime error|error stop|unsupported" "$name.log" | sed 's/^ */       /'
    rc=1
  fi
}
# check NAME OK TEXT: prints ok or FAIL NAME: TEXT, as OK is 0 or not
check() { if [ "$2" -eq 0 ]; then echo "ok   $1: $3"; else echo "FAIL $1: $3"; rc=1; fi; }
# mkstr BASE NAME RST [PARAM...]: BASE as NAME.str, with the run name NAME,
# the restart file RST and each PARAM added at the top of $para
mkstr() {
  local base=$1 name=$2 rst=$3 add; shift 3
  add="$(IFS=';'; echo "$*")"
  sed -e "3s/.*/        $name/" -e "s/'strip_rst.rst'/'$rst'/" "$base" \
    | awk -v add="$add" '{ print }
        $0 == "$para" && add != "" { n = split(add, a, ";"); for (i = 1; i <= n; i++) print "        " a[i] }' \
    > "$name.str"
}
# wanted LOG ID: the restart table of LOG says whether id ID is wanted (T/F)
wanted() { awk -v id="$2" '/id bwant bavail buse/ { t = 1; next } t && $1 == id { print $2; exit }' "$1"; }

rm -f strip_flg.* strip_v21.* strip_v21later.* strip_rv21.* strip_v2.* strip_rv2.* strip_v5.* strip_rst3.* strip_r45.* strip_r60.* strip_r90.* strip_tr*.*

# RST-4
mkstr strip_warm.str strip_flg strip_rst.rst "flgrst = 1000000001"
expect flgrst 0 "A restart has been performed" shyfem strip_flg.str
w="$(wanted flgrst.log 1) $(wanted flgrst.log 2) $(wanted flgrst.log 10)"
[ "$w" = "T F T" ]; check flgrst_ids $? "ids 1, 2, 10 wanted: $w (want T F T)"

# RST-7
cp strip_rst.rst strip_v21.rst
if [ "$(od -An -tu4 -N4 strip_rst.rst | tr -d ' ')" = 12 ] \
   && [ "$(od -An -tu4 -j8 -N4 strip_rst.rst | tr -d ' ')" = 20 ]; then
  printf '\025\000\000\000' | dd of=strip_v21.rst bs=1 seek=8 count=4 conv=notrunc 2> /dev/null
  v="$(od -An -tu4 -j8 -N4 strip_v21.rst | tr -d ' ')"
  [ "$v" = 21 ]; check v21_file $? "strip_v21.rst has version $v (want 21)"
  expect v21_rstinf 7 "unsupported restart file version" rstinf strip_v21.rst
  expect v21_rst2shy 7 "unsupported restart file version" rst2shy strip_v21.rst strip.bas
  mkstr strip_warm.str strip_rv21 strip_v21.rst
  expect v21_shyfem 33 "unsupported restart file version" shyfem strip_rv21.str
  cp strip_rst.rst strip_v2.rst
  printf '\002\000\000\000' | dd of=strip_v2.rst bs=1 seek=8 count=4 conv=notrunc 2> /dev/null
  v="$(od -An -tu4 -j8 -N4 strip_v2.rst | tr -d ' ')"
  [ "$v" = 2 ]; check v2_file $? "strip_v2.rst has version $v (want 2)"
  expect v2_rstinf 7 "unsupported restart file version" rstinf strip_v2.rst
  expect v2_rst2shy 7 "unsupported restart file version" rst2shy strip_v2.rst strip.bas
  mkstr strip_warm.str strip_rv2 strip_v2.rst
  expect v2_shyfem 33 "unsupported restart file version" shyfem strip_rv2.str
else
  check v21_file 1 "strip_rst.rst does not start with a 12-byte header record of version 20"
fi

# RST-8
expect checkval 7 "-checkval is not implemented" rstinf -checkval strip_rst.rst

# RST-9
mkstr strip_rst.str strip_rst3 none
sed -i "s/idtrst = -1/idtrst = '1800s'/" strip_rst3.str
expect ityrst2_write 0 "" shyfem strip_rst3.str
timeout 300 rstinf strip_rst3.rst > strip_rst3.inf.log 2>&1
# the record lines of rstinf: record number, time, date
nrecat() { awk -v d="$1" '$1 ~ /^[0-9]+$/ && $NF == d { n++ } END { print n + 0 }' strip_rst3.inf.log; }
n30=$(nrecat 2009-01-01::00:30:00); n45=$(nrecat 2009-01-01::00:45:00); n60=$(nrecat 2009-01-01::01:00:00)
[ "$n30 $n45 $n60" = "1 0 1" ]; check ityrst2_records $? "records at 00:30, 00:45, 01:00: $n30 $n45 $n60 (want 1 0 1)"
for t in 45:00 60:00 90:00; do
  r=strip_r${t%:00}; at="2009-01-01::00:$t"
  [ $t = 60:00 ] && at="2009-01-01::01:00:00"; [ $t = 90:00 ] && at="2009-01-01::01:30:00"
  mkstr strip_warm.str $r strip_rst3.rst "ityrst = 2" "idtrst = -1"
  sed -i "s/itrst = -1/itrst = '$at'/" $r.str
  expect ityrst2_$r 0 "A restart has been performed" shyfem $r.str
done
grep -qE "used restart time = +2009-01-01::01:00:00" ityrst2_strip_r45.log
check ityrst2_used $? "asked for 00:45: the log gives $(grep -m1 'used restart time' ityrst2_strip_r45.log | sed 's/.*= *//') as the time used (want 2009-01-01::01:00:00)"
grep -qE "used restart time = +2009-01-01::01:00:00" ityrst2_strip_r90.log
check ityrst2_used_eof $? "asked for 01:30: the log gives $(grep -m1 'used restart time' ityrst2_strip_r90.log | sed 's/.*= *//') as the time used (want 2009-01-01::01:00:00)"
expect ityrst2_same 0 "" rstinf strip_r45.rst strip_r60.rst
grep -qE "Differences found: +0$" ityrst2_same.log
check ityrst2_same_records $? "the restart files of the runs asking for 00:45 and 01:00 do not differ"

# RST-6
mkstr strip_rst.str strip_tr2 none "iconz = 2"
expect tracers_write 0 "" shyfem strip_tr2.str
mkstr strip_warm.str strip_tr1 strip_tr2.rst "iconz = 1"
expect tracers_2_read_1 33 "another number of tracers" shyfem strip_tr1.str
mkstr strip_warm.str strip_tr0 strip_tr2.rst
expect tracers_2_read_0 0 "A restart has been performed" shyfem strip_tr0.str
mkstr strip_warm.str strip_trflg strip_tr2.rst "iconz = 1" "flgrst = 111"
expect tracers_2_unwanted_1 0 "A restart has been performed" shyfem strip_trflg.str
mkstr strip_warm.str strip_trsame strip_tr2.rst "iconz = 2"
expect tracers_2_read_2 0 "A restart has been performed" shyfem strip_trsame.str
mkstr strip_warm.str strip_trnone strip_rst.rst "iconz = 1"
expect tracers_0_read_1 0 "A restart has been performed" shyfem strip_trnone.str
mkstr strip_rst.str strip_tr1w none "iconz = 1"
expect tracers_write_1 0 "" shyfem strip_tr1w.str
cat strip_tr1w.rst strip_tr2.rst > strip_tr12.rst && cat strip_tr2.rst strip_rst.rst > strip_tr20.rst
cat strip_rst.rst strip_tr2.rst > strip_tr02.rst
mkstr strip_warm.str strip_trcat12 strip_tr12.rst "iconz = 2"
expect tracers_1_then_2_read_2 0 "A restart has been performed" shyfem strip_trcat12.str
mkstr strip_warm.str strip_trcat20 strip_tr20.rst "iconz = 1"
expect tracers_2_then_0_read_1 0 "A restart has been performed" shyfem strip_trcat20.str
expect tracers_1_then_2_rst2shy 7 "another number of tracers" rst2shy strip_tr12.rst strip.bas
expect tracers_0_then_2_rst2shy 7 "another number of tracers" rst2shy strip_tr02.rst strip.bas
# a version 5 record: the header (time 3600 s, no date before version 9),
# nkn/nel/nlv, no vertical records (version 10), the five hydro arrays,
# hm3v, ibarcl and salt/temp/rho: records 0, 3, 7-11 and 19-23 of the
# version 20 record, whose 12-18 are the hydro arrays version 20 adds
python3 -I - strip_rst.rst strip_v5.rst << 'MKV5'
import struct, sys
data = open(sys.argv[1], 'rb').read()
recs = []; p = 0
while p < len(data):
    n = struct.unpack('<i', data[p:p+4])[0]
    recs.append(data[p+4:p+4+n]); p += 8 + n
_, nvers, nrec = struct.unpack('<3i', recs[0])
if nvers != 20 or len(recs) < 24 or struct.unpack('<i', recs[20])[0] != 1:
    sys.exit("not the version 20 record with ibarcl = 1 this expects")
out = [struct.pack('<3i', 3600, 5, nrec)]
out += [recs[i] for i in (3, 7, 8, 9, 10, 11, 19, 20, 21, 22, 23)]
with open(sys.argv[2], 'wb') as f:
    for b in out:
        f.write(struct.pack('<i', len(b)) + b + struct.pack('<i', len(b)))
MKV5
check v5_file $? "strip_v5.rst written"
expect v5_rstinf 0 "" rstinf strip_v5.rst
v="$(awk '/^version nrec/ { getline; print $1, $6; exit }' v5_rstinf.log)"
[ "$v" = "5 111" ]; check v5_version $? "rstinf gives version and iflag: $v (want 5 111)"
expect v5_rst2shy 7 "3d file older than version 10" rst2shy strip_v5.rst strip.bas
cat strip_tr2.rst strip_v5.rst > strip_tr2v5.rst
expect tracers_2_then_v5_rst2shy 7 "another number of tracers" rst2shy strip_tr2v5.rst strip.bas
cat strip_rst.rst strip_v21.rst > strip_v21later.rst
expect v21_later_rst2shy 33 "unsupported restart file version" rst2shy strip_v21later.rst strip.bas

[ "$rc" -eq 0 ] || { echo "FAIL: the restart reader cases above"; exit 1; }
echo "PASS: restart written, skipped, converted and re-read on an nkn > nel mesh"

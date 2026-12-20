#!/bin/bash
#------------------------------------------------------------------------
# check_shympi_debug compares every time record of two debug files and its
# exit status says what it found.
#
# shyfem -debout (with itmdbg/idtdbg in the STR) writes the model state to
# a debug file (module shympi_debug, src/utils/shympi/mpi_debug.f90): each
# time record is the time, then for each variable [nh,nv,type], its name
# (256 characters) and its values, and [0,0,0] at the end of the time
# record.  check_shympi_debug A B compares two such files.  It took the
# [0,0,0] of the first time record for the end of the files: it compared
# that record only and exited 0, also when that record differed (the jump
# skipped the count of differing time records that sets its exit status).
# A file with fewer time records than the other gave no error, and its
# error stops (another size, type or name of a variable, another time, a
# time record that ends early in one file) ended with exit 0 too.
#
# A NaN against a number counted as equal in a build without floating
# point traps (|a-b| > maxdiff is false for a NaN), and in the default
# build, which traps invalid operations, the comparer died of SIGFPE
# (exit 136); so did the same infinity in both files (Inf - Inf), a
# signalling NaN (it traps when it is converted, compared or written) and
# two numbers whose difference overflows.
#
# The script writes small debug files with python3, in the layout of
# mpi_debug.f90 (3 time records; variables ipv and ipev, which the
# comparer needs to number nodes and elements, two reals, zenv and zov,
# and a 3D double precision variable), and asserts:
#   the file and a copy: exit 0, "time records read: 3", 0 differences
#   a value changed in time record 1 (double), 2 (real) or 3 (double):
#     exit 1 and the variable named (the comparer stops at that record)
#   zov changed in time records 1 and 2, where the comparer skips it
#     (handle_exception): exit 0, "ignoring zov in time record 2", and it
#     reads on: "time records read: 3", 0 differences; zov changed in time
#     record 3: exit 1
#   with -nostop, a value changed in time records 1 and 3: exit 1,
#     "time records read: 3", 2 differences
#   a file with 2 time records against one with 3, both orders: exit 7
#   time record 3 without its last variable, both orders: exit 7
#   time record 2 at another time: exit 7
#   one file alone (check_shympi_debug A): exit 0, "time records read: 3"
#   a NaN against a number, in time record 2 of a double (tempv) or a real
#     (zenv) variable, both orders: exit 1, the variable named and
#     "maximum difference: Infinity"; also with -maxdiff 1000, with -nostop
#     (1 difference) and with -summary -nostop ("nerr,maxerr: 1 Infinity")
#   the same NaN in both files, double or real: exit 0, 0 differences, and
#     for the double one the note "NaN in both files: tempv in time record
#     2, values: 1"; with a number changed next to the NaN: exit 1 and
#     "maximum difference: 0.25"
#   +Infinity against a number, against -Infinity or against a NaN: exit
#     1; the same infinity in both files, double or real: exit 0
#   a signalling NaN against a number, double or real: exit 1; a
#     signalling NaN in both files, or against a quiet NaN: exit 0
#   1.7e308 against -1.7e308 (the difference overflows): exit 1 and
#     "maximum difference: Infinity"
#   -maxdiff Inf or NaN (it hid a NaN, or every difference): exit 7
#   one file with -dump VAR (it stopped with "Unit number is negative" on
#     every file): exit 0 and dump.txt with VAR in the 3 time records,
#     for a double (tempv), a real (zenv) and an integer (ipv) variable
#     and for a signalling NaN in a double and in a real variable
#   an integer variable that differs (its listing, i_info, never set its
#     counter and its node/element switch: the default build listed no
#     value): the node header and the line of node 13 (ipv), the element
#     header and the line of element 21 (ipev), and of 24 differing values
#     of a 3D variable (iwork) the first 20 lines, the 20th that of i 20
#   -summary (it printed the line of a time record at the start of the
#     next one, so never for the record the comparer stops after):
#     "nerr,maxerr: 1 0.25" for a change in time record 1 and in time
#     record 3; with -nostop and changes in time records 1 and 3, 2 such
#     lines; the file and a copy: no such line
#   files that start with a header (time -1) holding ipv and ipev, as
#     shyfem writes them: the file and a copy: exit 0, "time records read:
#     4"; a change in time record 3: exit 1 and the line of node 13; a run
#     restarted at time record 2 against the whole run: exit 7 (time
#     mismatch)
#   -balance (it read unit 1 instead of the first file, for which gfortran
#     opened an empty file fort.1, and so stopped with "no header found"; it
#     also cleared the node numbers read from the headers, and skipped zov
#     in the second time record compared): the file and a copy: exit 0,
#     "time records read: 4"; the restarted run against the whole run, both
#     orders: exit 0, "starting time found 1 120.0", "time records read:
#     3"; a change in time record 3, both orders: exit 1 and the line of
#     node 13; zov changed in time record 2, the first compared: exit 0,
#     "ignoring zov in time record 2"; zov changed in time record 3: exit
#     1; a restarted run whose first time is not in the other file: exit 7;
#     another ipv in the header, one with 5 nodes, one with only the first
#     3 (both orders; any() compared 3 values and found them equal),
#     another ipev, or a header without ipv or without ipev, both orders
#     (it took them from the other header): exit 7 ("headers are
#     different"); a file without a header, either one: exit 7; no fort.*
#     file in the work folder; the rest of the header (it compared ipv
#     and ipev only): another xgv, both orders: exit 1 and the line of
#     node 12; a header without xgv, both orders: exit 7; a file that ends
#     a time record early, both orders: exit 7 (-balance aligns the start
#     only); a run read from a restart file, whose first time record holds
#     other values of the old time level (utlov, uov), against the
#     continuous run, both orders: exit 0, "ignoring utlov in time record
#     2"; with tempv changed in that record: exit 1, tempv listed only;
#     with utlov changed in the next one: exit 1 there; the same first
#     record without skipped time records: exit 1
#   a variable of 5 values, neither the 4 nodes nor the 3 elements, that
#     differs, double, real or integer: exit 7, and the error stop names
#     the listing that stops (the double one, d_info, said r_info)
#   -verbose (it put every variable under "differences found reading", with
#     an empty listing when the variable did not differ, and so stopped
#     with exit 7 on identical files at a variable of 5 values): the file
#     and a copy: exit 0, no such line, and the line of ipv in each of the
#     3 time records; a change in time record 1: exit 1 and such a line
#     for tempv only, also with -nodiff; identical files with a variable
#     of 5 values: exit 0
#
# Usage:  ./check_debug_compare.sh
# Needs check_shympi_debug and python3 on PATH (it checks the binary found
# on PATH).  Works in a folder from mktemp -d under ${TMPDIR:-/tmp},
# removed on success and kept on failure.
# PASS line: "DEBUG COMPARE CHECK: PASS"
#------------------------------------------------------------------------
for t in check_shympi_debug python3; do
  command -v "$t" > /dev/null 2>&1 || { echo "DEBUG COMPARE CHECK: FAIL ($t is not on PATH)"; exit 1; }
done
WORK="$(mktemp -d "${TMPDIR:-/tmp}/debug_compare.XXXXXX")" || exit 1

python3 - "$WORK" << 'PYEOF' || { echo "DEBUG COMPARE CHECK: FAIL (cannot write the debug files, kept in $WORK)"; exit 1; }
import os
import struct
import sys

work = sys.argv[1]


def rec(f, payload):
    # one Fortran unformatted sequential record: length, data, length
    n = struct.pack("<i", len(payload))
    f.write(n + payload + n)


def var(f, name, vtype, nh, nv, values):
    rec(f, struct.pack("<3i", nh, nv, vtype))
    rec(f, name.ljust(256).encode("ascii"))
    code = "<" + {1: "i", 2: "f", 3: "d"}[vtype]
    # a value given as bytes goes in as it is: a signalling NaN, which
    # struct would turn into a quiet one
    rec(f, b"".join(v if isinstance(v, bytes) else struct.pack(code, v) for v in values))


def write(name, ntime=3, change=(), drop_last_in=0, time_moved_in=0, setv=()):
    # setv: (time record, variable, index, value) put in that place
    with open(os.path.join(work, name), "wb") as f:
        for it in range(1, ntime + 1):
            dtime = 60.0 * it + (1.0 if it == time_moved_in else 0.0)
            zenv = [0.01 * it * k for k in range(1, 5)]
            zov = [0.02 * it * k for k in range(1, 5)]
            tempv = [10.0 + it + 0.1 * k for k in range(8)]  # nv = 2 levels, nh = 4 nodes
            ipv = [11, 12, 13, 14]
            ipev = [21, 22, 23]
            iwork = [100 * it + k for k in range(24)]  # nv = 6 levels, nh = 4 nodes
            if (it, "zenv") in change:
                zenv[2] += 0.5
            if (it, "zov") in change:
                zov[0] += 1.0
            if (it, "tempv") in change:
                tempv[5] += 0.25
            for t, v, i, value in setv:
                if t == it:
                    {"zenv": zenv, "tempv": tempv, "ipv": ipv, "ipev": ipev, "iwork": iwork}[v][i] = value
            rec(f, struct.pack("<d", dtime))
            var(f, "ipv", 1, 4, 1, ipv)
            var(f, "ipev", 1, 3, 1, ipev)
            var(f, "zenv", 2, 4, 1, zenv)
            var(f, "zov", 2, 4, 1, zov)
            var(f, "iwork", 1, 4, 6, iwork)
            if it != drop_last_in:
                var(f, "tempv", 3, 4, 2, tempv)
            rec(f, struct.pack("<3i", 0, 0, 0))


write("a.dbg")
write("copy.dbg")
write("t1.dbg", change=[(1, "tempv")])
write("t2.dbg", change=[(2, "zenv")])
write("t3.dbg", change=[(3, "tempv")])
write("t13.dbg", change=[(1, "tempv"), (3, "tempv")])
write("z12.dbg", change=[(1, "zov"), (2, "zov")])
write("z3.dbg", change=[(3, "zov")])
write("short.dbg", ntime=2)
write("cut.dbg", drop_last_in=3)
write("moved.dbg", time_moved_in=2)
write("ipv1.dbg", setv=[(1, "ipv", 2, 99)])  # node 13 in time record 1
write("ipev2.dbg", setv=[(2, "ipev", 0, 77)])  # element 21 in time record 2
write("iw1.dbg", setv=[(1, "iwork", k, 1000 + k) for k in range(24)])  # all 24
nan = float("nan")
inf = float("inf")
for n in ("nan_t2.dbg", "nan_t2b.dbg"):
    write(n, setv=[(2, "tempv", 5, nan)])
write("nan_t2c.dbg", setv=[(2, "tempv", 5, nan), (2, "tempv", 3, 12.55)])  # 12.3 there
for n in ("nan_z2.dbg", "nan_z2b.dbg"):
    write(n, setv=[(2, "zenv", 2, nan)])
for n in ("inf_t1.dbg", "inf_t1b.dbg"):
    write(n, setv=[(1, "tempv", 5, inf)])
write("ninf_t1.dbg", setv=[(1, "tempv", 5, -inf)])
write("inf_t2.dbg", setv=[(2, "tempv", 5, inf)])  # where nan_t2 has its NaN
snan_r = struct.pack("<I", 0x7FA00000)  # signalling NaN, real
snan_d = struct.pack("<Q", 0x7FF4000000000000)  # signalling NaN, double
for n in ("snan_t2.dbg", "snan_t2b.dbg"):
    write(n, setv=[(2, "tempv", 5, snan_d)])  # where nan_t2 has its NaN
for n in ("snan_z2.dbg", "snan_z2b.dbg"):
    write(n, setv=[(2, "zenv", 2, snan_r)])  # where nan_z2 has its NaN
write("big_t1.dbg", setv=[(1, "tempv", 5, 1.7e308)])
write("nbig_t1.dbg", setv=[(1, "tempv", 5, -1.7e308)])
for n in ("inf_z1.dbg", "inf_z1b.dbg"):
    write(n, setv=[(1, "zenv", 1, inf)])


def write_h(name, first=1, ntime=3, change=(), time_moved_in=0, ipv=(11, 12, 13, 14), ipev=(21, 22, 23), drop=(), xgv=(100.0, 200.0, 300.0, 400.0), olds=False, init_off=0.0):
    # as shyfem writes it: a header (time -1) with ipv, ipev and a real
    # variable, then time records first..ntime without ipv and ipev; a run
    # restarted at time record 2 writes the header and time records 2, 3;
    # olds: also two variables of the old time level on the 3 elements,
    # utlov and uov, which init_off changes in time record first (a run
    # read from a restart file writes its first record before its first
    # time step, with the old time level equal to the restored new one)
    with open(os.path.join(work, name), "wb") as f:
        rec(f, struct.pack("<d", -1.0))
        if "ipv" not in drop:
            var(f, "ipv", 1, len(ipv), 1, list(ipv))
        if "ipev" not in drop:
            var(f, "ipev", 1, len(ipev), 1, list(ipev))
        if "xgv" not in drop:
            var(f, "xgv", 2, 4, 1, list(xgv))
        rec(f, struct.pack("<3i", 0, 0, 0))
        for it in range(first, ntime + 1):
            dtime = 60.0 * it + (1.0 if it == time_moved_in else 0.0)
            zov = [0.02 * it * k for k in range(1, 5)]
            tempv = [10.0 + it + 0.1 * k for k in range(8)]
            if (it, "zov") in change:
                zov[0] += 1.0
            if (it, "tempv") in change:
                tempv[5] += 0.25
            utlov = [0.1 * it * k for k in range(1, 4)]
            uov = [0.2 * it * k for k in range(1, 4)]
            if it == first:
                utlov[0] += init_off
                uov[1] += init_off
            if (it, "utlov") in change:
                utlov[2] += 0.5
            rec(f, struct.pack("<d", dtime))
            var(f, "zov", 2, 4, 1, zov)
            if olds:
                var(f, "utlov", 2, 3, 1, utlov)
                var(f, "uov", 2, 3, 1, uov)
            var(f, "tempv", 3, 4, 2, tempv)
            rec(f, struct.pack("<3i", 0, 0, 0))


write_h("h.dbg")
write_h("hcopy.dbg")
write_h("h_t3.dbg", change=[(3, "tempv")])
write_h("hlate.dbg", first=2)
write_h("hlate_t3.dbg", first=2, change=[(3, "tempv")])
write_h("hlate_z2.dbg", first=2, change=[(2, "zov")])
write_h("hlate_z3.dbg", first=2, change=[(3, "zov")])
write_h("hlate_moved.dbg", first=2, time_moved_in=2)  # 121 s: not in h.dbg
write_h("hlate_ipv.dbg", first=2, ipv=(11, 12, 99, 14))
write_h("hlate_ipv5.dbg", first=2, ipv=(11, 12, 13, 14, 15))
write_h("hlate_ipv3.dbg", first=2, ipv=(11, 12, 13))  # the first 3 of ipv
write_h("hlate_ipev.dbg", first=2, ipev=(21, 99, 23))
write_h("hlate_noipv.dbg", first=2, drop=("ipv",))  # a header without ipv
write_h("hlate_noipev.dbg", first=2, drop=("ipev",))
write_h("hlate_xgv.dbg", first=2, xgv=(100.0, 250.0, 300.0, 400.0))  # node 12 moved
write_h("hlate_noxgv.dbg", first=2, drop=("xgv",))  # a header without xgv
write_h("hshort.dbg", ntime=2)  # ends a time record before h.dbg
write_h("ho.dbg", olds=True)  # the continuous run
write_h("hrst.dbg", olds=True, first=2, init_off=0.5)  # read from a restart file at 120 s
write_h("hrst_t.dbg", olds=True, first=2, init_off=0.5, change=[(2, "tempv")])
write_h("hrst_u3.dbg", olds=True, first=2, init_off=0.5, change=[(3, "utlov")])
write_h("ho_off.dbg", olds=True, init_off=0.5)  # the same start, its first record differs


def write_odd(name, vtype, last):
    # one time record with ipv, ipev and a variable of 5 values, neither
    # the 4 nodes nor the 3 elements, so its listing cannot number them
    with open(os.path.join(work, name), "wb") as f:
        rec(f, struct.pack("<d", 60.0))
        var(f, "ipv", 1, 4, 1, [11, 12, 13, 14])
        var(f, "ipev", 1, 3, 1, [21, 22, 23])
        var(f, "odd", vtype, 5, 1, [1, 2, 3, 4, last])
        rec(f, struct.pack("<3i", 0, 0, 0))


for vtype, t in ((3, "d"), (2, "r"), (1, "i")):
    write_odd("odd_" + t + ".dbg", vtype, 5)
    write_odd("odd_" + t + "2.dbg", vtype, 6)
write_odd("odd_dc.dbg", 3, 5)  # a copy of odd_d.dbg
PYEOF

fail=0
# run NAME WANT_EXIT [PATTERN] -- ARGS: one comparer run in $WORK; the exit
# status must be WANT_EXIT and the output must hold PATTERN (if given)
run() {
  local name="$1" want="$2" pattern="$3" r
  shift 4
  ( cd "$WORK" && timeout 60 check_shympi_debug "$@" < /dev/null > "$name.log" 2>&1 )
  r=$?
  if [ "$r" != "$want" ]; then
    echo "  $name: exit $r, $want expected (check_shympi_debug $*)"; fail=1
  elif [ -n "$pattern" ] && ! grep -Eq "$pattern" "$WORK/$name.log"; then
    echo "  $name: no line /$pattern/ in the output (check_shympi_debug $*)"; fail=1
  else
    echo "  ok  $name: exit $r"
  fi
}

all3='time records read: +3 +differences found: +0'
run same      0 "$all3" -- a.dbg copy.dbg
run record1   1 "differences found reading tempv" -- a.dbg t1.dbg
run record2   1 "differences found reading zenv" -- a.dbg t2.dbg
run record3   1 "differences found reading tempv" -- a.dbg t3.dbg
run record3r  1 "differences found reading tempv" -- t3.dbg a.dbg
run nostop13  1 "time records read: +3 +differences found: +2" -- -nostop a.dbg t13.dbg
run zov12     0 "$all3" -- a.dbg z12.dbg
run zov12msg  0 "ignoring zov in time record +2" -- a.dbg z12.dbg
run zov3      1 "differences found reading zov" -- a.dbg z3.dbg
run short2    7 "error stop" -- a.dbg short.dbg
run short1    7 "error stop" -- short.dbg a.dbg
run cut2      7 "error stop" -- a.dbg cut.dbg
run cut1      7 "error stop" -- cut.dbg a.dbg
run moved     7 "error stop" -- a.dbg moved.dbg
run onefile   0 "time records read: +3" -- a.dbg
# a NaN against a number differs whatever -maxdiff is; the same NaN or the
# same infinity in both files does not
run nan_d        1 "differences found reading tempv" -- a.dbg nan_t2.dbg
run nan_d_rev    1 "differences found reading tempv" -- nan_t2.dbg a.dbg
run nan_r        1 "differences found reading zenv" -- a.dbg nan_z2.dbg
run nan_r_rev    1 "differences found reading zenv" -- nan_z2.dbg a.dbg
run nan_maxd     1 "maximum difference: +Infinity" -- a.dbg nan_t2.dbg
run nan_tol      1 "differences found reading tempv" -- -maxdiff 1000 a.dbg nan_t2.dbg
run nan_nostop   1 "time records read: +3 +differences found: +1" -- -nostop a.dbg nan_t2.dbg
run nan_summary  1 "nerr,maxerr: +1 +Infinity" -- -summary -nostop a.dbg nan_t2.dbg
run nan_both_d   0 "$all3" -- nan_t2.dbg nan_t2b.dbg
run nan_both_msg 0 "NaN in both files: tempv in time record 2, values: 1" -- nan_t2.dbg nan_t2b.dbg
run nan_both_r   0 "$all3" -- nan_z2.dbg nan_z2b.dbg
run nan_plus     1 "maximum difference: +0\.25" -- nan_t2.dbg nan_t2c.dbg
run inf_d        1 "differences found reading tempv" -- a.dbg inf_t1.dbg
run inf_sign     1 "differences found reading tempv" -- inf_t1.dbg ninf_t1.dbg
run nan_inf      1 "differences found reading tempv" -- nan_t2.dbg inf_t2.dbg
run snan_d       1 "differences found reading tempv" -- a.dbg snan_t2.dbg
run snan_r       1 "differences found reading zenv" -- snan_z2.dbg a.dbg
run snan_both_d  0 "$all3" -- snan_t2.dbg snan_t2b.dbg
run snan_both_r  0 "$all3" -- snan_z2.dbg snan_z2b.dbg
run snan_qnan    0 "$all3" -- nan_t2.dbg snan_t2.dbg
run big          1 "maximum difference: +Infinity" -- big_t1.dbg nbig_t1.dbg
# a tolerance that is not a number would hide differences: an error
run maxd_inf     7 "maxdiff" -- -maxdiff Inf a.dbg nan_t2.dbg
run maxd_nan     7 "maxdiff" -- -maxdiff NaN a.dbg t1.dbg
run inf_both_d   0 "$all3" -- inf_t1.dbg inf_t1b.dbg
run inf_both_r   0 "$all3" -- inf_z1.dbg inf_z1b.dbg

# dump_row NAME VAR FILE NVAL [PATTERN]: check_shympi_debug -dump VAR FILE
# exits 0 and writes dump.txt with the 3 time records of VAR, NVAL values
# in all, and a line with PATTERN (if given)
dump_row() {
  local name="$1" var="$2" file="$3" nval="$4" pattern="$5" nb nv
  rm -f "$WORK/dump.txt"
  run "$name" 0 "dumping data record for $var to dump.txt" -- -dump "$var" "$file"
  if [ ! -f "$WORK/dump.txt" ]; then
    echo "  $name: no dump.txt"; fail=1; return
  fi
  nb=$(grep -c "var  = $var *\$" "$WORK/dump.txt")
  nv=$(grep -cvE "time = |var  = " "$WORK/dump.txt")
  if [ "$nb" != 3 ] || [ "$nv" != "$nval" ]; then
    echo "  $name: dump.txt has $nb time records of $var and $nv values, 3 and $nval expected"; fail=1
  elif [ -n "$pattern" ] && ! grep -Eq "$pattern" "$WORK/dump.txt"; then
    echo "  $name: no line /$pattern/ in dump.txt"; fail=1
  else
    echo "  ok  $name: dump.txt"
  fi
}
dump_row dump_d     tempv a.dbg       24 "^ +6 +13\.5000"   # time record 3
dump_row dump_r     zenv  a.dbg       12
dump_row dump_i     ipv   a.dbg       12 "^ +4 +14 *$"
dump_row dump_snand tempv snan_t2.dbg 24 "^ +6 +NaN"
dump_row dump_snanr zenv  snan_z2.dbg 12 "^ +3 +NaN"

# integer variables (i_info): the header for nodes or elements and the
# first 20 values that differ, each with the number of its node or element
# lines NAME N PATTERN: the output of run NAME has N lines with PATTERN
lines() {
  local name="$1" want="$2" pattern="$3" n
  n=$(grep -cE "$pattern" "$WORK/$name.log")
  if [ "$n" != "$want" ]; then
    echo "  $name: $n lines /$pattern/ in the output, $want expected"; fail=1
  else
    echo "  ok  $name: $n lines /$pattern/"
  fi
}
run int_node   1 "^diff: +3 +3 +1 +13 +13 +99 *$" -- a.dbg ipv1.dbg
lines int_node 1 "irec +k +l +kext"
run int_elem   1 "^diff: +1 +1 +1 +21 +21 +77 *$" -- a.dbg ipev2.dbg
lines int_elem 1 "irec +ie +l +ieext"
run int_many   1 "^diff: +20 +4 +2 +14 +119 +1019 *$" -- a.dbg iw1.dbg
lines int_many 20 "^diff:"
# a variable that differs and has neither the size of ipv nor that of
# ipev: its listing stops, and the error stop names that listing
run odd_d   7 "error stop d_info: unknown nh" -- odd_d.dbg odd_d2.dbg
run odd_r   7 "error stop r_info: unknown nh" -- odd_r.dbg odd_r2.dbg
run odd_i   7 "error stop i_info: unknown nh" -- odd_i.dbg odd_i2.dbg

# -verbose: a line for each variable, and the listing ("differences found
# reading" and the values) only for a variable that differs
run verb_same   0 "$all3" -- -verbose a.dbg copy.dbg
lines verb_same 0 "differences found reading"
lines verb_same 3 " 0\.000000 ipv$"
run verb_diff   1 "differences found reading tempv" -- -verbose a.dbg t1.dbg
lines verb_diff 1 "differences found reading"
run verb_odd    0 "time records read: +1 +differences found: +0" -- -verbose odd_d.dbg odd_dc.dbg
# -verbose lists a variable that differs also with -nodiff
run verb_nodiff   1 "differences found reading tempv" -- -verbose -nodiff a.dbg t1.dbg
lines verb_nodiff 1 "differences found reading"

# -summary: a line "nerr,maxerr: N MAX" for each time record with
# differences, also the one the comparer stops after
run sum_stop1   1 "nerr,maxerr: +1 +0\.25" -- -summary a.dbg t1.dbg
run sum_stop3   1 "nerr,maxerr: +1 +0\.25" -- -summary a.dbg t3.dbg
run sum_nostop  1 "time records read: +3 +differences found: +2" -- -summary -nostop a.dbg t13.dbg
lines sum_nostop 2 "nerr,maxerr: +1 +0\.25"
run sum_same    0 "$all3" -- -summary a.dbg copy.dbg
lines sum_same 0 "nerr,maxerr"

# files with a header (time -1), as shyfem writes them; without -balance
# the header is time record 1 and a run restarted later does not match
h4='time records read: +4 +differences found: +0'
h3='time records read: +3 +differences found: +0'
run hdr_same    0 "$h4" -- h.dbg hcopy.dbg
run hdr_t3      1 "^diff: +6 +3 +2 +13 +13\.500000 +13\.750000" -- h.dbg h_t3.dbg
run hdr_late    7 "time mismatch" -- h.dbg hlate.dbg
# -balance: both headers are read and their ipv and ipev must be equal, the
# earlier time records of one file are skipped to the first time of the
# other, and the comparison goes on from there as without -balance (the
# header counts as time record 1, zov is ignored in the first time record
# compared, the node numbers come from the header)
run bal_same    0 "$h4" -- -balance h.dbg hcopy.dbg
run bal_late    0 "$h3" -- -balance h.dbg hlate.dbg
run bal_latemsg 0 "starting time found +1 +120\.0" -- -balance h.dbg hlate.dbg
run bal_late_r  0 "$h3" -- -balance hlate.dbg h.dbg
run bal_t3      1 "^diff: +6 +3 +2 +13 +13\.500000 +13\.750000" -- -balance h.dbg hlate_t3.dbg
run bal_t3_r    1 "^diff: +6 +3 +2 +13 +13\.750000 +13\.500000" -- -balance hlate_t3.dbg h.dbg
run bal_z2      0 "ignoring zov in time record +2" -- -balance h.dbg hlate_z2.dbg
run bal_z3      1 "differences found reading zov" -- -balance h.dbg hlate_z3.dbg
run bal_moved   7 "no corresponding time record" -- -balance h.dbg hlate_moved.dbg
run bal_ipv     7 "headers are different" -- -balance h.dbg hlate_ipv.dbg
run bal_ipv5    7 "headers are different" -- -balance h.dbg hlate_ipv5.dbg
run bal_ipv3    7 "headers are different" -- -balance h.dbg hlate_ipv3.dbg
run bal_ipv3_r  7 "headers are different" -- -balance hlate_ipv3.dbg h.dbg
run bal_ipev    7 "headers are different" -- -balance h.dbg hlate_ipev.dbg
run bal_noipv   7 "headers are different" -- -balance h.dbg hlate_noipv.dbg
run bal_noipv_r 7 "headers are different" -- -balance hlate_noipv.dbg h.dbg
run bal_noipev  7 "headers are different" -- -balance h.dbg hlate_noipev.dbg
run bal_noipev_r 7 "headers are different" -- -balance hlate_noipev.dbg h.dbg
run bal_nohdr2  7 "does not start with a header" -- -balance h.dbg a.dbg
run bal_nohdr1  7 "does not start with a header" -- -balance a.dbg h.dbg
# the whole headers are compared, as without -balance: another value of
# xgv is a difference (with its node number), a header without xgv an error
run bal_xgv     1 "^diff: +2 +2 +1 +12 +200\.000000 +250\.000000" -- -balance h.dbg hlate_xgv.dbg
run bal_xgv_r   1 "^diff: +2 +2 +1 +12 +250\.000000 +200\.000000" -- -balance hlate_xgv.dbg h.dbg
run bal_noxgv   7 "error stop" -- -balance h.dbg hlate_noxgv.dbg
run bal_noxgv_r 7 "error stop" -- -balance hlate_noxgv.dbg h.dbg
# -balance aligns the start only: a file that ends early (as a run that
# stopped does) is an error, both orders
run bal_short   7 "file 2 has fewer time records" -- -balance h.dbg hshort.dbg
run bal_short_r 7 "file 1 has fewer time records" -- -balance hshort.dbg h.dbg
# when -balance skipped time records, the first time record compared is
# the first of a run read from a restart file, written before its first
# time step: its old time level (utlov, uov, ...) is not compared there,
# the rest is, and from the next time record on everything is
run bal_rst     0 "$h3" -- -balance ho.dbg hrst.dbg
run bal_rstmsg  0 "ignoring utlov in time record +2" -- -balance ho.dbg hrst.dbg
run bal_rst_r   0 "$h3" -- -balance hrst.dbg ho.dbg
run bal_rst_t   1 "differences found reading tempv" -- -balance ho.dbg hrst_t.dbg
lines bal_rst_t 1 "differences found reading"
run bal_rst_u3  1 "time records read: +3 +differences found: +1" -- -balance ho.dbg hrst_u3.dbg
run bal_rst_same 1 "differences found reading utlov" -- -balance ho.dbg ho_off.dbg
# it read unit 1, for which gfortran opened an empty file fort.1
nfort=$(find "$WORK" -maxdepth 1 -name 'fort.*' | wc -l)
if [ "$nfort" != 0 ]; then
  echo "  fort_files: $nfort fort.* files in the work folder, none expected"; fail=1
else
  echo "  ok  fort_files: none"
fi

if [ "$fail" = 0 ]; then
  echo "DEBUG COMPARE CHECK: PASS"
  rm -rf "$WORK"
else
  echo "DEBUG COMPARE CHECK: FAIL (kept in $WORK)"
  exit 1
fi

#!/bin/bash
#------------------------------------------------------------------------
# Simple sediment (issedi = 1): a run read from a restart file must go on
# as the run that was not interrupted, with the same bed mass and height.
#
# The restart record of simple_sedi (src/shyfem/simple_sedi.f90) holds the
# bed sediment per area, conza, only.  The bed mass conzs and the bed
# height conzh, which simple_sedi adds to at every step, were left at
# their initial values (zero) in a run read from a restart file, so its
# .ssed.shy file (851 bed mass, 853 bed height) and the bed column of the
# sedimt: lines of its .inf file started again from zero: at 2009-01-05
# the bed mass was 0.504e9 kg against the continuous run's 6.26e9 (851
# and 853 off by a relative 1.0 at the first output after the restart),
# while conza (852) was right.  Now simple_sedi rebuilds both from conza
# at its first step after a restart, with the relations its update keeps:
# conzs = area * conza and conzh = conza / rhos.
#
# Runs, on each NP of NPS (default 1 2; 1 is a plain run without mpirun),
# from the Mar Menor STR files with idtcon = '1h' added (.ssed.shy every
# hour):
#   c  mm_rst_ssedi_write.str to 2009-01-05 without a restart file: four
#      days from rest with a uniform initial concentration
#   w  mm_rst_ssedi_write.str: 2009-01-01 to 01-03, restart file with its
#      last record (c and w run at the same time)
#   r  mm_rst_ssedi_read.str, with ityrst = 0 (no file or no record is an
#      error): from the last record of w's restart file to 2009-01-05
# Required, for every NP:
#   - every run ends (exit code 0 and "simulation end" in its log), r's
#     log says "A restart has been performed", and the log of a run on NP
#     processes has the line "shympi initialized: ID NP" once from each
#     rank 0 to NP-1 (so that NP serial runs cannot pass);
#   - .ssed.shy: r has the variables 851, 852, 853 at every hour from
#     2009-01-03 01:00 to 01-05 00:00 (48 records each) and at no other
#     time, c has them at these hours too, and c's bed mass at the restart
#     time is above zero somewhere (otherwise there is nothing to lose);
#     at every one of these records and every node |r - c| <= RTOL * |c|
#     (the denominator floored at 1e-6 of the record's largest |c|; no
#     node has a zero bed here: at the restart time the smallest 851 is
#     1.8e4 kg against a largest 2.0e7);
#   - .inf: r's sedimt: lines (suspended, bed and total mass) are as many
#     as c's after 2009-01-03 00:00, each has the line of c with the same
#     time, and every column agrees within RTOL (relative to c), the last
#     line (2009-01-05 00:00) included.
# RTOL = 5e-5.  Measured with the fix, serially and on 2 and 4
# processes, the largest relative difference is 2.96e-6 (851) and
# 2.54e-6 (853), at the first output after the restart (c's running sums
# against r's rebuilt products, rounded otherwise), and does not grow; 10
# of the 576 sedimt: lines differ in their sixth digit (1.7e-6; the .inf
# file has six digits, so its last digit alone can make up to 1e-5).
# 5e-5 leaves about 17 times the measured difference for another
# compiler or partition; before the fix the difference is 1.0 (851, 853
# and the bed column of the sedimt: lines).
#
# Usage:  ./check_ssedi_restart.sh [NP ...]
# Needs shyfem, shypre, python3 (with numpy) and prlimit on PATH, and
# mpirun (an OpenMPI build) for NP > 1; SHYFEM_BIN=DIR puts DIR first on
# PATH.  Every model run has timeout and prlimit --core=1:1 (a crash
# leaves no core dump); mpirun runs with --oversubscribe --bind-to none
# and HWLOC_COMPONENTS=-opencl (unless set).  Works in a folder made with
# mktemp -d under ${TMPDIR:-/tmp} (GRID/MM_coarse.grd is copied there and
# its basin built there with shypre, the STR files are made there from
# this folder's, python3 -B imports shy_maxdiff.py from here), so nothing
# in this folder changes.  The folder is removed when everything passes
# and kept otherwise (its path is printed before the verdict, which is
# the last line: "SSEDI RESTART CHECK: PASS" or "SSEDI RESTART CHECK:
# FAIL"; exit 0 or 1).  Takes about 16 s for 1 and 2 on the development
# machine.
#------------------------------------------------------------------------
set -u
NPS="${*:-1 2}"
RTOL=5e-5
HERE="$(cd "$(dirname "$0")" && pwd)" || exit 1
[ -n "${SHYFEM_BIN:-}" ] && PATH="$SHYFEM_BIN:$PATH"
export HWLOC_COMPONENTS="${HWLOC_COMPONENTS:--opencl}"
needmpi=no
for np in $NPS; do
  case "$np" in ''|*[!0-9]*|0) echo "usage: $0 [NP ...] (1: serial)"; exit 2 ;; esac
  [ "$np" -gt 1 ] && needmpi=yes
done
tools="shyfem shypre python3 prlimit"
[ "$needmpi" = yes ] && tools="$tools mpirun"
for t in $tools; do
  command -v "$t" > /dev/null 2>&1 || { echo "SSEDI RESTART CHECK: FAIL ($t is not on PATH)"; exit 1; }
done
python3 -c 'import numpy' 2> /dev/null || { echo "SSEDI RESTART CHECK: FAIL (python3 has no numpy)"; exit 1; }
for f in GRID/MM_coarse.grd mm_rst_ssedi_write.str mm_rst_ssedi_read.str shy_maxdiff.py; do
  [ -f "$HERE/$f" ] || { echo "SSEDI RESTART CHECK: FAIL (missing $HERE/$f)"; exit 1; }
done
SHY="$(command -v shyfem)"
P="$(mktemp -d "${TMPDIR:-/tmp}/ssedrst.XXXXXX")" || exit 1
T0=$(date +%s)
echo "ssedi restart check: $SHY, NP $NPS, in $P  $(date +%H:%M:%S)"
rc=0
fail() { echo "SSEDI RESTART CHECK FAIL: $*"; rc=1; }
verdict() {
  echo "  $(( $(date +%s) - T0 )) s"
  if [ "$rc" = 0 ]; then
    rm -rf "$P"; echo "SSEDI RESTART CHECK: PASS"
  else
    echo "  files kept in $P"; echo "SSEDI RESTART CHECK: FAIL"
  fi
  exit "$rc"
}

mkdir "$P/GRID" && cp "$HERE/GRID/MM_coarse.grd" "$P/GRID/" || exit 1
( cd "$P/GRID" && timeout 300 prlimit --core=1:1 shypre MM_coarse.grd < /dev/null > shypre.log 2>&1 )
[ -s "$P/GRID/MM_coarse.bas" ] || { fail "shypre failed (log $P/GRID/shypre.log)"; verdict; }

#--- the STR files, from the shipped ones; every edit is checked
# idtcon after "issedi = 1"
addcon() { sed "/^[[:space:]]*issedi = 1[[:space:]]*$/a\\        idtcon = '1h'"; }
sed -e 's/^\([[:space:]]*\)mm_rst_ssedi_write[[:space:]]*$/\1mm_rst_ssedi_cont/' \
    -e "s/itend = '2009-01-03'/itend = '2009-01-05'/" \
    -e '/^[[:space:]]*idtrst = -1[[:space:]]*$/d' -e '/^[[:space:]]*itmrst = -1[[:space:]]*$/d' \
    "$HERE/mm_rst_ssedi_write.str" | addcon > "$P/c.str"
addcon < "$HERE/mm_rst_ssedi_write.str" > "$P/w.str"
sed -e 's/^\([[:space:]]*\)ityrst = 1[[:space:]]*$/\1ityrst = 0/' \
    "$HERE/mm_rst_ssedi_read.str" | addcon > "$P/r.str"
strok() {  # FILE PATTERN COUNT
  [ "$(grep -c -- "$2" "$P/$1")" = "$3" ] || fail "$1: expected $3 line(s) matching '$2' after the edit"
}
strok c.str "^        idtcon = '1h'$" 1; strok c.str '^[[:space:]]*mm_rst_ssedi_cont[[:space:]]*$' 1
strok c.str "itend = '2009-01-05'" 1; strok c.str 'idtrst\|itmrst\|itrst' 0
strok w.str "^        idtcon = '1h'$" 1; strok w.str "itend = '2009-01-03'" 1
strok w.str '^[[:space:]]*idtrst = -1[[:space:]]*$' 1; strok w.str '^[[:space:]]*itmrst = -1[[:space:]]*$' 1
strok r.str "^        idtcon = '1h'$" 1; strok r.str '^[[:space:]]*ityrst = 0[[:space:]]*$' 1
strok r.str '^[[:space:]]*itrst = -1[[:space:]]*$' 1; strok r.str "restrt = 'mm_rst_ssedi_write.rst'" 1
strok r.str "itend = '2009-01-05'" 1
[ "$rc" = 0 ] || verdict

#--- runs
# ranks_ok LOG NP: each of the NP ranks printed once "shympi initialized:
# ID NP" (shympi_setup, src/utils/shympi/mpi_node.f90; printed only when
# the run is parallel)
ranks_ok() {
  awk -v np="$2" '/shympi initialized:/ { n++; if ($4 == np && $3 >= 0 && $3 < np) seen[$3]++ }
    END { ok = (n == np); for (i = 0; i < np; i++) if (seen[i] != 1) ok = 0; exit !ok }' "$1"
}
run() {  # NP CASE STR-NAME (in $P/np$NP/CASE; log CASE.log there)
  local d="$P/np$1/$2" r
  if [ "$1" = 1 ]; then
    ( cd "$d" && timeout 600 prlimit --core=1:1 "$SHY" "$3.str" < /dev/null > "$2.log" 2>&1 )
  else
    ( cd "$d" && timeout 600 prlimit --core=1:1 mpirun --oversubscribe --bind-to none -np "$1" \
        "$SHY" "$3.str" < /dev/null > "$2.log" 2>&1 )
  fi
  r=$?
  echo "$r" > "$d/exit"
  return "$r"
}
runok() {  # NP CASE: the run ended, on NP processes; r restarted
  local d="$P/np$1/$2" log="$P/np$1/$2/$2.log"
  if [ "$(cat "$d/exit" 2> /dev/null)" != 0 ] || ! grep -q "simulation end" "$log"; then
    tail -3 "$log" | sed 's/^/    /'
    fail "np $1: run $2 did not end (exit code $(cat "$d/exit" 2> /dev/null), log $log)"; return 1
  fi
  if [ "$2" = r ] && ! grep -q "A restart has been performed" "$log"; then
    fail "np $1: the log of r does not say 'A restart has been performed' ($log)"; return 1
  fi
  if [ "$1" != 1 ] && ! ranks_ok "$log" "$1"; then
    fail "np $1: run $2 does not show $1 MPI processes: $(grep -c 'shympi initialized:' "$log") 'shympi initialized:' lines ($log)"
    return 1
  fi
  return 0
}

for np in $NPS; do
  echo "=== np $np"
  for c in c w r; do
    mkdir -p "$P/np$np/$c" && ln -s ../../GRID "$P/np$np/$c/GRID" || exit 1
  done
  cp "$P/c.str" "$P/np$np/c/mm_rst_ssedi_cont.str" && cp "$P/w.str" "$P/np$np/w/mm_rst_ssedi_write.str" \
    && cp "$P/r.str" "$P/np$np/r/mm_rst_ssedi_read.str" || exit 1
  run "$np" c mm_rst_ssedi_cont & pc=$!
  run "$np" w mm_rst_ssedi_write
  wait "$pc"
  runok "$np" c; okc=$?
  runok "$np" w || continue
  cp "$P/np$np/w/mm_rst_ssedi_write.rst" "$P/np$np/r/" || { fail "np $np: w wrote no restart file"; continue; }
  run "$np" r mm_rst_ssedi_read
  runok "$np" r || continue
  [ "$okc" = 0 ] || continue
  d="$P/np$np"
  python3 -B - "$HERE" "$d/c/mm_rst_ssedi_cont.ssed.shy" "$d/r/mm_rst_ssedi_read.ssed.shy" \
      "$d/c/mm_rst_ssedi_cont.inf" "$d/r/mm_rst_ssedi_read.inf" "$RTOL" <<'PY' || fail "np $np: r differs from c (above)"
import sys
import numpy as np
here, cshy, rshy, cinf, rinf, rtol = sys.argv[1:7]
rtol = float(rtol)
sys.path.insert(0, here)
import shy_maxdiff as sm  # noqa: E402

TRST = 48 * 3600.          # 2009-01-03 00:00, seconds from the files' date
HOURS = [TRST + 3600. * h for h in range(1, 49)]     # 01-03 01:00 .. 01-05 00:00
VARS = (851, 852, 853)
NAMES = {851: 'bed mass', 852: 'bed mass per area', 853: 'bed height'}
ok = True


def bad(msg):
    global ok
    print('  ' + msg)
    ok = False


def load(path):
    try:
        recs = sm.records(path)
        start, _, data = sm.shy_data(recs, path)
    except (OSError, sm.FormatError) as e:
        sys.exit('  cannot read %s: %s' % (path, e))
    out = {}
    for t, iv, size, v in data:
        if (t, iv) in out:
            sys.exit('  %s: two records of %d at %g h' % (path, iv, t / 3600.))
        out[(t, iv)] = np.frombuffer(v, dtype='<f4').astype(float)
    return start, out


cs, c = load(cshy)
rs, r = load(rshy)
if cs != rs:
    sys.exit('  the .ssed.shy files have other start dates: %s %s' % (cs, rs))
want = {(t, iv) for t in HOURS for iv in VARS}
if set(r) != want:
    bad('r .ssed.shy: %d records, not the %d of 851/852/853 at every hour 49-96 (missing %d, other %d)'
        % (len(r), len(want), len(want - set(r)), len(set(r) - want)))
if not want <= set(c):
    bad('c .ssed.shy lacks %d of the records at hours 49-96' % len(want - set(c)))
if (TRST, 851) not in c or not (c[(TRST, 851)] > 0).any():
    bad('c .ssed.shy: no bed mass above zero at the restart time (hour 48)')
for iv in VARS:
    worst, wt, n = 0., None, 0
    for t in HOURS:
        if (t, iv) not in c or (t, iv) not in r:
            continue
        a, b = c[(t, iv)], r[(t, iv)]
        if a.shape != b.shape:
            bad('%d at hour %g: %d values in c, %d in r' % (iv, t / 3600., a.size, b.size))
            continue
        if not (np.isfinite(a).all() and np.isfinite(b).all()):
            bad('%d at hour %g: a value that is not a finite number' % (iv, t / 3600.))
            continue
        den = np.maximum(np.abs(a), 1e-6 * np.abs(a).max())
        rel = np.where(den > 0, np.abs(b - a) / np.where(den > 0, den, 1.), np.where(b != a, np.inf, 0.))
        n += 1
        if rel.max() > worst:
            worst, wt = float(rel.max()), t / 3600.
    line = '%d %-18s %2d records compared, largest relative difference %.3e%s' % (
        iv, NAMES[iv], n, worst, '' if wt is None else ' (hour %g)' % wt)
    if worst > rtol:
        bad(line + ' > %g' % rtol)
    else:
        print('  ' + line)


def sedimt(path):
    out = {}
    for ln in open(path, errors='replace'):
        w = ln.split()
        if len(w) == 5 and w[0] == 'sedimt:':
            out[w[1]] = [float(x) for x in w[2:]]
    return out


ci, ri = sedimt(cinf), sedimt(rinf)
cafter = {k: v for k, v in ci.items() if k > '2009-01-03::00:00:00'}
if not ri:
    bad('r .inf: no sedimt: line')
elif set(ri) != set(cafter):
    bad('r .inf: %d sedimt: lines, c %d after the restart time; %d times of r are not in c'
        % (len(ri), len(cafter), len(set(ri) - set(cafter))))
else:
    worst = [0., 0., 0.]
    for k, b in ri.items():
        a = cafter[k]
        for j in range(3):
            d = abs(b[j] - a[j]) / abs(a[j]) if a[j] != 0 else (0. if b[j] == 0 else np.inf)
            worst[j] = max(worst[j], d)
    last = max(ri)
    if last != '2009-01-05::00:00:00':
        bad('r .inf: the last sedimt: line is at %s, not 2009-01-05::00:00:00' % last)
    line =('sedimt: %d lines compared, largest relative difference suspended %.2e, bed %.2e, total %.2e'
            % (len(ri), worst[0], worst[1], worst[2]))
    if max(worst) > rtol:
        bad(line + ' > %g' % rtol)
    else:
        print('  ' + line)
    print('  last sedimt: %s  c %s  r %s' % (last, '  '.join('%.6e' % x for x in cafter[last]),
                                              '  '.join('%.6e' % x for x in ri[last])))
sys.exit(0 if ok else 1)
PY
done

verdict

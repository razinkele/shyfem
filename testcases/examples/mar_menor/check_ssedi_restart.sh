#!/bin/bash
#------------------------------------------------------------------------
# Simple sediment (issedi = 1): a run read from a restart file must go on
# as the run that was not interrupted, with the same bed mass and height,
# in 2D and in 3D.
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
# conzs = area * conza and conzh = conza / rhos, with the area of the
# node's bottom layer, areanode(lmax,k) (volnode = depnode * areanode).
#
# Runs, on each NP of NPS (default 1 2; 1 is a plain run without mpirun),
# with idtcon = '1h' (.ssed.shy every hour), each case a continuous run c
# and a write run w (at the same time), then a read run r from the last
# record of w's restart file (ityrst = 0: no file or no record is an
# error):
#   2d  mm_rst_ssedi_write.str and mm_rst_ssedi_read.str, GRID/MM_coarse,
#       closed, from rest with a uniform initial concentration: c
#       2009-01-01 to 01-05, w to 01-03, r from 01-03 to 01-05
#   3d  mm_hyd_41.str without its tilt lines (ztilt, ktilt; tilting stops
#       on several processes) with iconz = 1, conref = 1., issedi = 1:
#       GRID/MM_coarse_smooth with 19 levels (the nodes have 1 to 19
#       layers, so the bottom layer and its thickness differ from node to
#       node), GOTM, the open boundary, the river, wind and heat flux: c
#       2009-01-01 00:00 to 01-02 00:00, w to 01-01 12:00, r from 12:00
#       to 01-02 00:00
# Required, for every NP and case:
#   - every run ends (exit code 0 and "simulation end" in its log), r's
#     log says "A restart has been performed", and the log of a run on NP
#     processes has the line "shympi initialized: ID NP" once from each
#     rank 0 to NP-1 (so that NP serial runs cannot pass);
#   - .ssed.shy: r has the variables 851, 852, 853 at every hour after
#     the restart time to the end (2d 48 records each, 3d 12) and at no
#     other time, c has them at these hours too, and c's bed mass at the
#     restart time is above zero somewhere (otherwise there is nothing to
#     lose); 3d: the records of c's .csed.shy have more than one layer;
#   - at every one of these records and every node |r - c| <= RTOL * D:
#     2d  D = |c| (floored at 1e-6 of the record's largest |c|; no node
#         has a zero bed: at the restart time the smallest 851 is 1.8e4 kg
#         against a largest 2.0e7, and the bed only grows);
#     3d  D = the largest |c| of the node in c's records up to that hour
#         (floored at 1e-6 of the largest over the nodes).  In 3D the bed
#         of some nodes is eroded back to about zero (one holds 0.09 kg at
#         20:00 after 8.1e5 kg; at 01-02 00:00 six nodes of c are below
#         zero, down to -0.21 kg), where c and r keep different rounding
#         residues of their running sums: against |c| the difference
#         there reaches 3.9e-3 (851) and 5.6e-3 (853), at up to 18 and 21
#         nodes of a record, which hold at most 7.1e-3 of their own
#         largest bed; against that largest bed it is 1.3e-6;
#   - .inf: r's sedimt: lines (suspended, bed and total mass) are as many
#     as c's after the restart time, each has the line of c with the same
#     time, and every column agrees within RTOL (relative to c), the last
#     line included; a value of c or r that is not a finite number (NaN,
#     an infinity, a field that is no number) fails.
# RTOL = 5e-5.  Measured with the fix, serially and on 2 (and for 2d 4)
# processes, the largest relative difference is 2.96e-6 (851) and 2.54e-6
# (853) in 2d, 1.30e-6 and 1.36e-6 in 3d, at the first output after the
# restart (c's running sums against r's rebuilt products, rounded
# otherwise); the sedimt: lines differ by 1.7e-6 (2d) and 1.0e-6 (3d) at
# most (the .inf file has six digits, so its last digit alone can make up
# to 1e-5).  5e-5 leaves about 17 times the largest measured difference
# for another compiler or partition; before the fix the difference is
# 1.0 (851 and 853 in both cases; the bed column of the sedimt: lines
# 1.0 in 2d, 0.99 in 3d).  In the 3d case (serially) 852, .conz.shy,
# .csed.shy and .hydro.shy of r are the same bytes as c's.
#
# Usage:  ./check_ssedi_restart.sh [NP ...]
# Needs shyfem, shypre, python3 (with numpy) and prlimit on PATH, and
# mpirun (an OpenMPI build) for NP > 1; SHYFEM_BIN=DIR puts DIR first on
# PATH (a relative DIR, and a program found through a relative PATH
# entry, are taken from the caller's folder).  Every model run has timeout and prlimit --core=1:1 (a crash
# leaves no core dump); mpirun runs with --oversubscribe --bind-to none
# and HWLOC_COMPONENTS=-opencl (unless set).  Works in a folder made with
# mktemp -d under ${TMPDIR:-/tmp} (GRID/MM_coarse.grd and
# GRID/MM_coarse_smooth.grd are copied there and their basins built there
# with shypre, INPUT is linked, the STR files are made there from this
# folder's, python3 -B imports shy_maxdiff.py from here), so nothing in
# this folder changes.  The folder is removed when everything passes and
# kept otherwise (its path is printed before the verdict, which is the
# last line: "SSEDI RESTART CHECK: PASS" or "SSEDI RESTART CHECK: FAIL";
# exit 0 or 1).  Takes about 55 s for 1 and 2 on the development machine
# (53 s measured; the 3d case is most of it).
#------------------------------------------------------------------------
set -u
NPS="${*:-1 2}"
RTOL=5e-5
HERE="$(cd "$(dirname "$0")" && pwd)" || exit 1
# the runs work in folders of their own: SHYFEM_BIN, AQUABC_BIN_DIR and
# the programs found on PATH are made absolute here, from the caller's
# folder (a relative PATH entry would no longer find them)
abspath() { case "$1" in /*) printf '%s\n' "$1" ;; *) printf '%s\n' "$PWD/$1" ;; esac; }
if [ -n "${SHYFEM_BIN:-}" ]; then
  d="$(cd "$SHYFEM_BIN" 2> /dev/null && pwd)" || { echo "SSEDI RESTART CHECK: FAIL (SHYFEM_BIN=$SHYFEM_BIN is not a folder)"; exit 1; }
  PATH="$d:$PATH"
fi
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
for f in GRID/MM_coarse.grd GRID/MM_coarse_smooth.grd mm_rst_ssedi_write.str mm_rst_ssedi_read.str \
         mm_hyd_41.str shy_maxdiff.py INPUT/level_Mar_Menor.dat INPUT/S_MarMenor.txt INPUT/T_MarMenor.txt \
         INPUT/river.txt INPUT/wind09.txt INPUT/qflux09.txt INPUT/rain09.txt INPUT/gotmturb.nml; do
  [ -f "$HERE/$f" ] || { echo "SSEDI RESTART CHECK: FAIL (missing $HERE/$f)"; exit 1; }
done
SHY="$(abspath "$(command -v shyfem)")"; SHYPRE="$(abspath "$(command -v shypre)")"
MPIRUN="$(command -v mpirun)" && MPIRUN="$(abspath "$MPIRUN")"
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

mkdir "$P/GRID" || exit 1
for g in MM_coarse MM_coarse_smooth; do
  cp "$HERE/GRID/$g.grd" "$P/GRID/" || exit 1
  ( cd "$P/GRID" && timeout 300 prlimit --core=1:1 "$SHYPRE" "$g.grd" < /dev/null > "shypre_$g.log" 2>&1 )
  [ -s "$P/GRID/$g.bas" ] || { fail "shypre failed on $g.grd (log $P/GRID/shypre_$g.log)"; verdict; }
done

#--- the STR files, from the shipped ones; every edit is checked
strok() {  # FILE PATTERN COUNT
  [ "$(grep -c -- "$2" "$P/$1")" = "$3" ] || fail "$1: expected $3 line(s) matching '$2' after the edit"
}
# 2d: idtcon after "issedi = 1"
addcon() { sed "/^[[:space:]]*issedi = 1[[:space:]]*$/a\\        idtcon = '1h'"; }
sed -e 's/^\([[:space:]]*\)mm_rst_ssedi_write[[:space:]]*$/\1mm_rst_ssedi_cont/' \
    -e "s/itend = '2009-01-03'/itend = '2009-01-05'/" \
    -e '/^[[:space:]]*idtrst = -1[[:space:]]*$/d' -e '/^[[:space:]]*itmrst = -1[[:space:]]*$/d' \
    "$HERE/mm_rst_ssedi_write.str" | addcon > "$P/mm_rst_ssedi_cont.str"
addcon < "$HERE/mm_rst_ssedi_write.str" > "$P/mm_rst_ssedi_write.str"
sed -e 's/^\([[:space:]]*\)ityrst = 1[[:space:]]*$/\1ityrst = 0/' \
    "$HERE/mm_rst_ssedi_read.str" | addcon > "$P/mm_rst_ssedi_read.str"
for f in cont write read; do
  strok "mm_rst_ssedi_$f.str" "^        idtcon = '1h'$" 1
  strok "mm_rst_ssedi_$f.str" "^[[:space:]]*mm_rst_ssedi_$f[[:space:]]*$" 1
done
strok mm_rst_ssedi_cont.str "itend = '2009-01-05'" 1; strok mm_rst_ssedi_cont.str 'idtrst\|itmrst\|itrst' 0
strok mm_rst_ssedi_write.str "itend = '2009-01-03'" 1
strok mm_rst_ssedi_write.str '^[[:space:]]*idtrst = -1[[:space:]]*$' 1
strok mm_rst_ssedi_write.str '^[[:space:]]*itmrst = -1[[:space:]]*$' 1
strok mm_rst_ssedi_read.str '^[[:space:]]*ityrst = 0[[:space:]]*$' 1
strok mm_rst_ssedi_read.str '^[[:space:]]*itrst = -1[[:space:]]*$' 1
strok mm_rst_ssedi_read.str "restrt = 'mm_rst_ssedi_write.rst'" 1
strok mm_rst_ssedi_read.str "itend = '2009-01-05'" 1
# 3d: mk41 NAME ITEND LINES: mm_hyd_41.str without tilt, run name NAME,
# itend ITEND, idtcon = '1h', and after the line "ibarcl = 3" the
# concentration, the simple sediment and the lines LINES (\n-separated)
mk41() {
  sed -e '/^[[:space:]]*ztilt[[:space:]]*=/d' -e '/^[[:space:]]*ktilt[[:space:]]*=/d' \
      -e "s/^\([[:space:]]*\)mm_hyd_41[[:space:]]*$/\1$1/" \
      -e "s/itend = '2009-01-31'/itend = '$2'/" \
      -e "s/^\([[:space:]]*\)idtcon = '3h'[[:space:]]*$/\1idtcon = '1h'/" \
      -e "s/^[[:space:]]*ibarcl = 3[[:space:]]*$/&\n        iconz = 1       conref = 1.\n        issedi = 1$3/" \
      "$HERE/mm_hyd_41.str"
}
mk41 ss3d_cont "2009-01-02" "" > "$P/ss3d_cont.str"
mk41 ss3d_write "2009-01-01::12" "\n        idtrst = -1\n        itmrst = -1" > "$P/ss3d_write.str"
mk41 ss3d_read "2009-01-02" "\n        itrst = -1\n        ityrst = 0" \
  | sed -e "s/^\$name[[:space:]]*$/&\n        restrt = 'ss3d_write.rst'/" > "$P/ss3d_read.str"
for f in cont write read; do
  strok "ss3d_$f.str" 'tilt' 0; strok "ss3d_$f.str" "^[[:space:]]*ss3d_$f[[:space:]]*$" 1
  strok "ss3d_$f.str" "^        idtcon = '1h'$" 1; strok "ss3d_$f.str" '^        iconz = 1       conref = 1.$' 1
  strok "ss3d_$f.str" '^        issedi = 1$' 1
done
strok ss3d_cont.str "itend = '2009-01-02'" 1; strok ss3d_cont.str 'idtrst\|itmrst\|itrst' 0
strok ss3d_write.str "itend = '2009-01-01::12'" 1
strok ss3d_write.str '^        idtrst = -1$' 1; strok ss3d_write.str '^        itmrst = -1$' 1
strok ss3d_read.str "itend = '2009-01-02'" 1; strok ss3d_read.str '^        itrst = -1$' 1
strok ss3d_read.str '^        ityrst = 0$' 1; strok ss3d_read.str "^        restrt = 'ss3d_write.rst'$" 1
[ "$rc" = 0 ] || verdict

#--- runs
# ranks_ok LOG NP: each of the NP ranks printed once "shympi initialized:
# ID NP" (shympi_setup, src/utils/shympi/mpi_node.f90; printed only when
# the run is parallel)
ranks_ok() {
  awk -v np="$2" '/shympi initialized:/ { n++; if ($4 == np && $3 >= 0 && $3 < np) seen[$3]++ }
    END { ok = (n == np); for (i = 0; i < np; i++) if (seen[i] != 1) ok = 0; exit !ok }' "$1"
}
run() {  # DIR NP NAME: NAME.str in DIR, log NAME.log, exit code in exit
  local d="$1" r
  if [ "$2" = 1 ]; then
    ( cd "$d" && timeout 600 prlimit --core=1:1 "$SHY" "$3.str" < /dev/null > "$3.log" 2>&1 )
  else
    ( cd "$d" && timeout 600 prlimit --core=1:1 "$MPIRUN" --oversubscribe --bind-to none -np "$2" \
        "$SHY" "$3.str" < /dev/null > "$3.log" 2>&1 )
  fi
  r=$?
  echo "$r" > "$d/exit"
  return "$r"
}
runok() {  # DIR NP NAME TAG: the run ended, on NP processes; a read run restarted
  local d="$1" log="$1/$3.log"
  if [ "$(cat "$d/exit" 2> /dev/null)" != 0 ] || ! grep -q "simulation end" "$log"; then
    tail -3 "$log" | sed 's/^/    /'
    fail "$4: run $3 did not end (exit code $(cat "$d/exit" 2> /dev/null), log $log)"; return 1
  fi
  if [ "${3%_read}" != "$3" ] && ! grep -q "A restart has been performed" "$log"; then
    fail "$4: the log of $3 does not say 'A restart has been performed' ($log)"; return 1
  fi
  if [ "$2" != 1 ] && ! ranks_ok "$log" "$2"; then
    fail "$4: run $3 does not show $2 MPI processes: $(grep -c 'shympi initialized:' "$log") 'shympi initialized:' lines ($log)"
    return 1
  fi
  return 0
}
compare() {  # TAG DIM PREFIX DIR TRST_H TEND_H
  local d="$4"
  python3 -B - "$HERE" "$2" "$5" "$6" "$RTOL" "$d/c/$3_cont" "$d/r/$3_read" <<'PY' || fail "$1: r differs from c (above)"
import datetime
import sys
import numpy as np
here, dim, trst_h, tend_h, rtol, cbase, rbase = sys.argv[1:8]
dim, trst_h, tend_h, rtol = int(dim), int(trst_h), int(tend_h), float(rtol)
sys.path.insert(0, here)
import shy_maxdiff as sm  # noqa: E402

DATE = datetime.datetime(2009, 1, 1)       # date of every file of the runs
TRST = trst_h * 3600.                      # restart time, seconds from DATE
HOURS = [3600. * h for h in range(trst_h + 1, tend_h + 1)]
VARS = (851, 852, 853)
NAMES = {851: 'bed mass', 852: 'bed mass per area', 853: 'bed height'}
ok = True


def stamp(h):
    return (DATE + datetime.timedelta(hours=h)).strftime('%Y-%m-%d::%H:%M:%S')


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
    out, sizes = {}, set()
    for t, iv, size, v in data:
        if (t, iv) in out:
            sys.exit('  %s: two records of %d at %g h' % (path, iv, t / 3600.))
        out[(t, iv)] = np.frombuffer(v, dtype='<f4').astype(float)
        sizes.add(size)
    return start, out, sizes


cs, c, _ = load(cbase + '.ssed.shy')
rs, r, _ = load(rbase + '.ssed.shy')
if cs != rs:
    sys.exit('  the .ssed.shy files have other start dates: %s %s' % (cs, rs))
if dim == 3:
    _, _, sizes = load(cbase + '.csed.shy')
    lmax = max(s[2] for s in sizes) if sizes else 0
    if lmax <= 1:
        bad('c .csed.shy: records of %d layer(s), not a 3D run' % lmax)
    else:
        print('  c .csed.shy: %d layers' % lmax)
want = {(t, iv) for t in HOURS for iv in VARS}
span = 'hours %d-%d' % (trst_h + 1, tend_h)
if set(r) != want:
    bad('r .ssed.shy: %d records, not the %d of 851/852/853 at every one of %s (missing %d, other %d)'
        % (len(r), len(want), span, len(want - set(r)), len(set(r) - want)))
if not want <= set(c):
    bad('c .ssed.shy lacks %d of the records at %s' % (len(want - set(c)), span))
if (TRST, 851) not in c or not (c[(TRST, 851)] > 0).any():
    bad('c .ssed.shy: no bed mass above zero at the restart time (hour %d)' % trst_h)
ctimes = sorted({t for t, iv in c})
for iv in VARS:
    worst, wt, n = 0., None, 0
    peak = None              # 3d: each node's largest |c| up to the hour
    for t in ctimes:
        a = c[(t, iv)]
        peak = np.abs(a) if peak is None or peak.shape != a.shape else np.maximum(peak, np.abs(a))
        if t not in HOURS or (t, iv) not in r:
            continue
        b = r[(t, iv)]
        if a.shape != b.shape:
            bad('%d at hour %g: %d values in c, %d in r' % (iv, t / 3600., a.size, b.size))
            continue
        if not (np.isfinite(a).all() and np.isfinite(b).all()):
            bad('%d at hour %g: a value that is not a finite number' % (iv, t / 3600.))
            continue
        ref = np.abs(a) if dim == 2 else peak
        den = np.maximum(ref, 1e-6 * ref.max())
        rel = np.where(den > 0, np.abs(b - a) / np.where(den > 0, den, 1.), np.where(b != a, np.inf, 0.))
        n += 1
        if rel.max() > worst:
            worst, wt = float(rel.max()), t / 3600.
    line = '%d %-18s %2d records compared, largest relative difference%s %.3e%s' % (
        iv, NAMES[iv], n, '' if dim == 2 else ' (to the node\'s largest bed)', worst,
        '' if wt is None else ' (hour %g)' % wt)
    if worst > rtol:
        bad(line + ' > %g' % rtol)
    else:
        print('  ' + line)


def number(x):
    try:
        return float(x)
    except ValueError:      # e.g. a field of asterisks: no number
        return float('nan')


def sedimt(path):
    out = {}
    for ln in open(path, errors='replace'):
        w = ln.split()
        if len(w) == 5 and w[0] == 'sedimt:':
            out[w[1]] = [number(x) for x in w[2:]]
    return out


ci, ri = sedimt(cbase + '.inf'), sedimt(rbase + '.inf')
cafter = {k: v for k, v in ci.items() if k > stamp(trst_h)}
if not ri:
    bad('r .inf: no sedimt: line')
elif set(ri) != set(cafter):
    bad('r .inf: %d sedimt: lines, c %d after the restart time; %d times of r are not in c'
        % (len(ri), len(cafter), len(set(ri) - set(cafter))))
else:
    # a value that is not a finite number (NaN, an infinity, no number)
    # fails: max() and the comparison with RTOL would let a NaN pass
    nonfinite = sorted(k for k in ri if not np.isfinite(ri[k] + cafter[k]).all())
    if nonfinite:
        bad('sedimt: %d lines of c or r hold a value that is not a finite number, the first at %s: c %s, r %s'
            % (len(nonfinite), nonfinite[0], cafter[nonfinite[0]], ri[nonfinite[0]]))
    worst = [0., 0., 0.]
    for k, b in ri.items():
        a = cafter[k]
        if k in nonfinite:
            continue
        for j in range(3):
            d = abs(b[j] - a[j]) / abs(a[j]) if a[j] != 0 else (0. if b[j] == 0 else np.inf)
            worst[j] = max(worst[j], d)
    last = max(ri)
    if last != stamp(tend_h):
        bad('r .inf: the last sedimt: line is at %s, not %s' % (last, stamp(tend_h)))
    line = ('sedimt: %d lines compared, largest relative difference suspended %.2e, bed %.2e, total %.2e'
            % (len(ri), worst[0], worst[1], worst[2]))
    if max(worst) > rtol:
        bad(line + ' > %g' % rtol)
    else:
        print('  ' + line)
    print('  last sedimt: %s  c %s  r %s' % (last, '  '.join('%.6e' % x for x in cafter[last]),
                                              '  '.join('%.6e' % x for x in ri[last])))
sys.exit(0 if ok else 1)
PY
}
case_run() {  # NP CASE PREFIX DIM TRST_H TEND_H
  local np="$1" d="$P/np$1/$2" tag="$2 np $1" x pc okc
  echo "=== $tag"
  for x in c w r; do
    mkdir -p "$d/$x" && ln -s ../../../GRID "$d/$x/GRID" && ln -s "$HERE/INPUT" "$d/$x/INPUT" || exit 1
  done
  cp "$P/$3_cont.str" "$d/c/" && cp "$P/$3_write.str" "$d/w/" && cp "$P/$3_read.str" "$d/r/" || exit 1
  run "$d/c" "$np" "$3_cont" & pc=$!
  run "$d/w" "$np" "$3_write"
  wait "$pc"
  runok "$d/c" "$np" "$3_cont" "$tag"; okc=$?
  runok "$d/w" "$np" "$3_write" "$tag" || return
  cp "$d/w/$3_write.rst" "$d/r/" || { fail "$tag: w wrote no restart file"; return; }
  run "$d/r" "$np" "$3_read"
  runok "$d/r" "$np" "$3_read" "$tag" || return
  [ "$okc" = 0 ] || return
  compare "$tag" "$4" "$3" "$d" "$5" "$6"
}

for np in $NPS; do
  case_run "$np" 2d mm_rst_ssedi 2 48 96
  case_run "$np" 3d ss3d 3 12 24
done

verdict

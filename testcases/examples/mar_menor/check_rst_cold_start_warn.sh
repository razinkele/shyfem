#!/bin/bash
#------------------------------------------------------------------------
# A run read from a restart file must say which models start again from
# their initial values, because the restart file holds no state of
# theirs, and must go on running (a warning, never a stop).
#
# The restart file has no record of the ice model (icemod > 0) or of the
# sediment transport (isedi > 0), so a run read from it started both from
# their initial values without a word; the restart table only lists what
# the file holds.  An AQUABC build wrote ieco = ibio and no ecological
# record, and a reader then marked the ecological model (id 6) as read
# and used.  Now rst_perform_restart (src/shyfem/restart.f90) writes,
# after the table:
#   *** warning: the restart file holds no ice model state (icemod = N):
#   ***   the ice model starts from its initial values
# (when the heat flux runs: the ice model is stepped only inside it),
#   *** warning: the restart file holds no sediment-transport state (isedi = N):
#   ***   suspended sediment and the sediment bed start from their initial values (the depth is restored)
# (with "(the depth is not restored)" when flgrst leaves the depth out or
# the file lacks it), and, for a model that reads no ecological record while ibio > 0,
#   *** warning: the restart file holds no ecological model data this program reads (ibio = N):
#   ***   the file says ieco = N, but the ecological model of this program (AQUABC) writes no restart records and reads none
#   ***   the ecological model starts from its initial conditions
# (the second line only when the file says ieco > 0); an AQUABC build
# writes ieco = 0 and marks id 6 as not available.
#
# Pairs, each a write run w (2009-01-01 00:00-01:00, restart file with
# its last record) and a read run r from that record (itrst = -1,
# ityrst = 0: no file or no record is an error) to 02:00, from
# mm_hyd_41.str without its tilt lines (ztilt, ktilt; tilting stops on
# several processes): 3D, GOTM, heat flux from INPUT/qflux09.txt:
#   ctrl     as it is: r has none of these warnings
#   ice      icemod = 1 in both: r has the two ice lines once, no
#            sediment line, and says the ice model is active
#            ("shyice is active", "qflux3d: bqflux,bheat,bice:  T T T")
#   sedi     a $sedtr section (isedi = 1, sedgrs = 0.1 0.2) in both: r has
#            the two sediment lines once, no ice line, and says "Sediment
#            model initialized"
#   sedi_nodepth  sedi with flgrst = 11111101 in r (every record of ids 1
#            to 8 but the depth, id 2): r's table has id 2 as "F T F",
#            and r has the first sediment line once and the second with
#            "(the depth is not restored)" once, not "(... is restored)"
#            (flgrst is read in single precision, so a value of more
#            than 8 digits, ids 9 and 10, is not exact; 11111101 is)
#   ice_npN  icemod = 1, on NP processes (default 2; NP 1 leaves it
#            out): r has the two ice lines from 1 to NP times each
#            (every process writes the table and the warnings) and no
#            sediment line, and the log has "shympi initialized: ID NP"
#            once from each rank 0 to NP-1.  (Until the sediment
#            transport model was refused on several processes, this row
#            had the $sedtr section too; such a run now stops at start-up,
#            which check_serial_only.sh tests.)
# Every run ends (exit code 0, "simulation end"), and every r says "A
# restart has been performed".
# With AQUABC_BIN_DIR, the bin folder of a build with ECOLOGICAL=AQUABC
# (shyfem and rstinf), three more rows on the file of an AQUABC build of
# before: a 2D run of that build (mm_rst_ssedi_write.str to 01:00, ibio =
# 0) writes a restart file, whose ieco record is then set to 1 (the patch
# walks the record markers and checks the file's tail: nlv-1 = 0, ieco,
# imerc and ibfm 0, issedi 1, the bed sediment of every node):
#   aq_rstinf  rstinf of the build lists id 6 (ecological model) as F
#   aq_ibio0   a read run with ibio = 0 to 02:00 ends, and its table has
#              id 6 as "T F F" (wanted, not available, not used)
#   aq_ibio1   a read run with ibio = 1: its table has id 6 as "T F F"
#              and the log has the three ecological lines.  Without
#              AQUABC's input files the model cannot take a step (it
#              stops at its first step on the empty parameter file name),
#              so this run ends at the record's time: no step, the run
#              stops in setup_time after the restart, and the row
#              requires that stop's own lines ("itend too small, no time
#              step will be performed", "error stop setup_time: dtend"),
#              so that another stop or a crash fails it
# Without AQUABC_BIN_DIR these rows print SKIPPED and do not fail the
# check: a default build (ECOLOGICAL=NONE) stops on a file with ieco > 0,
# before and after the change, so it cannot show either.
#
# Usage:  [AQUABC_BIN_DIR=DIR] ./check_rst_cold_start_warn.sh [NP]
# Needs shyfem, shypre and prlimit on PATH, and mpirun (an OpenMPI build)
# for NP > 1, python3 for the AQUABC rows; SHYFEM_BIN=DIR puts DIR first
# on PATH (a relative DIR or AQUABC_BIN_DIR, and a program found through
# a relative PATH entry, are taken from the caller's folder).  Every
# model run has timeout and prlimit --core=1:1 (a crash
# leaves no core dump); mpirun runs with --oversubscribe --bind-to none
# and HWLOC_COMPONENTS=-opencl (unless set).  Works in a folder made with
# mktemp -d under ${TMPDIR:-/tmp} (the basins are built there with shypre
# from GRID/MM_coarse_smooth.grd and GRID/MM_coarse.grd, INPUT is linked,
# the STR files are made there with sed), so nothing in this folder
# changes.  The folder is removed when every row passes and kept
# otherwise (its path is printed before the verdict, which is the last
# line: "COLD START WARNING CHECK: PASS" or "COLD START WARNING CHECK:
# FAIL"; exit 0 or 1).  Takes about 6 s (7 s with the AQUABC rows) on the
# development machine.
#------------------------------------------------------------------------
set -u
NP="${1:-2}"
case "$NP" in ''|*[!0-9]*|0) echo "usage: [AQUABC_BIN_DIR=DIR] $0 [NP]"; exit 2 ;; esac
HERE="$(cd "$(dirname "$0")" && pwd)" || exit 1
# the runs work in folders of their own: SHYFEM_BIN, AQUABC_BIN_DIR and
# the programs found on PATH are made absolute here, from the caller's
# folder (a relative PATH entry would no longer find them)
abspath() { case "$1" in /*) printf '%s\n' "$1" ;; *) printf '%s\n' "$PWD/$1" ;; esac; }
if [ -n "${SHYFEM_BIN:-}" ]; then
  d="$(cd "$SHYFEM_BIN" 2> /dev/null && pwd)" || { echo "COLD START WARNING CHECK: FAIL (SHYFEM_BIN=$SHYFEM_BIN is not a folder)"; exit 1; }
  PATH="$d:$PATH"
fi
export HWLOC_COMPONENTS="${HWLOC_COMPONENTS:--opencl}"
AQ=""
if [ -n "${AQUABC_BIN_DIR:-}" ]; then
  AQ="$(cd "$AQUABC_BIN_DIR" 2> /dev/null && pwd)" \
    || { echo "COLD START WARNING CHECK: FAIL (AQUABC_BIN_DIR=$AQUABC_BIN_DIR is not a folder)"; exit 1; }
fi
tools="shyfem shypre prlimit"
[ "$NP" -gt 1 ] && tools="$tools mpirun"
[ -n "$AQ" ] && tools="$tools python3"
for t in $tools; do
  command -v "$t" > /dev/null 2>&1 || { echo "COLD START WARNING CHECK: FAIL ($t is not on PATH)"; exit 1; }
done
for f in GRID/MM_coarse_smooth.grd GRID/MM_coarse.grd mm_hyd_41.str mm_rst_ssedi_write.str \
         INPUT/level_Mar_Menor.dat INPUT/S_MarMenor.txt INPUT/T_MarMenor.txt INPUT/river.txt \
         INPUT/wind09.txt INPUT/qflux09.txt INPUT/rain09.txt INPUT/gotmturb.nml; do
  [ -f "$HERE/$f" ] || { echo "COLD START WARNING CHECK: FAIL (missing $HERE/$f)"; exit 1; }
done
if [ -n "$AQ" ]; then
  for t in shyfem rstinf; do
    [ -x "$AQ/$t" ] || { echo "COLD START WARNING CHECK: FAIL (AQUABC_BIN_DIR=$AQ has no $t)"; exit 1; }
  done
fi
SHY="$(abspath "$(command -v shyfem)")"; SHYPRE="$(abspath "$(command -v shypre)")"
MPIRUN="$(command -v mpirun)" && MPIRUN="$(abspath "$MPIRUN")"
P="$(mktemp -d "${TMPDIR:-/tmp}/coldwarn.XXXXXX")" || exit 1
T0=$(date +%s)
echo "cold start warning check: $SHY, NP $NP, AQUABC_BIN_DIR ${AQ:-(not set)}, in $P  $(date +%H:%M:%S)"
rc=0; nf=0     # nf: the number of failures so far (a row passes if it adds none)
fail() { echo "COLD START WARNING CHECK FAIL: $*"; rc=1; nf=$(( nf + 1 )); }
verdict() {
  echo "  $(( $(date +%s) - T0 )) s"
  if [ "$rc" = 0 ]; then
    rm -rf "$P"; echo "COLD START WARNING CHECK: PASS"
  else
    echo "  files kept in $P"; echo "COLD START WARNING CHECK: FAIL"
  fi
  exit "$rc"
}

ICE1=' *** warning: the restart file holds no ice model state (icemod = 1):'
ICE2=' ***   the ice model starts from its initial values'
SED1=' *** warning: the restart file holds no sediment-transport state (isedi = 1):'
SED2=' ***   suspended sediment and the sediment bed start from their initial values (the depth is restored)'
SED2N=' ***   suspended sediment and the sediment bed start from their initial values (the depth is not restored)'
ECO1=' *** warning: the restart file holds no ecological model data this program reads (ibio = 1):'
ECO2=' ***   the file says ieco = 1, but the ecological model of this program (AQUABC) writes no restart records and reads none'
ECO3=' ***   the ecological model starts from its initial conditions'
ANY='the restart file holds no'

#--- the basins
for g in MM_coarse_smooth MM_coarse; do
  mkdir -p "$P/bas" && cp "$HERE/GRID/$g.grd" "$P/bas/" || exit 1
  ( cd "$P/bas" && timeout 300 prlimit --core=1:1 "$SHYPRE" "$g.grd" < /dev/null > "shypre_$g.log" 2>&1 )
  [ -s "$P/bas/$g.bas" ] || { fail "shypre failed on $g.grd (log $P/bas/shypre_$g.log)"; verdict; }
done

#--- the STR files
# mk41 NAME ITEND LINES: mm_hyd_41.str without tilt, run name NAME, itend
# ITEND, the lines LINES (\n-separated, sed) after the line "ibarcl = 3"
mk41() {
  sed -e '/^[[:space:]]*ztilt[[:space:]]*=/d' -e '/^[[:space:]]*ktilt[[:space:]]*=/d' \
      -e "s/^\([[:space:]]*\)mm_hyd_41[[:space:]]*$/\1$1/" \
      -e "s/itend = '2009-01-31'/itend = '$2'/" \
      -e "s/^[[:space:]]*ibarcl = 3[[:space:]]*$/&\n$3/" "$HERE/mm_hyd_41.str"
}
strok() {  # FILE PATTERN COUNT
  [ "$(grep -c -- "$2" "$1")" = "$3" ] || fail "$(basename "$1"): expected $3 line(s) matching '$2' after the edit"
}
mkpair() {  # DIR ICE(yes/no) SEDTR(yes/no) [FLGRST of r]
  local d="$P/$1" f ice="" nice=0 nsed=0 rl="" nfl=0
  [ "$2" = yes ] && { ice="        icemod = 1\n"; nice=1; }
  [ "$3" = yes ] && nsed=1
  [ -n "${4:-}" ] && { rl="\n        flgrst = $4"; nfl=1; }
  mkdir -p "$d" && ln -s ../bas "$d/GRID" && ln -s "$HERE/INPUT" "$d/INPUT" || exit 1
  mk41 w "2009-01-01::01" "$ice        idtrst = -1\n        itmrst = -1" > "$d/w.str"
  mk41 r "2009-01-01::02" "$ice        itrst = -1\n        ityrst = 0$rl" \
    | sed -e "s/^\$name[[:space:]]*$/&\n        restrt = 'w.rst'/" > "$d/r.str"
  for f in w r; do
    [ "$3" = yes ] && sed -i -e "s/^\$extra[[:space:]]*$/\$sedtr\n        isedi = 1\n        sedgrs = 0.1 0.2\n\$end\n\n&/" "$d/$f.str"
    strok "$d/$f.str" 'tilt' 0
    strok "$d/$f.str" "^[[:space:]]*$f[[:space:]]*$" 1
    strok "$d/$f.str" '^        icemod = 1$' "$nice"
    strok "$d/$f.str" '^        isedi = 1$' "$nsed"
    strok "$d/$f.str" '^\$sedtr$' "$nsed"
  done
  strok "$d/w.str" "itend = '2009-01-01::01'" 1; strok "$d/w.str" '^        idtrst = -1$' 1
  strok "$d/w.str" '^        itmrst = -1$' 1
  strok "$d/r.str" "itend = '2009-01-01::02'" 1; strok "$d/r.str" '^        itrst = -1$' 1
  strok "$d/r.str" '^        ityrst = 0$' 1; strok "$d/r.str" "^        restrt = 'w.rst'$" 1
  strok "$d/r.str" "^        flgrst = ${4:-}$" "$nfl"; strok "$d/w.str" 'flgrst' 0
}
mkpair ctrl no no
mkpair ice yes no
mkpair sedi no yes
mkpair sedi_nodepth no yes 11111101
[ "$NP" -gt 1 ] && mkpair "ice_np$NP" yes no
[ "$rc" = 0 ] || verdict

#--- runs
ranks_ok() {  # LOG NP: "shympi initialized: ID NP" once from each rank
  awk -v np="$2" '/shympi initialized:/ { n++; if ($4 == np && $3 >= 0 && $3 < np) seen[$3]++ }
    END { ok = (n == np); for (i = 0; i < np; i++) if (seen[i] != 1) ok = 0; exit !ok }' "$1"
}
run() {  # DIR NAME NP [BIN]: run NAME.str in DIR, log NAME.log, exit code in NAME.exit
  local d="$P/$1" bin="${4:-$SHY}"
  if [ "$3" = 1 ]; then
    ( cd "$d" && timeout 600 prlimit --core=1:1 "$bin" "$2.str" < /dev/null > "$2.log" 2>&1 )
  else
    ( cd "$d" && timeout 600 prlimit --core=1:1 "$MPIRUN" --oversubscribe --bind-to none -np "$3" \
        "$bin" "$2.str" < /dev/null > "$2.log" 2>&1 )
  fi
  echo $? > "$d/$2.exit"
}
ended() {  # DIR NAME NP: exit 0, "simulation end", ranks; r: restart performed
  local log="$P/$1/$2.log" st
  st="$(cat "$P/$1/$2.exit" 2> /dev/null)"
  if [ "$st" != 0 ] || ! grep -q "simulation end" "$log" 2> /dev/null; then
    [ -f "$log" ] && tail -3 "$log" | sed 's/^/    /'
    fail "$1: run $2 did not end (exit code ${st:-none: not run}, log $log)"; return 1
  fi
  if [ "$3" != 1 ] && ! ranks_ok "$log" "$3"; then
    fail "$1: run $2 does not show $3 MPI processes ($log)"; return 1
  fi
  if [ "${2#r}" != "$2" ] && ! grep -q "A restart has been performed" "$log"; then
    fail "$1: run $2 does not say 'A restart has been performed' ($log)"; return 1
  fi
  return 0
}
count() {  # DIR NAME TEXT LO HI: TEXT (fixed string) LO to HI times in the log
  local n
  n="$(grep -cF -- "$3" "$P/$1/$2.log")"
  if [ "$n" -lt "$4" ] || [ "$n" -gt "$5" ]; then
    fail "$1: $2.log has '$3' $n times, expected $4$([ "$4" = "$5" ] || echo " to $5")"
  fi
}
pair() {  # DIR NP: w, then r if w ended with exit 0 (judged below)
  run "$1" w "$2"
  [ "$(cat "$P/$1/w.exit")" = 0 ] && run "$1" r "$2"
}
pair ctrl 1 & p1=$!
pair ice 1 & p2=$!
pair sedi 1 & p3=$!
pair sedi_nodepth 1 & p5=$!
p4=""
if [ "$NP" -gt 1 ]; then pair "ice_np$NP" "$NP" & p4=$!; fi
wait $p1 $p2 $p3 $p4 $p5
for d in ctrl ice sedi sedi_nodepth $([ "$NP" -gt 1 ] && echo "ice_np$NP"); do
  np=1; [ "$d" = "ice_np$NP" ] && np="$NP"
  ended "$d" w "$np" && ended "$d" r "$np" || continue
  n0=$nf
  case "$d" in
    ctrl) count ctrl r "$ANY" 0 0 ;;
    ice)  count ice r "$ICE1" 1 1; count ice r "$ICE2" 1 1; count ice r "$ANY" 1 1
          count ice r "shyice is active:" 1 1; count ice r "qflux3d: bqflux,bheat,bice:  T T T" 1 1 ;;
    sedi) count sedi r "$SED1" 1 1; count sedi r "$SED2" 1 1; count sedi r "$ANY" 1 1
          count sedi r "Sediment model initialized" 1 1 ;;
    sedi_nodepth)
          count "$d" r "$SED1" 1 1; count "$d" r "$SED2N" 1 1; count "$d" r "$SED2" 0 0
          count "$d" r "$ANY" 1 1; count "$d" r "Sediment model initialized" 1 1
          n="$(grep -cE '^ +2 +F +T +F +depth' "$P/$d/r.log")"
          [ "$n" = 1 ] || fail "$d: r's table does not have id 2 (depth) as F T F ($P/$d/r.log)" ;;
    *)    for s in "$ICE1" "$ICE2"; do count "$d" r "$s" 1 "$NP"; done
          count "$d" r "$SED1" 0 0; count "$d" r "$ANY" 1 "$NP" ;;
  esac
  if [ "$nf" = "$n0" ]; then
    echo "  $d: w and r ended, r: $(grep -cF "$ANY" "$P/$d/r.log") 'the restart file holds no' lines, as required"
  else
    l="$(grep -E '^ \*\*\* ' "$P/$d/r.log" | sort | uniq -c | head -8)"
    echo "    the '*** ' lines of r.log:"; echo "${l:-(none)}" | sed 's/^/      /'
  fi
done

#--- AQUABC
if [ -z "$AQ" ]; then
  echo "  aq_rstinf aq_ibio0 aq_ibio1: SKIPPED (need AQUABC_BIN_DIR, a build with ECOLOGICAL=AQUABC)"
  verdict
fi
d="$P/aq"; n0=$nf
mkdir "$d" && ln -s ../bas "$d/GRID" || exit 1
sed -e 's/^\([[:space:]]*\)mm_rst_ssedi_write[[:space:]]*$/\1aqw/' \
    -e "s/itend = '2009-01-03'/itend = '2009-01-01::01'/" "$HERE/mm_rst_ssedi_write.str" > "$d/aqw.str"
# ra0, ra1: read aqw_eco.rst; ra1 ends at the record's time (no step)
for c in 0 1; do
  te="2009-01-01::02"; [ "$c" = 1 ] && te="2009-01-01::01"
  { sed -e "s/^\([[:space:]]*\)mm_rst_ssedi_write[[:space:]]*$/\1ra$c/" \
        -e "s/itend = '2009-01-03'/itend = '$te'/" \
        -e "s/^\([[:space:]]*\)issedi = 1[[:space:]]*$/&\n\1ibio = $c/" \
        -e 's/^\([[:space:]]*\)idtrst = -1[[:space:]]*$/\1itrst = -1/' \
        -e 's/^\([[:space:]]*\)itmrst = -1[[:space:]]*$/\1ityrst = 0/' "$HERE/mm_rst_ssedi_write.str"
    printf '\n%s\n%s\n%s\n' '$name' "        restrt = 'aqw_eco.rst'" '$end'
  } > "$d/ra$c.str"
  strok "$d/ra$c.str" "^[[:space:]]*ibio = $c$" 1; strok "$d/ra$c.str" "itend = '$te'" 1
  strok "$d/ra$c.str" '^[[:space:]]*itrst = -1$' 1; strok "$d/ra$c.str" '^[[:space:]]*ityrst = 0$' 1
  strok "$d/ra$c.str" "^        restrt = 'aqw_eco.rst'$" 1
done
strok "$d/aqw.str" "itend = '2009-01-01::01'" 1; strok "$d/aqw.str" '^[[:space:]]*idtrst = -1$' 1
strok "$d/aqw.str" 'ibio' 0
[ "$nf" = "$n0" ] || verdict
run aq aqw 1 "$AQ/shyfem"
if ended aq aqw 1; then
  python3 -I - "$d/aqw.rst" "$d/aqw_eco.rst" <<'PY' || fail "aq: cannot make the file with ieco = 1 (above)"
import struct
import sys
src, dst = sys.argv[1], sys.argv[2]
buf = bytearray(open(src, 'rb').read())
recs = []      # (offset of the payload, length)
p = 0
while p < len(buf):
    (n,) = struct.unpack_from('<i', buf, p)
    if n < 0 or p + 8 + n > len(buf) or struct.unpack_from('<i', buf, p + 4 + n)[0] != n:
        sys.exit('  %s: bad record markers at byte %d' % (src, p))
    recs.append((p + 4, n))
    p += 8 + n
idfile, nvers, nrec = struct.unpack_from('<3i', buf, recs[0][0])
if nvers != 20:
    sys.exit('  %s: version %d, not 20' % (src, nvers))
tail = [struct.unpack_from('<i', buf, o)[0] if n == 4 else None for o, n in recs[-6:-1]]
# writer order (rst_write_record): ..., nlv-1, ieco, imerc, ibfm, issedi, conza
if tail != [0, 0, 0, 0, 1] or recs[-1][1] != 4 * 1402:
    sys.exit('  %s: the tail is %s and a last record of %d bytes, not nlv-1 = 0, ieco = 0, imerc = 0, '
             'ibfm = 0, issedi = 1 and 1402 reals' % (src, tail, recs[-1][1]))
struct.pack_into('<i', buf, recs[-5][0], 1)
open(dst, 'wb').write(buf)
print('  aq: %s: %d records, version 20; its ieco record (record %d) set to 1 in %s'
      % (src.split('/')[-1], len(recs), len(recs) - 4, dst.split('/')[-1]))
PY
fi
if [ -s "$d/aqw_eco.rst" ]; then
  ( cd "$d" && timeout 300 prlimit --core=1:1 "$AQ/rstinf" aqw_eco.rst < /dev/null > rstinf.log 2>&1 )
  st=$?
  row="$(grep -E '^ +6 +100000 +[TF] +ecological model' "$d/rstinf.log")"
  if [ "$st" = 0 ] && echo "$row" | grep -qE '^ +6 +100000 +F +ecological model' \
     && grep -q 'turbulence block' "$d/rstinf.log"; then
    echo "  aq_rstinf: exit 0, id 6 is F:$row"
  else
    fail "aq_rstinf: exit $st, id 6 row '$row' (wanted F, and the version 20 lines after it; log $d/rstinf.log)"
  fi
  run aq ra0 1 "$AQ/shyfem"
  if ended aq ra0 1; then
    row="$(grep -E '^ +6 +[TF] +[TF] +[TF] +ecological model' "$d/ra0.log")"
    if echo "$row" | grep -qE '^ +6 +T +F +F +ecological model'; then
      echo "  aq_ibio0: ended, id 6 is T F F:$row"
    else
      fail "aq_ibio0: id 6 row '$row', wanted T F F ($d/ra0.log)"
    fi
  fi
  run aq ra1 1 "$AQ/shyfem"
  n1=$nf
  row="$(grep -E '^ +6 +[TF] +[TF] +[TF] +ecological model' "$d/ra1.log")"
  echo "$row" | grep -qE '^ +6 +T +F +F +ecological model' || fail "aq_ibio1: id 6 row '$row', wanted T F F ($d/ra1.log)"
  grep -q "A restart has been performed" "$d/ra1.log" || fail "aq_ibio1: no 'A restart has been performed' ($d/ra1.log)"
  for s in "$ECO1" "$ECO2" "$ECO3"; do count aq ra1 "$s" 1 1; done
  count aq ra1 "itend too small, no time step will be performed" 1 1
  count aq ra1 "error stop setup_time: dtend" 1 1
  [ "$nf" = "$n1" ] && echo "  aq_ibio1: id 6 is T F F, the three ecological lines, then the stop of setup_time (exit $(cat "$d/ra1.exit"))"
fi
verdict

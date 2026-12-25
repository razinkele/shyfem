#!/bin/bash
#------------------------------------------------------------------------
# The partition quality limit pqual stops a run whose partition is worse.
#
# At the start of a run on several processes the master computes a
# quality index of the METIS partition (smaller is better, printed as
# "partition quality:"), and the run stops when it is above pqual
# (default 2.5).  That check never fired: it compared pqual with the
# variable pquality of module shympi, which nothing set (the index went
# to a local variable of handle_partition), so it always compared 0; and
# it read pqual with nint, so 2.5 meant 3 and 1.7 meant 2.
#
# Usage:  ./check_partition_quality.sh [NP]     (default 4, NP > 1)
#
# Each row runs a scratch copy of mm_hyd_41.str cut to one hour (run name
# of its own, made by sed in this folder, its outputs and partition files
# removed at the end, and partition.* files that were in this folder put
# back; the logs go to a folder made with mktemp under ${TMPDIR:-/tmp},
# removed when every row passed, kept and named when one failed).  A run has ended only if it exits with 0, its log has
# "simulation end" and no "STOP" line.
#
#   1. NP processes, pqual left out: the run ends, and its log has the
#      index Q ("partition quality:"), 0 < Q < 2.5 (1.75 for
#      MM_coarse_smooth on 4 processes).
#   2. NP processes, pqual = Q - 0.05 (two decimals): the run stops before
#      the time loop: exit status 33, no "simulation end", the
#      explanation "computed partition quality" printed once (by the
#      master only).  Before the fix it ran to the end.
#   3. one process (no mpirun), pqual = 0.: the run ends (one domain has
#      no partition and no index: the check compares 0 with 0).
#   4. NP = 4 processes on a basin that carries the hand-written partition
#      part_first.grd (docs/reviews/evidence/2026-11-lagrange-mpi/d5, put
#      into MM_coarse with shypre -partition in the mktemp folder; quality
#      2.617, above the default 2.5), pqual left out, the one-hour case of
#      check_setnod_mpi.sh: the run ends, and says "partition of the basin:
#      the limit pqual does not apply".  The limit is for the partition the
#      model makes with METIS (its message points to partition.NP.node.grd,
#      which only a METIS run writes); a partition stored in the basin was
#      chosen by the user and is used as it is.
#
# Needs shyfem, shypre and mpirun (an OpenMPI build) on PATH, git, and
# `make init` done.
# Exit code 0 (PARTITION QUALITY CHECK: PASS) or 1 (... FAIL).
#------------------------------------------------------------------------
set -u
NP="${1:-4}"
case "$NP" in ''|*[!0-9]*) echo "usage: $0 [NP]  (NP > 1)"; exit 2 ;; esac
[ "$NP" -gt 1 ] || { echo "usage: $0 [NP]  (NP > 1)"; exit 2; }
HERE="$(cd "$(dirname "$0")" && pwd)" || exit 1
cd "$HERE" || exit 1
rc=0
fail() { echo "PARTITION QUALITY CHECK FAIL: $*"; rc=1; }

for t in shyfem shypre mpirun git; do
  command -v "$t" > /dev/null 2>&1 || { echo "PARTITION QUALITY CHECK FAIL: $t is not on PATH"; exit 1; }
done
[ -f GRID/MM_coarse_smooth.bas ] || { echo "PARTITION QUALITY CHECK FAIL: GRID/MM_coarse_smooth.bas is missing: run 'make init'"; exit 1; }

SCR="$(mktemp -d "${TMPDIR:-/tmp}/pquality.XXXXXX")" || exit 1
TAG="pq$$_"			# the _ ends the PID: the cleanup glob of PID 123 misses PID 1234
# a run writes partition.NP.* in this folder: keep the ones that were here
PSAVE="$SCR/partition-saved"
nosave() { rm -rf "$SCR"; echo "PARTITION QUALITY CHECK FAIL: cannot keep a copy of $1 in $PSAVE"; exit 1; }
mkdir "$PSAVE" || nosave "the partition files"
for f in partition.*; do
  [ -e "$f" ] || continue
  cp -p "$f" "$PSAVE/" || nosave "$f"
done
DROP_SCR=0			# set on PASS: then $SCR goes, after the partition files are back
cleanup() {
  local f ok=1
  trap - EXIT			# once: INT/TERM run it and then exit, which would run it again
  for f in "$HERE/${TAG}"*; do [ -e "$f" ] && rm -f "$f"; done
  rm -f "$HERE"/partition.*
  for f in "$PSAVE"/partition.*; do
    [ -e "$f" ] || continue
    cp -p "$f" "$HERE/" || { ok=0; echo "PARTITION QUALITY CHECK: cannot put back $f: the copies stay in $PSAVE"; }
  done
  if [ "$DROP_SCR" = 1 ] && [ "$ok" = 1 ]; then rm -rf "$SCR"; fi
}
trap cleanup EXIT
trap 'cleanup; exit 130' INT TERM

[ "$(grep -c '^        mm_hyd_41$' mm_hyd_41.str)" = 1 ] \
  || { echo "PARTITION QUALITY CHECK FAIL: cannot find the run name line of mm_hyd_41.str"; exit 1; }

# make_str NAME [PQUAL]: the scratch copy NAME.str of mm_hyd_41.str, one
# hour (and pqual = PQUAL)
make_str() {
  local extra="        pqual = ${2:-}"
  sed -e '/^[[:space:]]*ztilt[[:space:]]*=/d' -e '/^[[:space:]]*ktilt[[:space:]]*=/d' \
      -e "s/^        mm_hyd_41\$/        $1/" \
      -e "s/itanf = '[^']*'/itanf = '2009-01-01'/" \
      -e "s/itend = '[^']*'/itend = '2009-01-01::01:00:00'/" \
      -e "s/idtout = '[^']*'/idtout = '1800s'/" \
      mm_hyd_41.str > "$1.str"
  if [ -n "${2:-}" ]; then
    sed -i "s/^\(        iturb = 1      ievap = 1       hmin = 1\.    aapar = 0\.\)\$/\1\n$extra/" "$1.str"
    [ "$(grep -c "^$extra\$" "$1.str")" = 1 ] \
      || { echo "PARTITION QUALITY CHECK FAIL: a sed expression did not apply to $1.str"; exit 1; }
  fi
  [ "$(grep -c "itend = '2009-01-01::01:00:00'" "$1.str")" = 1 ] \
    || { echo "PARTITION QUALITY CHECK FAIL: a sed expression did not apply to $1.str"; exit 1; }
}

ended() { [ "$1" = 0 ] && grep -q "simulation end" "$2" && ! grep -q "STOP" "$2"; }

# run RUN [NP]: runs RUN.str (on NP processes); sets R to the exit status
run() {
  if [ -n "${2:-}" ]; then
    timeout 600 nice -n 10 mpirun --oversubscribe -np "$2" shyfem "$1.str" > "$SCR/$1.log" 2>&1; R=$?
  else
    timeout 600 nice -n 10 shyfem "$1.str" > "$SCR/$1.log" 2>&1; R=$?
  fi
}

echo "=== 1. $NP processes, pqual left out"
make_str "${TAG}a"
run "${TAG}a" "$NP"
Q=$(grep -a 'partition quality:' "$SCR/${TAG}a.log" | head -1 | awk '{print $NF}')
echo "  exit $R, partition quality ${Q:-not printed}"
ended "$R" "$SCR/${TAG}a.log" || fail "row 1: the run did not end (exit $R)"
awk -v q="${Q:-x}" 'BEGIN { exit !(q+0 > 0 && q+0 < 2.5) }' \
  || fail "row 1: the partition quality '${Q:-}' is not between 0 and 2.5"

if awk -v q="${Q:-x}" 'BEGIN { exit !(q+0 > 0.1) }'; then
  P=$(awk -v q="$Q" 'BEGIN { printf "%.2f", q - 0.05 }')
  echo "=== 2. $NP processes, pqual = $P (below the quality $Q)"
  make_str "${TAG}b" "$P"
  run "${TAG}b" "$NP"
  n=$(grep -a -c 'computed partition quality' "$SCR/${TAG}b.log")
  echo "  exit $R, 'simulation end' $(grep -a -c 'simulation end' "$SCR/${TAG}b.log"), explanation printed $n time(s)"
  [ "$R" = 33 ] || fail "row 2: exit status $R, not 33, with pqual = $P below the quality $Q"
  grep -a -q 'simulation end' "$SCR/${TAG}b.log" && fail "row 2: the run went to the end with pqual = $P below the quality $Q"
  [ "$n" = 1 ] || fail "row 2: the explanation was printed $n times, not once"
else
  fail "row 2 not run: no partition quality from row 1"
fi

echo "=== 3. one process, pqual = 0."
make_str "${TAG}c" 0.
run "${TAG}c"
echo "  exit $R"
ended "$R" "$SCR/${TAG}c.log" || fail "row 3: the serial run with pqual = 0. did not end (exit $R)"

echo "=== 4. 4 processes on a basin with a hand-written partition (quality above 2.5), pqual left out"
W="$(git -C "$HERE" rev-parse --show-toplevel)"
PART="$W/docs/reviews/evidence/2026-11-lagrange-mpi/d5/part_first.grd"
B="$SCR/basin4"
if [ -f "$PART" ] && [ -d INPUT ] && mkdir -p "$B/GRID" && cp GRID/MM_coarse.grd "$PART" "$B/GRID/" \
   && ( cd "$B/GRID" && shypre -partition part_first.grd MM_coarse.grd > shypre.log 2>&1 ) \
   && grep -q 'reading partitioning file part_first.grd' "$B/GRID/shypre.log" \
   && ln -s "$HERE/INPUT" "$B/INPUT"; then
  cat > "$B/basin4.str" <<'EOF'
$title
        partition quality test: a partition stored in the basin
        basin4
        GRID/MM_coarse
$end

$para
        itanf = '2009-01-01'    itend = '2009-01-01::01:00:00'
        idt = '300s'
        idtout = '1h'
        date = 20090101
        ilin = 1
$end

$bound1
        kbound = 85 86 87 88 89 90 91 92 93 94
         95 96 97 98 99 100 101 102 103 104 105
        106 107 108 109 110 111 112 113 114 115
        116 117 118 119 120 121 122 123 124 125
        126 127 128 129 130 131 132 133 134 135
        136 137 138 139 140 141 142 143 144 145
        146 147 148 149 150 151 152 153 154 155
        156 157 158 159 160 161 162 163 164 165
        166 167 168 169 170 171 172 173 174 175
        176 177
        ibtyp = 1
        boundn = 'INPUT/level_Mar_Menor.dat'
$end
EOF
  ( cd "$B" && timeout 600 nice -n 10 mpirun --oversubscribe -np 4 shyfem basin4.str > run.log 2>&1 ); R=$?
  q4=$(grep -a 'partition quality:' "$B/run.log" | head -1 | awk '{print $NF}')
  echo "  exit $R, partition quality ${q4:-not printed}"
  ended "$R" "$B/run.log" || fail "row 4: the run on the basin partition did not end (exit $R, log $B/run.log)"
  grep -a -q 'using these partitiones' "$B/run.log" || fail "row 4: the basin partition was not used"
  grep -a -q 'partition of the basin: the limit pqual does not apply' "$B/run.log" \
    || fail "row 4: no line 'partition of the basin: the limit pqual does not apply'"
  awk -v q="${q4:-x}" 'BEGIN { exit !(q+0 > 2.5) }' \
    || fail "row 4: the basin partition's quality '${q4:-}' is not above 2.5 (the row tests nothing)"
else
  fail "row 4: cannot make the basin with the partition $PART"
fi

if [ "$rc" -eq 0 ]; then
  DROP_SCR=1			# cleanup removes $SCR once the partition files are back
  echo "PARTITION QUALITY CHECK: PASS"
else
  echo "PARTITION QUALITY CHECK: FAIL (logs kept in $SCR)"
fi
exit "$rc"

#!/bin/bash
#------------------------------------------------------------------------
# femelab -split writes one file per variable, however many there are.
#
# femelab -split writes one output file per scalar variable and three per
# directional pair (the x/y file, its speed and its direction file).  It
# kept the names of the files it opened in a list of 10, and the 11th
# file stopped it with "STOP error stop handle_open_output_file:
# nfill>nmax" and exit status 0: the 11th file was opened but left
# empty, and the time records after the first were never written.
#
# Usage:  ./check_femelab_split.sh
#
# It works in a mktemp -d folder with the femelab found on PATH, on FEM
# files it writes there (formatted, one node, one level, two time
# records, value 1. everywhere), and asserts for each row that femelab
# exits with 0, prints no "error stop", lists every file in its closing
# "the following files have been written" list, and that every output
# file holds both time records (femelab -info on it reads 2 records):
#   1. 11 scalars: 11 files.
#   2. 8 scalars and the wind velocity x/y pair: 11 files (8 + the wind
#      file + windspeed + winddir).
#   3. 27 scalars: 27 files (the list of names starts at 10 and doubles
#      twice).
#
# Exit code 0 (FEMELAB SPLIT CHECK: PASS) or 1 (FEMELAB SPLIT CHECK: FAIL).
#------------------------------------------------------------------------
set -u
rc=0
fail() { echo "FEMELAB SPLIT CHECK FAIL: $*"; rc=1; }

command -v femelab > /dev/null 2>&1 || { echo "FEMELAB SPLIT CHECK FAIL: femelab is not on PATH"; exit 1; }

SCR="$(mktemp -d "${TMPDIR:-/tmp}/femsplit.XXXXXX")" || exit 1

# mkfem FILE NAME... : a formatted FEM file (version 3, one node, one
# level, ntype 0) with one variable per NAME and two time records
mkfem() {
  local out="$1"; shift
  local n=$# t name
  {
    for t in 0 3600; do
      printf '%20d%4d%8d%12d%6d%4d%6d\n' "$t" 3 957839 1 1 "$n" 0
      for name in "$@"; do
        echo "$name"
        echo "           1           1"
        echo "   1.00000    "
      done
    done
  } > "$out"
}

# row NAME NFILES VARIABLE... : split a file with these variables in a
# folder of its own and check the result
row() {
  local name="$1" nfiles="$2"; shift 2
  local dir="$SCR/$name" f n nrec
  mkdir "$dir" || { fail "$name: cannot make $dir"; return; }
  ( cd "$dir" && mkfem in.fem "$@" ) || { fail "$name: cannot write in.fem"; return; }
  ( cd "$dir" && femelab -split in.fem > split.log 2>&1 < /dev/null )
  local ex=$?
  [ "$ex" -eq 0 ] || fail "$name: femelab -split exit $ex (log $dir/split.log)"
  if grep -a -q -i 'error stop' "$dir/split.log"; then
    fail "$name: $(grep -a -i -m1 'error stop' "$dir/split.log")"
  fi
  n=$(ls "$dir"/out.*.fem 2>/dev/null | wc -l)
  [ "$n" -eq "$nfiles" ] || fail "$name: $n output files, expected $nfiles"
  for f in "$dir"/out.*.fem; do
    [ -e "$f" ] || continue
    grep -a -q "^ *$(basename "$f")\$" "$dir/split.log" \
      || fail "$name: $(basename "$f") is not in the closing list"
    nrec=$( cd "$dir" && femelab "$(basename "$f")" 2>&1 < /dev/null \
              | grep -a 'time records read' | awk '{print $1}' )
    [ "$nrec" = "2" ] || fail "$name: $(basename "$f") has '${nrec:-no}' time records, expected 2"
  done
  echo "row $name: femelab exit $ex, $n output files"
}

S11=("water level" "depth" "salinity" "temperature" "density" "oxygen" \
     "discharge" "atmospheric pressure" "solar radiation" "air temperature" \
     "cloud cover")
row scalars11 11 "${S11[@]}"

row pair 11 "water level" "depth" "salinity" "temperature" "density" \
     "oxygen" "discharge" "atmospheric pressure" "wind velocity x" \
     "wind velocity y"

# 27 scalars: registered names with 27 different variable codes (two
# names of one code would write one file)
S34=("${S11[@]}" "precipitation" "evaporation" "wind speed" \
     "wind direction" "wet bulb temperature" "generic tracer" \
     "mass field" "current speed" "current direction" "transport speed" \
     "transport direction" "skin temperature" "w velocity" "rms speed" \
     "current vorticity" "humidity (relative)" )
row many "${#S34[@]}" "${S34[@]}"

if [ "$rc" -eq 0 ]; then
  rm -rf "$SCR"
  echo "FEMELAB SPLIT CHECK: PASS"
else
  echo "FEMELAB SPLIT CHECK: FAIL (files kept in $SCR)"
fi
exit "$rc"

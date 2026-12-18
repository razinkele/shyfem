#!/bin/bash
#------------------------------------------------------------------------
# NetCDF fill gate: `shyelab -outformat nc` (unstructured, the web UI's
# Convert to NetCDF and results map) writes the declared _FillValue (-999),
# not 0.0, in the layers of a node that hold no data.
#
# It runs mm_hyd_41.str (19 layers) for 2 hours, output every 1800 s, the
# tilt lines out, and asserts, at the first record:
#   1. the T/S file: salinity and temperature of each node have a value in
#      layers 1..L and the fill in L+1..19, L the node's layer count as
#      `shyelab -outformat gis` prints it (another writer); some node must
#      have fewer than 19 layers
#   2. the hydro file: the same for u_velocity and v_velocity
#   3. a 2D variable in a file of more than one layer: the 3D weutro file
#      of weutro_box (12 layers, written by an ECOLOGICAL=EUTRO build:
#      weutro_box/check_light.sh; WEUTRO_3D_SHY names another copy, a path
#      from the caller's directory, and the gate fails if it names no
#      readable file; rows 3 and 4 print a SKIP line without the file):
#      ulva_nitrogen_quota (id 742, 2D) has a value in layer 1 and the
#      fill in layers 2..12 at every node
#   4. a 3D map that shyelab computes: -influencemap of that file (its
#      last variable, 742, is 2D) has a value in layers 1..L and the fill
#      below, L from the gis extract of the file's weutrop variables
# Before the fix none of these cells was fill: below the bottom and under
# a 2D record they were 0.0, which a reader that masks _FillValue (xarray,
# the UI's results map) takes as a value.  Row 4 guards the computed map:
# a fill after the layer count of the last input variable would hide
# layers 2..L of it.
#
# Requires the mar_menor basin (make init).  A build without NetCDF
# (NETCDF=false, the default of Rules.make and of CI) cannot write the
# file: the script prints a SKIP line and exits 0.
# Usage:  ./check_nc_fill.sh      (SHYFEM_BIN=<bin dir> for another build)
#------------------------------------------------------------------------
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"
BIN="${SHYFEM_BIN:-$HERE/../../../bin}"
export PATH="$BIN:/usr/bin:$PATH"
# the 3D weutro file of rows 3 and 4, made absolute before any cd; empty
# (the rows SKIP) when WEUTRO_3D_SHY is unset and the default is missing
if [ -n "${WEUTRO_3D_SHY:-}" ]; then
  case "$WEUTRO_3D_SHY" in /*) ECO="$WEUTRO_3D_SHY" ;; *) ECO="$PWD/$WEUTRO_3D_SHY" ;; esac
  [ -r "$ECO" ] && [ -s "$ECO" ] || { echo "FAIL: WEUTRO_3D_SHY=$WEUTRO_3D_SHY: $ECO is no readable file"; exit 1; }
else
  ECO="$HERE/../weutro_box/eco_3d_light.eutro.shy"
  [ -s "$ECO" ] || ECO=
fi
NOECO="no $HERE/../weutro_box/eco_3d_light.eutro.shy (an ECOLOGICAL=EUTRO build writes it: weutro_box/check_light.sh)"
TMP="$(mktemp -d "${TMPDIR:-/tmp}/check_nc_fill.XXXXXX")"
trap 'rm -rf "$TMP"' EXIT
rc=0

[ -f "$HERE/GRID/MM_coarse_smooth.bas" ] || { echo "FAIL: GRID/MM_coarse_smooth.bas missing (make init)"; exit 1; }

mkdir "$TMP/run" && cd "$TMP/run" || exit 1
cp -r "$HERE/GRID" "$HERE/INPUT" . || exit 1
sed -e '/^[[:space:]]*ztilt[[:space:]]*=/d' -e '/^[[:space:]]*ktilt[[:space:]]*=/d' \
    -e "s/itend = '[^']*'/itend = '2009-01-01::02:00:00'/" \
    -e "s/idtout = '[^']*'/idtout = '1800s'/" \
    -e "s/idtcon = '[^']*'/idtcon = '1800s'/" "$HERE/mm_hyd_41.str" > mm_hyd_41.str
[ "$(grep -c "idtout = '1800s'" mm_hyd_41.str)" = 1 ] && [ "$(grep -c "idtcon = '1800s'" mm_hyd_41.str)" = 1 ] \
  || { echo "FAIL: a sed expression did not apply to mm_hyd_41.str"; exit 1; }
timeout 600 shyfem mm_hyd_41.str > run.log 2>&1; r=$?
if [ "$r" != 0 ] || ! grep -q "simulation end" run.log || grep -q "STOP" run.log; then
  echo "FAIL: shyfem did not complete (exit $r)"; tail -3 run.log; exit 1
fi

# nc_of DIR FILE [OPTION...]: shyelab -outformat nc OPTION... FILE in DIR
# (made); 0 if out.nc is there
nc_of() {
  local d="$1" f="$2"; shift 2
  mkdir -p "$d" && ( cd "$d" && shyelab -outformat nc "$@" "$f" > nc.log 2>&1 ) && [ -s "$d/out.nc" ]
}

nc_of nc_ts "$TMP/run/mm_hyd_41.ts.shy"; st=$?
if grep -q "no netcdf support" nc_ts/nc.log 2> /dev/null; then
  echo "SKIP: this shyelab has no NetCDF (a NETCDF=false build): nothing checked"
  echo "=================================================================="
  echo "NC FILL GATE: SKIP"
  exit 0
fi
command -v ncdump > /dev/null || { echo "FAIL: ncdump not found"; exit 1; }
[ "$st" = 0 ] || { echo "FAIL: shyelab -outformat nc on the T/S file"; tail -4 nc_ts/nc.log; exit 1; }

# layer counts of the nodes (internal order): the gis extract of salt
mkdir gis && ( cd gis && shyelab -outformat gis -rmax 1 "$TMP/run/mm_hyd_41.ts.shy" > gis.log 2>&1 )
awk '!/^#/ && NF >= 5 { print $4 }' gis/extract_salt_*.gis > layers.txt 2> /dev/null

# check_fill NC VAR LAYERS LABEL: at the first record of VAR in NC node i
# has a value in layers 1..L(i) and the fill (ncdump's _) below, L(i) the
# i-th line of LAYERS; prints the counts, returns 1 on a wrong cell
check_fill() {
  local nc="$1" var="$2" lay="$3" label="$4" nkn nlv out
  nkn=$(ncdump -h "$nc" | awk '/nMesh2_node =/ { print $3; exit }')
  nlv=$(ncdump -h "$nc" | awk '$1 == "level" && $2 == "=" { print $3; exit }')
  out=$(ncdump -v "$var" "$nc" | awk -v nm="$var" -v nkn="${nkn:-0}" -v nlv="${nlv:-0}" -v lay="$lay" '
    BEGIN { while ((getline line < lay) > 0) L[++nl] = line + 0 }
    /^data:/ { d = 1; next }
    d && $1 == nm && $2 == "=" { on = 1; sub(/^[^=]*=/, "") }
    on { gsub(/[;,}]/, " "); for (i = 1; i <= NF; i++) if (n < nkn*nlv) a[++n] = $i }
    END {
      if (nkn < 1 || nlv < 2 || nl != nkn || n < nkn*nlv) {
        printf "WRONG input: %d layer counts for %d nodes, %d of %d values, %d layers\n", nl, nkn, n, nkn*nlv, nlv; exit }
      for (k = 1; k <= nkn; k++) {
        if (L[k] < nlv) short++
        for (l = 1; l <= nlv; l++) {
          v = a[(k-1)*nlv + l]
          if (l <= L[k]) {
            if (v == "_") { if (bad++ < 3) printf "WRONG node %d layer %d of %d: fill; ", k, l, L[k] } else val++
          } else {
            if (v != "_") { if (bad++ < 3) printf "WRONG node %d layer %d below %d: %s; ", k, l, L[k], v } else fill++ } } }
      if (short == 0) { bad++; printf "WRONG no node with fewer than %d layers; ", nlv }
      printf "%d nodes (%d with fewer than %d layers): %d values, %d fill, %d wrong\n", nkn, short, nlv, val, fill, bad + 0 }')
  echo "  $label $var: $out"
  case "$out" in *WRONG*) return 1 ;; esac
  return 0
}

echo "=== 1. the T/S file (3D): fill below the bottom"
for v in salinity temperature; do
  check_fill nc_ts/out.nc "$v" layers.txt ts || rc=1
done

echo "=== 2. the hydro file (3D): fill below the bottom"
if nc_of nc_hydro "$TMP/run/mm_hyd_41.hydro.shy"; then
  for v in u_velocity v_velocity; do
    check_fill nc_hydro/out.nc "$v" layers.txt hydro || rc=1
  done
else
  echo "FAIL: shyelab -outformat nc on the hydro file"; tail -4 nc_hydro/nc.log; rc=1
fi

echo "=== 3. a 2D variable in a file of more than one layer: fill in layers 2..n"
if [ -z "$ECO" ]; then
  echo "  SKIP row 3: $NOECO"
elif nc_of nc_eco "$ECO"; then
  nkn=$(ncdump -h nc_eco/out.nc | awk '/nMesh2_node =/ { print $3; exit }')
  awk -v n="${nkn:-0}" 'BEGIN { for (i = 1; i <= n; i++) print 1 }' > ones.txt
  check_fill nc_eco/out.nc ulva_nitrogen_quota ones.txt eco || rc=1
else
  echo "FAIL: shyelab -outformat nc on $ECO"; tail -4 nc_eco/nc.log; rc=1
fi

echo "=== 4. a computed 3D map (-influencemap) of that file: values to the bottom"
if [ -z "$ECO" ]; then
  echo "  SKIP row 4: $NOECO"
elif nc_of nc_inf "$ECO" -influencemap; then
  # layer counts of the file's nodes: the gis extract of its weutrop variables
  mkdir egis && ( cd egis && shyelab -outformat gis -rmax 1 "$ECO" > gis.log 2>&1 )
  awk '!/^#/ && NF >= 5 { print $4 }' egis/extract_weutrop_*.gis > elayers.txt 2> /dev/null
  check_fill nc_inf/out.nc general_index elayers.txt influencemap || rc=1
else
  echo "FAIL: shyelab -outformat nc -influencemap on $ECO"; tail -4 nc_inf/nc.log; rc=1
fi

echo "=================================================================="
if [ "$rc" -eq 0 ]; then echo "NC FILL GATE: PASS"; else echo "NC FILL GATE: FAIL"; fi
exit $rc

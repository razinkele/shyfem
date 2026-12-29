#!/bin/bash
#------------------------------------------------------------------------
# Exit status gate of the NetCDF tools (#338): nc2fem and ts2nc exit 7 on
# an input or option error, with "error stop ROUTINE: TEXT" on stdout.
#
# Before #338 each of the error rows ended with exit status 0 (a bare
# stop), so a script could not see that nothing, or half a file, was
# written.  nc2fem ends a good run with exit status 99, not 0: unchanged.
#
# It writes a small NetCDF file with ncgen (4 x 3 points, 3 layers, 2
# times, 2D and 3D variables) and variants of it with one fault each, in a
# mktemp -d folder, and asserts
#   1. good calls: exit 99, no "error stop", and out.fem or the named file
#   2. errors in the options: exit 7 and the message
#   3. errors in the file: exit 7 and the message
#   4. an output file that cannot be opened: exit 7 and the message
#   5. ts2nc without its three input files: exit 7 and the message; with
#      them: exit 0 and netcdf.nc
#
# Not reached here: failed allocations, internal errors, and all the stops
# of elab_nc.f90, netcdf.f90 and netcdf_util.f90 (the library that
# shyelab -outformat nc uses too).
#
# A build without NetCDF (the default of Rules.make and of CI) has no
# nc2fem: the script prints a SKIP line and exits 0.
# Usage:  ./check_nc2fem_exit.sh      (SHYFEM_BIN=<bin dir>: another build)
#------------------------------------------------------------------------
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"
BIN="${SHYFEM_BIN:-$HERE/../../../bin}"
if [ ! -x "$BIN/nc2fem" ]; then
  echo "SKIP: no nc2fem in $BIN (a NETCDF=false build): nothing checked"
  echo "NC2FEM EXIT: SKIP"
  exit 0
fi
BIN="$(cd "$BIN" && pwd)"
export PATH="$BIN:/usr/bin:$PATH"
command -v ncgen > /dev/null || { echo "FAIL: ncgen not found"; exit 1; }
TMP="$(mktemp -d "${TMPDIR:-/tmp}/check_nc2fem_exit.XXXXXX")"
trap 'rm -rf "$TMP"' EXIT
cd "$TMP" || exit 1
rows=0; nfail=0
fail() { echo "FAIL $*"; nfail=$((nfail + 1)); }

cat > good.cdl <<'EOF'
netcdf good {
dimensions:
	time = UNLIMITED ; depth = 3 ; lat = 3 ; lon = 4 ;
variables:
	double time(time) ;
		time:units = "hours since 2009-01-01 00:00:00" ;
	float depth(depth) ;
	float lat(lat) ;
	float lon(lon) ;
	float t2m(time, lat, lon) ;
	float so(time, depth, lat, lon) ;
	float topo(lat, lon) ;
	float mask(lat, lon) ;
data:
 time = 0, 1 ;
 depth = 1, 2, 3 ;
 lat = 45, 45.5, 46 ;
 lon = 12, 12.5, 13, 13.5 ;
 t2m = 1,2,3,4,5,6,7,8,9,10,11,12, 2,3,4,5,6,7,8,9,10,11,12,13 ;
 so = 1,1,1,1,1,1,1,1,1,1,1,1, 2,2,2,2,2,2,2,2,2,2,2,2, 3,3,3,3,3,3,3,3,3,3,3,3,
      4,4,4,4,4,4,4,4,4,4,4,4, 5,5,5,5,5,5,5,5,5,5,5,5, 6,6,6,6,6,6,6,6,6,6,6,6 ;
 topo = 5,6,7,8,5,6,7,8,5,6,7,8 ;
 mask = 1,1,1,1,1,0,0,1,1,1,1,1 ;
}
EOF
ncgen -o good.nc good.cdl || { echo "FAIL: ncgen good.cdl"; exit 1; }
# variant NAME SED-ARGUMENT...: good.cdl with one fault, as NAME.nc
variant() {
  local n=$1; shift
  sed "$@" good.cdl > "$n.cdl"
  cmp -s good.cdl "$n.cdl" && { echo "FAIL: the sed expression of $n did not apply"; exit 1; }
  ncgen -o "$n.nc" "$n.cdl" || { echo "FAIL: ncgen $n.cdl"; exit 1; }
}
variant latinv  's/lat = 45, 45.5, 46/lat = 46, 45.5, 45/'
variant loninv  's/lon = 12, 12.5, 13, 13.5/lon = 13.5, 13, 12.5, 12/'
variant lonmix  's/lon = 12, 12.5, 13, 13.5/lon = 12, 13, 12.5, 13.5/'
variant yirr    's/lat = 45, 45.5, 46/lat = 45, 45.5, 47/'
variant units   's/hours since/fortnights since/'
variant timeref 's/2009-01-01 00:00:00/yesterday/'
variant nolon   -e 's/float lon(lon)/float xq(lon)/' -e 's/^ lon =/ xq =/'
variant zodd    's/depth = 1, 2, 3/depth = 1, 9, 30/'
variant nounits '/time:units/d'
variant swap    's/float t2m(time, lat, lon)/float t2m(time, lon, lat)/'
printf '12.6 45.6\n13.1 45.2\n' > pts
printf '12.6 abc\n' > badpts

# run PROGRAM...: in a new folder run/, the status in $r
run() {
  rm -rf run; mkdir run; [ -n "${BLOCK:-}" ] && mkdir "run/$BLOCK"
  ( cd run && timeout 60 "$@" > ../log 2>&1 < /dev/null ); r=$?
  rows=$((rows + 1))
}
# good FILE ARGUMENT...: nc2fem exits 99 and writes FILE ("-": none)
good() {
  local f=$1; shift
  run nc2fem "$@"
  if [ "$r" != 99 ] || grep -qi "error stop" log; then
    fail "nc2fem $*: exit $r, want 99: $(tail -1 log)"
  elif [ "$f" != - ] && [ ! -s "run/$f" ]; then
    fail "nc2fem $*: no $f"
  fi
}
# bad MESSAGE PROGRAM...: exit 7 and the line "error stop MESSAGE"
bad() {
  local m=$1; shift
  run "$@"
  [ "$r" = 7 ] || { fail "$*: exit $r, want 7"; return; }
  grep -qF "error stop $m" log || fail "$*: no line \"error stop $m\": $(tail -1 log)"
}
G=../good.nc; T="-vars t2m -descrp airt"

echo "=== 1. good calls"
good - $G
good - -info $G
good - -time $G
good coords_orig.dat -coords $G
good bathy.fem -bathy topo -slmask mask $G
good out.fem $T $G
good out.fem $T -unform $G
good out.fem $T -fact 2 -offset 1 $G
good out.fem $T -domain 12.2,45.2,13.2,45.8 $G
good out.fem $T -single ../pts $G
good out.fem -vars so -descrp salinity $G
good out.fem $T ../yirr.nc

echo "=== 2. errors in the options"
bad "handle_variable_description: no such variable"  nc2fem -vars nosuch -descrp airt $G
bad "handle_variable_description: no description"    nc2fem -vars t2m $G
bad "parse_strings: too many strings"                nc2fem -vars t2m -descrp a,b,c $G
bad "parse_strings: wrong number of strings"         nc2fem -vars t2m,so,mask -descrp airt,rain $G
bad "write_variables: mixing 2d and 3d"              nc2fem -vars t2m,so -descrp airt,salinity $G
bad "nc2fem: error in option"                        nc2fem $T -fact 2 -rfact 2 $G
bad "setup_facts: parse error"                       nc2fem $T -fact x $G
bad "handle_domain: need 4 values"                   nc2fem $T -domain 1,2,3 $G
bad "handle_domain: too many values"                 nc2fem -domain 1,2,3,4,5,6,7,8 $G
bad "handle_irregular_domain: numbers given"         nc2fem -domain 1,2,3 ../yirr.nc
bad "read_single_points: cannot open file"           nc2fem $T -single ../nofile $G
bad "read_single_points: read error"                 nc2fem $T -single ../badpts $G
bad "setup_bathymetry: no such variable"             nc2fem -bathy nosuch $G
bad "setup_bathymetry: not 2D depth"                 nc2fem -bathy so $G
bad "setup_sealand: no such variable"                nc2fem -slmask nosuch $G
bad "setup_sealand: not 2D depth"                    nc2fem -slmask so $G

echo "=== 3. errors in the file"
bad "check_regular_coords: dx<=0"                    nc2fem ../loninv.nc
bad "check_regular_coords: dy<=0"                    nc2fem ../latinv.nc
bad "check_monotone: error in values"                nc2fem ../lonmix.nc
bad "parse_time_units: cannot parse"                 nc2fem ../units.nc
bad "parse_time_units: parsing time"                 nc2fem ../timeref.nc
bad "ncnames_get_dims_and_coords: incompatible dimension or variable names" nc2fem ../nolon.nc
bad "setup_zcoord: strange z coords"                 nc2fem ../zodd.nc
bad "write_variables: date string"                   nc2fem $T ../nounits.nc
bad "handle_data: dimensions x/y"                    nc2fem $T ../swap.nc

echo "=== 4. a folder in place of the output file"
BLOCK=coords_orig.grd bad "write_coordinates: cannot open file" nc2fem -coords $G
BLOCK=coords_orig.dat bad "write_coordinates: cannot open file" nc2fem -coords $G
BLOCK=coords_new.grd  bad "write_regular_coordinates_as_grd: cannot open file" nc2fem -coords $G
BLOCK=bathy.dat       bad "write_2d_dat: cannot open file"      nc2fem -bathy topo $G
BLOCK=bathy.grd       bad "write_2d_grd: cannot open file"      nc2fem -bathy topo $G
BLOCK=bathy.fem       bad "write_2d_fem: cannot open file"      nc2fem -bathy topo $G

echo "=== 5. ts2nc without its input files"
bad "get_date_and_time: cannot open file"            ts2nc
bad "get_date_and_time: cannot open file"            bash -c 'echo 20090101 > date0; ts2nc'
bad "ts2nc: cannot open file"                        bash -c 'echo 20090101 > date0; echo 0 > time0; ts2nc'
# 180 records: ts2nc reads that many
run bash -c 'echo 20090101 > date0; echo 0 > time0
  for i in $(seq 0 179); do echo "$((1 + i/24)) 1 2009 $((i % 24)) 0 0 0.1 0.2 0.3"; done > datats.dat; ts2nc'
{ [ "$r" = 0 ] && [ -s run/netcdf.nc ] && ! grep -qi "error stop" log; } || fail "ts2nc with its input files: exit $r, want 0 and netcdf.nc: $(tail -1 log)"

echo "$rows rows, $nfail failed"
if [ "$nfail" = 0 ]; then echo "NC2FEM EXIT: PASS"; exit 0; fi
echo "NC2FEM EXIT: FAIL"; exit 1

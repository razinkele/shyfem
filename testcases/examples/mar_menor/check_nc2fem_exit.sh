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
#   6. #570, a grid that is not regular is not taken as regular: regular,
#      irregular in x, in y, in both, and rotated (2D coordinates). The
#      variable is linear in lon and lat, which the interpolation keeps,
#      so each value of out.fem is checked at its own place; and a regular
#      grid with 2D coordinates stays regular. Before #570
#      the grid irregular only in x and the rotated one were written as
#      they were on a regular grid, exit 99
#   7. #574, -domain with limits at or beyond the last point of a regular
#      grid: the points of the file only, each at its place; limits that do
#      not touch the grid: exit 7. Before #574 a column and a row from
#      outside of the array were added, exit 99 (or a crash)
#   8. #575, -bathy: a depth of 0 is kept if the variable has no
#      _FillValue, and is missing if _FillValue is 0
#   9. #576, NaN is a missing value: a file with NaN gives the same output
#      as the same file with -999. Before #576 NaN was written, exit 99
#  10. #577, a grid with one column or one row, and -domain limits in the
#      wrong order: exit 7. Before #577 a floating point exception, and one
#      point with exit 99
#  11. #580, NaN in the -slmask variable is written as -999, and NaN in a
#      coordinate is an error (exit 7; before, a floating point exception)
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

echo "=== 6. grids that are not regular: every value at its place"
# grid NAME "LON of ix, iy" "LAT of ix, iy" DIMS: NAME.nc, 4 x 3 points, one
# time, t2m = 2*(lon-12) + 10*(lat-45); DIMS 1 or 2: of the coordinates
grid() {
  awk -v n="$1" -v fx="$2" -v fy="$3" -v d="$4" '
    function join(a, m,   i, s) { for (i = 1; i <= m; i++) s = s (i > 1 ? ", " : "") a[i]; return s }
    BEGIN { split(fx, X, " "); split(fy, Y, " "); k = 0
      for (j = 1; j <= 3; j++) for (i = 1; i <= 4; i++) { k++
        if (d == 1) { x = X[i]; y = Y[j] } else { x = X[k]; y = Y[k] }
        v[k] = 2*(x-12) + 10*(y-45) }
      printf "netcdf %s {\ndimensions: time = UNLIMITED ; lat = 3 ; lon = 4 ;\nvariables:\n", n
      print "double time(time) ; time:units = \"hours since 2009-01-01 00:00:00\" ;"
      print d == 1 ? "float lat(lat) ; float lon(lon) ;" : "float lat(lat, lon) ; float lon(lat, lon) ;"
      print "float t2m(time, lat, lon) ; float topo(lat, lon) ; topo:_FillValue = -999.f ;\ndata: time = 0 ;"
      print "lat = " join(Y, d == 1 ? 3 : 12) " ;\nlon = " join(X, d == 1 ? 4 : 12) " ;\nt2m = " join(v, 12) " ;\ntopo = " join(v, 12) " ;\n}" }' > "$1.cdl"
  ncgen -o "$1.nc" "$1.cdl" || { echo "FAIL: ncgen $1.cdl"; exit 1; }
}
# placed KIND MIN NAME [OPTION...]: nc2fem calls the grid KIND, and every value
# of out.fem that is not the flag (-999), at least MIN, is right at its place;
# with -bathy topo in the options also of bathy_new.fem
placed() {
  run nc2fem $T "${@:4}" "../$3.nc"
  [ "$r" = 99 ] || { fail "$3: exit $r, want 99: $(tail -1 log)"; return; }
  grep -q "original coordinates are $1\$" log || fail "$3: not taken as $1"
  values "$2" "$3" 3 run/out.fem
  case " ${*:4} " in *" -bathy "*) values "$2" "$3 ${*:4}" 2 run/bathy_new.fem ;; esac
}
# values MIN NAME LINE FILE: the check of the values; LINE has the grid, the
# values start 3 lines below
values() {
  awk -v min="$1" -v g="$3" 'NR == g { nx = $1; ny = $2; x0 = $3; y0 = $4; dx = $5; dy = $6 }
    NR > g + 2 { for (i = 1; i <= NF; i++) { k = n++
        if ($i !~ /^[-+]?([0-9]+[.]?[0-9]*|[.][0-9]+)([eE][-+]?[0-9]+)?$/) { bad++; printf "value %d is %s; ", k+1, $i; continue }
        if ($i == -999) continue
        w = 2*(x0 + (k%nx)*dx - 12) + 10*(y0 + int(k/nx)*dy - 45); e = $i - w; ok++
        if (e > 0.001 || e < -0.001) { bad++; if (bad == 1) printf "value %d is %g, want %g; ", k+1, $i, w } } }
    END { printf "%d of %d values, %d wrong", ok, n, bad; exit !(n && n == nx*ny && ok >= min && !bad) }' "$4" > res \
    || fail "$2, ${4##*/}: $(cat res)"
}
grid lreg "12 12.5 13 13.5" "45 45.5 46" 1;  placed regular   12 lreg
grid lreg2 "12 12.5 13 13.5 12 12.5 13 13.5 12 12.5 13 13.5" \
           "45 45 45 45 45.5 45.5 45.5 45.5 46 46 46 46" 2;  placed regular 12 lreg2
grid lx   "12 12.5 13 14.5" "45 45.5 46" 1;  placed irregular 12 lx
grid ly   "12 12.5 13 13.5" "45 45.5 47" 1;  placed irregular 12 ly
grid lxy  "12 12.5 13 14.5" "45 45.5 47" 1;  placed irregular 12 lxy
# equal steps of 0.003 at 150: single precision keeps them uneven
grid lfar "150.1 150.103 150.106 150.109" "45 45.5 46" 1;  placed regular 12 lfar
# steps of 1, 4 and 1 units in the last digit (2**-16): not regular
grid lulp "150 150.0000152587890625 150.0000762939453125 150.000091552734375" "45 45.5 46" 1
# (only the kind: the triangles are too small for the interpolation, which
# stops with "av2fm: area of element")
run nc2fem $T ../lulp.nc
grep -q "original coordinates are irregular$" log || fail "lulp: not taken as irregular"
# steps of 0.5, turned by the angle with cos 0.8 and sin 0.6
grid lrot "12 12.4 12.8 13.2 11.7 12.1 12.5 12.9 11.4 11.8 12.2 12.6" \
          "45 45.3 45.6 45.9 45.4 45.7 46 46.3 45.8 46.1 46.4 46.7" 2;  placed irregular 8 lrot
# the output grid has more points than the file: the bathymetry too (it was
# kept in an array of the size of the file)
placed irregular 8 lrot -bathy topo
placed irregular 100 ly -bathy topo -domain 0.05,0.05
# single precision: 3 steps of the mean spacing are less than the extent (#572)
grid lrnd "0 0.01 0.02 0.049" "45 45.5 46" 1;  placed irregular 9 lrnd

echo "=== 7. -domain on a regular grid: limits at or beyond its last point (#574)"
# cut_to "NX NY X0 Y0" NAME OPTION...: the output grid is exactly this part of the
# grid NAME, and every value is right at its place
cut_to() {
  local w=$1 v; shift; set -- $w "$@"
  placed regular $(($1 * $2)) "${@:5}"
  v=$(awk 'NR == 3 { print $1+0, $2+0, $3+0, $4+0 }' run/out.fem 2>/dev/null)
  [ "$v" = "$w" ] || fail "${*:5}: the output grid is $v, want $w"
}
cut_to "4 3 12 45"     lreg -domain 12,45,13.5,46
cut_to "4 3 12 45"     lreg -bathy topo -domain 11,44,14,47
cut_to "3 3 12.5 45"   lreg -domain 12.6,45,14,46
cut_to "4 2 12 45.5"   lreg -domain 12,45.6,13.4,47
cut_to "1 1 13.5 46"   lreg -domain 13.5,46,14,47
cut_to "2 2 12 45"     lreg -domain 11,44,12.2,45.2
cut_to "4 3 150.1 45"  lfar -domain 150.1,45,150.109,46
# 3D: the limits of the whole grid give the same file as no limits
good out.fem -vars so -descrp salinity $G; cp run/out.fem so.fem
good out.fem -vars so -descrp salinity -domain 12,45,13.5,46 $G
cmp -s so.fem run/out.fem || fail "3D with the limits of the whole grid: not the same file"
for d in 20,45,21,46 5,45,6,46 12,50,13,51 12,40,13,41; do
  bad "handle_domain: domain outside of grid"        nc2fem $T -domain $d $G
done

echo "=== 8. -bathy: a depth of 0 is missing only if the file says so (#575)"
# depth WANT NAME ATTRIBUTE [OPTION...]: the first three depths, 0, 6 and -999
# in the file, are WANT in bathy.fem
depth() {
  variant "$2" -e "s/float topo(lat, lon) ;/& $3/" -e 's/topo = 5,6,7,8/topo = 0,6,-999,8/'
  good bathy.fem -bathy topo "${@:4}" "../$2.nc"
  local v; v=$(awk 'NR == 5 { print $1+0, $2+0, $3+0 }' run/bathy.fem 2>/dev/null)
  v=${v/#-0 /0 }
  [ "$v" = "$1" ] || fail "$2 ${*:4}: depths $v, want $1"
}
depth "0 6 -999"     dnone  ""
depth "0 -6 999"     dnone  "" -invertdepth
depth "-999 6 -999"  dzero  "topo:_FillValue = 0.f ;"
depth "0 -999 -999"  dother "topo:FillValue_ = 6.f ;"

echo "=== 9. NaN is a missing value (#576)"
# miss NAME VALUE [SED-ARGUMENT...]: good.cdl with VALUE as _FillValue and as
# some of the values: one of t2m, two layers of a column of so, one of topo
miss() {
  variant "$1" -e "s/float t2m(time, lat, lon) ;/& t2m:_FillValue = $2 ;/" \
    -e "s/float so(time, depth, lat, lon) ;/& so:_FillValue = $2 ;/" \
    -e "s/float topo(lat, lon) ;/& topo:_FillValue = $2 ;/" \
    -e "s/t2m = 1,2,3/t2m = 1,$2,3/" -e "s/topo = 5,6,7/topo = 5,6,$2/" \
    -e "s/ 2,2,2,2,2,2,2,2,2,2,2,2, 3,3/ 2,$2,2,2,2,2,2,2,2,2,2,2, 3,$2/" "${@:3}"
}
Y="s/lat = 45, 45.5, 46/lat = 45, 45.5, 47/"
miss mnan NaNf;            miss mflag -999.f;   miss mbig 1.e20f
miss mnany NaNf -e "$Y";   miss mflagy -999.f -e "$Y"
variant mnone -e "s/t2m = 1,2,3/t2m = 1,NaNf,3/" -e "s/topo = 5,6,7/topo = 5,6,NaNf/"
# same_missing FILE A B OPTION...: A.nc and B.nc give the same FILE, which has
# the flag and no NaN
same_missing() {
  good "$1" "${@:4}" "../$3.nc"; cp "run/$1" want 2>/dev/null
  good "$1" "${@:4}" "../$2.nc"
  cmp -s want "run/$1" || fail "$2 ${*:4}: $1 is not the same as from $3"
  grep -qi nan "run/$1" && fail "$2 ${*:4}: NaN in $1"
  grep -q -- "-999.000 " "run/$1" || fail "$2 ${*:4}: no -999 in $1"
}
same_missing out.fem   mnan  mflag  $T
same_missing out.fem   mnan  mflag  $T -fact 2 -offset 1
same_missing out.fem   mnan  mflag  -vars so -descrp salinity
same_missing bathy.fem mnan  mflag  -bathy topo
same_missing bathy.fem mnan  mflag  -bathy topo -invertdepth
same_missing out.fem   mnany mflagy $T
same_missing bathy_new.fem mnany mflagy -bathy topo
# another fill value
same_missing out.fem   mbig  mflag  $T
same_missing out.fem   mbig  mflag  -vars so -descrp salinity
same_missing bathy.fem mbig  mflag  -bathy topo
# NaN without the attribute
same_missing out.fem   mnone mflag  $T
same_missing bathy.fem mnone mflag  -bathy topo

echo "=== 10. one column or row, limits in the wrong order (#577)"
E1='s/lon = 4 ;/lon = 1 ;/'; E2='s/lat = 3 ;/lat = 1 ;/'
grep -q 'lon = 4 ;' good.cdl && grep -q 'lat = 3 ;' good.cdl || fail "good.cdl: other dimensions"
small='/float so(/d; /float topo(/d; /float mask(/d; /^ so =/,/;$/d; /^ topo =/d; /^ mask =/d'
variant onecol -e "$E1" -e "$small" -e 's/lon = 12, 12.5, 13, 13.5/lon = 12/' -e 's/t2m = .*/t2m = 1,2,3,4,5,6 ;/'
variant onerow -e "$E2" -e "$small" -e 's/lat = 45, 45.5, 46/lat = 45/' -e 's/t2m = .*/t2m = 1,2,3,4,5,6,7,8 ;/'
for f in onecol onerow; do
  bad "check_regular_coords: less than 2 points"       nc2fem $T ../$f.nc
done
bad "handle_domain: limits in wrong order"             nc2fem $T -domain 13,45,12.2,46 $G
bad "handle_domain: limits in wrong order"             nc2fem $T -domain 12,46,13,45 $G

echo "=== 11. NaN in the mask and in the coordinates (#580)"
variant masknan -e 's/mask = 1,1,1/mask = 1,NaNf,0/'
for o in "" -invertslm; do
  good sea_land.fem -slmask mask $o ../masknan.nc
  v=$(awk 'NR == 5 { print $1+0, $2+0, $3+0 }' run/sea_land.fem 2>/dev/null)
  w="0 -999 1"; [ -z "$o" ] || w="1 -999 0"
  [ "$v" = "$w" ] || fail "masknan $o: mask $v, want $w"
done
variant lonnan -e 's/lon = 12, 12.5, 13/lon = 12, NaNf, 13/'
variant latnan -e 's/lat = 45, 45.5, 46/lat = 45, 45.5, NaNf/'
variant depnan -e 's/depth = 1, 2, 3/depth = 1, NaNf, 3/'
for f in lonnan latnan depnan; do
  bad "check_coord_nan: NaN in coordinate"             nc2fem $T ../$f.nc
done
# coordinates with two dimensions
for f in lon lat; do
  sed "s/^\( *$f = [^,]*\),[^,]*,/\1, NaNf,/" lrot.cdl > ${f}2nan.cdl
  [ "$(grep -c NaNf ${f}2nan.cdl)" = 1 ] || fail "${f}2nan: no NaN in the file"
  ncgen -o ${f}2nan.nc ${f}2nan.cdl
  bad "check_coord_nan: NaN in coordinate"             nc2fem $T ../${f}2nan.nc
done

echo "$rows rows, $nfail failed"
if [ "$nfail" = 0 ]; then echo "NC2FEM EXIT: PASS"; exit 0; fi
echo "NC2FEM EXIT: FAIL"; exit 1

# the awk program of check_eco.sh lines 55-61, fed with records whose values are NaN
TOL=0.0; DO_MAX=25.0; tag=2D
feed() { printf ' l,ivar,min,aver,max :     %d  %d    %s    %s    %s\n' 1 704 "$1" "$1" "$1"; printf ' l,ivar,min,aver,max :     %d  %d    %s    %s    %s\n' 1 706 "$1" "$1" "$1"; }
for v in NaN nan -NaN Infinity -Infinity "-5.0"; do
  feed "$v" | "$AWK" -v tol="$TOL" -v domax="$DO_MAX" -v tag="$tag" '
      { seen++; l=$3; ivar=$4; mn=$5+0; av=$6+0; mx=$7+0;
        if (mn ~ /[Nn][Aa][Nn]/ || mx ~ /[Nn][Aa][Nn]/) {print "FAIL["tag"]: NaN var "ivar" layer "l; bad=1}
        if (ivar>=701 && ivar<=709 && mn < -tol) {printf "FAIL[%s]: negative var %d layer %d min=%g\n",tag,ivar,l,mn; bad=1}
        if (ivar==706 && (mx > domax)) {printf "FAIL[%s]: DO out of range var706 layer %d max=%g\n",tag,l,mx; bad=1}
      }
      END{ if(seen==0){print "FAIL: no records parsed"; exit 1}; if(bad) exit 1 }' > out.txt 2>&1
  echo "$AWK value=$v -> awk exit $? ; $(tr '\n' ';' < out.txt)"
done

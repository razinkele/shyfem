# area-weighted surface average of the first record of a -outformat gis file
# usage: python3 -B area_avg.py GRD GISFILE
import sys
grd, gis = sys.argv[1], sys.argv[2]
xy = {}; els = []
for l in open(grd):
    p = l.split()
    if not p: continue
    if p[0] == '1': xy[int(p[1])] = (float(p[3]), float(p[4]))
    elif p[0] == '2' and int(p[3]) == 3: els.append([int(p[4]), int(p[5]), int(p[6])])
area = {k: 0.0 for k in xy}
for a, b, c in els:
    (x1, y1), (x2, y2), (x3, y3) = xy[a], xy[b], xy[c]
    A = abs((x2-x1)*(y3-y1)-(x3-x1)*(y2-y1))/2
    for k in (a, b, c): area[k] += A/3
pts = list(xy.items())
num = den = 0
for r in (l.split() for l in open(gis) if not l.startswith('#') and l.strip()):
    x, y, v = float(r[1]), float(r[2]), float(r[4])
    k = min(pts, key=lambda t: (x-t[1][0])**2+(y-t[1][1])**2)[0]
    num += area[k]*v; den += area[k]
print('area-weighted surface average %.4f, total area %.4e' % (num/den, den))

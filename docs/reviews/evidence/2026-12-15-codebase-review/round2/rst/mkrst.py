# writes a tiny 2D restart record in the layout of rst_write_record
# (restart.f90:740-823), version NVERS, with a NaN in znv
import struct, sys
out, nvers = sys.argv[1], int(sys.argv[2])
nkn, nel, nlv = 4, 2, 1
def rec(fmt, *vals):
    b = struct.pack('<' + fmt, *vals)
    return struct.pack('<i', len(b)) + b + struct.pack('<i', len(b))
r = b''
r += rec('3i', 749652, nvers, 1)          # idfrst, nvers, nrec
r += rec('2i', 20090101, 0)               # date, time
r += rec('d', 0.0)                        # atime
r += rec('3i', nkn, nel, nlv)
r += rec(f'{nel}i', *[0]*nel)             # iwegv
r += rec(f'{nkn}f', float('nan'), 0., 0., 0.)   # znv with a NaN
r += rec(f'{3*nel}f', *[0.]*(3*nel))      # zenv
r += rec(f'{nlv*nel}f', *[0.]*(nlv*nel))  # utlnv
r += rec(f'{nlv*nel}f', *[0.]*(nlv*nel))  # vtlnv
if nvers >= 20:
    r += rec(f'{nel}i', *[0]*nel)         # iwetv
    r += rec(f'{nkn}f', *[0.]*nkn)        # evapv
    r += rec('i', 0)                      # itdrag
    r += rec(f'{nkn}f', *[2.5e-3]*nkn)    # windcd
    r += rec('i', 0)                      # heat flag
    r += rec(f'{nkn}f', *[0.]*nkn)        # tws
    r += rec(f'{nkn}f', *[0.]*nkn)        # dtw
r += rec(f'{3*nel}f', *[5.]*(3*nel))      # hm3v
for v in (0, 0, 0, nlv-1, 0, 0, 0, 0):   # ibarcl iturb iconz iwvert ieco imerc ibfm issedi
    r += rec('i', v)
open(out, 'wb').write(r)
print(out, len(r), 'bytes, nvers', nvers)

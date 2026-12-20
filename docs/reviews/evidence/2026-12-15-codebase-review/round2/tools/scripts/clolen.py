import re, sys, os
root = sys.argv[1]
pat_call = re.compile(r"call\s+clo_(get_file|get_next_file|peek_next_file|get_last_file|get_option)\s*\(\s*([^)]*)\)", re.I)
decl = re.compile(r"^\s*character\s*(?:\*\s*\(?\s*(\d+|\*)\s*\)?|\(\s*(?:len\s*=\s*)?(\d+|\*|\w+)\s*\))\s*(?:,[^:]*)?(?:::)?\s*(.*)$", re.I)
for dp, dn, fn in os.walk(root):
    for f in fn:
        if not f.endswith(('.f90','.f','.F90','.F')): continue
        p = os.path.join(dp,f)
        try: lines = open(p, errors='replace').read().splitlines()
        except: continue
        # map var -> list of (len, line)
        decls = {}
        for i,l in enumerate(lines):
            s = l.split('!')[0]
            m = decl.match(s)
            if m:
                ln = m.group(1) or m.group(2)
                rest = m.group(3)
                # strip initializers / dims
                rest = re.sub(r"\([^()]*\)", "", rest)
                for v in rest.split(','):
                    v = v.split('=')[0].strip().lower()
                    if re.match(r"^[a-z_]\w*$", v):
                        decls.setdefault(v, []).append((ln, i+1))
        for i,l in enumerate(lines):
            s = l.split('!')[0]
            m = pat_call.search(s)
            if not m: continue
            kind = m.group(1); args = [a.strip() for a in m.group(2).split(',')]
            var = args[-1].lower()
            if var in decls:
                lens = decls[var]
                out = [x for x in lens if x[0] not in ('*',)]
                if out:
                    minlen = min(int(x[0]) if x[0].isdigit() else 99999 for x in out)
                    if (kind == 'get_option' and minlen < 1024) or minlen < 256:
                        print(f"{p}:{i+1}: {kind} {args} -> {var} len {[x for x in lens]}")

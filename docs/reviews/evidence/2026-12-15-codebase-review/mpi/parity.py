import re, sys
def parse(path):
    src = open(path, encoding='latin-1').read().lower()
    # join continuation lines
    lines = []
    buf = ''
    for raw in src.split('\n'):
        l = raw.split('!')[0].rstrip() if not raw.strip().startswith('!$') else raw
        if not l.strip():
            continue
        if buf:
            l2 = l.strip()
            if l2.startswith('&'): l2 = l2[1:]
            buf += ' ' + l2
        else:
            buf = l
        if buf.rstrip().endswith('&'):
            buf = buf.rstrip()[:-1]
            continue
        lines.append(buf); buf = ''
    interfaces = {}
    cur = None
    procs = {}
    modvars = {}
    in_contains = False
    curproc = None
    for l in lines:
        s = l.strip()
        m = re.match(r'interface\s+(\w+)', s)
        if m and not in_contains:
            cur = m.group(1); interfaces[cur] = []; continue
        if s.startswith('end interface'):
            cur = None; continue
        if cur:
            m = re.match(r'module procedure\s+(.*)', s)
            if m:
                interfaces[cur] += [x.strip() for x in m.group(1).split(',') if x.strip()]
            continue
        if s == 'contains':
            in_contains = True; continue
        m = re.match(r'(?:(?:recursive|pure|elemental)\s+)*(subroutine|(?:[\w\s\(\)\*=]*?)function)\s+(\w+)\s*(\(([^)]*)\))?', s)
        if m and not s.startswith('end') and ('subroutine' in s.split('(')[0] or 'function' in s.split('(')[0]) and '::' not in s.split('(')[0] and "'" not in s.split('(')[0]:
            name = m.group(2)
            args = [a.strip() for a in (m.group(4) or '').split(',') if a.strip()]
            kind = 'sub' if 'subroutine' in m.group(1) else 'fun'
            curproc = name
            procs[name] = {'kind': kind, 'args': args, 'decl': {}, 'in_module': in_contains, 'prefix': m.group(1).strip()}
            continue
        if s.startswith('end subroutine') or s.startswith('end function'):
            curproc = None; continue
        if curproc and '::' in s or (curproc and re.match(r'(integer|real|logical|double precision|character|type)\b', s)):
            if '::' in s:
                left, right = s.split('::', 1)
            else:
                m = re.match(r'((?:integer|real|logical|double precision|character)(?:\s*\([^)]*\)|\s*\*\s*\(?\w+\)?)?)\s+(.*)', s)
                if not m: continue
                left, right = m.group(1), m.group(2)
            # split right on commas not inside parens
            depth = 0; item = ''; items = []
            for ch in right:
                if ch == '(': depth += 1
                if ch == ')': depth -= 1
                if ch == ',' and depth == 0:
                    items.append(item); item = ''
                else: item += ch
            items.append(item)
            for it in items:
                it = it.strip()
                m = re.match(r'(\w+)\s*(\(.*\))?', it)
                if not m: continue
                nm = m.group(1); dim = m.group(2) or ''
                if curproc and nm in procs[curproc]['args'] or (curproc and nm == curproc):
                    typ = re.sub(r'\s+', '', left)
                    # normalise rank
                    mdim = re.search(r'dimension(\([^)]*\)+)', typ)
                    d = dim or (mdim.group(1) if mdim else '')
                    rank = d.count(',') + 1 if d else 0
                    base = re.sub(r',?dimension\([^)]*\)+', '', typ)
                    procs[curproc]['decl'][nm] = (base, rank)
    return interfaces, procs

node_i, node_p = parse('src/utils/shympi/mpi_node.f90')
dum_i, dum_p = parse('src/utils/shympi/mpi_dummy.f90')
print('interfaces only in node:', sorted(set(node_i) - set(dum_i)))
print('interfaces only in dummy:', sorted(set(dum_i) - set(node_i)))
for k in sorted(set(node_i) & set(dum_i)):
    a, b = set(node_i[k]), set(dum_i[k])
    if a != b:
        print('INTERFACE', k, 'only node:', sorted(a-b), 'only dummy:', sorted(b-a))
pn = {k for k,v in node_p.items() if v['in_module']}
pd = {k for k,v in dum_p.items() if v['in_module']}
print('module procs only in node:', sorted(pn - pd))
print('module procs only in dummy:', sorted(pd - pn))
for k in sorted(pn & pd):
    a, b = node_p[k], dum_p[k]
    if a['kind'] != b['kind']:
        print('KIND', k, a['kind'], b['kind'])
    if len(a['args']) != len(b['args']):
        print('NARGS', k, a['args'], b['args']); continue
    for x, y in zip(a['args'], b['args']):
        da = a['decl'].get(x); db = b['decl'].get(y)
        if da != db:
            print('ARG', k, x, da, '|', y, db)
    if a['kind']=='fun':
        ra = a['decl'].get(k) or a['prefix']; rb = b['decl'].get(k) or b['prefix']
        if ra != rb: print('RESULT', k, ra, rb)

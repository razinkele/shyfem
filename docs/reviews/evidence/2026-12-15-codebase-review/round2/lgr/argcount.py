import re,sys,glob,os
root='/home/razinka/wt-review-1215/src'
files=glob.glob(root+'/**/*.f90',recursive=True)
def joined(path):
    out=[];buf=''
    for line in open(path,errors='replace'):
        s=line.rstrip('\n')
        # strip comments (naive: ! not in quotes)
        q=None;t=''
        for ch in s:
            if q:
                t+=ch
                if ch==q:q=None
            elif ch in "'\"":
                q=ch;t+=ch
            elif ch=='!':break
            else:t+=ch
        t=t.rstrip()
        m=re.match(r'^\s*&(.*)',t)
        if m: t=m.group(1)
        if buf: buf+=' '+t
        else: buf=t
        if buf.endswith('&'):
            buf=buf[:-1];continue
        out.append(buf);buf=''
    return out
def nargs(s):
    s=s.strip()
    if s=='':return 0
    d=0;n=1;q=None
    for ch in s:
        if q:
            if ch==q:q=None
            continue
        if ch in "'\"":q=ch
        elif ch in '([':d+=1
        elif ch in ')]':d-=1
        elif ch==',' and d==0:n+=1
    return n
defs={};calls=[]
inmod={}
for f in files:
    modlvl=0
    for ln in joined(f):
        l=ln.strip().lower()
        if re.match(r'^module\s+(?!procedure)\w+\s*$',l):modlvl+=1
        if re.match(r'^end\s+module',l):modlvl-=1
        m=re.match(r'^(?:recursive\s+|pure\s+|elemental\s+)*subroutine\s+(\w+)\s*(?:\((.*)\))?',l)
        if m and modlvl==0:
            defs.setdefault(m.group(1),[]).append((nargs(m.group(2) or ''),f))
        for m in re.finditer(r'\bcall\s+(\w+)\s*(\((.*)\))?\s*$',l):
            a=m.group(3) or ''
            calls.append((m.group(1),nargs(a),f,ln.strip()[:100]))
bad=0
for name,n,f,txt in calls:
    if name in defs:
        ns={d[0] for d in defs[name]}
        if n not in ns and ('lagrange' in f or any('lagrange' in d[1] for d in defs[name])):
            bad+=1
            print(name,n,sorted(ns),os.path.relpath(f,root),'|',txt)
print('mismatches',bad)

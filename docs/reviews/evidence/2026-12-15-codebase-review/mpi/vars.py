import re,subprocess
def modvars(path):
    src=open(path,encoding='latin-1').read().lower().split('\n')
    out=set(); inmod=False
    for l in src:
        s=l.split('!')[0].strip()
        if re.match(r'module\s+shympi\b',s): inmod=True; continue
        if not inmod: continue
        if s=='contains': break
        if '::' in s and re.match(r'(integer|real|logical|double|character|type\s*\()',s):
            right=s.split('::',1)[1]
            depth=0; item=''; items=[]
            for ch in right:
                if ch=='(': depth+=1
                if ch==')': depth-=1
                if ch==',' and depth==0: items.append(item); item=''
                else: item+=ch
            items.append(item)
            for it in items:
                m=re.match(r'\s*(\w+)',it)
                if m: out.add(m.group(1))
    return out
a=modvars('src/utils/shympi/mpi_node.f90'); b=modvars('src/utils/shympi/mpi_dummy.f90')
print('only node:',sorted(a-b)); print('only dummy:',sorted(b-a))
for v in sorted(a-b):
    r=subprocess.run(['grep','-rlw',v,'src','--include=*.f90'],capture_output=True,text=True).stdout.split()
    r=[x for x in r if 'mpi_node' not in x]
    print(v,'->',r[:8])

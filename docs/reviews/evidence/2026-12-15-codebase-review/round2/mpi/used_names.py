import re,os,sys,subprocess
root='src'
def names_defined(path):
    s=open(path,encoding='latin-1').read().lower()
    s=re.sub(r'!.*','',s)
    d=set(re.findall(r'\b(?:subroutine|function|interface)\s+(\w+)',s))
    d|=set(re.findall(r'module\s+procedure\s+([\w\s,&]+)',s) and [])
    # module variables
    for m in re.finditer(r'::\s*([^\n]+)',s):
        for it in re.split(r',(?![^()]*\))',m.group(1)):
            mm=re.match(r'\s*(\w+)',it)
            if mm: d.add(mm.group(1))
    return d
node=names_defined('src/utils/shympi/mpi_node.f90')|names_defined('src/utils/shympi/mpi_node_internal.f90')
dum=names_defined('src/utils/shympi/mpi_dummy.f90')
used={}
for dp,dn,fn in os.walk(root):
    for f in fn:
        if not f.endswith(('.f90','.f','.F90')): continue
        p=os.path.join(dp,f)
        if p.endswith(('mpi_node.f90','mpi_dummy.f90','mpi_node_internal.f90')): continue
        s=open(p,encoding='latin-1').read().lower()
        s='\n'.join(l.split('!')[0] for l in s.split('\n'))
        for n in set(re.findall(r'\b(shympi_\w+|n_threads|my_id|bmpi\w*|nkn_\w+|nel_\w+|nlv_\w+|id_node|id_elem|ip_\w+|nn_max|nk_max|ne_max|ghost_\w+|n_ghost\w*|error_stop)\b',s)):
            used.setdefault(n,set()).add(p)
miss=[(n,sorted(used[n])[:4]) for n in sorted(used) if n in node and n not in dum]
for n,ps in miss: print(n,ps)

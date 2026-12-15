import re,sys
p=sys.argv[1]
L=open(p).read().splitlines()
i=0
n=len(L)
def code(s): return s.split('!')[0]
while i<n:
    s=code(L[i])
    if re.search(r'\bretval\s*=\s*nf_\w+', s) or re.search(r'\bretval\s*=\s*nf90_\w+', s):
        start=i
        # statement continues while line ends with & or next line starts with &
        j=i
        while True:
            cur=code(L[j]).rstrip()
            nxt=L[j+1] if j+1<n else ''
            if cur.endswith('&') or re.match(r'^\s{5}[&$*1-9]|^\s*&', nxt) :
                j+=1; continue
            break
        # next non-blank code line
        k=j+1
        while k<n and (code(L[k]).strip()=='' ): k+=1
        nx=code(L[k]) if k<n else ''
        if 'retval' not in nx:
            print(f"{p}:{start+1}: {L[start].strip()[:70]} || next({k+1}): {nx.strip()[:60]}")
        i=j+1; continue
    i+=1

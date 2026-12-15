# lists allocate statements without stat= in .f90 files under the folders given,
# joining & continuation lines; usage: python3 -B count_alloc.py DIR...
import re, glob, sys
pat = re.compile(r"^\s*(?:if\s*\(.*\)\s*)?allocate\s*\(", re.I)
for d in sys.argv[1:]:
    hits = []
    for f in sorted(glob.glob(d + "/**/*.f90", recursive=True)):
        lines = open(f, errors="replace").read().split("\n")
        i = 0
        while i < len(lines):
            code = lines[i].split("!")[0]; start = i
            while code.rstrip().endswith("&") and i + 1 < len(lines):
                i += 1; code = code.rstrip()[:-1] + lines[i].split("!")[0].lstrip().lstrip("&")
            if pat.search(code) and not re.search(r"stat\s*=", code, re.I):
                hits.append(f"{f}:{start+1}: {code.strip()[:90]}")
            i += 1
    print(d, "allocate without stat=:", len(hits))
    for h in hits: print("  ", h)

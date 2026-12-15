# counts bare `stop` statements (not F2008 `error stop`) in the code part of
# .f90/.f files under the folders given; usage: python3 -B count_stops.py DIR...
import re, glob, sys
pat = re.compile(r"(?<![a-z_0-9])stop\s*(?:'|\"|[0-9]|$)", re.I)
for d in sys.argv[1:]:
    n = 0; files = set()
    for f in glob.glob(d + "/**/*.f90", recursive=True) + glob.glob(d + "/**/*.f", recursive=True):
        for line in open(f, errors="replace"):
            if f.endswith(".f") and line[:1] in "cC*":
                continue
            code = line.split("!")[0]
            for m in pat.finditer(code):
                if code[:m.start()].rstrip().lower().endswith("error"):
                    continue
                n += 1; files.add(f)
    print(d, "bare stop statements:", n, "in", len(files), "files")

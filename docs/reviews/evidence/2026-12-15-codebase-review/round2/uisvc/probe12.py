"""Round trip every testcase STR through StrParser (no edit), and with one edit."""
import sys, glob
sys.path.insert(0, "/home/razinka/wt-review-1215/shyfem-ui")
from shyfem_ui.services.parser_str import StrParser, STR_MAX_LINE
files = sorted(glob.glob("/home/razinka/wt-review-1215/testcases/**/*.str", recursive=True))
bad, err, longl = [], [], []
for f in files:
    raw = open(f, encoding="utf-8", errors="surrogateescape").read()
    try:
        s = StrParser.parse(raw)
        out = StrParser.generate(s)
    except Exception as e:
        err.append((f, repr(e)[:100])); continue
    if out != raw and out != raw + "\n":
        bad.append(f)
    # one edit of an existing $para key: does any line exceed 80?
    para = s.sections.get("para")
    if para and para.parameters:
        k = next((k for k in para.parameters if not k.startswith("_")), None)
        if k:
            s.set_param("para", k, para.parameters[k])
            out2 = StrParser.generate(s)
            for ln in out2.splitlines():
                if len(ln.rstrip()) > STR_MAX_LINE and ln not in raw.splitlines():
                    longl.append((f, ln)); break
print(len(files), "files; changed by a plain round trip:", len(bad), "; parse errors:", len(err), "; new long lines after one edit:", len(longl))
for f in bad[:10]: print("  changed:", f)
for f, e in err[:10]: print("  error:", f, e)
for f, l in longl[:5]: print("  long:", f, l)

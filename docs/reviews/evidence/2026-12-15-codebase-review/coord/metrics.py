"""Convention metrics over tracked Fortran sources. Joins continuation lines,
drops comments, then counts statements. Heuristic; counts are approximate."""
import re, subprocess, sys, collections
root = sys.argv[1]
files = subprocess.run(["git", "-C", root, "ls-files", "src"], capture_output=True, text=True).stdout.split()
files = [f for f in files if re.search(r"\.(f90|F90|f|F)$", f)]

def statements(path):
    fixed = path.endswith((".f", ".F"))
    try:
        raw = open(f"{root}/{path}", encoding="latin-1").read().splitlines()
    except OSError:
        return []
    out, cur, start = [], "", 0
    for n, line in enumerate(raw, 1):
        if fixed:
            if line[:1] in "cC*!dD" and line[:1] != "": continue
            body = line[:72]
            cont = len(body) > 5 and body[5] not in " 0" and body[:5].strip() == ""
            code = body[6:] if len(body) > 6 else ""
            label = body[:5]
        else:
            body, cont, code, label = line, False, line, ""
        # strip trailing comment (naive about '!' in strings)
        m = re.match(r"""^((?:[^!'"]|'[^']*'|"[^"]*")*)""", code)
        code = m.group(1) if m else code
        if not code.strip(): continue
        if fixed:
            if cont: cur += " " + code.strip(); continue
            if cur: out.append((start, cur))
            cur, start = (label + " " + code).strip(), n
        else:
            s = code.strip()
            if s.startswith("&"): s = s[1:]
            if not cur: start = n
            if s.endswith("&"): cur += " " + s[:-1]; continue
            cur += " " + s
            out.append((start, cur.strip())); cur = ""
    if cur: out.append((start, cur.strip()))
    return out

tot = collections.Counter(); per = collections.defaultdict(collections.Counter)
for f in files:
    area = "/".join(f.split("/")[:2])
    for n, s in statements(f):
        low = re.sub(r"'[^']*'|\"[^\"]*\"", "''", s.lower())
        k = []
        if re.search(r"\bgo\s*to\b", low): k.append("goto")
        if re.search(r"(^|\)\s*|^\d+\s+|\belse\s+)stop\b(?!\s*=)", low) and not re.search(r"error\s+stop", low): k.append("bare_stop")
        if re.search(r"\berror\s+stop\b", low): k.append("error_stop_stmt")
        if re.match(r"^(\d+\s+)?allocate\s*\(", low) or re.search(r"\)\s*allocate\s*\(", low):
            k.append("allocate")
            if "stat=" not in low.replace(" ", ""): k.append("allocate_nostat")
        if re.match(r"^(real|double precision)\b[^!]*\bd?getpar\b", low) and "function" not in low: k.append("getpar_external")
        if re.match(r"^(\d+\s+)?open\s*\(\s*(unit\s*=\s*)?\d+", low): k.append("open_literal_unit")
        if re.match(r"^(\d+\s+)?(write|read)\s*\(\s*(unit\s*=\s*)?(?!6\b|5\b|0\b)\d+\s*[,)]", low): k.append("io_literal_unit")
        if re.match(r"^data\b", low): k.append("data_stmt")
        if re.match(r"^common\b", low): k.append("common_block")
        if re.match(r"^equivalence\b", low): k.append("equivalence")
        if re.match(r"^implicit\s+none", low): k.append("implicit_none")
        if re.match(r"^(\w+\s+)*(subroutine|function|program|module)\s+\w+", low) and not low.startswith(("end", "module procedure")): k.append("program_unit")
        for x in k: tot[x] += 1; per[x][f] += 1
print("files", len(files))
for x in sorted(tot): print(f"{x:20s} {tot[x]}")
for x in ("goto", "bare_stop", "allocate_nostat", "getpar_external", "io_literal_unit", "common_block", "equivalence"):
    byarea = collections.Counter()
    for f, c in per[x].items(): byarea["/".join(f.split("/")[:2])] += c
    print(f"\n{x}: by area {dict(byarea.most_common(6))}")
    print("  top files:", ", ".join(f"{f.split('/',1)[1]}={c}" for f, c in per[x].most_common(8)))

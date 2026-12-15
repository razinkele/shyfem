"""Compare the UI's STR parameter catalogue (COMMON_PARAMS, read by AST, no
import) with the model's definitions (addpar/addfnm in def_para.f90)."""
import ast, re, sys
root = sys.argv[1]
# --- core
core = {}   # name -> list of (section, default_text, line)
sec = None
src = open(f"{root}/src/shyfem/def_para.f90", encoding="latin-1").read().splitlines()
for n, line in enumerate(src, 1):
    code = line.split("!")[0]
    m = re.search(r"call\s+sct(par|fnm)\s*\(\s*'([^']*)'", code, re.I)
    if m:
        if m.group(1).lower() == "par": sec = m.group(2).strip()
        continue
    m = re.search(r"call\s+addpar\s*\(\s*'([^']+)'\s*,\s*([^)]+)\)", code, re.I)
    if m: core.setdefault(m.group(1).strip().lower(), []).append((sec, m.group(2).strip(), n))
def num(t):
    t = t.strip().lower().replace("d", "e")
    try: return float(t)
    except ValueError: return None
# --- ui
tree = ast.parse(open(f"{root}/shyfem-ui/shyfem_ui/services/parser_str.py").read())
ui = {}
for node in ast.walk(tree):
    tgt = None
    if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name): tgt = node.target.id
    if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name): tgt = node.targets[0].id
    if tgt != "COMMON_PARAMS": continue
    for ksec, vsec in zip(node.value.keys, node.value.values):
        s = ast.literal_eval(ksec)
        if not isinstance(vsec, ast.Dict): continue
        for kp, vp in zip(vsec.keys, vsec.values):
            name = ast.literal_eval(kp)
            typ = default = None
            if isinstance(vp, ast.Call):
                try: typ = ast.literal_eval(vp.args[1]); default = ast.literal_eval(vp.args[2])
                except Exception: default = "<expr>"
            ui[(s, name)] = (typ, default, vp.lineno)
print(f"core: {len(core)} names from def_para.f90; UI catalogue: {len(ui)} entries in sections {sorted({s for s,_ in ui})}")
unknown, wrongsec, diffdef, same = [], [], [], 0
for (s, name), (typ, d, ln) in sorted(ui.items()):
    c = core.get(name.lower())
    if not c: unknown.append((s, name, ln)); continue
    secs = [x[0] for x in c]
    if s not in secs: wrongsec.append((s, name, secs, ln)); continue
    cs, ctext, cl = next(x for x in c if x[0] == s)
    cv = num(ctext)
    if isinstance(d, (int, float)) and not isinstance(d, bool) and cv is not None:
        if abs(float(d) - cv) > 1e-9 * max(1.0, abs(cv)): diffdef.append((s, name, d, ctext, ln, cl))
        else: same += 1
    else:
        diffdef.append((s, name, d, ctext + " (not compared: non-numeric)", ln, cl)) if cv is None or not isinstance(d,(int,float)) else None
print(f"\nUI entries not defined in def_para.f90 ({len(unknown)}):")
for x in unknown: print("  $%s %s  (parser_str.py:%d)" % x)
print(f"\nUI entries filed under another section than the model's ({len(wrongsec)}):")
for s, name, secs, ln in wrongsec: print(f"  UI ${s} {name}  model: {secs}  (parser_str.py:{ln})")
print(f"\nDefaults: {same} equal; differing or not comparable ({len(diffdef)}):")
for s, name, d, ctext, ln, cl in diffdef: print(f"  ${s} {name}: UI {d!r}  model {ctext}  (parser_str.py:{ln}, def_para.f90:{cl})")

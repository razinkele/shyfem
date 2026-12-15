"""Every (parameter, section) pair the Physics page can write, against the
section in which the model defines the parameter (all of src/shyfem)."""
import ast, re, sys, glob
root = sys.argv[1]
core = {}
for path in sorted(glob.glob(f"{root}/src/shyfem/*.f90")):
    sec = None
    for n, line in enumerate(open(path, encoding="latin-1"), 1):
        code = line.split("!")[0]
        m = re.search(r"call\s+sctpar\s*\(\s*'([^']*)'", code, re.I)
        if m: sec = m.group(1).strip(); continue
        m = re.search(r"call\s+(addpar|para_add_array_value)\s*\(\s*'([^']+)'", code, re.I)
        if m: core.setdefault(m.group(2).strip().lower(), set()).add((sec, path.split("/")[-1], n))
tree = ast.parse(open(f"{root}/shyfem-ui/shyfem_ui/pages/physics.py").read())
pairs = {}
for node in ast.walk(tree):
    tgt = None
    if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name): tgt = node.target.id
    elif isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name): tgt = node.targets[0].id
    if tgt == "PHYSICS_PANELS":
        panels = ast.literal_eval(node.value)
        for pid, p in panels.items():
            for name, s in p.get("params", {}).items(): pairs[(name, s)] = f"panel {pid}"
    if tgt == "_INPUT_ID_REMAP":
        for iid, (s, name) in ast.literal_eval(node.value).items(): pairs[(name, s)] = f"remap {iid}"
bad = unknown = 0
for (name, s), where in sorted(pairs.items()):
    c = core.get(name.lower())
    if c is None:
        unknown += 1; print(f"  not found by this scan: ${s} {name} ({where})"); continue
    secs = {x[0] for x in c}
    if s not in secs:
        bad += 1; print(f"  WRONG SECTION: UI writes ${s} {name} ({where}); model defines it in {sorted(str(x) for x in secs)} at {sorted((x[1], x[2]) for x in c)}")
print(f"{len(pairs)} pairs, {bad} in a wrong section, {unknown} not found by the scan")

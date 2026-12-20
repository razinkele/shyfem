import ast, sys
from pathlib import Path
pkg = Path("/home/razinka/wt-review-1215/shyfem-ui/shyfem_ui")
NAMES = {"run_command","run_shypre","run_shybas","run_shyparts","run_shyfem","run_shyelab","submit","create_workflow",
         "run_shyelab_and_name","import_and_register","import_project","create_subprocess_exec","run_partition","stage_and_partition"}
def name(call):
    f = call.func
    return f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", None)
for path in sorted(pkg.rglob("*.py")):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for fn in ast.walk(tree):
        if not isinstance(fn, ast.AsyncFunctionDef): continue
        for node in ast.walk(fn):
            if isinstance(node, ast.Await):
                calls = [c for c in ast.walk(node.value) if isinstance(c, ast.Call)]
                hit = [name(c) for c in calls if name(c) in NAMES]
                if hit:
                    sh = any(name(c) == "shield" for c in calls)
                    print(f"{path.relative_to(pkg)}:{node.lineno} {fn.name}: {'SHIELD ' if sh else 'bare   '} {hit}")

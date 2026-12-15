import ast
from pathlib import Path
ROOT = Path("/home/razinka/wt-review-1215/shyfem-ui/shyfem_ui")
def decos(fn): return [ast.unparse(d) for d in fn.decorator_list]
for f in sorted(list((ROOT/"pages").glob("*.py")) + list((ROOT/"components").glob("*.py")) + [ROOT/"app.py"]):
    tree = ast.parse(f.read_text())
    for fn in ast.walk(tree):
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)): continue
        d = decos(fn)
        if not any("reactive.effect" in x for x in d) or any("reactive.event" in x for x in d): continue
        # collect gets not under isolate, and sets
        gets, sets = {}, {}
        def visit(node, iso):
            for c in ast.iter_child_nodes(node):
                if isinstance(c, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)): continue
                ciso = iso
                if isinstance(c, ast.With) and any("isolate" in ast.unparse(i.context_expr) for i in c.items): ciso = True
                if isinstance(c, ast.Call) and isinstance(c.func, ast.Attribute) and c.func.attr in ("get","set"):
                    name = ast.unparse(c.func.value)
                    if c.func.attr == "get" and not iso and not c.args: gets.setdefault(name, c.lineno)
                    if c.func.attr == "set": sets.setdefault(name, c.lineno)
                visit(c, ciso)
        visit(fn, False)
        both = set(gets) & set(sets)
        if both:
            print(f"{f.relative_to(ROOT)}:{fn.lineno} {fn.name}: " + ", ".join(f"{n} get@{gets[n]} set@{sets[n]}" for n in sorted(both)))

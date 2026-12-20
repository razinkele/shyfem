import ast
from pathlib import Path
ROOT = Path("/home/razinka/wt-review-1215/shyfem-ui/shyfem_ui")
CREATORS = ("input_", "str_file_selectize", "project_file_select", "project_dir_select")
for f in sorted(list((ROOT/"pages").glob("*.py")) + list((ROOT/"components").glob("*.py"))):
    tree = ast.parse(f.read_text())
    for fn in ast.walk(tree):
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)): continue
        if not any("render.ui" in ast.unparse(d) for d in fn.decorator_list): continue
        reads, made = {}, {}
        def visit(node, iso):
            for c in ast.iter_child_nodes(node):
                if isinstance(c, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)): continue
                ciso = iso
                if isinstance(c, ast.With) and any("isolate" in ast.unparse(i.context_expr) for i in c.items): ciso = True
                if isinstance(c, ast.Call):
                    fnm = c.func
                    # input.X()
                    if isinstance(fnm, ast.Attribute) and isinstance(fnm.value, ast.Name) and fnm.value.id == "input" and not iso:
                        reads.setdefault(fnm.attr, c.lineno)
                    # input["X"]()
                    if isinstance(fnm, ast.Subscript) and isinstance(fnm.value, ast.Name) and fnm.value.id=="input" and not iso:
                        reads.setdefault(ast.unparse(fnm.slice), c.lineno)
                    name = fnm.attr if isinstance(fnm, ast.Attribute) else getattr(fnm, "id", "")
                    if any(name.startswith(p) for p in CREATORS) and c.args and isinstance(c.args[0], ast.Constant):
                        made.setdefault(c.args[0].value, c.lineno)
                visit(c, ciso)
        visit(fn, False)
        both = set(reads) & set(made)
        if both:
            print(f"{f.relative_to(ROOT)}:{fn.lineno} {fn.name}: " + ", ".join(f"{n} read@{reads[n]} made@{made[n]}" for n in sorted(both)))

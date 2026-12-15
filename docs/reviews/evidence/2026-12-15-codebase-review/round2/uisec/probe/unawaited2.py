import ast
from pathlib import Path
ROOT = Path("/home/razinka/wt-review-1215/shyfem-ui/shyfem_ui")
files = sorted(ROOT.rglob("*.py"))
async_names, sync_names = set(), set()
for f in files:
    for n in ast.walk(ast.parse(f.read_text())):
        if isinstance(n, ast.AsyncFunctionDef): async_names.add(n.name)
        elif isinstance(n, ast.FunctionDef): sync_names.add(n.name)
async_names |= {"update", "set_controls", "fit_bounds", "send_custom_message", "send_input_message"}
for f in files:
    tree = ast.parse(f.read_text())
    for n in ast.walk(tree):
        # bare expression statement calls, or assigned without await
        if isinstance(n, (ast.Expr, ast.Assign)) and isinstance(n.value, ast.Call):
            c = n.value
            name = c.func.attr if isinstance(c.func, ast.Attribute) else getattr(c.func, "id", None)
            if name in async_names:
                amb = " (also a sync name)" if name in sync_names else ""
                print(f"{f.relative_to(ROOT)}:{n.lineno} {ast.unparse(c)[:80]}{amb}")

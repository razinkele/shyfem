import ast, sys
from pathlib import Path
ROOT = Path("/home/razinka/wt-review-1215/shyfem-ui/shyfem_ui")
ASYNC_ATTRS = {"send_custom_message", "send_input_message", "close", "reload", "_send_message", "send_message", "set_message_handler"}
for f in sorted(list((ROOT/"pages").glob("*.py")) + list((ROOT/"components").glob("*.py")) + [ROOT/"app.py"]):
    tree = ast.parse(f.read_text())
    parents = {}
    for p in ast.walk(tree):
        for c in ast.iter_child_nodes(p): parents[c] = p
    for n in ast.walk(tree):
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in ASYNC_ATTRS:
            base = ast.unparse(n.func.value)
            if "session" not in base: continue
            # find enclosing function and whether awaited
            p = parents.get(n); awaited = isinstance(p, ast.Await)
            fn = p
            while fn is not None and not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)): fn = parents.get(fn)
            kind = type(fn).__name__ if fn else "module"
            if not awaited:
                print(f"{f.relative_to(ROOT)}:{n.lineno} {ast.unparse(n)[:70]} in {kind} {getattr(fn,'name','')}")

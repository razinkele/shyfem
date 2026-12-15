import ast
from pathlib import Path
ROOT = Path("/home/razinka/wt-review-1215/shyfem-ui/shyfem_ui")
TARGETS = {"confine_path", "validate_save_path", "validate_path", "new_project_path", "user_projects_root"}

def handler_types(h):
    if h.type is None:
        return ["<bare>"]
    if isinstance(h.type, ast.Tuple):
        return [ast.unparse(e) for e in h.type.elts]
    return [ast.unparse(h.type)]

class V(ast.NodeVisitor):
    def __init__(self, f):
        self.f = f; self.stack = []; self.fn = []
    def visit_FunctionDef(self, n):
        self.fn.append(n.name); saved = self.stack; self.stack = []
        self.generic_visit(n); self.stack = saved; self.fn.pop()
    visit_AsyncFunctionDef = visit_FunctionDef
    def visit_Try(self, n):
        caught = [t for h in n.handlers for t in handler_types(h)]
        self.stack.append(caught)
        for s in n.body: self.visit(s)
        self.stack.pop()
        for h in n.handlers: self.visit(h)
        for s in n.orelse + n.finalbody: self.visit(s)
    def visit_Call(self, n):
        f = n.func
        name = f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", None)
        if name in TARGETS:
            caught = [t for lvl in self.stack for t in lvl]
            ok = any(t in ("OSError", "Exception", "BaseException", "<bare>") for t in caught)
            kws = {k.arg: ast.unparse(k.value) for k in n.keywords}
            mode = "W" if kws.get("for_write") == "True" else "R"
            flag = "" if ok else "   <-- OSError not caught"
            print(f"{self.f}:{n.lineno} {'.'.join(self.fn[-2:]):45s} {name}({mode}) caught={caught}{flag}")
        self.generic_visit(n)

for f in sorted(list((ROOT/"pages").glob("*.py")) + list((ROOT/"components").glob("*.py")) + [ROOT/"app.py"] + list((ROOT/"services").glob("*.py"))):
    V(f.relative_to(ROOT)).visit(ast.parse(f.read_text()))

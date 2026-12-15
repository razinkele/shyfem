"""List reactive handlers per page/component with guard calls and write sinks."""
import ast, sys
from pathlib import Path

ROOT = Path("/home/razinka/wt-review-1215/shyfem-ui/shyfem_ui")
GUARDS = {"editor_denied_reason", "identity_denied_reason", "job_cancel_denied_reason",
          "job_read_denied_reason", "check_project_access", "confine_path",
          "validate_save_path", "validate_path", "new_project_path", "user_projects_root",
          "load_project_context", "_require_admin", "_admin_denied", "is_admin"}
SINK_ATTRS = {"write_text", "write_bytes", "unlink", "rmtree", "rename", "replace", "mkdir",
              "copy", "copy2", "copyfile", "copytree", "move", "save", "submit", "cancel",
              "export_grd", "extractall", "symlink_to", "touch", "rmdir", "to_csv", "to_netcdf",
              "savefig", "dump", "writestr", "delete_user", "create_user", "update_user",
              "set_password", "share_project", "unshare_project", "delete_project",
              "atomic_write", "write"}

def name_of(call):
    f = call.func
    if isinstance(f, ast.Attribute):
        return f.attr
    if isinstance(f, ast.Name):
        return f.id
    return None

def is_reactive(fn):
    for d in fn.decorator_list:
        s = ast.unparse(d)
        if "reactive.effect" in s or "reactive.event" in s or "render." in s or "render_widget" in s or "reactive.calc" in s or "reactive.extended_task" in s:
            return s
    return None

for f in sorted(list((ROOT / "pages").glob("*.py")) + list((ROOT / "components").glob("*.py")) + [ROOT / "app.py"]):
    tree = ast.parse(f.read_text())
    print(f"\n=== {f.relative_to(ROOT)}")
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            decs = [ast.unparse(d) for d in node.decorator_list]
            kind = " ".join(decs)
            if not any("reactive.effect" in d or "reactive.event" in d or "extended_task" in d for d in decs):
                continue
            guards, sinks, runs = [], [], []
            for sub in ast.walk(node):
                if isinstance(sub, ast.Call):
                    n = name_of(sub)
                    if n in GUARDS:
                        extra = ""
                        if n == "confine_path":
                            kws = {k.arg: ast.unparse(k.value) for k in sub.keywords}
                            extra = "(W)" if kws.get("for_write") == "True" else "(R)" if "for_write" not in kws else f"({kws['for_write']})"
                        guards.append(f"{n}{extra}@{sub.lineno}")
                    elif n in SINK_ATTRS:
                        sinks.append(f"{n}@{sub.lineno}")
                    elif n and (n.startswith("run_") or n.startswith("_run") or n.startswith("start_")):
                        runs.append(f"{n}@{sub.lineno}")
                    elif n == "open":
                        s = ast.unparse(sub)
                        if "'w" in s or '"w' in s or "'a" in s or "'x" in s:
                            sinks.append(f"open-w@{sub.lineno}")
            ev = [d for d in decs if "reactive.event" in d]
            print(f"{node.lineno:5d} {node.name:40s} ev={ev[0][15:70] if ev else '-':55s}\n        G={guards}\n        S={sinks} R={runs}")

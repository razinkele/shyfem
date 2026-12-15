"""Disk full during a project clone: what is left on disk."""
import errno, os, shutil, sys
sys.path.insert(0, "/home/razinka/wt-review-1215/shyfem-ui")
from pathlib import Path
P = Path(__file__).resolve().parent
from shyfem_ui.services import project_export as pe
real = shutil.copyfile
n = {"c": 0}
def copyfile(src, dst, **kw):
    n["c"] += 1
    if n["c"] == 3:
        raise OSError(errno.ENOSPC, "No space left on device", dst)
    return real(src, dst, **kw)
shutil.copyfile = copyfile
shutil.rmtree(P / "clonedst", ignore_errors=True); (P / "clonedst").mkdir()
try:
    pe.clone_project(P / "clonesrc", {"name": "src"}, P / "clonedst")
except Exception as e:
    print("clone raised:", type(e).__name__, str(e)[:120])
left = sorted(str(p.relative_to(P / "clonedst")) for p in (P / "clonedst").rglob("*") if p.is_file())
print("left on disk:", left)
shutil.copyfile = real
shutil.rmtree(P / "clonedst"); (P / "clonedst").mkdir()
r = pe.clone_project(P / "clonesrc", {"name": "src"}, P / "clonedst")
print("a full clone copies the cache too:", (r["work_dir"] / ".boxmodel_cache/run1/state_daily.parquet").exists())

"""L4: one PETSc run is judged under the name shyfem-petsc."""
import sys
sys.path.insert(0, "/home/razinka/wt-review-1215/shyfem-ui")
from pathlib import Path
from shyfem_ui.services.shyfem_wrapper import ShyfemWrapper, tool_failure
w = ShyfemWrapper("/home/razinka/shyfem")
wd = Path(__file__).resolve().parent / "work7"
line = "2020-01-01::00:15:00     900.000      60.00     15 /    96    15.6 %"
for name in ("shyfem", "shyfem-petsc"):
    print(f"{name:13s} outputs={[Path(f).name for f in w._find_output_files(name, wd, {})]} progress={w._parse_progress(name, line)} footer-check={tool_failure(name, 0, 'no footer', '')!r}")
print("run_shyfem(solver='petsc') runs tool:", ShyfemWrapper.SOLVER_EXECUTABLES["petsc"])

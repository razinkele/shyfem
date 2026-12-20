"""SVC-10 with the real shyelab: a re-run on a .shy cut in half (a run that died writing it)."""
import asyncio, os, shutil, sys
sys.path.insert(0, "/home/razinka/wt-review-1215/shyfem-ui")
from pathlib import Path
from shyfem_ui.services.postprocess_logic import run_shyelab_and_name
from shyfem_ui.services.shyfem_wrapper import ShyfemWrapper
P = Path(__file__).resolve().parent / "pp2"
for f in P.iterdir():
    f.unlink()
src = Path("/home/razinka/shyfem/testcases/examples/venice_lagoon/venlag_smoke.ts.shy")
data = src.read_bytes()
(P / "X.shy").write_bytes(data[: len(data) // 2])            # the input, cut
(P / "X.temporal_avg.shy").write_text("GOOD RESULT OF THE EARLIER RUN")
w = ShyfemWrapper("/home/razinka/shyfem")
r = asyncio.run(run_shyelab_and_name(w, P / "X.shy", P, ["-aver", "-out"], "temporal_avg"))
t = P / "X.temporal_avg.shy"
print("success:", r.success, "rc:", r.return_code, "| reason:", r.reason)
print("output_files:", [Path(f).name for f in r.output_files])
print("X.temporal_avg.shy:", t.stat().st_size, "bytes; still the earlier result:", t.read_bytes().startswith(b"GOOD"))

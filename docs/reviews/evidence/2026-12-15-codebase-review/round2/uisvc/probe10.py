"""tool_failure/judge_run against what the real tools print on bad input."""
import subprocess, sys, os
sys.path.insert(0, "/home/razinka/wt-review-1215/shyfem-ui")
from shyfem_ui.services.shyfem_wrapper import judge_run, exit_ok, TAIL_CHARS
B = "/home/razinka/shyfem/bin"
cases = [
    
    ("shybas", ["bad.bas"]), ("shybas", ["-quality", "bad.bas"]),
    ("shyelab", ["missing.shy"]), ("shyelab", ["bad.shy"]), ("shyelab", ["-split", "bad.shy"]),
    ("shyelab", ["-outformat", "nc", "bad.shy"]), ("shyparts", ["-np", "2", "missing.grd"]),
    ("shyparts", ["-np", "2", "bad.grd"]), ("shyelab", ["-nosuchopt", "x.shy"]),
]
os.chdir(os.path.join(os.path.dirname(os.path.abspath(__file__)), "tools"))
for tool, args in cases:
    try:
        p = subprocess.run(["prlimit", "--core=1:1", f"{B}/{tool}", *args], capture_output=True, text=True, timeout=10, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired as e:
        print(f"{tool} {' '.join(args):28s} HANGS > 10 s; output so far: {(e.stdout or b'')[-200:]!r}")
        continue
    ok = exit_ok(tool, p.returncode)
    failure, reason = judge_run(tool, 0 if ok else p.returncode, p.stdout[-TAIL_CHARS:], p.stderr[-TAIL_CHARS:])
    verdict = "SUCCESS" if ok and failure is None else "failed"
    last = [l for l in (p.stdout + p.stderr).splitlines() if l.strip()][-2:]
    print(f"{tool} {' '.join(args):28s} rc={p.returncode:3d} verdict={verdict:7s} why={(failure or reason)!r:.70} | last={last}")

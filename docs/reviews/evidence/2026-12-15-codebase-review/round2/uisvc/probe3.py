"""L3: the supervisor's pid-record write fails (ENOSPC) after it started the tool."""
import io, json, os, sys, time, errno
P = os.path.dirname(os.path.abspath(__file__))
os.environ["SHYFEM_UI_DATABASE_URL"] = f"sqlite:///{P}/p3.db"
os.environ["SHYFEM_UI_JOB_STATE_DIR"] = f"{P}/state"
sys.path.insert(0, "/home/razinka/wt-review-1215/shyfem-ui")
import logging
from shyfem_ui.db.base import Base, get_engine, db_session
from shyfem_ui.models import audit_log, feedback, project, user, workflow  # noqa
from shyfem_ui.models.project import Job
from shyfem_ui.services.job_queue import JobStatus
Base.metadata.create_all(bind=get_engine())
import shyfem_ui.job_runner as jr

which = sys.argv[1]          # "pid" or "exit"
job_id = f"probe3-{which}"
with db_session() as db:
    db.add(Job(job_uuid=job_id, name=which, job_type="shybas", command="", working_dir=f"{P}/work3", status=JobStatus.RUNNING))

real = jr.write_json_atomic
def failing(path, data):
    if str(path).endswith("." + which):
        raise OSError(errno.ENOSPC, "No space left on device", str(path))
    return real(path, data)
jr.write_json_atomic = failing

marker = f"{P}/work3/alive_{which}.txt"
spec = {"job_id": job_id, "cmd": ["/bin/sh", "-c", f"sleep 2; echo finished > {marker}; echo 'simulation end:'"], "cwd": f"{P}/work3",
        "stdout_file": f"{P}/work3/{job_id}.stdout", "tool_name": "shybas", "timeout": None}
sys.stdin = io.StringIO(json.dumps(spec))
t0 = time.time()
rc = jr.main(["job_runner", job_id])
print(f"[{which}] supervisor main() returned {rc} after {time.time()-t0:.1f} s; tool's marker exists now: {os.path.exists(marker)}")
with db_session() as db:
    r = db.query(Job).filter(Job.job_uuid == job_id).first()
    print(f"[{which}] row: {r.status.value!r} {r.error_message!r}")
time.sleep(3)
print(f"[{which}] 3 s later the tool's marker exists: {os.path.exists(marker)}  (the tool ran on after its supervisor ended)" if which == "pid" else f"[{which}] marker: {os.path.exists(marker)}")

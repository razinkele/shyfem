"""L2: the end record fails once in the worker (cancel path: the supervisor leaves the record to the worker)."""
import asyncio, os, sys, glob, sqlite3
P = os.path.dirname(os.path.abspath(__file__))
os.environ["SHYFEM_UI_DATABASE_URL"] = f"sqlite:///{P}/p2.db"
os.environ["SHYFEM_UI_JOB_STATE_DIR"] = f"{P}/state"
os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
os.environ["PYTHONPATH"] = "/home/razinka/wt-review-1215/shyfem-ui"
os.environ["PROBE_SLEEP"] = "30"
sys.path.insert(0, "/home/razinka/wt-review-1215/shyfem-ui")
import logging; logging.basicConfig(level=logging.CRITICAL)
from shyfem_ui.db.base import Base, get_engine, db_session
from shyfem_ui.models import audit_log, feedback, project, user, workflow  # noqa
from shyfem_ui.models.project import Job
Base.metadata.create_all(bind=get_engine())
import shyfem_ui.services.job_local as jl
from shyfem_ui.services.job_queue import JobSpec
from shyfem_ui.services.job_detached import JobFiles, read_json
from pathlib import Path
from sqlalchemy.exc import OperationalError

real = jl.finalize_job_row
def full(*a, **k):
    raise OperationalError("UPDATE jobs", {}, sqlite3.OperationalError("database or disk is full"))

def rows():
    with db_session() as db:
        return [(r.name, r.status.value, r.error_message) for r in db.query(Job).order_by(Job.id)]

async def main():
    q = jl.LocalJobQueue(shyfem_dir=Path(P) / "fake", max_workers=1)
    events = []
    q.add_event_callback("t", lambda e: events.append((e.status.value, e.previous.value if e.previous else None)))
    j = await q.submit(JobSpec(name="c", tool_name="shybas", args=["x.bas"], working_dir=Path(P) / "work2"))
    await asyncio.sleep(1.5)
    files = JobFiles.for_stdout(q._jobs[j].stdout_file)
    pgid = read_json(files.pid)["pgid"]
    jl.finalize_job_row = full
    answer = await q.cancel(j)
    jl.finalize_job_row = real
    await asyncio.sleep(0.5)
    try:
        os.killpg(pgid, 0); alive = True
    except ProcessLookupError:
        alive = False
    s = await q.get_status(j)
    print("cancel() answered:", answer)
    print("tool alive       :", alive)
    print("exit record      :", read_json(files.exit))
    print("memory           :", s.status.value, repr(s.error_message), "| task:", j in q._tasks)
    print("row              :", rows())
    print("events           :", events)
    print("active_job_count :", q.active_job_count)
asyncio.run(main())

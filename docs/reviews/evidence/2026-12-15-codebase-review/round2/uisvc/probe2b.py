"""L2b: a run ends on its own while neither the supervisor nor the worker can write the row (disk full)."""
import asyncio, os, sys, sqlite3
P = os.path.dirname(os.path.abspath(__file__))
os.environ["SHYFEM_UI_DATABASE_URL"] = f"sqlite:///{P}/p2b.db"
os.environ["SHYFEM_UI_JOB_STATE_DIR"] = f"{P}/state"
os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
os.environ["PYTHONPATH"] = "/home/razinka/wt-review-1215/shyfem-ui"
os.environ["PROBE_SLEEP"] = "2"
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
    # the supervisor started next gets a database it cannot open: its row write fails
    j = await q.submit(JobSpec(name="end", tool_name="shybas", args=["x.bas"], working_dir=Path(P) / "work2"))
    os.environ["SHYFEM_UI_DATABASE_URL"] = f"sqlite:///{P}/no_such_dir/x.db"
    await asyncio.sleep(1.0)
    jl.finalize_job_row = full          # and the worker's end record fails too
    for _ in range(40):
        await asyncio.sleep(0.25)
        if j not in q._tasks:
            break
    jl.finalize_job_row = real
    files = JobFiles.for_stdout(q._jobs[j].stdout_file)
    s = await q.get_status(j)
    print("exit record      :", read_json(files.exit))
    print("memory           :", s.status.value, repr(s.error_message), "| task:", j in q._tasks)
    print("row              :", rows())
    print("events           :", events)
    print("active_job_count :", q.active_job_count)
    print("runner log tail  :", files.runner_log.read_text()[-300:].replace("\n", " | "))
asyncio.run(main())

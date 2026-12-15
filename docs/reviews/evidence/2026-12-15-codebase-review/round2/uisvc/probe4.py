"""L3b: the commit of the first history load fails (disk full) while one job runs under its supervisor."""
import asyncio, os, sys, sqlite3, glob
P = os.path.dirname(os.path.abspath(__file__))
os.environ["SHYFEM_UI_DATABASE_URL"] = f"sqlite:///{P}/p4.db"
os.environ["SHYFEM_UI_JOB_STATE_DIR"] = f"{P}/state"
os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
os.environ["PYTHONPATH"] = "/home/razinka/wt-review-1215/shyfem-ui"
os.environ["PROBE_SLEEP"] = "4"
sys.path.insert(0, "/home/razinka/wt-review-1215/shyfem-ui")
import logging; logging.basicConfig(level=logging.CRITICAL)
from shyfem_ui.db.base import Base, get_engine, db_session
from shyfem_ui.models import audit_log, feedback, project, user, workflow  # noqa
from shyfem_ui.models.project import Job
from shyfem_ui.services.job_queue import JobSpec, JobStatus
Base.metadata.create_all(bind=get_engine())
import shyfem_ui.services.job_local as jl
from pathlib import Path
from sqlalchemy.orm import Session
from sqlalchemy.exc import OperationalError

def rows():
    with db_session() as db:
        return [(r.name, r.status.value, r.error_message) for r in db.query(Job).order_by(Job.id)]

async def main():
    a = jl.LocalJobQueue(shyfem_dir=Path(P) / "fake", max_workers=1)
    j = await a.submit(JobSpec(name="live", tool_name="shybas", args=["x.bas"], working_dir=Path(P) / "work4"))
    with db_session() as db:   # a phantom left by an older process: its correction must be committed
        db.add(Job(job_uuid="phantom", name="phantom", job_type="shybas", command="", working_dir=f"{P}/work4", status=JobStatus.RUNNING))
    await asyncio.sleep(1.5)
    # worker A goes away (its watcher stops; the supervisor runs on)
    a._tasks[j].cancel()
    await asyncio.sleep(0.2)
    real = Session.commit
    n = {"c": 0}
    def failing_commit(self):
        n["c"] += 1
        if n["c"] == 1:
            raise OperationalError("UPDATE jobs", {}, sqlite3.OperationalError("database or disk is full"))
        return real(self)
    Session.commit = failing_commit
    b = jl.LocalJobQueue(shyfem_dir=Path(P) / "fake", max_workers=1)
    await b._ensure_history_loaded()
    Session.commit = real
    print("rows after B :", rows())
    print("B after load : watcher task for live job:", j in b._tasks, "| memory:", b._jobs[j].status.value)
    await asyncio.sleep(5)  # the tool ends; its supervisor records the row
    print("rows         :", rows())
    print("B memory live:", b._jobs[j].status.value, "| B active_job_count:", b.active_job_count)
asyncio.run(main())

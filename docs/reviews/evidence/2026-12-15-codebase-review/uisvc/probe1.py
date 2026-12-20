"""L1: a job waiting for a slot in worker A, while worker B does its first history load."""
import asyncio, os, sys, glob
P = os.path.dirname(os.path.abspath(__file__))
os.environ["SHYFEM_UI_DATABASE_URL"] = f"sqlite:///{P}/p1.db"
os.environ["SHYFEM_UI_JOB_STATE_DIR"] = f"{P}/state"
os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
os.environ["PYTHONPATH"] = "/home/razinka/wt-review-1215/shyfem-ui"
sys.path.insert(0, "/home/razinka/wt-review-1215/shyfem-ui")
import logging; logging.basicConfig(level=logging.WARNING)
from shyfem_ui.db.base import Base, get_engine, db_session
from shyfem_ui.models import audit_log, feedback, project, user, workflow  # noqa
from shyfem_ui.models.project import Job
Base.metadata.create_all(bind=get_engine())
from shyfem_ui.services.job_local import LocalJobQueue
from shyfem_ui.services.job_queue import JobSpec
from pathlib import Path

def rows():
    with db_session() as db:
        return [(r.name, r.status.value, r.error_message) for r in db.query(Job).order_by(Job.id)]

async def main():
    a = LocalJobQueue(shyfem_dir=Path(P) / "fake", max_workers=1)   # the old worker
    events = []
    a.add_event_callback("t", lambda e: events.append((e.name, e.status.value)))
    j1 = await a.submit(JobSpec(name="first", tool_name="shybas", args=["x.bas"], working_dir=Path(P) / "work1"))
    j2 = await a.submit(JobSpec(name="second", tool_name="shybas", args=["x.bas"], working_dir=Path(P) / "work1"))
    await asyncio.sleep(1.5)   # first runs under its supervisor, second waits for the slot
    print("before B loads :", rows())
    b = LocalJobQueue(shyfem_dir=Path(P) / "fake", max_workers=1)   # the new worker, first use
    await b._ensure_history_loaded()
    print("after B loaded :", rows())
    await asyncio.sleep(6)     # first ends; the slot is free for second
    s2 = await a.get_status(j2)
    print("rows at the end:", rows())
    print("A memory second:", s2.status.value, "| task:", j2 in a._tasks, "| running_count:", a._running_count)
    print("A events       :", events)
    print("tool starts    :", len(glob.glob(f"{P}/work1/ran_*.txt")), "(2 submitted)")
    print("A active_job_count:", a.active_job_count)
    for t in list(b._tasks.values()): t.cancel()
asyncio.run(main())

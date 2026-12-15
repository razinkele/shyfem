"""SVC-1b: the worker stops (idle timeout) with one job running and one queued."""
import asyncio, os, sys, glob
P = os.path.dirname(os.path.abspath(__file__))
os.environ["SHYFEM_UI_DATABASE_URL"] = f"sqlite:///{P}/p6.db"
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
from shyfem_ui.services.job_local import LocalJobQueue
from shyfem_ui.services.job_queue import JobSpec
from pathlib import Path

def rows():
    with db_session() as db:
        return [(r.name, r.status.value, r.error_message) for r in db.query(Job).order_by(Job.id)]

async def main():
    a = LocalJobQueue(shyfem_dir=Path(P) / "fake", max_workers=1)
    j1 = await a.submit(JobSpec(name="running", tool_name="shybas", args=["x.bas"], working_dir=Path(P) / "work6"))
    while a._jobs[j1].status.value != "running":
        await asyncio.sleep(0.05)
    await a.submit(JobSpec(name="queued", tool_name="shybas", args=["x.bas"], working_dir=Path(P) / "work6"))
    await asyncio.sleep(1.0)
    for t in list(a._tasks.values()):   # the worker stops: its loop cancels every task
        t.cancel()
    await asyncio.sleep(0.3)
    print("rows when A has stopped :", rows())
    b = LocalJobQueue(shyfem_dir=Path(P) / "fake", max_workers=1)
    await b._ensure_history_loaded()
    await asyncio.sleep(3)
    print("rows after B ran 3 s    :", rows())
    print("tool starts             :", len(glob.glob(f"{P}/work6/ran_*.txt")), "(2 submitted)")
asyncio.run(main())

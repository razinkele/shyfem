"""L6: the worker stops (its loop cancels every task) while a workflow's first step runs."""
import asyncio, os, sys, glob
P = os.path.dirname(os.path.abspath(__file__))
os.environ["SHYFEM_UI_DATABASE_URL"] = f"sqlite:///{P}/p5.db"
os.environ["SHYFEM_UI_JOB_STATE_DIR"] = f"{P}/state"
os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
os.environ["PYTHONPATH"] = "/home/razinka/wt-review-1215/shyfem-ui"
os.environ["PROBE_SLEEP"] = "3"
sys.path.insert(0, "/home/razinka/wt-review-1215/shyfem-ui")
import logging; logging.basicConfig(level=logging.CRITICAL)
from shyfem_ui.db.base import Base, get_engine, db_session
from shyfem_ui.models import audit_log, feedback, project, user, workflow  # noqa
from shyfem_ui.models.project import Job
from shyfem_ui.models.workflow import Workflow
Base.metadata.create_all(bind=get_engine())
import shyfem_ui.services.job_local as jl
import shyfem_ui.services.workflow as wfm
from pathlib import Path

wfm.WORKFLOW_TEMPLATES["probe"] = {"name": "probe", "description": "", "steps": [
    wfm.WorkflowStep(name="one", tool_name="shybas", args_template=["a.bas"]),
    wfm.WorkflowStep(name="two", tool_name="shybas", args_template=["b.bas"]),
]}

async def main():
    q = jl.LocalJobQueue(shyfem_dir=Path(P) / "fake", max_workers=2)
    eng = wfm.WorkflowEngine(job_queue=q)
    wid = await eng.create_workflow("probe", working_dir=str(Path(P) / "work5"))
    await asyncio.sleep(1.5)
    # what asyncio.run's shutdown does to every task left: cancel the driver and the job's watcher
    for t in list(eng._polling_tasks.values()) + list(q._tasks.values()):
        t.cancel()
    await asyncio.sleep(0.3)
    with db_session() as db:
        w = db.query(Workflow).get(int(wid))
        print("workflow row after the stop :", w.status.value)
    await asyncio.sleep(4)
    with db_session() as db:
        print("job rows 4 s later          :", [(r.name, r.status.value) for r in db.query(Job)])
    print("tool starts                 :", len(glob.glob(f"{P}/work5/ran_*.txt")), "(2 steps)")
    print("reconcile at next start     :", wfm.WorkflowEngine.reconcile_orphaned_workflows())
asyncio.run(main())

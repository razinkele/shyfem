"""L5: the supervisor gets SIGTERM from somebody other than a user's cancel (host shutdown)."""
import asyncio, os, sys, signal
P = os.path.dirname(os.path.abspath(__file__))
os.environ["SHYFEM_UI_DATABASE_URL"] = f"sqlite:///{P}/p8.db"
os.environ["SHYFEM_UI_JOB_STATE_DIR"] = f"{P}/state"
os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
os.environ["PYTHONPATH"] = "/home/razinka/wt-review-1215/shyfem-ui"
os.environ["PROBE_SLEEP"] = "20"
sys.path.insert(0, "/home/razinka/wt-review-1215/shyfem-ui")
import logging; logging.basicConfig(level=logging.CRITICAL)
from shyfem_ui.db.base import Base, get_engine, db_session
from shyfem_ui.models import audit_log, feedback, project, user, workflow  # noqa
from shyfem_ui.models.project import Job
Base.metadata.create_all(bind=get_engine())
from shyfem_ui.services.job_local import LocalJobQueue
from shyfem_ui.services.job_queue import JobSpec
from shyfem_ui.services.job_detached import JobFiles, read_json
from pathlib import Path

def rows():
    with db_session() as db:
        return [(r.name, r.status.value, r.error_message) for r in db.query(Job).order_by(Job.id)]

async def main():
    a = LocalJobQueue(shyfem_dir=Path(P) / "fake", max_workers=1)
    j = await a.submit(JobSpec(name="long", tool_name="shybas", args=["x.bas"], working_dir=Path(P) / "work8"))
    await asyncio.sleep(1.5)
    files = JobFiles.for_stdout(a._jobs[j].stdout_file)
    for t in list(a._tasks.values()):   # the worker goes first (stop)
        t.cancel()
    await asyncio.sleep(0.2)
    os.kill(read_json(files.pid)["runner_pid"], signal.SIGTERM)   # then SIGTERM reaches the supervisor
    await asyncio.sleep(3)
    print("exit record :", read_json(files.exit))
    b = LocalJobQueue(shyfem_dir=Path(P) / "fake", max_workers=1)
    await b._ensure_history_loaded()
    print("row at next start:", rows())
asyncio.run(main())

import os, sys, traceback
P = "/tmp/claude-1000/s/612974136047/scratchpad/review/uisec/probe"
os.environ.update({"SHYFEM_UI_DEPLOYMENT_MODE": "server", "SHYFEM_UI_DEFAULT_ADMIN_PASSWORD": "x",
    "SHYFEM_UI_USER_DATA_ROOT": P + "/data", "SHYFEM_UI_WORK_DIR": P + "/work",
    "SHYFEM_UI_DATABASE_URL": "sqlite:///" + P + "/probe.db"})
sys.path.insert(0, "/home/razinka/wt-review-1215/shyfem-ui")
from shyfem_ui.config import Config
c = Config(_env_file=None)
alice = {"id": 2, "username": "alice", "role": "user"}
try:
    c.confine_path(P + "/data/alice/proj/" + "e" * 300, alice, for_write=True)
except BaseException as e:
    print(type(e).__name__, isinstance(e, ValueError)); traceback.print_exc(limit=-3)

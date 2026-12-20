import os, sys
P = "/tmp/claude-1000/s/612974136047/scratchpad/review/uisec/probe"
os.environ.update({
    "SHYFEM_UI_DEPLOYMENT_MODE": "server",
    "SHYFEM_UI_DEFAULT_ADMIN_PASSWORD": "x",
    "SHYFEM_UI_USER_DATA_ROOT": P + "/data",
    "SHYFEM_UI_WORK_DIR": P + "/work",
    "SHYFEM_UI_DATABASE_URL": "sqlite:///" + P + "/probe.db",
    "DATABASE_URL": "sqlite:///" + P + "/probe.db",
})
sys.path.insert(0, "/home/razinka/wt-review-1215/shyfem-ui")
from shyfem_ui.config import Config
c = Config(_env_file=None)
print("python", sys.version.split()[0], "db", c.database_url)
alice = {"id": 2, "username": "alice", "role": "user"}
cases = {
    "long name 300 bytes": P + "/data/alice/" + "a" * 300 + ".str",
    "long dir 300 bytes": P + "/data/alice/" + "d" * 300 + "/x.str",
    "nul": P + "/data/alice/a\x00b",
    "surrogate": P + "/data/alice/a\udcffb.str",
    "tilde user": "~root/x",
}
for label, path in cases.items():
    for fw in (False, True):
        try:
            r = c.confine_path(path, alice, for_write=fw)
            print(f"{label:22s} for_write={fw}: OK -> ...{str(r)[-30:]!r}")
        except BaseException as e:
            print(f"{label:22s} for_write={fw}: {type(e).__name__}: {str(e)[:90]}")

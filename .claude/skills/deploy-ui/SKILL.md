---
name: deploy-ui
description: Deploy shyfem-ui to laguna.ku.lt safely — reload the symlinked worker, refresh editable metadata on a version bump, apply Alembic migrations with a DB backup, and verify /health reports the new version. Use when shipping UI changes to production.
disable-model-invocation: true
---

# Deploy shyfem-ui to laguna.ku.lt

Production deploy of the Shiny UI. **This affects the live prod app** — per project policy, confirm with the user before running the side-effecting steps. This skill is user-invoked (`/deploy-ui`); do not trigger it autonomously.

## Topology (why deploy is just "act locally")

`laguna.ku.lt` **is this dev box** (`hostname: laguna`). The live app directory `/srv/shiny-server/shyfem-ui` is a **symlink to the git working tree** `/home/razinka/shyfem/shyfem-ui`. So there is no copy/rsync step — updating the tree + reloading the worker *is* the deploy.

```
nginx (443) → Shiny Server (127.0.0.1:3838, node) → Python worker (runs as `shiny` user, reads .env, server mode)
```

- The worker **lazy-spawns** on the first request after a restart (~5s).
- The worker reads `shyfem-ui/.env` (server mode). systemd `Environment=` vars do NOT reach it (`su --login` strips them).

## Reload mechanisms (pick the lightest that applies)

| Mechanism | Effect | When |
|-----------|--------|------|
| `touch shyfem-ui/restart.txt` | Shiny Server respawns the Python worker on next request | Code-only change (no dependency/metadata change) |
| `sudo systemctl restart shiny-server` | Full Shiny Server restart | Rarely needed; heavier, also kills other apps |

Prefer `touch restart.txt`. `restart.txt` already exists in the tree.

## Decision: what kind of deploy is this?

1. **Code-only** (Python edits, no version bump): tree up to date → `touch restart.txt` → verify. Done.
2. **Version bump** (`shyfem-ui/pyproject.toml` changed): ALSO refresh editable metadata (below), or `/health` will keep reporting the OLD version.
3. **Schema change** (new Alembic migration): ALSO back up the DB and run `alembic upgrade` (below) BEFORE reloading.

Always do these in order: **migrate → metadata refresh → reload → verify**.

## Pre-flight checks

```bash
cd /home/razinka/shyfem
git status --short                      # tree should be the commit you intend to ship
git log --oneline -1
# Confirm the live app dir really points at this tree:
ls -l /srv/shiny-server/shyfem-ui
# What shiny version will the WORKER actually load? (user-site is disabled for the worker)
PYTHONNOUSERSITE=1 /opt/micromamba/envs/shiny/bin/python -c "import shiny; print('worker shiny', shiny.__version__)"
```

> ⚠️ **shiny version drift.** The conda env the worker loads drifts independently of `environment.yml`/CI and of the interactive user-site in `~/.local` (which shadows it). History: 1.4.0 → 1.6.3 (2026-07-22) → 1.8.0 (2026-09-16). CI pins the worker's current minor (`shiny>=1.8,<1.9` since 2026-09-16) — when the worker env moves, bump that pin deliberately. Until then CI green ≠ prod-safe. Before deploying, run the unit suite against the worker's exact env:
>
> ```bash
> PYTHONNOUSERSITE=1 /opt/micromamba/envs/shiny/bin/python -m pytest -q \
>   --ignore=tests/test_db_init_alembic.py --ignore=tests/test_db_fk.py --ignore=tests/test_migrations_env.py
> ```
>
> Expect a block of failures that all read `async def functions are not natively supported` (pytest-asyncio, alembic and playwright live only in the user-site, not the conda env) — those are noise. Any *other* failure is a real incompatibility. Also `git diff <last-deploy>..HEAD -- shyfem-ui/shyfem_ui | grep '^+' | grep -oE 'ui\.[a-z_]+\('` and check the added calls exist in the worker's shiny.

> ℹ️ **The worker is short-lived.** `shiny-server.conf` sets no `app_idle_timeout` for shyfem-ui (default ≈5 s), so the worker exits a few seconds after the last session closes and the next visit spawns a fresh one from the symlinked tree. Merged code therefore goes live on the next visit even without a restart; `touch restart.txt` guarantees replacement of a lingering worker (open session, spinning). `/health` reporting `uptime_seconds` ≈0 means the request itself spawned the worker.

## Step 1 — Schema change only: back up DB + migrate

The prod DB is SQLite at `/home/razinka/shyfem/shyfem-ui/shyfem_ui.db` (per `.env` `SHYFEM_UI_DATABASE_URL`).

```bash
cd /home/razinka/shyfem/shyfem-ui
# Timestamped backup BEFORE any migration (never skip this):
cp shyfem_ui.db "shyfem_ui.db.bak.$(date +%Y%m%d-%H%M%S)"
# Inspect pending migrations, then apply:
/opt/micromamba/envs/shiny/bin/alembic current
/opt/micromamba/envs/shiny/bin/alembic heads
/opt/micromamba/envs/shiny/bin/alembic upgrade head
/opt/micromamba/envs/shiny/bin/alembic current   # confirm it advanced
```

> The `.db` file AND its parent dir must be writable by the `shiny` user (uid 998) — SQLite needs to create WAL/journal files. If permissions drifted: `chgrp shiny shyfem_ui.db && chmod 664 shyfem_ui.db`.
>
> ⚠️ **WAL-sidecar trap (bit us 2026-09-16).** Any process that opens the prod DB read-write creates `shyfem_ui.db-wal`/`-shm` with *its* primary group. From a plain `razinka` shell that is group `razinka`, which `shiny` is not in — the worker then fails every write with `attempt to write a readonly database` (first symptom: `GET /api/whoami` → 500, logins break) and the files persist while the worker holds its pooled connection. **Closed structurally on 2026-09-17: `shyfem-ui/` carries the setgid bit (`drwxrwsr-x razinka:shiny`), so every file created directly in it inherits group `shiny`, and razinka's umask 0002 makes it group-writable** — verified by opening the DB read-write from a plain shell and inspecting the live `-wal`/`-shm` (`-rw-rw-r-- razinka:shiny`). It relies on that umask: a `umask 022` shell would still produce group-read-only sidecars, so `sg shiny -c "umask 002; <command>"` remains the belt-and-braces form for scripted DB writes. Directory modes are not tracked by git; re-check with `stat -c '%A' shyfem-ui` after any re-clone. Read-only inspection is always safe via `sqlite3.connect("file:shyfem_ui.db?mode=ro", uri=True)`. Recovery if it ever recurs: `chgrp shiny shyfem_ui.db-wal shyfem_ui.db-shm` (no sudo; razinka owns them).

## Step 2 — Version bump only: refresh editable metadata

`shyfem_ui.__version__` derives from `importlib.metadata.version("shyfem-ui")`, which reads the cached `*.dist-info`. A `git pull`/code reload does NOT refresh it — `/health` will report the stale version until you reinstall the editable metadata.

```bash
cd /home/razinka/shyfem/shyfem-ui
/opt/micromamba/envs/shiny/bin/pip install -e . --no-deps   # --no-deps: only refresh metadata, don't touch the conda-managed deps
```

> Do NOT drop `--no-deps`. pip-forcing conda-managed packages (shiny, shinywidgets, shiny-deckgl) corrupts the env, which is owned `shiny:micromamba`.

## Step 3 — Reload the worker

```bash
touch /home/razinka/shyfem/shyfem-ui/restart.txt
```

## Step 4 — Verify (the deploy is NOT done until this passes)

```bash
sleep 6   # let the worker lazy-spawn on first request
curl -fsS https://laguna.ku.lt/shyfem-ui/health    # or the app's health route; expect HTTP 200
# Confirm the reported version matches pyproject.toml on a version bump:
grep '^version' /home/razinka/shyfem/shyfem-ui/pyproject.toml
```

- `/health` should return **200** and the **new** version. If it 503s or shows the old version, the deploy did not fully take — re-check Step 2 (metadata) and Step 3 (restart).
- Open `https://laguna.ku.lt/shyfem-ui/` in a browser and confirm login works and no WS-disconnect-on-login (the classic shiny-version-split symptom).

### Password-less headless smoke test

No credentials needed: mint a 1 h session for the least-privileged real user, inject the cookie, load the app, then delete the session. Run it **under `sg shiny`** (see the WAL-sidecar trap above).

```bash
cd /home/razinka/shyfem/shyfem-ui
sg shiny -c "umask 002; /opt/micromamba/envs/shiny/bin/python - <<'PY'
import glob, os, time
from shyfem_ui.services.auth_service import AuthService
from playwright.sync_api import sync_playwright
BASE = 'https://laguna.ku.lt/shyfem-ui/'
svc = AuthService(); token = svc.create_session(user_id=3, ttl_hours=1, ip_address='deploy-smoke')
try:
    with sync_playwright() as p:
        b = p.chromium.launch(); ctx = b.new_context()
        ctx.add_cookies([{'name': 'shyfem_session', 'value': token, 'url': BASE, 'secure': True, 'httpOnly': True}])
        page = ctx.new_page(); errs = []
        page.on('console', lambda m: errs.append(m.text) if m.type == 'error' else None)
        page.goto(BASE, wait_until='networkidle', timeout=60000)
        assert '/login' not in page.url, 'cookie rejected'
        page.locator('.shiny-bound-output').first.wait_for(state='attached', timeout=30000)
        time.sleep(5)
        assert any(t.strip() for t in page.locator('.shiny-bound-output').all_inner_texts()), 'no output rendered'
        for sel in ('#shiny-disconnected-overlay', '#ss-connect-dialog'):
            loc = page.locator(sel); assert not (loc.count() and loc.first.is_visible()), sel + ' visible'
        print('console errors:', errs)
        log = sorted(glob.glob('/var/log/shiny-server/shyfem-ui-*.log'), key=os.path.getmtime)[-1]
        print(open(log).read()[-1500:])   # read while the session keeps the worker alive
        b.close()
finally:
    print('session deleted:', svc.delete_session(token))
PY"
```

Pass = landed on the app (not `/login`), outputs carry text, neither overlay is *visible* (`#ss-connect-dialog` is always in the DOM), no console errors, and the worker log shows `GET /api/whoami … 200` with no traceback.

## Observing failures

Shiny Server **deletes a worker's log on clean exit** — only crashed workers leave logs in `/var/log/shiny-server/`. To capture a traceback for a WS-disconnect, read `/var/log/shiny-server/*shyfem*` **while the worker is alive** (readable as the `shiny` group). The browser console shows only the SockJS close code (e.g. 4503), never the server traceback.

## Rollback

The revision to go back to is the one `alembic current` printed before the upgrade (Step 1). Before a downgrade, read `downgrade()` in every revision between it and head: many drop a table or a column with its rows (`3ff08d13def3` drops `workflows`, `4fe049836d15` drops `projects`, `grids`, `simulations` and `jobs`), so take a backup first to keep what was written since the deploy. `dc4f049e0a19` and `f088f3abfc03` only rebuild a table and keep every row.

```bash
cd /home/razinka/shyfem/shyfem-ui
git log --oneline -5                                  # find the last-good commit
# Schema deploy: the database goes back FIRST, with the deployed code still
# checked out (only it has the new revisions' downgrade steps). The app runs
# `alembic upgrade head` at start (db/base.py init_db), so a worker of the
# deployed code that starts before the checkout migrates the database again.
# One command line keeps that window short but does not close it: the old
# tree's `alembic current` then shows no match (or "Can't locate revision")
# and the line stops before the restart. To close the window, stop Shiny
# Server around the line (sudo; it stops every app it serves).
# (DB writes under sg shiny -c "umask 002; ..." as the checklist says.)
/opt/micromamba/envs/shiny/bin/alembic downgrade <revision before the upgrade> \
  && git -C /home/razinka/shyfem checkout --detach <last-good-commit> \
  && /opt/micromamba/envs/shiny/bin/alembic current | grep -q '<revision before the upgrade>' \
  && touch restart.txt
# Stopped at `alembic current`? A worker migrated again in between: check out
# the deployed commit and run the line again.
# Code-only deploy: the checkout and the touch alone.
/opt/micromamba/envs/shiny/bin/pip install -e . --no-deps   # if version changed
# Re-verify /health.
```

- Not `alembic downgrade -1`: it undoes one revision, and a deploy can bring several (#485 and #487 added one each).
- Not `git checkout <last-good-commit> -- .`: a path checkout never removes files, so a migration the deploy added stays, and the app migrates again at start. `checkout --detach` switches the whole tree (to keep a branch checked out, `git revert -m 1 <merge>` instead).
- In the other order, the old code on a migrated database does not start (`Can't locate revision identified by ...`), and the old tree has no downgrade step for the new revision.
- Restoring the pre-migration backup is a separate way back, for a migration that went wrong; it loses every write since the backup was taken. It has the same window: run `cp shyfem_ui.db.bak.<timestamp> shyfem_ui.db` in place of the downgrade in the line above, with the same check before the touch (or with Shiny Server stopped).

## Deploy checklist (create one todo per item)

- [ ] Pre-flight: tree is the intended commit; app dir symlink confirmed; worker shiny version checked
- [ ] Unit suite run with `PYTHONNOUSERSITE=1` against the worker env (only async-plugin failures allowed); diff scanned for shiny APIs new to the worker's version
- [ ] `stat -c '%A' shyfem-ui` shows `drwxrwsr-x` (setgid) and `umask` is 0002; otherwise run DB writes under `sg shiny -c "umask 002; …"`
- [ ] (Schema) `alembic current` noted (the rollback target), DB backed up, then `alembic upgrade head`, then `alembic current` confirms advance
- [ ] (Version) `pip install -e . --no-deps` to refresh metadata
- [ ] `touch restart.txt`
- [ ] `/health` returns 200 with the expected version
- [ ] Browser smoke test: password-less headless recipe above (or manual login) + no WS-disconnect + `whoami` 200 in the worker log

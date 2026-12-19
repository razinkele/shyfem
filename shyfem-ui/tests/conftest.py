"""Shared test fixtures for unit and browser tests.

Provides:
- Environment isolation (strips SHYFEM_UI_* env vars)
- Temporary config/database isolation for all tests
- A live Shiny app server on a free port for browser tests
- Playwright browser/page fixtures
"""

import contextlib
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from collections.abc import Iterator
from pathlib import Path
from urllib.parse import urlparse

import pytest
from sqlalchemy import event
from sqlalchemy.engine import Engine

# ---------------------------------------------------------------------------
# Foreign-key enforcement for the whole test session
# ---------------------------------------------------------------------------
# Production turns on PRAGMA foreign_keys via the base.py connect-listener, but
# most DB test fixtures build their own create_engine("sqlite:///:memory:") and
# would bypass it — so the suite couldn't prove the delete paths are FK-clean.
# Register the PRAGMA on the Engine class so EVERY SQLite connection opened
# during tests enforces foreign keys, matching production exactly.
#
# CAUTION (N50): because this listener is registered on the Engine CLASS, it
# also fires on engines built via shyfem_ui.db.base.get_engine() — the
# PRODUCTION engine factory, which registers its own equivalent listener
# (db/base.py:44-53). That means a test which merely observes "PRAGMA
# foreign_keys is ON" on a base.get_engine() connection proves nothing about
# production: it would stay green even if base.py's own listener were deleted,
# because this convenience listener papers over the gap. De-globalizing this
# fully (registering per-instance on every ad-hoc create_engine(...) call
# across ~20 test files) was judged too invasive for what N50 needs — those
# files legitimately rely on this listener for their own FK/cascade
# assertions. Instead, `fk_listener_detached()` below lets a specific test
# temporarily remove *this* listener so it can verify production's own
# listener is what's actually enforcing FKs — see
# tests/test_db_fk_production_listener.py.


@event.listens_for(Engine, "connect")
def _tests_enforce_sqlite_foreign_keys(dbapi_conn, _record):
    cur = dbapi_conn.cursor()
    cur.execute("PRAGMA foreign_keys=ON")
    cur.close()


@contextlib.contextmanager
def fk_listener_detached():
    """Temporarily remove the session-wide FK PRAGMA listener.

    Lets a test build an engine (typically via ``shyfem_ui.db.base.get_engine()``)
    and observe FK enforcement that can ONLY have come from production code —
    not from this conftest's blanket convenience listener — closing the N50
    gap where the harness could mask a regression in ``db/base.py``'s own
    connect-listener. Restores the listener on exit (including on error) so
    every other test in the session keeps its FK guarantee.
    """
    event.remove(Engine, "connect", _tests_enforce_sqlite_foreign_keys)
    try:
        yield
    finally:
        event.listen(Engine, "connect", _tests_enforce_sqlite_foreign_keys)


# ---------------------------------------------------------------------------
# Environment isolation — prevent host env vars from leaking into tests
# ---------------------------------------------------------------------------


@pytest.fixture(autouse=True, scope="session")
def _isolate_env(tmp_path_factory):
    """Isolate the test session from ambient SHYFEM_UI_* configuration.

    Pydantic Settings reads env vars automatically AND from an ``.env`` file
    (``env_file=".env"``). Stripping env VARS alone is not enough: the
    production checkout carries ``SHYFEM_UI_DEPLOYMENT_MODE=server`` in ``.env``,
    which still leaks into ``Config()`` after the strip and flips the
    fail-closed auth gates (editor_denied_reason / load_project_context) to deny
    on user=None — making the suite pass in a worktree (no .env) but fail in the
    main checkout (this broke the Phase 3B merge). So we also pin
    DEPLOYMENT_MODE=local explicitly; an env var overrides the .env file in
    pydantic's precedence, giving a deterministic default. Tests that need
    server mode opt in with monkeypatch.setenv (which overrides per-test).

    Also pin DATABASE_URL to a session-temp path. The default url is a RELATIVE
    ``sqlite:///./shyfem_ui.db`` — i.e. the PRODUCTION DB — so any test that
    inits the global engine (e.g. a LocalJobQueue load/persist) would otherwise
    read and WRITE the real database (this had leaked hundreds of test job rows
    into prod). The temp DB is left uninitialised, so the job-queue load/persist
    paths no-op exactly as the tests expect, and prod is never touched. Tests
    needing a real schema set up their own DB (monkeypatch + init_db).
    """
    saved = {}
    for key in list(os.environ):
        if key.startswith("SHYFEM_UI_"):
            saved[key] = os.environ.pop(key)
    os.environ["SHYFEM_UI_DEPLOYMENT_MODE"] = "local"
    _db = tmp_path_factory.mktemp("global_db") / "session.db"
    os.environ["SHYFEM_UI_DATABASE_URL"] = f"sqlite:///{_db}"
    # Job supervisor records (J-01) default to shyfem-ui/.job_state beside the
    # production DB; keep tests out of it.
    os.environ["SHYFEM_UI_JOB_STATE_DIR"] = str(tmp_path_factory.mktemp("job_state"))
    # Disable the "what's new" modal in tests: a fresh Playwright browser has
    # empty localStorage, so the modal would appear and its backdrop blocks the
    # shared E2E session page (mass timeouts). Subprocess app fixtures inherit
    # os.environ, so this covers the local/auth/ws-identity E2E apps too.
    os.environ["SHYFEM_UI_WHATS_NEW_ENABLED"] = "false"

    # Drop any cached engine/config so the temp URL takes effect from first use.
    import shyfem_ui.config as _cfg
    import shyfem_ui.db.base as _db_base

    _cfg._config = None
    _db_base._engine = None
    _db_base._SessionLocal = None
    yield
    os.environ.pop("SHYFEM_UI_DEPLOYMENT_MODE", None)
    os.environ.pop("SHYFEM_UI_DATABASE_URL", None)
    os.environ.pop("SHYFEM_UI_WHATS_NEW_ENABLED", None)
    os.environ.pop("SHYFEM_UI_JOB_STATE_DIR", None)
    os.environ.update(saved)
    _cfg._config = None
    _db_base._engine = None
    _db_base._SessionLocal = None


@pytest.fixture
def outside_tmp_dir() -> Iterator[Path]:
    """Writable scratch directory outside /tmp.

    Config.analysis_roots rejects anything under /tmp (spec: box-model analysis
    design, Config.analysis_roots), and pytest's tmp_path lives there, so tests
    that need an accepted analysis root build it here instead.
    """
    base = Path.home() / ".cache" / "shyfem-ui-tests"
    base.mkdir(parents=True, exist_ok=True)
    scratch = Path(tempfile.mkdtemp(prefix="root-", dir=base))
    try:
        yield scratch
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


@pytest.fixture
def no_tools_on_path(monkeypatch, tmp_path):
    """A PATH with no SHYFEM tool on it, for the tests of "this tool is not there".

    The wrapper looks in its folder's bin/, in the folder itself and then on
    PATH, so on a machine with SHYFEM's bin/ on PATH those tests found the
    tool: the ones of tests/test_wrapper.py failed (#425), and one of
    tests/test_job_local.py started the shypre it found (#430).
    """
    empty = tmp_path / "no_tools"
    empty.mkdir()
    monkeypatch.setenv("PATH", str(empty))


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


# Playwright default timeout for the shared browser pages. 30s (not 15s):
# CI runners are slow/contended — 3 session-scoped Shiny server subprocesses
# + Chromium share ~2 cores — so element actionability and reactive re-renders
# that take <1s locally can exceed a 15s default under load. The full suite
# passes 190/190 locally; this margin is purely for the slower CI environment.
_PW_DEFAULT_TIMEOUT_MS = 30000


def _find_free_port() -> int:
    """Return a free TCP port on localhost."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _open_server_log(tmp_dir: Path):
    """Return a writable file for a test server's stdout/stderr.

    Never ``subprocess.PIPE``: nothing drains the pipe while the server runs,
    so once ~64 KB of log output (about 2.3 KB per page load) fills the OS pipe
    buffer, the server blocks on its next log write and every later request
    hangs. A file never fills; it is read back only for the startup-failure
    message.
    """
    return open(tmp_dir / "server.log", "w+b")


def _server_log_text(log) -> str:
    log.flush()
    log.seek(0)
    return log.read().decode(errors="replace")


def _wait_for_server(host: str, port: int, timeout: float = 30.0) -> bool:
    """Wait until the server accepts TCP connections."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with socket.create_connection((host, port), timeout=1):
                return True
        except OSError:
            time.sleep(0.3)
    return False


# ---------------------------------------------------------------------------
# App server fixture (session-scoped – one server for all browser tests)
# ---------------------------------------------------------------------------


@pytest.fixture(scope="session")
def app_port():
    """Return the port the test app will listen on."""
    return _find_free_port()


@pytest.fixture(scope="session")
def app_url(app_port):
    """Return the base URL for the running test app."""
    return f"http://127.0.0.1:{app_port}"


@pytest.fixture(scope="session")
def app_work_dir(tmp_path_factory) -> Path:
    """The ``work_dir`` the live ``_app_server`` app subprocess is configured with.

    A test that only needs to *inject* an ``active_project`` dict via the
    ``window.__test_set_active_project`` hook (the pattern every existing
    picker E2E test uses) can point ``work_dir`` at any throwaway string --
    nothing ever reads it from disk. But a test that makes the live app
    actually READ a real project (e.g. the box-model E2E, which drives
    ``load_manifest``/``confine_path`` inside the app subprocess and then
    spawns a real cache-build child process) needs a project directory the
    APP SUBPROCESS's own config will accept, and two independent checks both
    key off *that* ``config.work_dir`` specifically:

    * ``Config.confine_path`` -- in local mode this delegates to
      ``validate_path``, which also accepts ``/tmp`` and ``config.shyfem_dir``;
    * the cache-build child's own ``--trusted-base`` allowlist
      (``services/boxmodel_cache.py::start_build`` passes only
      ``[config.user_data_root, config.work_dir]`` -- NOT ``/tmp``, NOT
      ``shyfem_dir``).

    So a project under ``/tmp`` (e.g. pytest's own ``tmp_path``) would load
    fine but every cache build would end ``failed``. And ``get_config()``
    called from the pytest process itself is no help either: it reads that
    process's own environment, which never has ``SHYFEM_UI_WORK_DIR`` set (see
    ``_isolate_env`` above), so it defaults to ``~/.shyfem-ui/projects`` --
    not the directory the running app subprocess actually trusts.

    This fixture exposes that one true directory so such a test can build a
    project inside it directly, instead of guessing.
    """
    d = tmp_path_factory.mktemp("shyfem_ui_test") / "work"
    d.mkdir()
    return d


@pytest.fixture(scope="session")
def _app_server(app_work_dir, app_port):
    """Start the Shiny app in a subprocess for the test session.

    The server is killed when the session ends.
    """
    tmp_dir = app_work_dir.parent
    log = _open_server_log(tmp_dir)
    db_path = tmp_dir / "test.db"
    work_dir = app_work_dir

    env = os.environ.copy()
    env.update(
        {
            "SHYFEM_UI_HOST": "127.0.0.1",
            "SHYFEM_UI_PORT": str(app_port),
            "SHYFEM_UI_DATABASE_URL": f"sqlite:///{db_path}",
            "SHYFEM_UI_WORK_DIR": str(work_dir),
            "SHYFEM_UI_DEPLOYMENT_MODE": "local",
            "SHYFEM_UI_AUTH_ENABLED": "false",
            "SHYFEM_UI_DEBUG": "false",
        }
    )

    python = sys.executable
    # Use the test-specific app entry point that stubs the run module's
    # server to avoid its reactive effects deadlocking the event loop.
    test_app = str(Path(__file__).resolve().parent / "_test_app.py")
    proc = subprocess.Popen(
        [
            python,
            test_app,
            "--port",
            str(app_port),
            "--host",
            "127.0.0.1",
        ],
        env=env,
        stdout=log,
        stderr=subprocess.STDOUT,
        cwd=str(Path(__file__).resolve().parent.parent),
    )

    if not _wait_for_server("127.0.0.1", app_port, timeout=30):
        proc.kill()
        stdout = _server_log_text(log)
        pytest.fail(f"Shiny app did not start within 30 s.\nOutput:\n{stdout}")

    yield proc

    proc.terminate()
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()
    log.close()


@pytest.fixture(scope="session")
def live_server(_app_server, app_url):
    """Ensure the live server is running and return its base URL."""
    return app_url


# ---------------------------------------------------------------------------
# Playwright fixtures
# ---------------------------------------------------------------------------


# Map imagery the app fetches from third-party servers at page load (every
# deck.gl map is built then, hidden pages included). No E2E test looks at
# tile pixels, but a slow server keeps "networkidle" from arriving: on
# 2026-11-20 the EMODnet bathymetry WMS took 30-40 s per tile, and every
# fresh page load (page.goto(..., wait_until="networkidle")) timed out in
# CI (#208, twice) and locally on main. The JS libraries (cdn.jsdelivr.net)
# and the basemap style (basemaps.cartocdn.com) are left alone: the maps
# need them to build.
_THIRD_PARTY_IMAGERY = frozenset({"ows.emodnet-bathymetry.eu", "tiles.basemaps.cartocdn.com"})


def _is_third_party_imagery(url: str) -> bool:
    return urlparse(url).hostname in _THIRD_PARTY_IMAGERY


class _BrowserWithoutImagery:
    """The session browser; every context it opens fails map-imagery requests at once."""

    def __init__(self, browser):
        self._browser = browser

    def new_context(self, *args, **kwargs):
        ctx = self._browser.new_context(*args, **kwargs)
        ctx.route(_is_third_party_imagery, lambda route: route.abort())
        return ctx

    def __getattr__(self, name):
        return getattr(self._browser, name)


@pytest.fixture(scope="session")
def pw_browser():
    """Launch a Playwright Chromium browser for the test session.

    Contexts opened from it do not fetch third-party map imagery (see
    _THIRD_PARTY_IMAGERY).
    """
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        pytest.skip("playwright not installed — pip install pytest-playwright")

    pw = sync_playwright().start()
    try:
        browser = pw.chromium.launch(headless=True)
    except Exception as exc:
        pw.stop()
        pytest.skip(
            f"Playwright browsers not installed: {exc}\n"
            "Run: python -m playwright install chromium --with-deps"
        )
    yield _BrowserWithoutImagery(browser)
    browser.close()
    pw.stop()


@pytest.fixture(autouse=True)
def _reset_active_project_state(request):
    """Reset `active_project` to None before every Playwright test.

    `pw_page` is session-scoped (Shiny's single-threaded asyncio server
    can't reliably accept new WebSocket connections after disconnect) so
    page state — including `active_project = reactive.value(None)` in
    `_test_app.py` — leaks across tests. Without this reset, the first
    test in alphabetically-prior file `test_playwright_*.py` to set an
    active_project pollutes every subsequent test that expects None.

    Originally added per-class in Section M's picker tests (autouse on
    `TestGridPrepPickerNoProject` etc.). Promoted to conftest in
    Section M.2 follow-up so existing TestFilesTab tests (which assume
    no-project state but have no class-level reset) also pass.

    Skipped if the `pw_page` fixture isn't requested by the test —
    avoids importing playwright in non-Playwright tests.
    """
    if "pw_page" not in request.fixturenames:
        yield
        return
    page = request.getfixturevalue("pw_page")
    # Reset active_project via the test hook, and wait until the page
    # has drawn what that changed on the page that is showing, so no
    # redraw of the reset arrives during the test.
    #
    # We do NOT navigate to a specific tab here: cumulative test
    # classes (e.g. TestMeshCreationFlow) rely on the page state
    # left by the previous test in their class. Each test that
    # depends on no-active-project navigates to its target tab
    # itself, which fires a fresh render against the now-None
    # active_project value.
    set_active_project(page, None)
    # A test may end while its modal is still fading out, and the backdrop
    # takes every click until Bootstrap removes it: the next test's first
    # menu click then misses and the page it waits for never opens. Wait
    # for any fade to end. A modal that is open (shown) is left alone; a
    # backdrop that outlives the wait with no modal open is an orphan, and
    # goes the way _dismiss_modals removes them.
    from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

    try:
        page.wait_for_function(_NO_MODAL_FADING_JS, timeout=5000)
    except PlaywrightTimeoutError:
        if not page.evaluate("() => !!document.querySelector('.modal.show')"):
            _dismiss_modals(page)
    yield


@pytest.fixture(scope="session")
def pw_page(pw_browser, live_server):
    """A single Playwright page (Shiny session) shared across ALL tests.

    Shiny's single-threaded asyncio server cannot reliably accept new WebSocket
    connections after a previous one disconnects, so we keep one page alive for
    the entire session.  Tests must clean up after themselves (close modals,
    switch back to Dashboard tab).
    """
    ctx = pw_browser.new_context(viewport={"width": 1280, "height": 900})
    page = ctx.new_page()
    page.set_default_timeout(_PW_DEFAULT_TIMEOUT_MS)
    page.goto(live_server, wait_until="networkidle", timeout=30000)
    # Wait for Shiny to fully connect AND reactive outputs to render.
    # We probe `home-system_health_count` (the dashboard "Tools Ready" badge)
    # — a small reactive output that renders early, so once it's no longer
    # `recalculating`, the WebSocket is live and the home page is hydrated.
    page.wait_for_function(
        "() => {"
        '  const el = document.getElementById("home-system_health_count");'
        '  return el && !el.classList.contains("recalculating") && el.children.length > 0;'
        "}",
        timeout=30000,
    )
    # Dismiss any modal / backdrop that may have appeared during initialization
    _dismiss_modals(page)
    yield page
    page.close()
    ctx.close()


def expect_option(select, text, timeout: int = 15000) -> None:
    """Wait until ``select`` has an option whose text matches ``text``.

    ``text`` is a substring, or a compiled regex for an exact label (e.g.
    ``re.compile(r"^p/$")``). Never read a picker's options once after a fixed
    wait: with no project the picker is a disabled placeholder select with the
    SAME id, and the page is shared across tests, so the element is "attached"
    long before the project's listing renders into it (the IBM picker failure
    on #187, fixed in #189).
    """
    from playwright.sync_api import expect

    expect(select.locator("option", has_text=text).first).to_be_attached(timeout=timeout)


# Calls one of _test_app.py's round-trip hooks and waits for the server's
# acknowledgement of that call (see the hooks' comment there).
_ROUND_TRIP_JS = """async ([fn, project, ms]) => {
    if (typeof window[fn] !== 'function') {
        throw new Error(fn + ' is missing: tests/_test_app.py defines it');
    }
    if (!window.Shiny || !Shiny.shinyapp || !Shiny.shinyapp.isConnected()) {
        throw new Error(fn + ': the page is not connected to the server');
    }
    let timer;
    const late = new Promise((_, reject) => {
        timer = setTimeout(
            () => reject(new Error(
                fn + ': the server did not acknowledge it in ' + ms + ' ms'
                + ' (still busy with an earlier effect, or the session ended?)'
            )),
            ms,
        );
    });
    try {
        await Promise.race([window[fn](project), late]);
    } finally {
        clearTimeout(timer);
    }
}"""

# True when no modal is fading in or out: no backdrop, or an open modal
# that Bootstrap has finished showing.
_NO_MODAL_FADING_JS = """() => {
    if (!document.querySelector('.modal-backdrop')) return true;
    const m = document.querySelector('.modal.show');
    const i = m && window.bootstrap && bootstrap.Modal.getInstance(m);
    return !!i && !i._isTransitioning;
}"""


def set_active_project(page, project: dict | None, timeout: int = 15000) -> None:
    """Make ``project`` the test app's active project (``None``: no project).

    Returns once the server has handled the change and the page has drawn
    the outputs the server sent in reply, on the page that is showing, with
    the inputs inside them bound. Outputs on a hidden page are drawn when
    the page is shown: open it with :func:`show_page`.

    What follows from that reply can come later: an input drawn in a
    redrawn output sends its value only once it is drawn, and whatever the
    server redraws for that value goes out in a later reply; so does an
    output first drawn inside a redrawn one. Check such content with a
    polling ``expect()``.

    Do not follow a set with a fixed wait and a check that an element is
    "attached". The page is shared across tests, so the element drawn for
    the previous project is attached too, and the redraw that arrives
    after the check replaces it under the test (#389).
    """
    page.evaluate(_ROUND_TRIP_JS, ["__test_set_active_project", project or "", timeout])


def show_page(page, name: str, timeout: int = 15000) -> None:
    """Open the sidebar page ``name`` and wait until its outputs are drawn.

    Outputs on a hidden page are not redrawn while it is hidden; it shows
    what it last drew until the server has drawn it for the current state.
    Returns once the server has done so, as :func:`set_active_project`
    does (and with the same limits).
    """
    from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

    page.locator(f".sf-nav-item[data-nav='{name}']").click(force=True)
    page_id = "sf-page-" + name.replace(" ", "-")
    try:
        page.wait_for_function(
            "(id) => !!document.getElementById(id)?.classList.contains('active')",
            arg=page_id,
            timeout=5000,
        )
    except PlaywrightTimeoutError:
        raise AssertionError(
            f"show_page: the click on the {name!r} menu item did not open #{page_id}"
            " (an open modal or its backdrop in the way?)"
        ) from None
    page.evaluate(_ROUND_TRIP_JS, ["__test_sync", None, timeout])


def wait_modal_shown(page, timeout: int = 5000) -> None:
    """Wait until Bootstrap has finished showing the open modal.

    Bootstrap 5 ignores ``hide()`` -- including a click on a
    ``data-bs-dismiss`` button such as ``ui.modal_button("Close")`` -- while
    the modal is still transitioning in. A Close clicked as soon as the
    content is in the DOM can therefore leave the modal open, and its
    backdrop then takes every later click on the shared page: on #203 and
    #205 the Dashboard Details modal stayed open and the next test's menu
    click (IBM picker) hit it, leaving the IBM page unopened.
    """
    page.wait_for_function(
        "() => { const m = document.querySelector('.modal.show');"
        " const i = m && window.bootstrap && bootstrap.Modal.getInstance(m);"
        " return !!i && !i._isTransitioning; }",
        timeout=timeout,
    )


def _dismiss_modals(page):
    """Remove any lingering modal / backdrop via JS.

    Shiny's modal system can leave behind backdrop elements that intercept
    pointer events.  We aggressively remove ALL modal-related overlays.
    """
    page.evaluate("""() => {
        // Remove backdrops entirely
        document.querySelectorAll('.modal-backdrop').forEach(el => el.remove());
        // Remove modal elements entirely so Shiny recreates them fresh
        // (setting display:none breaks Shiny's modal reuse since the inline
        // style persists even after Shiny adds the .show class)
        document.querySelectorAll('.modal').forEach(el => el.remove());
        document.body.classList.remove('modal-open');
        document.body.style.overflow = '';
        document.body.style.paddingRight = '';
    }""")
    page.wait_for_timeout(100)


# ---------------------------------------------------------------------------
# Server-mode app (with authentication) for auth/sharing E2E tests
# ---------------------------------------------------------------------------


@pytest.fixture(scope="session")
def auth_app_port():
    """Return a free port for the server-mode test app."""
    return _find_free_port()


@pytest.fixture(scope="session")
def _auth_app_server(tmp_path_factory, auth_app_port):
    """Start a server-mode Shiny app with authentication enabled."""
    tmp_dir = tmp_path_factory.mktemp("shyfem_ui_auth_test")
    log = _open_server_log(tmp_dir)
    db_path = tmp_dir / "auth_test.db"
    work_dir = tmp_dir / "work"
    work_dir.mkdir()

    env = os.environ.copy()
    env = {k: v for k, v in env.items() if not k.startswith("SHYFEM_UI_")}
    env.update(
        {
            "SHYFEM_UI_HOST": "127.0.0.1",
            "SHYFEM_UI_PORT": str(auth_app_port),
            "SHYFEM_UI_DATABASE_URL": f"sqlite:///{db_path}",
            "SHYFEM_UI_WORK_DIR": str(work_dir),
            # MUST set explicitly: create_user does mkdir({user_data_root}/{user})
            # and the default is /data/shyfem (not writable on CI). The local pass
            # only worked via a checked-out .env; a fresh CI checkout has none, so
            # create_user raised PermissionError('/data') — the real cause of the
            # server-mode auth E2E failures (issue #11).
            "SHYFEM_UI_USER_DATA_ROOT": str(work_dir / "user_data"),
            "SHYFEM_UI_DEPLOYMENT_MODE": "server",
            "SHYFEM_UI_DEFAULT_ADMIN_USERNAME": "admin",
            "SHYFEM_UI_DEFAULT_ADMIN_PASSWORD": "testpass",
            "SHYFEM_UI_AUTH_SESSION_TTL_HOURS": "24",
            "SHYFEM_UI_DEBUG": "false",
        }
    )

    python = sys.executable
    test_app = str(Path(__file__).resolve().parent / "_test_auth_app.py")
    proc = subprocess.Popen(
        [
            python,
            test_app,
            "--port",
            str(auth_app_port),
            "--host",
            "127.0.0.1",
            "--db",
            str(db_path),
            "--workdir",
            str(work_dir),
        ],
        env=env,
        stdout=log,
        stderr=subprocess.STDOUT,
        cwd=str(Path(__file__).resolve().parent.parent),
    )

    if not _wait_for_server("127.0.0.1", auth_app_port, timeout=30):
        proc.kill()
        stdout = _server_log_text(log)
        pytest.fail(f"Auth app did not start within 30 s.\nOutput:\n{stdout}")

    yield proc

    proc.terminate()
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()
    log.close()


@pytest.fixture(scope="session")
def auth_live_server(_auth_app_server, auth_app_port):
    """Ensure the auth server is running and return its base URL."""
    return f"http://127.0.0.1:{auth_app_port}"


def _login(page, base_url: str, username: str, password: str):
    """Log into the server-mode app by filling the login form."""
    page.goto(f"{base_url}/login", wait_until="networkidle", timeout=15000)
    page.locator("#username").fill(username)
    page.locator("#password").fill(password)
    page.locator("button[type='submit']").click()
    page.wait_for_url(f"{base_url}/", timeout=15000)
    page.wait_for_timeout(2000)


def _wait_auth_identity_resolved(page):
    """Block until server-mode WS identity has resolved **server-side**.

    In server mode, write handlers are fail-closed on ``current_user() is None``
    (the Phase 3B WS-auth guards). After login the page renders before the async
    identity round-trip finishes: the client fetches ``api/whoami`` and pushes a
    ``_wsauth`` token, which the server's ``_resolve_ws_identity`` effect turns
    into the real user (a DB lookup) — only THEN is ``current_user()`` non-None
    and writes allowed.

    We wait on ``#sf_ws_identity_ready`` — a hidden output the app renders to
    ``"ready"`` from ``current_user()`` itself — NOT the client-side
    ``#sf-current-username`` (set the moment whoami returns, before the server
    resolves the token). Waiting on the client signal was insufficient: writes
    still fired before resolution on slow CI runners and were silently denied.
    """
    page.wait_for_function(
        "() => !!document.getElementById('sf-ws-ready-marker')",
        timeout=30000,
    )


@pytest.fixture(scope="session")
def pw_auth_page(pw_browser, auth_live_server):
    """A Playwright page logged into the server-mode app as admin."""
    ctx = pw_browser.new_context(viewport={"width": 1280, "height": 900})
    page = ctx.new_page()
    page.set_default_timeout(_PW_DEFAULT_TIMEOUT_MS)
    _login(page, auth_live_server, "admin", "testpass")
    _wait_auth_identity_resolved(page)
    _dismiss_modals(page)
    yield page
    page.close()
    ctx.close()


# ---------------------------------------------------------------------------
# WS trusted-identity (Phase 4) — seeded server with a non-admin viewer
# ---------------------------------------------------------------------------
#
# A SEPARATE server (own DB, own port) from `_auth_app_server` so the seeded
# users/projects can't interfere with the admin-only auth E2E suite. Seeds
# `viewer1` + a `Shared` project (viewer permission) + a `Private` project
# (not shared) — see tests/_test_ws_identity_app.py.

VIEWER_USERNAME = "viewer1"
VIEWER_PASSWORD = "viewerpass"


@pytest.fixture(scope="session")
def ws_identity_app_port():
    """Return a free port for the seeded WS-identity test app."""
    return _find_free_port()


@pytest.fixture(scope="session")
def _ws_identity_app_server(tmp_path_factory, ws_identity_app_port):
    """Start the seeded server-mode app for WS trusted-identity E2E tests."""
    tmp_dir = tmp_path_factory.mktemp("shyfem_ui_ws_identity")
    log = _open_server_log(tmp_dir)
    db_path = tmp_dir / "ws_identity.db"
    work_dir = tmp_dir / "work"
    work_dir.mkdir()

    env = os.environ.copy()
    env = {k: v for k, v in env.items() if not k.startswith("SHYFEM_UI_")}
    env.update(
        {
            "SHYFEM_UI_HOST": "127.0.0.1",
            "SHYFEM_UI_PORT": str(ws_identity_app_port),
            "SHYFEM_UI_DATABASE_URL": f"sqlite:///{db_path}",
            "SHYFEM_UI_WORK_DIR": str(work_dir),
            # see _auth_app_server: default user_data_root=/data/shyfem isn't
            # writable on CI; this server seeds viewer1 so it needs a writable one.
            "SHYFEM_UI_USER_DATA_ROOT": str(work_dir / "user_data"),
            "SHYFEM_UI_DEPLOYMENT_MODE": "server",
            "SHYFEM_UI_DEFAULT_ADMIN_USERNAME": "admin",
            "SHYFEM_UI_DEFAULT_ADMIN_PASSWORD": "testpass",
            "SHYFEM_UI_AUTH_SESSION_TTL_HOURS": "24",
            "SHYFEM_UI_DEBUG": "false",
        }
    )

    python = sys.executable
    test_app = str(Path(__file__).resolve().parent / "_test_ws_identity_app.py")
    proc = subprocess.Popen(
        [
            python,
            test_app,
            "--port",
            str(ws_identity_app_port),
            "--host",
            "127.0.0.1",
            "--db",
            str(db_path),
            "--workdir",
            str(work_dir),
        ],
        env=env,
        stdout=log,
        stderr=subprocess.STDOUT,
        cwd=str(Path(__file__).resolve().parent.parent),
    )

    if not _wait_for_server("127.0.0.1", ws_identity_app_port, timeout=30):
        proc.kill()
        stdout = _server_log_text(log)
        pytest.fail(f"WS-identity app did not start within 30 s.\nOutput:\n{stdout}")

    proc.db_path = db_path  # tests that change accounts mid-session need it
    yield proc

    proc.terminate()
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()
    log.close()


@pytest.fixture(scope="session")
def ws_identity_live_server(_ws_identity_app_server, ws_identity_app_port):
    """Ensure the seeded WS-identity server is running and return its base URL."""
    return f"http://127.0.0.1:{ws_identity_app_port}"


@pytest.fixture(scope="session")
def ws_identity_db_path(_ws_identity_app_server):
    """SQLite file of the seeded WS-identity server (to change accounts live)."""
    return _ws_identity_app_server.db_path


def _wait_hydrated(page):
    """Block until Shiny's session is initialised and, while the Dashboard is
    the active page, its health badge has rendered.

    A non-admin is sent to Tutorial by whoami's callback; when that runs
    before Shiny initialises, the Dashboard is hidden at bind time and its
    outputs stay unrendered until the user opens it. Requiring the badge then
    hung every non-admin fixture (seen in CI 2026-10-16).
    """
    page.wait_for_function(
        "() => {"
        "  const S = window.Shiny;"
        "  if (!S || !S.initializedPromise || !S.initializedPromise.resolved()) return false;"
        '  const dash = document.getElementById("sf-page-Dashboard");'
        '  if (dash && !dash.classList.contains("active")) return true;'
        '  const el = document.getElementById("home-system_health_count");'
        '  return el && !el.classList.contains("recalculating") && el.children.length > 0;'
        "}",
        timeout=30000,
    )


@pytest.fixture(scope="session")
def pw_viewer_page(pw_browser, ws_identity_live_server):
    """A Playwright page logged into the seeded server as the viewer1 account.

    Session-scoped: Shiny can't reliably accept a fresh WS after disconnect,
    so the whole WS-identity suite shares this one logged-in viewer session.
    """
    ctx = pw_browser.new_context(viewport={"width": 1280, "height": 900})
    page = ctx.new_page()
    page.set_default_timeout(_PW_DEFAULT_TIMEOUT_MS)
    _login(page, ws_identity_live_server, VIEWER_USERNAME, VIEWER_PASSWORD)
    _wait_hydrated(page)
    _dismiss_modals(page)
    yield page
    page.close()
    ctx.close()

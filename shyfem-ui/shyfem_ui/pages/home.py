"""Home/Dashboard page for SHYFEM UI."""

import asyncio
import logging
import shutil
from datetime import datetime
from io import BytesIO
from pathlib import Path

from shiny import module, reactive, render, ui
from sqlalchemy import or_

from shyfem_ui.components.project_select import (
    dir_name_choices,
    project_file_select,
    str_file_selectize,
)
from shyfem_ui.config import Config
from shyfem_ui.db.base import db_session
from shyfem_ui.models.project import Grid, Project, Simulation
from shyfem_ui.models.user import ROLE_ADMIN, ProjectPermission
from shyfem_ui.services.downloads import SessionDownloads
from shyfem_ui.services.file_utils import make_folder
from shyfem_ui.services.job_queue import JobQueue, JobStatus
from shyfem_ui.services.project_names import (
    free_project_name,
    name_taken_message,
    project_name_taken,
    taken_meanwhile,
)
from shyfem_ui.services.run_logic import list_scoped_jobs, row_id, text_problem
from shyfem_ui.services.ws_identity import IDENTITY_POLL_SECONDS
from shyfem_ui.tutorial_content import TUTORIAL_CONTENT

logger = logging.getLogger(__name__)

# Shown when load_project_context cannot read from the database (it is locked
# or unreadable): it reads the user's role on the project (for a signed-in
# user other than an administrator), then the project with its grids,
# simulations and files. For Open, Details, Export and Clone that read is the
# access check; Import Grid makes it after its editor check. A refusal: the
# action does not run.
_PROJECT_READ_FAILED_MSG = (
    "Could not read the project from the database; try again or reload the page."
)

# Shown when the project list cannot be read again after a change that is
# already saved (a project created, cloned or imported, a grid imported, a
# share added or removed): the change stands, so this is a warning about the
# list, not a verdict on the change. _poll_visible_projects reads the list
# again every IDENTITY_POLL_SECONDS.
_LIST_REFRESH_FAILED_MSG = (
    "The project list could not be refreshed; it is read again every "
    f"{IDENTITY_POLL_SECONDS} seconds."
)

# Shown when a tutorial project is saved but cannot then be opened: its read
# (load_project_context) fails, or finds nothing for this session (in server
# mode, a session that cannot be read). The project stands; only opening it
# failed.
_TUTORIAL_OPEN_FAILED_MSG = (
    "The tutorial project was created but could not be opened; open it from the project list."
)

# Project names are unique across all users (projects.name). The tutorial
# dialog proposes the first free of these.
_TUTORIAL_NAME = "mar_menor_tutorial"
_NAME_CHECK_FAILED_MSG = "Could not check whether that project name is free; please try again"
# Notes for a failed create. The error itself (SQL, parameters, host paths)
# goes to the log only.
_CREATE_FAILED_MSG = "Failed to create project; the details are in the server log"
_TUTORIAL_FAILED_MSG = "Failed to create tutorial project; the details are in the server log"
_IMPORT_FAILED_MSG = "Import failed; the details are in the server log"
_GRID_COPY_FAILED_MSG = "Failed to copy grid file; the details are in the server log"
_GRID_RECORD_FAILED_MSG = "Failed to create grid record; the details are in the server log"
_UNSHARE_FAILED_MSG = "Access could not be removed; try again or reload the page."
_SHARE_USER_MSG = "Choose a user to share with."


def _safe_filename(name: str) -> str:
    """Sanitize a project name for use as a filename.

    Replaces non-alphanumeric characters (except hyphens, underscores, and
    spaces) with underscores and strips leading/trailing whitespace.

    Args:
        name: Raw project name string.

    Returns:
        Sanitized string safe for use in filenames.
    """
    return "".join(c if c.isalnum() or c in "-_ " else "_" for c in name).strip()


def get_visible_projects(db, user_id: int, role: str, limit: int | None = None) -> list:
    """Return projects visible to a user based on ownership and permissions.

    Admins see all projects. Regular users see their own projects
    plus projects shared with them. No limit by default: the Dashboard is
    the only place a project can be opened, so a project it leaves out
    cannot be opened at all (H-01).
    """
    if role == ROLE_ADMIN:
        q = db.query(Project).order_by(Project.updated_at.desc(), Project.id.desc())
        return (q.limit(limit) if limit else q).all()

    q = (
        db.query(Project)
        .filter(
            or_(
                Project.owner_id == user_id,
                Project.id.in_(
                    db.query(ProjectPermission.project_id).filter(
                        ProjectPermission.user_id == user_id
                    )
                ),
            )
        )
        .order_by(Project.updated_at.desc(), Project.id.desc())
    )
    return (q.limit(limit) if limit else q).all()


def _dashboard_projects(db, user: dict | None, is_server_mode: bool) -> list:
    """Return the Project rows to show on the dashboard, fail-CLOSED on an
    unresolved identity in server mode.

    Behind the Shiny Server proxy the reactive layer runs with ``user=None``
    until the ``_wsauth`` token resolves. A ``None`` user in server mode must
    see NOTHING — otherwise the first reactive flush of every session lists
    every user's recent projects (read-isolation failure). In local desktop
    mode there is no auth, so ``None`` legitimately lists all projects.
    """
    if is_server_mode and user is None:
        return []
    if user and user.get("role") != ROLE_ADMIN:
        return get_visible_projects(db, user["id"], user["role"])
    return db.query(Project).order_by(Project.updated_at.desc(), Project.id.desc()).all()


def _should_show_share_button(project: dict, user: dict | None) -> bool:
    """Return True if user should see the Share button for this project.

    Only project owners and admins can share.
    """
    if user is None:
        return False
    if user.get("role") == ROLE_ADMIN:
        return True
    return project.get("owner_id") == user.get("id")


def _human_size(n: int) -> str:
    """Byte count as a short human-readable string."""
    step = float(n)
    for unit in ("B", "KB", "MB", "GB"):
        if step < 1024 or unit == "GB":
            return f"{step:.0f} {unit}" if unit == "B" else f"{step:.1f} {unit}"
        step /= 1024
    return f"{step:.1f} GB"


def _fmt_num(x, d: int = 2) -> str:
    """Format a number for a details table; None/NaN -> em dash."""
    if x is None:
        return "—"
    if isinstance(x, float):
        return "—" if x != x else f"{x:.{d}f}"  # NaN check
    return str(x)


def _th_row(*headers):
    return ui.tags.thead(ui.tags.tr(*[ui.tags.th(h) for h in headers]))


def _summary_grids_block(summary: dict):
    grids = summary.get("grids") or []
    if not grids:
        return None
    rows = [
        ui.tags.tr(
            ui.tags.td(g["file"]),
            ui.tags.td(_fmt_num(g.get("nodes"), 0), class_="text-end"),
            ui.tags.td(_fmt_num(g.get("elements"), 0), class_="text-end"),
            ui.tags.td(f"{_fmt_num(g.get('depth_min'))} – {_fmt_num(g.get('depth_max'))} m"),
        )
        for g in grids
    ]
    return ui.tags.table(
        _th_row("Grid", "Nodes", "Elements", "Depth range"),
        ui.tags.tbody(*rows),
        class_="table table-sm",
    )


def _summary_runs_block(summary: dict):
    runs = summary.get("runs") or []
    if not runs:
        return None
    rows = [
        ui.tags.tr(
            ui.tags.td(r.get("label") or r.get("id")),
            ui.tags.td(r.get("period") or "—"),
            ui.tags.td(r.get("cache") or "—"),
        )
        for r in runs
    ]
    return ui.tags.table(
        _th_row("Run", "Period", "Cache"), ui.tags.tbody(*rows), class_="table table-sm"
    )


def _summary_forcing_block(summary: dict):
    forcing = summary.get("forcing") or []
    if not forcing:
        return None
    rows = []
    for f in forcing:
        for s in f.get("series", []):
            name = f["file"] if s.get("series") == "value" else f"{f['file']} [{s['series']}]"
            rows.append(
                ui.tags.tr(
                    ui.tags.td(name),
                    ui.tags.td(_fmt_num(s.get("n"), 0), class_="text-end"),
                    ui.tags.td(f"{s.get('start') or '—'} … {s.get('end') or '—'}"),
                    ui.tags.td(_fmt_num(s.get("min")), class_="text-end"),
                    ui.tags.td(_fmt_num(s.get("max")), class_="text-end"),
                    ui.tags.td(_fmt_num(s.get("mean")), class_="text-end"),
                )
            )
    if not rows:
        return None
    return ui.tags.table(
        _th_row("Forcing series", "n", "Period", "Min", "Max", "Mean"),
        ui.tags.tbody(*rows),
        class_="table table-sm",
    )


def _summary_obs_block(summary: dict):
    obs = summary.get("observations") or []
    if not obs:
        return None
    rows = [
        ui.tags.tr(
            ui.tags.td(o["site"]),
            ui.tags.td(o["variable"]),
            ui.tags.td(_fmt_num(o.get("n"), 0), class_="text-end"),
            ui.tags.td(f"{o.get('start') or '—'} … {o.get('end') or '—'}"),
            ui.tags.td(_fmt_num(o.get("min")), class_="text-end"),
            ui.tags.td(_fmt_num(o.get("max")), class_="text-end"),
            ui.tags.td(_fmt_num(o.get("mean")), class_="text-end"),
        )
        for o in obs
    ]
    return ui.tags.table(
        _th_row("Station", "Variable", "n", "Period", "Min", "Max", "Mean"),
        ui.tags.tbody(*rows),
        class_="table table-sm",
    )


def _summary_files_block(summary: dict):
    files = summary.get("files") or []
    if not files:
        return ui.p("No files on disk.", class_="text-muted")
    rows = [
        ui.tags.tr(ui.tags.td(f["path"]), ui.tags.td(_human_size(f["size"]), class_="text-end"))
        for f in files
    ]
    table = ui.tags.table(_th_row("File", "Size"), ui.tags.tbody(*rows), class_="table table-sm")
    if summary.get("files_truncated"):
        return ui.div(table, ui.p("Listing truncated.", class_="text-muted small"))
    return table


def _audit_sharing(
    audit_service,
    actor: dict | None,
    action: str,
    project_id: int,
    target_user_id: int,
    role: str | None = None,
) -> None:
    """Write a share/unshare to the audit log (SEC-05). Best effort: a failed
    audit write is logged and never closes the user's session."""
    if audit_service is None:
        return
    detail = f"project_id={project_id}, target_user_id={target_user_id}"
    if role is not None:
        detail += f", role={role}"
    try:
        audit_service.log(
            username=(actor or {}).get("username") or "unknown",
            action=action,
            detail=detail,
        )
    except Exception:
        logger.exception("Failed to write %s audit entry", action)


def _sharing_denied_reason(project_id: int, user: dict | None, session_factory=None) -> str | None:
    """Return a user-facing error if ``user`` may NOT modify sharing, else None.

    Only project owners and admins may share or unshare. The rendered Share
    button is only a visibility hint; a client can fire ``confirm_share_<pid>``
    / ``unshare_<pid>_<uid>`` directly over the WebSocket, so the mutation
    handlers must re-check server-validated identity. Distinguishes an
    unresolved actor (not signed in / WS identity missing) from a resolved but
    unauthorized one so each case surfaces its own notification.

    Sharing is a mutation, so the central tutorial read-only policy applies
    here too: a ROLE_TUTORIAL account that owns a project (e.g. a regular user
    later demoted to tutorial — ``update_user`` changes the role but leaves
    ownership/permission rows intact) would otherwise pass the owner check and
    mutate sharing. Deny it before the owner check, from the server-validated
    ``user`` dict, mirroring ``editor_denied_reason``.
    """
    from shyfem_ui.models.user import ROLE_TUTORIAL
    from shyfem_ui.services.access_control import (
        _ACCESS_CHECK_FAILED_MSG,
        _TUTORIAL_READONLY_MSG,
        check_project_access,
    )

    if user is None:
        return "You must be signed in to manage sharing."
    if user.get("role") == ROLE_TUTORIAL:
        return _TUTORIAL_READONLY_MSG
    # A failed read is a refusal, never None (the write would go on) and never
    # raised (an exception out of the Share/Unshare effect closes the session).
    try:
        allowed = (
            check_project_access(
                project_id, user, min_role="owner", session_factory=session_factory
            )
            is not None
        )
        # An administrator passes the check above without the project being
        # read: a record removed since the page was drawn (#481) would
        # otherwise go on to a permission row that its foreign key refuses.
        exists = allowed and _project_exists(project_id, session_factory)
    except Exception:
        logger.exception("Could not check sharing access to project %s", project_id)
        return _ACCESS_CHECK_FAILED_MSG
    if not allowed:
        return "You are not authorized to manage sharing for this project."
    if not exists:
        return "This project no longer exists; reload the page."
    return None


def _project_exists(project_id: int, session_factory=None) -> bool:
    from shyfem_ui.models.project import Project

    if session_factory is None:
        from shyfem_ui.db.base import get_session_factory

        session_factory = get_session_factory()
    with session_factory() as db:
        return db.get(Project, project_id) is not None


def _remove_made_folder(path: Path) -> None:
    """Remove the folder Create project made, after its save failed: only
    while it is empty (rmdir), and only when no project names it -- another
    worker process may have reused it and saved first. When that cannot be
    read, the folder is kept."""
    from shyfem_ui.services.project_export import folder_in_use

    try:
        with db_session() as db:
            if folder_in_use(db, path):
                logger.warning("Create project: kept the folder %s: a project names it", path)
                return
    except Exception:
        logger.exception(
            "Create project: kept the folder %s: could not read whether a project names it",
            path,
        )
        return
    try:
        path.rmdir()
    except OSError as err:
        logger.warning("Create project: kept the folder %s after the failed save: %s", path, err)


def _share_with_user(project_id: int, user_id: int, role: str, session_factory=None) -> str | None:
    """Give ``user_id`` ``role`` on the project; return a message if that
    failed, else None. Reported, not raised: an exception out of the share
    handler closes the session, and the record can go between the gate and
    this write."""
    from shyfem_ui.services.sharing_service import SharingService

    try:
        SharingService(session_factory=session_factory).share_project(project_id, user_id, role)
    except Exception:
        logger.exception("Could not share project %s with user %s", project_id, user_id)
        return (
            "The user was not added: the project may have been removed or changed. "
            "Reload the page."
        )
    return None


def _build_permissions_table_data(permissions: list[dict]) -> list[dict]:
    """Format permission dicts for display in the share modal table."""
    return [
        {
            "user_id": p["user_id"],
            "username": p["username"],
            "display_name": p.get("display_name") or p["username"],
            "role": p["role"],
        }
        for p in permissions
    ]


def _project_by_id(project_rows: list[dict], pid) -> dict | None:
    """The dashboard project row whose ``id`` matches ``pid`` (str or int), or None.

    Used by the Import Grid modal to resolve the target project chosen in its
    select (input values are strings) into the row carrying ``work_dir``/``name``
    that ``project_file_select`` needs.
    """
    try:
        pid_int = int(pid)
    except (TypeError, ValueError):
        return None
    for row in project_rows:
        if row.get("id") == pid_int:
            return row
    return None


@module.ui
def home_ui() -> ui.Tag:
    """Dashboard page UI — rich metrics, project cards, activity timeline."""
    return ui.div(
        # Welcome header
        ui.div(
            ui.h3("Welcome to SHYFEM Workbench", class_="mb-1"),
            ui.p(
                "Finite Element Hydrodynamic Model — Web Interface",
                class_="text-muted mb-0",
                style="font-size:0.9rem",
            ),
            class_="mb-4",
        ),
        # Main two-column layout
        ui.row(
            # Left column (8/12) — metrics + projects
            ui.column(
                8,
                # Metric cards row
                ui.row(
                    ui.column(
                        4,
                        ui.div(
                            ui.div(
                                ui.div(
                                    ui.tags.i(class_="bi bi-folder", style="font-size:1.4rem"),
                                    class_="sf-metric-icon",
                                    style="background:rgba(26,107,138,0.1);color:var(--sf-ocean-mid)",
                                ),
                                ui.div(
                                    ui.output_ui("project_count"),
                                    ui.span("Projects", class_="sf-metric-label"),
                                    class_="sf-metric-text",
                                ),
                                class_="d-flex align-items-center gap-3",
                            ),
                            class_="card p-3",
                        ),
                    ),
                    ui.column(
                        4,
                        ui.div(
                            ui.div(
                                ui.div(
                                    ui.tags.i(class_="bi bi-activity", style="font-size:1.4rem"),
                                    class_="sf-metric-icon",
                                    style="background:rgba(61,184,160,0.1);color:var(--sf-teal)",
                                ),
                                ui.div(
                                    ui.output_ui("active_job_count"),
                                    ui.span("Active Jobs", class_="sf-metric-label"),
                                    class_="sf-metric-text",
                                ),
                                class_="d-flex align-items-center gap-3",
                            ),
                            class_="card p-3",
                        ),
                    ),
                    ui.column(
                        4,
                        ui.div(
                            ui.div(
                                ui.div(
                                    ui.tags.i(class_="bi bi-cpu", style="font-size:1.4rem"),
                                    class_="sf-metric-icon",
                                    style="background:rgba(61,184,160,0.1);color:var(--sf-teal)",
                                ),
                                ui.div(
                                    ui.output_ui("system_health_count"),
                                    ui.span("Tools Ready", class_="sf-metric-label"),
                                    class_="sf-metric-text",
                                ),
                                class_="d-flex align-items-center gap-3",
                            ),
                            class_="card p-3",
                        ),
                    ),
                    class_="mb-3",
                ),
                # Projects section
                ui.div(
                    ui.div(
                        ui.h5("Projects", class_="mb-0"),
                        class_="sf-card-header",
                    ),
                    ui.output_ui("projects_list"),
                    class_="card p-3",
                ),
            ),
            # Right column (4/12) — activity + quick start
            ui.column(
                4,
                # Recent activity
                ui.div(
                    ui.div(
                        ui.h5("Recent Activity", class_="mb-0"),
                        ui.output_ui("show_all_toggle_ui"),
                        class_="sf-card-header",
                    ),
                    ui.output_ui("recent_jobs"),
                    class_="card p-3 mb-3",
                ),
                # Quick start
                ui.div(
                    ui.div(
                        ui.h5("Quick Start", class_="mb-0"),
                        class_="sf-card-header",
                    ),
                    ui.input_action_button(
                        "new_project_btn",
                        ui.TagList(ui.tags.i(class_="bi bi-plus-lg me-2"), "New Project"),
                        class_="btn-primary w-100 mb-2",
                    ),
                    ui.input_action_button(
                        "open_project_btn",
                        ui.TagList(ui.tags.i(class_="bi bi-folder2-open me-2"), "Open Project"),
                        class_="btn-outline-primary w-100 mb-2",
                    ),
                    ui.input_action_button(
                        "import_grid_btn",
                        ui.TagList(ui.tags.i(class_="bi bi-upload me-2"), "Import Grid"),
                        class_="btn-outline-primary w-100 mb-2",
                    ),
                    ui.input_action_button(
                        "import_project_btn",
                        ui.TagList(
                            ui.tags.i(class_="bi bi-box-arrow-in-down me-2"), "Import Project"
                        ),
                        class_="btn-outline-primary w-100 mb-2",
                    ),
                    ui.hr(),
                    ui.input_action_button(
                        "tutorial_btn",
                        ui.TagList(
                            ui.tags.i(class_="bi bi-mortarboard me-2"), "Mar Menor Tutorial"
                        ),
                        class_="btn-success w-100",
                    ),
                    class_="card p-3",
                ),
            ),
        ),
    )


@module.server
def home_server(
    input,
    output,
    session,
    config: Config,
    job_queue: JobQueue | None = None,
    active_project=None,
    nav_callback=None,
    current_user=None,
    identity_rev=None,
    audit_service=None,
) -> None:
    """Dashboard page server logic.

    ``identity_rev`` is bumped when the live user's id or role changes
    (deactivation, demotion, logout elsewhere); the project list and jobs
    are re-scoped when it does.
    """
    projects = reactive.value([])
    recent_jobs_list = reactive.value([])
    _is_server_mode = config.deployment_mode == "server"

    # Dedup set prevents effect accumulation (Shiny for Python does not
    # auto-destroy child effects when a parent @reactive.effect re-runs).
    # Per-session (declared inside home_server); keys are prefix-namespaced
    # (load_, open_proj_, project_, details_, export_, clone_, share_, confirm_share_, unshare_)
    # so all per-project handler factories share this one set without collision.
    _registered_handlers: set = set()
    export_downloads = SessionDownloads(session, "export")

    def _user():
        # Server-validated user in the WS scope (None in local mode).
        return current_user() if current_user is not None else None

    @render.ui
    def show_all_toggle_ui():
        if not _is_server_mode:
            return ui.span()  # hidden in local mode
        return ui.input_switch("show_all_jobs", "All jobs", value=False)

    # Load initial data
    @reactive.effect
    async def _load_data():
        if identity_rev is not None:
            identity_rev.get()
        try:
            _refresh_projects()
            await _refresh_jobs()
        except Exception as e:
            logger.exception("Failed to load initial dashboard data")
            ui.notification_show(f"Error loading data: {e}", type="error", duration=6)

    def _refresh_projects():
        user = _user()
        with db_session() as db:
            project_list = _dashboard_projects(db, user, _is_server_mode)
            rows = [
                {
                    "id": p.id,
                    "name": p.name,
                    "description": p.description,
                    "work_dir": p.work_dir,
                    "updated_at": p.updated_at,
                    "owner_id": getattr(p, "owner_id", None),
                }
                for p in project_list
            ]
        # Compare before set: Value.set() dedups by identity, so a fresh but
        # equal list would re-render the list (and re-run every per-project
        # handler effect) on each poll below.
        with reactive.isolate():
            if rows == projects.get():
                return
        projects.set(rows)

    def _refresh_projects_after(action: str):
        # Re-read the list after a change that is already saved. A failed read
        # (a locked database) must not leave the effect -- Shiny would close
        # the session -- nor read as a failure of the change: it is logged and
        # the user is warned that the list is stale until its next re-check.
        try:
            _refresh_projects()
        except Exception:
            logger.exception("%s: the project list could not be refreshed", action)
            ui.notification_show(_LIST_REFRESH_FAILED_MSG, type="warning", duration=6)

    def _name_refused(name: str) -> bool:
        # Refuse a name some project already has (names are unique across all
        # users), before anything is made on disk; also when that cannot be
        # read. True when refused, the note shown.
        try:
            with db_session() as db:
                taken = project_name_taken(db, name)
        except Exception:
            logger.exception("Could not check whether the project name %r is free", name)
            ui.notification_show(_NAME_CHECK_FAILED_MSG, type="error", duration=6)
            return True
        if taken:
            ui.notification_show(name_taken_message(name), type="error", duration=6)
        return taken

    def _proposed_tutorial_name() -> str:
        # The first free of mar_menor_tutorial, mar_menor_tutorial_2, … When
        # the names cannot be read, the plain one (refused at Create if taken).
        try:
            with db_session() as db:
                return free_project_name(db, _TUTORIAL_NAME, lambda n: f"{_TUTORIAL_NAME}_{n}")
        except Exception:
            logger.exception("Could not pick a free name for the tutorial dialog")
            return _TUTORIAL_NAME

    # A share or unshare changes neither the user's id nor role, so
    # identity_rev cannot see it: re-query what this user may see.
    @reactive.effect
    def _poll_visible_projects():
        reactive.invalidate_later(IDENTITY_POLL_SECONDS)
        try:
            _refresh_projects()
        except Exception:
            # An exception escaping an effect closes the session.
            logger.warning("Dashboard project re-check failed", exc_info=True)

    def _requested_show_all() -> bool:
        try:
            return bool(input.show_all_jobs())
        except Exception:
            logger.debug("show_all_jobs input not yet rendered, defaulting to False")
            return False  # input not yet rendered on startup

    async def _refresh_jobs():
        if job_queue:
            # Scoped by the server-validated user identity (F17 completion),
            # never session_id -- shared with pages/run.py, pages/compare.py
            # and app.py's notification poll so they never drift apart.
            jobs = await list_scoped_jobs(
                job_queue,
                _is_server_mode,
                _user,
                show_all_fn=_requested_show_all,
                limit=5,
            )
            # Compare before set: the poll below lists every tick, and a
            # fresh-but-equal list would re-render both job cards each time.
            with reactive.isolate():
                if jobs == recent_jobs_list.get():
                    return
            recent_jobs_list.set(jobs)

    # Active Jobs and Recent Activity were listed only on load and identity
    # change, so a job submitted, started or finished while the Dashboard was
    # open never showed (H-06). The listing is async (no DB work on the loop).
    @reactive.effect
    async def _poll_jobs():
        reactive.invalidate_later(IDENTITY_POLL_SECONDS)
        try:
            await _refresh_jobs()
        except Exception:
            # An exception escaping an effect closes the session.
            logger.warning("Dashboard job re-check failed", exc_info=True)

    @render.ui
    def project_count():
        count = len(projects.get())
        return ui.span(str(count), class_="sf-metric-number")

    @render.ui
    def active_job_count():
        jobs = recent_jobs_list.get()
        active = sum(1 for j in jobs if j.status in (JobStatus.RUNNING, JobStatus.QUEUED))
        pulse = " sf-pulse" if active > 0 else ""
        return ui.span(str(active), class_=f"sf-metric-number{pulse}")

    @render.ui
    def system_health_count():
        from shyfem_ui.services.shyfem_wrapper import ShyfemWrapper

        wrapper = ShyfemWrapper(config.shyfem_dir)
        tools = ["shypre", "shybas", "shyparts", "shyfem", "shyelab", "shyplot"]
        available = sum(1 for t in tools if wrapper.check_available(t))
        color = "var(--sf-teal)" if available == len(tools) else "var(--sf-coral)"
        return ui.span(
            f"{available}/{len(tools)}",
            class_="sf-metric-number",
            style=f"color:{color}",
        )

    @render.ui
    def recent_jobs():
        jobs = recent_jobs_list.get()
        if not jobs:
            return ui.p("No recent jobs", class_="text-muted")

        job_items = []
        for job in jobs:
            status_class = {
                JobStatus.COMPLETED: "text-success",
                JobStatus.FAILED: "text-danger",
                JobStatus.RUNNING: "text-primary",
                JobStatus.PENDING: "text-secondary",
                JobStatus.QUEUED: "text-info",
            }.get(job.status, "text-secondary")

            job_items.append(
                ui.div(
                    ui.span(job.name, class_="fw-bold"),
                    ui.span(f" ({job.tool_name})", class_="text-muted"),
                    ui.span(
                        f" - {job.status.value}",
                        class_=status_class,
                    ),
                    class_="mb-1",
                )
            )

        return ui.div(*job_items)

    @render.ui
    def projects_list():
        project_data = projects.get()
        # The Share buttons depend on the role too: a demotion that leaves
        # the visible rows equal must still re-render them.
        if identity_rev is not None:
            identity_rev.get()
        if not project_data:
            return ui.p("No projects yet. Create one to get started!", class_="text-muted")

        # Resolve the identity once per render, not per row (every row of one
        # render sees the same user; tests/test_home_user_hoist.py).
        user = _user()
        rows = []
        for p in project_data:
            share_btn = ui.span()
            if _should_show_share_button(p, user):
                share_btn = ui.input_action_link(
                    f"share_{p['id']}",
                    "Share",
                    class_="btn btn-sm btn-outline-success me-1",
                )

            rows.append(
                ui.tags.tr(
                    ui.tags.td(
                        ui.input_action_link(
                            f"project_{p['id']}",
                            p["name"],
                            class_="fw-bold",
                        )
                    ),
                    ui.tags.td(p["description"] or "-"),
                    # A path has no spaces to wrap at: break it anywhere, or it
                    # widens the table and pushes Actions under the next card.
                    ui.tags.td(
                        ui.code(
                            config.display_path(p["work_dir"], user),
                            class_="small",
                            style="word-break: break-all;",
                        )
                    ),
                    ui.tags.td(
                        p["updated_at"].strftime("%Y-%m-%d %H:%M") if p["updated_at"] else "-"
                    ),
                    ui.tags.td(
                        ui.input_action_link(
                            f"load_{p['id']}",
                            "Load",
                            class_="btn btn-sm btn-primary me-1",
                        ),
                        ui.input_action_link(
                            f"details_{p['id']}",
                            "Details",
                            class_="btn btn-sm btn-outline-secondary me-1",
                        ),
                        share_btn,
                        ui.input_action_link(
                            f"export_{p['id']}",
                            "Export",
                            class_="btn btn-sm btn-outline-secondary me-1",
                        ),
                        ui.input_action_link(
                            f"clone_{p['id']}",
                            "Clone",
                            class_="btn btn-sm btn-outline-secondary",
                        ),
                    ),
                )
            )

        # table-responsive: anything still too wide scrolls inside the card
        # instead of spilling under the Quick Start column.
        return ui.div(
            ui.tags.table(
                ui.tags.thead(
                    ui.tags.tr(
                        ui.tags.th("Name"),
                        ui.tags.th("Description"),
                        ui.tags.th("Directory"),
                        ui.tags.th("Last Updated"),
                        ui.tags.th("Actions"),
                    )
                ),
                ui.tags.tbody(*rows),
                class_="table table-hover",
            ),
            class_="table-responsive",
        )

    # Modal handlers
    @reactive.effect
    @reactive.event(input.new_project_btn)
    def _show_new_project_modal():
        # The folder is created under the caller's project area: the user's
        # sandbox in server mode, config.work_dir locally. Offer the existing
        # folders there (a pick reuses one) and a fresh timestamped default;
        # any other name can be typed.
        user = _user()
        if config.deployment_mode == "server":
            # Fail closed: an unresolved identity gets no folder listing at all
            # (never the shared work_dir), matching the rest of this page.
            root = (config.user_data_root / user["username"]) if user is not None else None
        else:
            root = Path(config.work_dir)
        default_name = f"project_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
        m = ui.modal(
            ui.input_text("project_name", "Project Name", placeholder="my_simulation"),
            ui.input_text_area(
                "project_description",
                "Description (optional)",
                placeholder="Brief description of the project",
            ),
            str_file_selectize(
                "project_dir",
                "Project folder",
                default_name,
                dir_name_choices(root) if root is not None else [],
                placeholder="pick an existing folder or type a new name",
            ),
            title="Create New Project",
            easy_close=True,
            footer=ui.div(
                ui.input_action_button(
                    "create_project_btn",
                    "Create",
                    class_="btn-primary",
                ),
                ui.modal_button("Cancel"),
            ),
        )
        ui.modal_show(m)

    @reactive.effect
    @reactive.event(input.create_project_btn)
    def _create_project():
        name = input.project_name()
        description = input.project_description()
        folder = input.project_dir()

        # Text boxes and a folder picker send text. Any other JSON value comes
        # from a client that set the input itself: Path() raised on it outside
        # this handler's error handling, which closes the session, and a
        # number was saved as the name or the description.
        problem = (
            text_problem(name, "Project name")
            or text_problem(description, "Description")
            or text_problem(folder, "Project directory")
        )
        if problem:
            ui.notification_show(problem, type="error", duration=6)
            return
        work_dir = folder

        logger.info("User creating project %r in %r", name, work_dir)

        if not name:
            ui.notification_show("Project name is required", type="error", duration=6)
            return

        if not work_dir:
            ui.notification_show("Project directory is required", type="error", duration=6)
            return
        # The folder picker yields a bare name (picked or typed); the local-mode
        # branch below validates a full path, so root it under work_dir.
        if not Path(work_dir).is_absolute():
            work_dir = str(Path(config.work_dir) / work_dir)

        # Fail-closed: in server mode an unresolved identity must not create an
        # owner_id=None orphan project.
        from shyfem_ui.services.access_control import identity_denied_reason

        user = _user()
        _denied = identity_denied_reason(user)
        if _denied:
            ui.notification_show(_denied, type="error", duration=6)
            return

        # Validate and create directory. In server mode the folder is one plain
        # name in the owner's home sandbox, taken as typed: '/' must not become
        # the whole home (H-08), nor '../x' quietly 'x'. A picked existing
        # folder is reused.
        try:
            if config.deployment_mode == "server" and user is not None:
                project_path = config.new_project_path(folder, user, allow_existing=True)
            else:
                project_path = config.validate_save_path(work_dir)
        except ValueError as e:
            ui.notification_show(str(e), type="error", duration=6)
            return
        except OSError:
            logger.exception("Could not check the project folder %r", work_dir)
            ui.notification_show(
                "Could not create a project in that folder", type="error", duration=6
            )
            return

        if _name_refused(name):
            return

        # Made here or picked (reused as it is): a failed insert removes only
        # a folder this handler made, and only while it is empty.
        made = False
        try:
            project_path.mkdir(parents=True)
            made = True
        except FileExistsError:
            # is_dir raises an OSError other than "not there" (a stat that
            # fails: permissions, I/O); out of this handler it would close
            # the session, so it reads as the same failure.
            try:
                reusable = project_path.is_dir()
            except OSError as err:
                logger.warning(
                    "Create project: could not check the folder %s: %s", project_path, err
                )
                reusable = False
            if not reusable:
                logger.exception("Failed to create project directory %s", project_path)
                ui.notification_show(
                    "Failed to create the project folder", type="error", duration=6
                )
                return
        except Exception:
            # The OSError text names host paths; keep it in the log.
            logger.exception("Failed to create project directory %s", project_path)
            ui.notification_show("Failed to create the project folder", type="error", duration=6)
            return

        # Create project in database. Only the save is in the try: what
        # follows it must not read as a failed save (#498).
        try:
            with db_session() as db:
                project = Project(
                    name=name,
                    description=description or None,
                    work_dir=str(project_path),
                    owner_id=user["id"] if user else None,
                )
                db.add(project)
        except Exception as e:
            logger.exception("Failed to create project %r", name)
            if made:
                _remove_made_folder(project_path)
            # Taken since the check above: the same refusal.
            ui.notification_show(
                name_taken_message(name) if taken_meanwhile(e, name) else _CREATE_FAILED_MSG,
                type="error",
                duration=6,
            )
            return

        ui.notification_show(f"Project '{name}' created successfully", type="message", duration=4)
        ui.modal_remove()
        _refresh_projects_after("Create project")

    # Tutorial handlers
    @reactive.effect
    @reactive.event(input.tutorial_btn)
    def _show_tutorial_modal():
        m = ui.modal(
            ui.p(
                "Set up a guided tutorial project using the Mar Menor lagoon "
                "example. This copies the example grid and input files into a "
                "new project so you can work through the 6 tutorial phases."
            ),
            ui.input_text(
                "tutorial_project_name",
                "Project Name",
                value=_proposed_tutorial_name(),
            ),
            ui.hr(),
            ui.h6("Tutorial Phases"),
            ui.tags.ol(
                *[
                    ui.tags.li(
                        ui.span(phase["title"], class_="fw-bold"),
                        ui.span(f" — {phase['description']}", class_="text-muted"),
                        ui.br(),
                        ui.code(
                            ", ".join(sim["str_file"] for sim in phase["simulations"]),
                            class_="small",
                        ),
                    )
                    for phase in TUTORIAL_CONTENT
                ],
                class_="small",
            ),
            title="Mar Menor Tutorial",
            easy_close=True,
            footer=ui.div(
                ui.input_action_button(
                    "confirm_tutorial_btn",
                    "Create Tutorial Project",
                    class_="btn-primary",
                ),
                ui.modal_button("Cancel"),
            ),
        )
        ui.modal_show(m)

    @reactive.effect
    @reactive.event(input.confirm_tutorial_btn)
    def _create_tutorial_project():
        name = input.tutorial_project_name()
        # A text box sends text; .strip() raised on a null value, or on any
        # other value a client set, before this handler could show the error.
        problem = text_problem(name, "Project name")
        if problem:
            ui.notification_show(problem, type="error", duration=6)
            return
        name = (name or "").strip()
        logger.info("User creating tutorial project %r", name)
        if not name:
            ui.notification_show("Project name is required", type="error", duration=6)
            return

        # Fail-closed: in server mode an unresolved identity must not create an
        # owner_id=None orphan project.
        from shyfem_ui.services.access_control import identity_denied_reason

        user = _user()
        _denied = identity_denied_reason(user)
        if _denied:
            ui.notification_show(_denied, type="error", duration=6)
            return

        # Check source directory exists
        mar_menor_src = config.testcases_dir / "mar_menor"
        if not mar_menor_src.is_dir():
            ui.notification_show(
                f"Tutorial source not found: {mar_menor_src}", type="error", duration=6
            )
            return

        # The typed name picks only the folder's name, never its location
        # (H-03): server mode puts it in the owner's home, local in work_dir.
        try:
            project_path = config.new_project_path(name, user)
        except ValueError as e:
            ui.notification_show(str(e), type="error", duration=6)
            return
        except OSError:
            logger.exception("Could not check the tutorial project folder for %r", name)
            ui.notification_show(
                "Could not create a project with that name", type="error", duration=6
            )
            return

        if _name_refused(name):
            return

        try:
            project_path.parent.mkdir(parents=True, exist_ok=True)
            # copytree refuses an existing destination, so a folder made since
            # new_project_path checked is not written into.
            shutil.copytree(mar_menor_src, project_path)
        except Exception:
            # The OSError text names host paths; keep it in the log.
            logger.exception("Failed to copy tutorial files to %s", project_path)
            ui.notification_show(
                "Failed to copy the tutorial files (a folder with that name may " "already exist)",
                type="error",
                duration=6,
            )
            return

        # Create database records. Only a failure here may remove the copied
        # folder: the transaction is rolled back, so no record points at it.
        try:
            with db_session() as db:
                project = Project(
                    name=name,
                    description="Mar Menor tutorial — 6-phase guided introduction to SHYFEM",
                    work_dir=str(project_path),
                    owner_id=user["id"] if user else None,
                )
                db.add(project)
                db.flush()

                grid = Grid(
                    project_id=project.id,
                    name="MM_coarse",
                    description="Mar Menor coarse grid",
                    grd_file="GRID/MM_coarse.grd",
                    bas_file="GRID/MM_coarse.bas",
                )
                db.add(grid)
                db.flush()

                for phase in TUTORIAL_CONTENT:
                    for tsim in phase["simulations"]:
                        str_path = project_path / tsim["str_file"]
                        if not str_path.exists():
                            continue
                        sim = Simulation(
                            project_id=project.id,
                            grid_id=grid.id,
                            name=tsim["name"],
                            description=f"{phase['title']}: {tsim['title']}",
                            str_file=tsim["str_file"],
                        )
                        db.add(sim)

                # List the copied files and count them against the quota (F-01).
                from shyfem_ui.services.file_service import FileService

                FileService.register_existing_files(project.id, db=db)
                project_id = project.id
        except Exception as e:
            # Clean up copied directory on DB failure
            if project_path.exists():
                shutil.rmtree(project_path, ignore_errors=True)
            logger.exception("Failed to save tutorial project %r to database", name)
            # Taken since the check before the copy: the same refusal.
            ui.notification_show(
                name_taken_message(name) if taken_meanwhile(e, name) else _TUTORIAL_FAILED_MSG,
                type="error",
                duration=6,
            )
            return

        # The project is saved. From here on a failure must neither remove its
        # folder (its records stay) nor leave the effect (Shiny would close the
        # session): opening it and reading the list again are each guarded.

        # Activate project so target pages can auto-fill fields
        from shyfem_ui.services.project_context import load_project_context

        try:
            ctx = load_project_context(project_id, user=(_user()))
        except Exception:
            logger.exception("Tutorial project %r (%s): could not open it", name, project_id)
            ctx = None
        else:
            if ctx is None:
                logger.warning(
                    "Tutorial project %r (%s): saved, but not found for this session",
                    name,
                    project_id,
                )
        if ctx and active_project is not None:
            active_project.set(ctx)

        ui.notification_show(
            f"Tutorial project '{name}' created successfully!", type="message", duration=4
        )
        if ctx is None:
            ui.notification_show(_TUTORIAL_OPEN_FAILED_MSG, type="warning", duration=6)
        ui.modal_remove()
        _refresh_projects_after("Tutorial project")
        # Not opened: stay on the Dashboard, whose list it can be opened from.
        # The Tutorial page works on the open project, which would still be
        # whichever project was open before.
        if nav_callback and ctx is not None:
            nav_callback("Tutorial")

    # --- Active project handlers ---

    async def _activate_project(project_id: int):
        """Load project context, set active, navigate to Grid Prep."""
        from shyfem_ui.services.project_context import load_project_context

        _usr = _user()
        try:
            ctx = load_project_context(project_id, user=_usr)
        except Exception:
            # A failed read (a locked database, a missing table) must not
            # leave the effect: Shiny would close the session.
            logger.exception("Open project: could not read project %s", project_id)
            ui.notification_show(_PROJECT_READ_FAILED_MSG, type="error", duration=6)
            return
        if ctx is None:
            ui.notification_show("Project not found", type="error", duration=6)
            return
        if active_project is not None:
            active_project.set(ctx)
        ui.notification_show(f"Opened project: {ctx['name']}", type="message", duration=4)
        if nav_callback:
            nav_callback("Grid Prep")
        # Every opened project carries its cached summary; build it now if
        # missing/stale (best-effort, after opening, and in a thread: it scans
        # the whole project).
        try:
            from shyfem_ui.services.project_summary import load_summary

            await asyncio.to_thread(load_summary, ctx["work_dir"])
        except Exception:
            logger.debug("project summary build skipped for %s", project_id, exc_info=True)

    @reactive.effect
    @reactive.event(input.open_project_btn)
    def _show_open_project_modal():
        project_data = projects.get()
        if not project_data:
            m = ui.modal(
                ui.p("No projects yet. Create one first!", class_="text-muted"),
                title="Open Project",
                easy_close=True,
            )
            ui.modal_show(m)
            return

        user = _user()  # once per render, not per row
        project_links = []
        for p in project_data:
            project_links.append(
                ui.div(
                    ui.input_action_link(
                        f"open_proj_{p['id']}",
                        ui.span(p["name"], class_="fw-bold"),
                    ),
                    ui.span(
                        f" — {p['description'] or 'No description'}",
                        class_="text-muted small",
                    ),
                    ui.br(),
                    ui.code(config.display_path(p["work_dir"], user), class_="small text-muted"),
                    class_="mb-2 p-2 border rounded",
                )
            )

        m = ui.modal(
            *project_links,
            title="Open Project",
            easy_close=True,
        )
        ui.modal_show(m)

    @reactive.effect
    def _register_open_proj_handlers():
        project_data = projects.get()
        for p in project_data:
            _make_open_proj_handler(p["id"])

    def _make_open_proj_handler(pid: int):
        key = f"open_proj_{pid}"
        if key in _registered_handlers:
            return
        _registered_handlers.add(key)

        @reactive.effect
        @reactive.event(input[key])
        async def _open():
            ui.modal_remove()
            await _activate_project(pid)

    @reactive.effect
    def _register_load_handlers():
        project_data = projects.get()
        for p in project_data:
            _make_load_handler(p["id"])

    def _make_load_handler(pid: int):
        key = f"load_{pid}"
        if key in _registered_handlers:
            return
        _registered_handlers.add(key)

        @reactive.effect
        @reactive.event(input[key])
        async def _load():
            await _activate_project(pid)

    @reactive.effect
    def _register_details_handlers():
        project_data = projects.get()
        for p in project_data:
            _make_details_handler(p["id"])

    def _make_details_handler(pid: int):
        key = f"details_{pid}"
        if key in _registered_handlers:
            return
        _registered_handlers.add(key)

        @reactive.effect
        @reactive.event(input[key])
        async def _show_details():
            from shyfem_ui.services.project_context import load_project_context

            # The viewer-level read gate is THIS call (fail-closed in server
            # mode). Handler registration filtering via projects.get() is NOT
            # a security boundary: _registered_handlers never shrinks, so a
            # handler registered while a project was shared outlives the
            # share's revocation for the rest of the session.
            # The user is read once, for the read and the directory shown.
            _usr = _user()
            try:
                ctx = load_project_context(pid, user=_usr)
            except Exception:
                # A failed read (a locked database, a missing table) must not
                # leave the effect: Shiny would close the session.
                logger.exception("Details: could not read project %s", pid)
                ui.notification_show(_PROJECT_READ_FAILED_MSG, type="error", duration=6)
                return
            if ctx is None:
                ui.notification_show("Project not found or access denied", type="error", duration=6)
                return

            def _fmt(value, suffix=""):
                return f"{value}{suffix}" if value is not None else "—"

            sim_rows = [
                ui.tags.tr(
                    ui.tags.td(s["name"]),
                    ui.tags.td(s["start_time"] or "—"),
                    ui.tags.td(s["end_time"] or "—"),
                    ui.tags.td(_fmt(s["time_step"], " s")),
                )
                for s in ctx["simulations"]
            ]
            sims_block = (
                ui.tags.table(
                    ui.tags.thead(
                        ui.tags.tr(
                            ui.tags.th("Name"),
                            ui.tags.th("Start"),
                            ui.tags.th("End"),
                            ui.tags.th("Time step"),
                        )
                    ),
                    ui.tags.tbody(*sim_rows),
                    class_="table table-sm",
                )
                if sim_rows
                else ui.p("No simulations.", class_="text-muted")
            )
            from shyfem_ui.services.project_summary import load_summary

            summary = await asyncio.to_thread(load_summary, ctx["work_dir"])

            sections = [
                ui.h6("Overview"),
                ui.tags.dl(
                    ui.tags.dt("Description"),
                    ui.tags.dd(ctx.get("description") or "—"),
                    ui.tags.dt("Directory"),
                    ui.tags.dd(
                        ui.tags.code(config.display_path(ctx["work_dir"], _usr), class_="small")
                    ),
                    class_="row",
                ),
            ]
            for title, block in (
                ("Grids", _summary_grids_block(summary)),
                ("Box-model runs", _summary_runs_block(summary)),
                ("Forcing series", _summary_forcing_block(summary)),
                ("Measurements", _summary_obs_block(summary)),
            ):
                if block is not None:
                    sections += [ui.h6(title), block]
            if sim_rows:
                sections += [ui.h6("Simulations"), sims_block]
            sections += [ui.h6("Files"), _summary_files_block(summary)]
            m = ui.modal(
                *sections,
                title=f"Project: {ctx['name']}",
                easy_close=True,
                footer=ui.modal_button("Close"),
                size="l",
            )
            ui.modal_show(m)

    @reactive.effect
    def _register_project_link_handlers():
        project_data = projects.get()
        for p in project_data:
            _make_project_link_handler(p["id"])

    def _make_project_link_handler(pid: int):
        key = f"project_{pid}"
        if key in _registered_handlers:
            return
        _registered_handlers.add(key)

        @reactive.effect
        @reactive.event(input[key])
        async def _click():
            await _activate_project(pid)

    # --- Import grid handlers ---

    @reactive.effect
    @reactive.event(input.import_grid_btn)
    def _show_import_grid_modal():
        project_data = projects.get()
        if not project_data:
            ui.notification_show("Create a project first before importing a grid", type="warning")
            return

        choices = {str(p["id"]): p["name"] for p in project_data}

        m = ui.modal(
            ui.input_select("import_project_id", "Target Project", choices=choices),
            ui.output_ui("import_grd_path_picker"),
            ui.input_text(
                "import_grid_name",
                "Grid Name (optional)",
                placeholder="Leave blank to use filename",
            ),
            title="Import Grid",
            easy_close=True,
            footer=ui.div(
                ui.input_action_button("import_confirm_btn", "Import", class_="btn-primary"),
                ui.modal_button("Cancel"),
            ),
        )
        ui.modal_show(m)

    @render.ui
    def import_grd_path_picker():
        # Dropdown of .grd files under the *target* project chosen in the
        # modal (option values are absolute paths, so _do_import_grid's
        # confine-and-copy of input.import_grd_path() is unchanged). A grid
        # elsewhere is uploaded on the Files page first.
        # isolate: a poll refreshing `projects` must not reset the picker
        # (and the user's choice) while the modal is open.
        with reactive.isolate():
            project_rows = projects.get()
        proj = _project_by_id(project_rows, input.import_project_id())
        return project_file_select(
            "import_grd_path",
            "Grid File (.grd)",
            (".grd",),
            proj=proj,
            user=_user(),
            config=config,
        )

    @reactive.effect
    @reactive.event(input.import_confirm_btn)
    def _do_import_grid():
        grd_path_str = input.import_grd_path()
        project_id_str = input.import_project_id()
        grid_name = input.import_grid_name()
        # The picker and the box send text; anything else comes from a client
        # that sets the value itself and raised in .strip() or Path() (SEC-3).
        problem = text_problem(grd_path_str, "Grid File") or text_problem(grid_name, "Grid Name")
        if problem:
            logger.warning("Import Grid: refused a value: %s", problem)
            ui.notification_show(problem, type="error", duration=6)
            return
        grid_name = (grid_name or "").strip()

        logger.info("User importing grid %.200r into project %.40r", grd_path_str, project_id_str)

        if not grd_path_str:
            ui.notification_show("Grid file path is required", type="error", duration=6)
            return
        if not project_id_str:
            ui.notification_show("Select a target project", type="error", duration=6)
            return

        # Validate source file (confined to the requesting user's sandbox).
        # The user is read once: in server mode each _user() call reads the
        # database and is None when that read fails, so a second read after
        # the editor check would turn a failed read into "Project not found".
        _usr = _user()
        try:
            src_path = config.confine_path(grd_path_str, _usr, must_exist=True)
        except (ValueError, FileNotFoundError) as e:
            ui.notification_show(str(e), type="error", duration=6)
            return

        project_id = row_id(project_id_str)
        if project_id is None:
            ui.notification_show("Select a target project", type="error", duration=6)
            return

        # Importing a grid WRITES into the target project, so require editor
        # access (load_project_context below is only a viewer-level read gate).
        from shyfem_ui.services.access_control import editor_denied_reason

        _denied = editor_denied_reason(project_id, _usr, min_role="editor")
        if _denied:
            ui.notification_show(_denied, type="error", duration=6)
            return

        # Look up project work_dir
        from shyfem_ui.services.project_context import load_project_context

        try:
            ctx = load_project_context(project_id, user=_usr)
        except Exception:
            # A failed read (a locked database, a missing table) must not
            # leave the effect: Shiny would close the session. The dialog
            # stays open, as on the refusals above.
            logger.exception("Import Grid: could not read project %s", project_id)
            ui.notification_show(_PROJECT_READ_FAILED_MSG, type="error", duration=6)
            return
        if ctx is None:
            ui.notification_show("Project not found", type="error", duration=6)
            return

        work_dir = Path(ctx["work_dir"])
        grid_dir = work_dir / "GRID"
        problem = make_folder(grid_dir, "GRID folder")
        if problem:
            ui.notification_show(problem, type="error", duration=6)
            return

        dest_path = grid_dir / src_path.name
        if not grid_name:
            grid_name = src_path.stem

        from shyfem_ui.services.partitioning_logic import stage_grid

        try:
            # The dropdown lists .grd files already under the project, so the
            # pick may be GRID/<name> itself (registered in place) or a copy
            # with the same content (not copied again). A DIFFERENT file of
            # that name in GRID/ is kept, as Grid Prep and Partitioning keep
            # it (#350): its .bas and the Grid rows that name it belong to it,
            # and in a shared project it may be the owner's (SEC-8).
            stage_grid(src_path, grid_dir, folder="GRID folder")
        except ValueError:
            ui.notification_show(
                f"The project's GRID folder already has a different {src_path.name}; "
                "it was kept. To replace it, upload your grid into GRID on the Files "
                "page of that project. To keep both, rename your file before "
                "uploading it.",
                type="error",
                duration=10,
            )
            return
        except Exception as e:
            # The OSError text names host paths; keep it in the log. Its
            # reason (strerror, "No space left on device") names none.
            logger.exception("Failed to copy grid file %s to %s", src_path, dest_path)
            reason = e.strerror if isinstance(e, OSError) and e.strerror else None
            ui.notification_show(
                (
                    f"Failed to copy grid file: {reason}; the details are in the server log"
                    if reason
                    else _GRID_COPY_FAILED_MSG
                ),
                type="error",
                duration=6,
            )
            return

        # Create DB record. Only the save is in the try (as Create project).
        try:
            with db_session() as db:
                grid = Grid(
                    project_id=project_id,
                    name=grid_name,
                    grd_file=f"GRID/{src_path.name}",
                )
                db.add(grid)
        except Exception:
            logger.exception(
                "Failed to create grid record for %r in project %s", grid_name, project_id
            )
            ui.notification_show(_GRID_RECORD_FAILED_MSG, type="error", duration=6)
            return

        ui.notification_show(
            f"Imported grid '{grid_name}' into project", type="message", duration=4
        )
        ui.modal_remove()
        _refresh_projects_after("Import Grid")

    # --- Export/Import/Clone project handlers ---

    @reactive.effect
    def _register_export_handlers():
        project_data = projects.get()
        for p in project_data:
            _make_export_handler(p["id"], p["name"])

    def _make_export_handler(pid: int, pname: str):
        key = f"export_{pid}"
        if key in _registered_handlers:
            return
        _registered_handlers.add(key)

        @reactive.effect
        @reactive.event(input[key])
        async def _export():
            await _do_export(pid, pname)

    async def _do_export(project_id: int, project_name: str):
        """Export a project as ZIP and trigger browser download."""
        from shyfem_ui.services.project_context import load_project_context
        from shyfem_ui.services.project_export import export_meta, export_project

        logger.info("User exporting project %s %r", project_id, project_name)

        _usr = _user()
        try:
            ctx = load_project_context(project_id, user=_usr)
        except Exception:
            # A failed read (a locked database, a missing table) must not
            # leave the effect: Shiny would close the session.
            logger.exception("Export: could not read project %s", project_id)
            ui.notification_show(_PROJECT_READ_FAILED_MSG, type="error", duration=6)
            return
        if ctx is None:
            ui.notification_show("Project not found", type="error", duration=6)
            return
        # The current name: a handler is registered once per project id for
        # the session, and the record may have changed under its id since.
        # (Before migration f088f3abfc03 SQLite also gave a deleted
        # project's id to the next project.)
        project_name = ctx["name"]

        work_dir = Path(ctx["work_dir"])
        if not work_dir.is_dir():
            ui.notification_show("Project directory not found", type="error", duration=6)
            return

        meta = export_meta(ctx)

        try:
            zip_buf = await export_project(work_dir, meta)
            filename = f"{_safe_filename(project_name)}.zip"
            # The browser fetches the ZIP over HTTP, streamed from a thread.
            href = export_downloads.offer_buffer(zip_buf, filename, "application/zip")
            await session.send_custom_message("download_file", {"href": href, "filename": filename})
            ui.notification_show(f"Exported '{project_name}'", type="message", duration=4)
        except Exception as e:
            logger.exception("Failed to export project %s %r", project_id, project_name)
            ui.notification_show(f"Export failed: {e}", type="error", duration=6)

    @reactive.effect
    def _register_clone_handlers():
        project_data = projects.get()
        for p in project_data:
            _make_clone_handler(p["id"], p["name"])

    def _make_clone_handler(pid: int, pname: str):
        key = f"clone_{pid}"
        if key in _registered_handlers:
            return
        _registered_handlers.add(key)

        @reactive.effect
        @reactive.event(input[key])
        async def _clone():
            await _do_clone(pid, pname)

    async def _do_clone(project_id: int, project_name: str):
        """Clone a project."""
        from shyfem_ui.services.project_context import load_project_context
        from shyfem_ui.services.project_export import (
            clone_and_register,
            clone_failure_message,
            export_meta,
        )

        logger.info("User cloning project %s %r", project_id, project_name)

        _usr = _user()
        try:
            ctx = load_project_context(project_id, user=_usr)
        except Exception:
            # A failed read (a locked database, a missing table) must not
            # leave the effect: Shiny would close the session.
            logger.exception("Clone: could not read project %s", project_id)
            ui.notification_show(_PROJECT_READ_FAILED_MSG, type="error", duration=6)
            return
        if ctx is None:
            ui.notification_show("Project not found", type="error", duration=6)
            return
        # The current name: a handler is registered once per project id for
        # the session, and the record may have changed under its id since.
        # (Before migration f088f3abfc03 SQLite also gave a deleted
        # project's id to the next project.)
        project_name = ctx["name"]

        # Cloning creates a NEW owned project (a write). load_project_context
        # above is only a viewer-level read gate, so also fail closed on an
        # unresolved identity AND on a read-only tutorial account before writing.
        # The session is read again for the write, after the project read: in
        # server mode each _user() call re-validates it against the database,
        # so a logout, a deactivation or a demotion to a tutorial account since
        # the first read is refused here. This check, the target folder and the
        # owner judge this one read, and nothing is awaited between it and the
        # copy.
        from shyfem_ui.services.access_control import identity_denied_reason

        _writer = _user()
        _denied = identity_denied_reason(_writer)
        if _denied:
            ui.notification_show(_denied, type="error", duration=6)
            return

        work_dir = Path(ctx["work_dir"])
        if not work_dir.is_dir():
            ui.notification_show("Project directory not found", type="error", duration=6)
            return

        meta = export_meta(ctx)

        try:
            # The owner's home in server mode, so they can write in the clone (F-02).
            # Shielded: Shiny 1.9 cancels this effect when the tab closes while
            # it waits. The copy (checked first against the storage limit and
            # the free disk space, run in a thread off the event loop) and the
            # project records land together or not at all: the unit removes
            # the folder itself when either fails.
            result = await asyncio.shield(
                clone_and_register(
                    work_dir,
                    meta,
                    config.user_projects_root(_writer),
                    owner_id=_writer["id"] if _writer else None,
                )
            )
        except Exception as e:
            # The unit logs its own failures with their details; this names the
            # project, and the message for the user names no server folder.
            logger.warning(
                "Clone of project %s %r failed: %s",
                project_id,
                project_name,
                e,
                exc_info=not isinstance(e, ValueError),
            )
            ui.notification_show(
                f"Clone failed: {clone_failure_message(e)}", type="error", duration=6
            )
            return

        ui.notification_show(
            f"Cloned '{project_name}' as '{result['name']}'", type="message", duration=4
        )
        _refresh_projects_after("Clone")

    # Import project from ZIP
    @reactive.effect
    @reactive.event(input.import_project_btn)
    def _show_import_project_modal():
        m = ui.modal(
            ui.p("Upload a project ZIP archive (exported from SHYFEM UI)."),
            ui.input_file(
                "import_zip_file",
                "Select ZIP file",
                accept=[".zip"],
                multiple=False,
            ),
            title="Import Project",
            easy_close=True,
            footer=ui.div(
                ui.input_action_button(
                    "confirm_import_project_btn",
                    "Import",
                    class_="btn-primary",
                ),
                ui.modal_button("Cancel"),
            ),
        )
        ui.modal_show(m)

    @reactive.effect
    @reactive.event(input.confirm_import_project_btn)
    async def _do_import_project():
        file_info = input.import_zip_file()
        logger.info("User importing project from ZIP")
        if not file_info:
            ui.notification_show("No file selected", type="error", duration=6)
            return

        # Fail-closed: in server mode an unresolved identity must not create an
        # owner_id=None orphan project.
        from shyfem_ui.services.access_control import identity_denied_reason

        user = _user()
        _denied = identity_denied_reason(user)
        if _denied:
            ui.notification_show(_denied, type="error", duration=6)
            return

        file_path = file_info[0]["datapath"]
        size = file_info[0].get("size")
        max_size_bytes = config.max_upload_size_mb * 1024 * 1024
        if size is None:
            try:
                size = Path(file_path).stat().st_size
            except OSError as e:
                ui.notification_show(f"Import failed: {e}", type="error", duration=6)
                return
        if size > max_size_bytes:
            size_mb = size / (1024 * 1024)
            ui.notification_show(
                f"Import failed: ZIP is {size_mb:.1f} MB " f"(max {config.max_upload_size_mb} MB)",
                type="error",
                duration=6,
            )
            return

        from shyfem_ui.services.project_export import import_and_register

        # In server mode, extract under the owner's home sandbox so the imported
        # project is reachable once confine_path is enforced; local mode keeps
        # the shared work_dir.
        try:
            import_root = config.user_projects_root(user)
        except ValueError as e:
            ui.notification_show(f"Import failed: {e}", type="error", duration=6)
            return
        except OSError:
            # Its text names the folder on the server; keep it in the log.
            logger.exception("Could not make the home folder for a project import")
            ui.notification_show(_IMPORT_FAILED_MSG, type="error", duration=6)
            return

        try:
            with open(file_path, "rb") as f:
                zip_data = BytesIO(f.read())
            # Shielded: Shiny 1.9 cancels this effect when the tab closes
            # while it waits. The extraction and the project records land
            # together or not at all (the unit removes the folder itself when
            # the records fail), never an extracted folder no project owns.
            result = await asyncio.shield(
                import_and_register(zip_data, import_root, owner_id=user["id"] if user else None)
            )
        except ValueError as e:
            # A refusal, or an archive zipfile cannot read: the reason, which
            # names no server folder.
            logger.exception("Project ZIP import rejected: %s", file_path)
            ui.notification_show(f"Import failed: {e}", type="error", duration=6)
            return
        except Exception:
            logger.exception("Importing project ZIP failed: %s", file_path)
            ui.notification_show(_IMPORT_FAILED_MSG, type="error", duration=6)
            return

        ui.notification_show(f"Imported project '{result['name']}'", type="message", duration=4)
        ui.modal_remove()
        _refresh_projects_after("Import ZIP")

    # ------------------------------------------------------------------
    # Share project handlers
    # ------------------------------------------------------------------

    from shyfem_ui.services.sharing_service import SharingService

    @reactive.effect
    def _register_share_handlers():
        project_data = projects.get()
        for p in project_data:
            _make_share_handler(p["id"], p["name"])
            _make_confirm_share_handler(p["id"])

    def _make_share_handler(pid: int, pname: str):
        key = f"share_{pid}"
        if key in _registered_handlers:
            return
        _registered_handlers.add(key)

        @reactive.effect
        @reactive.event(input[key])
        def _share():
            # Current name (see _do_export): the record may have changed.
            name = next((p["name"] for p in projects.get() if p["id"] == pid), pname)
            _show_share_modal(pid, name)

    def _make_confirm_share_handler(pid: int):
        key = f"confirm_share_{pid}"
        if key in _registered_handlers:
            return
        _registered_handlers.add(key)

        @reactive.effect
        @reactive.event(input[key])
        def _do_share():
            actor = _user()
            denied = _sharing_denied_reason(pid, actor)
            if denied:
                ui.notification_show(denied, type="error", duration=6)
                return
            # The select sends a user's id as text of digits. int() raised on
            # other text or a list, and read true as user 1 and 2.5 as user 2;
            # row_id takes only plain ASCII digits and returns None otherwise.
            uid = row_id(input.share_user_id())
            if uid is None:
                ui.notification_show(_SHARE_USER_MSG, type="error", duration=6)
                return
            role = input.share_role()
            if role not in SharingService.SHAREABLE_ROLES:
                ui.notification_show(
                    "Invalid role; choose viewer or editor.", type="error", duration=6
                )
                return
            failed = _share_with_user(pid, uid, role)
            if failed:
                ui.notification_show(failed, type="error", duration=6)
                return
            _audit_sharing(audit_service, actor, "share_project", pid, uid, role)
            ui.notification_show("User added", type="message", duration=4)
            ui.modal_remove()
            _refresh_projects_after("Share")

    def _show_share_modal(project_id: int, project_name: str):
        _u = _user()
        denied = _sharing_denied_reason(project_id, _u)
        if denied:
            ui.notification_show(denied, type="error", duration=6)
            return
        svc = SharingService()
        user_id = _u["id"] if _u else 0
        shareable = svc.list_shareable_users(project_id, exclude_user_id=user_id)
        perms = svc.list_permissions(project_id)
        perm_data = _build_permissions_table_data(perms)

        # Build user choices
        user_choices = {
            str(u["id"]): f"{u['username']} ({u['display_name'] or u['username']})"
            for u in shareable
        }

        # Build permissions table
        perm_rows = []
        for p in perm_data:
            perm_rows.append(
                ui.tags.tr(
                    ui.tags.td(p["display_name"]),
                    ui.tags.td(ui.span(p["role"], class_="badge bg-info")),
                    ui.tags.td(
                        ui.input_action_link(
                            f"unshare_{project_id}_{p['user_id']}",
                            "Remove",
                            class_="btn btn-sm btn-outline-danger",
                        ),
                    ),
                )
            )

        if perm_rows:
            perm_table = ui.tags.table(
                ui.tags.thead(
                    ui.tags.tr(
                        ui.tags.th("User"),
                        ui.tags.th("Role"),
                        ui.tags.th(""),
                    )
                ),
                ui.tags.tbody(*perm_rows),
                class_="table table-sm",
            )
        else:
            perm_table = ui.p("No users shared with yet.", class_="text-muted small")

        if user_choices:
            user_select = ui.div(
                ui.input_select("share_user_id", "User", choices=user_choices),
                ui.input_select(
                    "share_role",
                    "Role",
                    choices={"viewer": "Viewer", "editor": "Editor"},
                ),
                ui.input_action_button(
                    f"confirm_share_{project_id}",
                    "Share",
                    class_="btn-primary mt-2",
                ),
            )
        else:
            user_select = ui.p("No users available to share with.", class_="text-muted small")

        m = ui.modal(
            ui.h6("Current Access"),
            perm_table,
            ui.hr(),
            ui.h6("Add User"),
            user_select,
            title=f"Share '{project_name}'",
            easy_close=True,
        )
        ui.modal_remove()
        ui.modal_show(m)

        # Register unshare handlers for existing permissions
        for p in perm_data:
            _make_unshare_handler(project_id, p["user_id"])

    def _make_unshare_handler(project_id: int, target_user_id: int):
        key = f"unshare_{project_id}_{target_user_id}"
        if key in _registered_handlers:
            return
        _registered_handlers.add(key)

        @reactive.effect
        @reactive.event(input[key])
        def _unshare():
            actor = _user()
            denied = _sharing_denied_reason(project_id, actor)
            if denied:
                ui.notification_show(denied, type="error", duration=6)
                return
            svc = SharingService()
            try:
                removed = svc.unshare_project(project_id, target_user_id)
            except Exception as e:
                # An exception out of the effect closes the session.
                # SharingService has logged the traceback.
                logger.warning(
                    "Unshare: could not remove user %s from project %s: %s",
                    target_user_id,
                    project_id,
                    e,
                )
                ui.notification_show(_UNSHARE_FAILED_MSG, type="error", duration=6)
                return
            if removed:
                _audit_sharing(audit_service, actor, "unshare_project", project_id, target_user_id)
            ui.notification_show("Access removed", type="message", duration=4)
            ui.modal_remove()
            _refresh_projects_after("Unshare")

    return {
        "projects": projects,
    }

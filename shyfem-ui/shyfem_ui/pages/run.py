"""Job execution page - submit and monitor simulations.

Features:
- Submit jobs with tool selection, MPI options, working directory
- Live progress dashboard with real-time progress bars, timestep, ETA
- Multi-job sortable table with status badges
- Job dependency visualization
- Auto-refresh for active jobs
"""

import asyncio
import logging
from datetime import datetime
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
from shiny import module, reactive, render, ui
from shinywidgets import output_widget

from shyfem_ui.components.job_feed import (
    SessionEventFeed,
    push_supported,
    subscribe_session_to_job_events,
)
from shyfem_ui.components.job_status import (
    format_datetime,
    format_duration,
    get_status_badge,
    job_history_frame,
)
from shyfem_ui.components.log_viewer import log_viewer_server, log_viewer_ui
from shyfem_ui.components.next_step_card import NextStepLink, next_step_card
from shyfem_ui.components.project_select import (
    default_project_file,
    project_dir_select,
    project_file_select,
)
from shyfem_ui.components.sample_data import sample_data_card_ui
from shyfem_ui.components.themed_widget import render_widget
from shyfem_ui.config import Config
from shyfem_ui.services.job_queue import JobInfo, JobQueue, JobQueueFactory, JobStatus
from shyfem_ui.services.parser_str import StrParser
from shyfem_ui.services.report import generate_job_report
from shyfem_ui.services.run_logic import (  # re-exported for backward compat (test_*.py)
    MPI_PROCESSES,
    WORKFLOW_PROCESSES,
    _estimate_eta,
    _get_job_metadata,  # noqa: F401  -- used by tests/test_job_ownership.py
    _stat_card,
    build_job_spec,
    choice_problem,
    compute_restart_choices,
    count_problem,
    detect_mesh_node_count,
    get_solver_recommendation,
    list_scoped_jobs,
    restart_info_text,
    restart_selection_denied_reason,
    stage_tool_input,
    text_problem,
    write_restart_str,
)
from shyfem_ui.services.shyfem_wrapper import ShyfemWrapper
from shyfem_ui.services.str_paths import checked_str_for_run
from shyfem_ui.services.str_validator import validate_str
from shyfem_ui.services.workflow import (
    StepJobNotStopped,
    WorkflowEngine,
    WorkflowStatus,
    template_uses_input_grd,
    template_uses_input_str,
)

logger = logging.getLogger(__name__)

#: Sentinel for "no project observed yet" in the preselect-drop effect.
_UNSET = object()


# The tools the Run page submits. shyparts is not one (#342): the page passes
# no -np, so it exits 7 ("no np given"), and shyparts writes next to its input,
# outside the job folder. The Partitioning page stages the grid properly.
RUN_TOOL_CHOICES = {
    "shyfem": "shyfem (Simulation)",
    "shypre": "shypre (Grid Prep)",
    "shybas": "shybas (Basin Analysis)",
    "shyelab": "shyelab (Post-process)",
    "shyplot": "shyplot (Plotting)",
    "exgrd": "exgrd (Grid Extraction)",
    "shyadj": "shyadj (Mesh Adjustment)",
}

# The model binaries: they read their argument as an STR, whatever its name.
STR_TOOLS = ("shyfem", "shyfem-petsc")


@module.ui
def run_ui() -> ui.Tag:
    """Job execution page UI."""
    return ui.div(
        ui.h3("Run Simulation"),
        ui.p("Submit and monitor SHYFEM simulation jobs.", class_="text-muted"),
        sample_data_card_ui("run"),
        ui.row(
            # Left panel - Submit job
            ui.column(
                4,
                ui.div(
                    ui.h5("Submit New Job"),
                    ui.input_text(
                        "job_name",
                        "Job Name",
                        placeholder="my_simulation",
                    ),
                    ui.input_select(
                        "tool_select",
                        "Tool",
                        choices=RUN_TOOL_CHOICES,
                    ),
                    ui.output_ui("input_file_picker"),
                    ui.output_ui("working_dir_picker"),
                    ui.hr(),
                    # MPI + Solver options (rendered server-side for module compatibility)
                    ui.output_ui("shyfem_options"),
                    # Restart options (shyfem only)
                    ui.output_ui("restart_section"),
                    ui.hr(),
                    ui.input_action_button(
                        "submit_btn",
                        "Submit Job",
                        class_="btn-primary w-100",
                    ),
                    # Next-step card shown after successful job submit
                    ui.output_ui("next_step_html_out"),
                    class_="card p-3",
                ),
            ),
            # Right panel - Job monitoring
            ui.column(
                8,
                ui.navset_card_tab(
                    ui.nav_panel(
                        "Dashboard",
                        ui.output_ui("dashboard"),
                    ),
                    ui.nav_panel(
                        "Active Jobs",
                        ui.output_ui("active_jobs"),
                    ),
                    ui.nav_panel(
                        "Job History",
                        ui.div(
                            # While the note says there is nothing yet, the
                            # empty grid (headers + filter boxes) is hidden;
                            # hidden, Shiny also defers its one render until
                            # the first job finishes.
                            ui.tags.style(
                                ".sf-job-history:has(.sf-no-completed-jobs)"
                                " .sf-job-history-grid { display: none; }"
                            ),
                            ui.output_ui("job_history_note"),
                            ui.div(
                                ui.output_data_frame("job_history"), class_="sf-job-history-grid"
                            ),
                            class_="sf-job-history",
                        ),
                    ),
                    ui.nav_panel(
                        "Job Timeline",
                        output_widget("timeline_chart"),
                    ),
                    ui.nav_panel(
                        "Selected Job",
                        ui.output_ui("selected_job_details"),
                    ),
                    ui.nav_panel(
                        "Log",
                        log_viewer_ui("job_log"),
                    ),
                    ui.nav_panel(
                        "Workflows",
                        ui.div(
                            ui.h5("Workflow Templates"),
                            ui.p(
                                "Chain multiple SHYFEM tools into automated pipelines.",
                                class_="text-muted small",
                            ),
                            ui.div(
                                ui.div(
                                    ui.input_select(
                                        "wf_template",
                                        "Template",
                                        choices={
                                            k: v["name"]
                                            for k, v in WorkflowEngine.list_templates().items()
                                        },
                                    ),
                                    class_="col-6",
                                ),
                                ui.div(
                                    ui.input_text(
                                        "wf_name",
                                        "Workflow Name",
                                        placeholder="my_workflow",
                                    ),
                                    class_="col-6",
                                ),
                                class_="row mb-2",
                            ),
                            ui.output_ui("wf_template_info"),
                            ui.hr(),
                            ui.h6("Parameters"),
                            ui.div(
                                ui.div(
                                    ui.output_ui("wf_input_str_picker"),
                                    class_="col-6",
                                ),
                                ui.div(
                                    ui.output_ui("wf_input_grd_picker"),
                                    class_="col-6",
                                ),
                                class_="row",
                            ),
                            ui.div(
                                ui.div(
                                    ui.output_ui("wf_working_dir_picker"),
                                    class_="col-6",
                                ),
                                ui.div(
                                    ui.input_numeric(
                                        "wf_mpi_np",
                                        "MPI Processes",
                                        value=4,
                                        min=WORKFLOW_PROCESSES[0],
                                        max=WORKFLOW_PROCESSES[1],
                                    ),
                                    class_="col-6",
                                ),
                                class_="row",
                            ),
                            ui.input_action_button(
                                "wf_launch_btn",
                                "Launch Workflow",
                                class_="btn-primary mt-2",
                            ),
                            ui.hr(),
                            ui.output_ui("wf_progress"),
                            ui.hr(),
                            ui.h6("Workflow History"),
                            ui.output_ui("wf_history"),
                            class_="p-2",
                        ),
                    ),
                ),
            ),
        ),
        # Auto-refresh timer
        ui.output_ui("run_show_all_toggle_ui"),
        ui.input_action_button(
            "refresh_btn",
            "Refresh",
            class_="btn-outline-secondary btn-sm mt-3",
        ),
    )


@module.server
def run_server(
    input,
    output,
    session,
    config: Config,
    job_queue: JobQueue | None = None,
    active_project=None,
    tutorial_context=None,
    user_role=None,
    current_user=None,
    project_files_rev=None,
) -> None:
    """Job execution page server logic."""
    # Initialize job queue if not provided
    if job_queue is None:
        queue_mode = "celery" if config.use_celery else "local"
        job_queue = JobQueueFactory.create(
            mode=queue_mode,
            shyfem_dir=config.shyfem_dir,
            max_workers=config.max_workers,
            redis_url=config.redis_url if config.use_celery else None,
        )

    def _ctx():
        proj = active_project.get() if active_project is not None else None
        usr = current_user() if current_user is not None else None
        return proj, usr

    # Paths outside the project (the bundled Mar Menor sample, a tutorial
    # context) cannot be pushed into a dropdown with ui.update_select -- a
    # value that is not one of the options is a silent no-op, and the select
    # may not exist yet. The sample/tutorial effects set these (abs_path,
    # label) pairs instead; the picker renders read them, preselect the path
    # and, for the STR file, inject it as an extra option.
    preselect_input_file: reactive.Value[tuple[str, str] | None] = reactive.value(None)
    preselect_working_dir: reactive.Value[tuple[str, str] | None] = reactive.value(None)
    # Last-seen project id: a switch to a *different* project drops the
    # sample/tutorial preselects so project A's files never leak into B's
    # dropdowns. None -> A ("first arrival") keeps them, so a sample picked
    # before opening a project stays selected.
    last_project_id: reactive.Value[int | None] = reactive.value(_UNSET)

    @reactive.effect
    def _drop_preselects_on_project_switch():
        if active_project is None:
            return
        proj = active_project.get()
        pid = proj.get("id") if proj is not None else None
        with reactive.isolate():
            prev = last_project_id.get()
        last_project_id.set(pid)
        if prev is not _UNSET and pid != prev:
            # Any project change (including opening or closing one) drops a
            # sample/tutorial preselect so it never leaks into another
            # project's dropdown.
            preselect_input_file.set(None)
            preselect_working_dir.set(None)

    @render.ui
    def input_file_picker():
        pre = preselect_input_file.get()
        proj, usr = _ctx()
        return project_file_select(
            "input_file",
            "Input STR File",
            (".str",),
            proj=proj,
            user=usr,
            config=config,
            selected=pre[0] if pre else default_project_file(proj, "str"),
            extra={pre[0]: pre[1]} if pre else None,
        )

    @render.ui
    def working_dir_picker():
        # A preselect outside the project (the sample dir) is injected as an
        # extra option, exactly like the sample STR in input_file_picker.
        pre = preselect_working_dir.get()
        proj, usr = _ctx()
        return project_dir_select(
            "working_dir",
            "Working Directory",
            proj=proj,
            user=usr,
            config=config,
            selected=pre[0] if pre else None,
            extra={pre[0]: pre[1]} if pre else None,
        )

    @render.ui
    def wf_input_str_picker():
        proj, usr = _ctx()
        return project_file_select(
            "wf_input_str",
            "Input STR File",
            (".str",),
            proj=proj,
            user=usr,
            config=config,
            selected=default_project_file(proj, "str"),
        )

    @render.ui
    def wf_input_grd_picker():
        # Reads the template, not its own value (re-rendering rule): the
        # picker exists only for templates whose steps use {input_grd}.
        try:
            key = input.wf_template()
        except Exception:
            logger.debug("Workflow template selection unavailable")
            key = None
        if key is not None and not template_uses_input_grd(key):
            if WorkflowEngine.list_templates().get(key, {}).get("grid_from_str"):
                return ui.p(
                    "The grid is the one the STR's $title names; the pipeline rewrites its .bas.",
                    class_="text-muted small",
                )
            return None
        proj, usr = _ctx()
        return project_file_select(
            "wf_input_grd",
            "Input GRD File",
            (".grd",),
            proj=proj,
            user=usr,
            config=config,
            selected=default_project_file(proj, "grd"),
        )

    @render.ui
    def wf_working_dir_picker():
        proj, usr = _ctx()
        return project_dir_select(
            "wf_working_dir",
            "Working Directory",
            proj=proj,
            user=usr,
            config=config,
        )

    # Auto-fill from tutorial navigation (the tutorial's work_dir is the
    # project's, so these normally resolve to listed options).
    @reactive.effect
    def _on_tutorial_context():
        if tutorial_context is None:
            return
        ctx = tutorial_context.get()
        if ctx is None or ctx.get("target_tab") != "Run":
            return
        str_path = Path(ctx["work_dir"]) / ctx["str_file"]
        preselect_input_file.set((str(str_path), f"Tutorial: {ctx['str_file']}"))
        preselect_working_dir.set(
            (str(ctx["work_dir"]), f"Tutorial: {Path(ctx['work_dir']).name}/")
        )
        ui.update_select("tool_select", selected="shyfem")
        tutorial_context.set(None)

    # Load sample data handler
    @reactive.effect
    @reactive.event(input.load_sample_btn)
    def _load_sample_data():
        str_path = config.testcases_dir / "mar_menor" / "mm_hyd_03.str"
        work_dir = config.testcases_dir / "mar_menor"
        if not str_path.exists():
            ui.notification_show(f"Sample STR not found: {str_path}", type="error", duration=6)
            return
        preselect_input_file.set((str(str_path), f"Sample: {str_path.name}"))
        preselect_working_dir.set((str(work_dir), f"Sample: {work_dir.name}/"))
        ui.update_select("tool_select", selected="shyfem")
        ui.notification_show(
            "Sample loaded: mm_hyd_03.str ready to run (~3s serial)",
            type="message",
            duration=4,
        )

    @render.ui
    def shyfem_options():
        """Render MPI + solver options only when shyfem is selected."""
        tool = input.tool_select()
        if tool != "shyfem":
            return ui.span()

        # The MPI checkbox renders unconditionally here; the conditional
        # process-count input lives in its own output (mpi_np_control).
        # Reading input.mpi_enabled() in THIS render would re-create the
        # checkbox on every toggle, resetting its client-side state and
        # flapping the toggle so the count input never stabilizes.
        return ui.div(
            ui.h6("MPI Options"),
            ui.input_checkbox("mpi_enabled", "Enable MPI", value=False),
            ui.output_ui("mpi_np_control"),
            ui.hr(),
            ui.h6("Solver Options"),
            ui.input_select(
                "solver_select",
                "Solver",
                choices={
                    "sparskit": "Direct Solver (SPARSKIT)",
                    "petsc": "Iterative Solver (PETSc)",
                },
                selected="sparskit",
            ),
            ui.output_ui("solver_hint"),
        )

    @render.ui
    def mpi_np_control():
        """Show the process-count input only when MPI is enabled."""
        try:
            enabled = bool(input.mpi_enabled())
        except Exception:
            return ui.span()
        if not enabled:
            return ui.span()
        return ui.input_numeric(
            "mpi_np",
            "Number of Processes",
            value=config.mpi_default_np,
            min=MPI_PROCESSES[0],
            max=MPI_PROCESSES[1],
        )

    @render.ui
    def solver_hint():
        """Show solver recommendation and availability hint."""
        # Check PETSc availability
        petsc_available = config.shyfem_dir and ShyfemWrapper(
            config.shyfem_dir
        ).check_solver_available("petsc")

        # Detect mesh size from input file. Confine both paths to the user's
        # sandbox (cross-user .str/.grd read IDOR — review H1); a path outside
        # it simply yields no hint rather than reading another user's files.
        input_file = input.input_file()
        working_dir = input.working_dir()
        num_nodes = None
        if input_file and working_dir:
            _usr = current_user() if current_user is not None else None
            try:
                safe_input = config.confine_path(input_file, _usr, must_exist=True)
                safe_workdir = config.confine_path(working_dir, _usr, must_exist=True)
                num_nodes = detect_mesh_node_count(str(safe_input), str(safe_workdir))
            except (ValueError, FileNotFoundError):
                num_nodes = None

        rec = get_solver_recommendation(num_nodes, config.solver_node_threshold)
        parts = []

        if not petsc_available:
            parts.append(
                ui.p(
                    "PETSc solver not installed. Build with: ",
                    ui.code("make petsc"),
                    class_="text-warning small mb-1",
                )
            )

        if rec["hint"]:
            parts.append(ui.p(rec["hint"], class_="text-muted small mb-0"))

        return ui.div(*parts) if parts else ui.div()

    @render.ui
    def restart_section():
        """Render restart dropdown only when shyfem is selected."""
        tool = input.tool_select()
        if tool != "shyfem":
            return ui.span()

        # Build choices from completed shyfem jobs that have .rst files.
        # compute_restart_choices is the SAME function _submit_job uses to
        # re-validate a submitted restart_from server-side (N42 IDOR
        # follow-up) -- sharing it means the dropdown and the allowlist can
        # never silently drift apart.
        choices: dict[str, str] = {"": "Fresh start (no restart)"}
        choices.update(restart_choices.get())
        # A rebuilt select would fall back to its first option; keep the pick.
        with reactive.isolate():
            try:
                current = input.restart_from()
            except Exception:
                current = ""
            try:
                until = input.restart_until()
            except Exception:
                until = ""
        selected = current if current in choices else ""

        return ui.div(
            ui.hr(),
            ui.h6("Restart"),
            ui.input_select(
                "restart_from",
                "Continue from job",
                choices=choices,
                selected=selected,
            ),
            ui.input_text(
                "restart_until",
                "Continue until",
                value=until,
                placeholder="e.g. 2002-01-01 (needed when continuing)",
            ),
            ui.output_ui("restart_info"),
        )

    @render.ui
    async def restart_info():
        """Show selected restart file path.

        Final security review, Finding 2: this used to stat() whatever
        path input.restart_from() held with NO allowlist -- a filesystem-
        wide existence/size oracle over anything the shiny worker process
        can stat (restart_from is client-controlled; a spoofed WS value
        could probe arbitrary paths). Gate on restart_info_text, which
        checks the SAME server-recomputed allowlist _submit_job uses
        (restart_selection_denied_reason + _list_scoped_jobs) before ever
        touching the filesystem, and render nothing for a denied value.
        Fail-closed: an unresolved identity makes _list_scoped_jobs return
        an empty list, so everything is denied.
        """
        try:
            rst = input.restart_from()
        except Exception:
            return ui.span()

        allowed_jobs = await _list_scoped_jobs()
        text = restart_info_text(rst, allowed_jobs)
        if text is None:
            return ui.span()

        css_class = "text-warning" if text.startswith("Warning") else "text-muted"
        return ui.p(text, class_=f"{css_class} small mb-0")

    # State
    active_jobs_data = reactive.value([])
    # The ids in active_jobs_data, as a plain set the push handler can read
    # without a reactive context.
    _shown_active_ids: set[str] = set()
    all_jobs_data = reactive.value([])
    # The restart choices alone, set only when they change, so the restart
    # select is not rebuilt on every progress update (J-07).
    restart_choices: reactive.Value[dict[str, str]] = reactive.value({})
    _restart_key: list[tuple | None] = [None]
    selected_job_id = reactive.value(None)
    selected_job = reactive.value(None)
    log_content = reactive.value("")
    next_step_html = reactive.value(None)

    # Initialize log viewer with auto-refresh callback
    async def _refresh_log():
        job = selected_job.get()
        if job is None:
            return
        # IDOR fix: gate this auto-poll log path too, for parity with
        # _view_job_log (defense-in-depth if the selected_job data flow changes).
        from shyfem_ui.services.access_control import job_read_denied_reason

        _denied = job_read_denied_reason(
            job_user_id=job.metadata.get("user_id"),
            job_project_id=job.metadata.get("project_id"),
            user=current_user() if current_user is not None else None,
        )
        if _denied:
            log_content.set(_denied)
            return
        try:
            stdout = await job_queue.get_output(job.id, "stdout", tail=500)
            stderr = await job_queue.get_output(job.id, "stderr", tail=100)
            log_content.set(f"=== STDOUT ===\n{stdout}\n\n=== STDERR ===\n{stderr}")
        except Exception as e:
            log_content.set(f"Error fetching log: {e}")

    from shyfem_ui.config import get_config

    log_viewer_server(
        "job_log",
        log_content,
        on_refresh=_refresh_log,
        refresh_interval=get_config().log_refresh_interval,
    )

    # Single unified poll loop: refresh every 2s while jobs or workflows are
    # active. CAUTION: this effect both READS reactive values (active_jobs_data
    # here, selected_job via _refresh_log) and WRITES them (via
    # _update_job_lists). reactive.Value.set() compares by identity, so every
    # write of a freshly-built-but-equal list would self-invalidate the effect
    # and spin the flush loop at 100% CPU, freezing every output in the
    # session before the first flush ever completes. _update_job_lists
    # therefore skips set() when content is unchanged, and the tick bump below
    # isolates its own read.
    _push = push_supported(session, job_queue)
    if _push:
        # Push (Shiny 1.9): the queue publishes every job change; this
        # session is woken once idle with the batch. The handler only bumps
        # reactive values (an idle run is synchronous and has no reactive
        # context); the effect below does the async listing and refreshes
        # the selected job's log tail while that job runs.
        _job_event_tick = reactive.value(0)

        def _on_job_events(events) -> None:
            # Progress of a job this page does not show is no reason to relist.
            # A plain mirror, not active_jobs_data.get(): an isolated read of a
            # reactive in every batch leaves a dead context behind each time.
            if not any(e.kind == "status" or e.job_id in _shown_active_ids for e in events):
                return
            with reactive.isolate():
                _job_event_tick.set(_job_event_tick.get() + 1)

        subscribe_session_to_job_events(session, job_queue, _on_job_events, key="run")

        @reactive.effect
        async def _refresh_on_job_events():
            _job_event_tick.get()  # once at start, then on every batch
            try:
                await _refresh_jobs()
                job = selected_job.get()
                if job is not None and job.is_active:
                    # Same shape as the legacy poll: _update_job_lists writes
                    # selected_job only when its content changed.
                    await _refresh_log()
            except Exception:
                logger.warning("Job refresh after events failed; retrying in 5 s", exc_info=True)
                reactive.invalidate_later(5)

    if not _push:

        @reactive.effect
        async def _auto_refresh():
            try:
                active = active_jobs_data.get()
                wf_id = active_workflow_id.get()
                wf_active = False
                if wf_id:
                    wf = workflow_engine.get_workflow(wf_id)
                    wf_active = wf.is_active if wf else False

                if active or wf_active:
                    reactive.invalidate_later(2)
                    with reactive.isolate():
                        _refresh_tick.set(_refresh_tick.get() + 1)
                await _refresh_jobs()
                await _refresh_log()
            except Exception:
                logger.debug("Auto-refresh poll failed, retrying in 5s", exc_info=True)
                reactive.invalidate_later(5)

    @reactive.effect
    @reactive.event(input.refresh_btn)
    async def _manual_refresh():
        try:
            await _refresh_jobs()
        except Exception as e:
            ui.notification_show(f"Refresh failed: {e}", type="error", duration=6)

    def _show_all_requested() -> bool:
        # The "All jobs" switch renders only once the Run page is shown
        # (render.ui outputs stay suspended while hidden), so reading it
        # raises SilentException for sessions that never open Run. Treat
        # "not rendered yet" as the fail-closed default (own jobs only)
        # instead of letting the exception abort the whole poll cycle.
        # Shared by the job and the workflow listings.
        from shiny.types import SilentException

        try:
            return bool(input.show_all_run_jobs())
        except SilentException:
            return False

    async def _list_scoped_jobs() -> list[JobInfo]:
        """Jobs visible to the current identity, server-side (F17).

        Thin wrapper around the shared run_logic.list_scoped_jobs (F17
        completion) -- also used by pages/home.py, pages/compare.py and
        app.py's cross-page notification poll, so every listing site scopes
        the SAME way: by the server-validated user identity (never
        session_id, which is ephemeral per-WS-connection and does not track
        ownership across reconnects/tabs). Fail-closed: an unresolved
        identity in server mode sees no jobs rather than falling through to
        an unfiltered list.

        Shared by _refresh_jobs (job lists/dashboard rendering) and
        _submit_job's restart_from allowlist check (N42 IDOR follow-up) so
        both always agree on which jobs -- and therefore which .rst restart
        files -- this identity may see. Recomputing this at submit time
        (rather than trusting the possibly-stale all_jobs_data reactive
        value) is deliberate: the allowlist must reflect a fresh
        server-side query, not client-cached state.
        """

        show_all_fn = _show_all_requested if _is_server_mode else None
        return await list_scoped_jobs(
            job_queue, _is_server_mode, current_user, show_all_fn=show_all_fn, limit=50
        )

    async def _refresh_jobs():
        """Refresh the reactive job-list state used by dashboard/history/
        restart_section rendering. See _list_scoped_jobs for the scoping
        rules."""
        jobs = await _list_scoped_jobs()
        _update_job_lists(jobs)

    def _update_job_lists(jobs: list[JobInfo]):
        # Apply any buffered progress updates from callbacks
        for job in jobs:
            if job.id in _latest_progress:
                job.progress, job.progress_message = _latest_progress[job.id]

        # Skip set() when content is unchanged. This runs inside _auto_refresh,
        # which READS active_jobs_data and selected_job; Value.set() compares
        # by identity, so unconditionally setting a fresh (but equal) list
        # every poll would self-invalidate that effect into an infinite flush
        # loop that freezes the whole session (blank About/Changelog pages,
        # worker at 100% CPU). JobInfo is a dataclass, so == compares fields.
        with reactive.isolate():
            prev_all = all_jobs_data.get()
            prev_active = active_jobs_data.get()
            prev_selected = selected_job.get()
            prev_restart = restart_choices.get()

        if jobs != prev_all:
            all_jobs_data.set(jobs)
        # compute_restart_choices lists each job's folder, so only redo it
        # when the set of finished shyfem runs changes, not on every poll.
        key = tuple(
            (j.id, j.working_dir)
            for j in jobs
            if j.tool_name == "shyfem" and j.status == JobStatus.COMPLETED
        )
        if key != _restart_key[0]:
            _restart_key[0] = key
            restart = compute_restart_choices(jobs)
            if restart != prev_restart:
                restart_choices.set(restart)
        active = [j for j in jobs if j.is_active]
        if active != prev_active:
            active_jobs_data.set(active)
            _shown_active_ids.clear()
            _shown_active_ids.update(j.id for j in active)
        # A job that left the active set has written its outputs: tell the
        # file pickers on other pages (Post-process, Visualize) to relist.
        finished = {j.id for j in prev_active} - {j.id for j in active}
        if finished and project_files_rev is not None:
            with reactive.isolate():
                rev = project_files_rev.get()
            project_files_rev.set(rev + 1)

        # Update selected job if exists
        if selected_job_id.get():
            for job in jobs:
                if job.id == selected_job_id.get():
                    if job != prev_selected:
                        selected_job.set(job)
                    break

    @reactive.effect
    @reactive.event(input.submit_btn)
    async def _submit_job():
        from shyfem_ui.services.access_control import editor_denied_reason

        _usr = current_user() if current_user is not None else None

        # Access check: require editor role on active project. Fail-closed in
        # server mode — a None project (no active project) or unresolved
        # identity is denied. The guard must run unconditionally; nesting it
        # inside `if active_project is not None` would skip it when no project
        # is active and let the mutation run unguarded. editor_denied_reason
        # also enforces the tutorial read-only policy centrally (tutorial
        # accounts are denied any editor-level write).
        _proj = active_project.get() if active_project is not None else None
        _denied = editor_denied_reason(
            _proj["id"] if _proj is not None else None, _usr, min_role="editor"
        )
        if _denied:
            ui.notification_show(_denied, type="error", duration=6)
            return

        # The select and the number box limit what the browser offers, not
        # what a client can send: check both before anything is read or
        # written (SEC-4). The count box exists only while MPI is on.
        tool = input.tool_select()
        problem = choice_problem(tool, RUN_TOOL_CHOICES)
        if problem:
            logger.warning("Run page: refused tool %.80r", tool)
            ui.notification_show(problem, type="error", duration=6)
            return
        mpi_enabled = tool == "shyfem" and bool(input.mpi_enabled())
        mpi_np = input.mpi_np() if mpi_enabled else 1
        problem = (
            count_problem(mpi_np, "Number of Processes", MPI_PROCESSES) if mpi_enabled else None
        )
        if problem:
            ui.notification_show(problem, type="error", duration=6)
            return

        job_name = input.job_name()
        input_file = input.input_file()
        working_dir = input.working_dir()
        # A text box or a file picker sends text; anything else comes from a
        # client that sets the value itself and raised in Path() (SEC-3).
        problem = (
            text_problem(job_name, "Job Name")
            or text_problem(input_file, "Input STR File")
            or text_problem(working_dir, "Working Directory")
        )
        if problem:
            logger.warning("Run page: refused a value: %s", problem)
            ui.notification_show(problem, type="error", duration=6)
            return
        name = job_name or f"job_{datetime.now().strftime('%Y%m%d_%H%M%S')}"

        if not input_file:
            ui.notification_show("Input file is required", type="error", duration=6)
            return

        try:
            validated_input = config.confine_path(input_file, _usr, must_exist=True)
        except (ValueError, FileNotFoundError) as e:
            ui.notification_show(str(e), type="error", duration=6)
            return

        # Validate STR parameters before submission
        if tool == "shyfem" and validated_input.suffix == ".str":
            try:
                parsed_str = StrParser.parse_file(validated_input)
                msgs = validate_str(parsed_str.sections)
                errors = [m for m in msgs if m.level == "error"]
                warnings = [m for m in msgs if m.level == "warning"]
                if errors:
                    for m in errors:
                        ui.notification_show(f"STR error: {m.message}", type="error", duration=8)
                    return
                for m in warnings:
                    ui.notification_show(f"STR warning: {m.message}", type="warning", duration=6)
            except Exception:
                # A file the parser cannot read at all still gets submitted
                # (the core gives the authoritative error), but silently
                # skipping the preflight hid a validator crash for months —
                # surface the skip.
                logger.warning("STR preflight validation skipped", exc_info=True)
                ui.notification_show(
                    "STR preflight validation could not run (unparseable file) — "
                    "submitting anyway; the core will report the exact error.",
                    type="warning",
                    duration=8,
                )

        if not working_dir:
            working_dir = str(validated_input.parent)

        try:
            validated_workdir = config.confine_path(working_dir, _usr, for_write=True)
        except ValueError as e:
            ui.notification_show(str(e), type="error", duration=6)
            return

        # Read all the form values + flags BEFORE delegating
        try:
            restart_from = input.restart_from() if tool == "shyfem" else None
        except Exception:
            logger.warning("Could not set restart_from file", exc_info=True)
            restart_from = None
        problem = text_problem(restart_from, "Continue from job")
        if problem:
            logger.warning("Run page: refused a value: %s", problem)
            ui.notification_show(problem, type="error", duration=6)
            return
        solver = input.solver_select() if tool == "shyfem" else "sparskit"

        # N42 IDOR follow-up: restart_from is a client-controlled input
        # value that write_restart_str below actually opens and folds into
        # the STR the SHYFEM worker executes -- a crafted WS message could
        # set it to any path, bypassing the restart_section dropdown
        # entirely (e.g. another user's .rst, disclosing their simulation
        # state). Re-validate it server-side against an allowlist freshly
        # recomputed from THIS identity's own scoped job list (the same
        # scoping restart_section's dropdown is built from) before it is
        # ever used. A bare confine_path check would be wrong here: the
        # admin "show all jobs" toggle legitimately lets an admin pick a
        # restart file outside their own sandbox, which confine_path would
        # incorrectly reject -- the allowlist check handles both cases
        # correctly.
        if restart_from:
            _allowed_jobs = await _list_scoped_jobs()
            _restart_denied = restart_selection_denied_reason(restart_from, _allowed_jobs)
            if _restart_denied:
                ui.notification_show(_restart_denied, type="error", duration=6)
                return

        # N42: apply the selected restart file to the STR SHYFEM actually
        # reads (previously it was recorded only in build_job_spec's
        # metadata and never applied, so the run silently started fresh).
        # This runs after the editor gate at the top of this handler and
        # after both confine_path validations above (validated_input,
        # validated_workdir), so the derived STR is only written once every
        # access/sandbox guard has already cleared.
        if restart_from and validated_input.suffix == ".str":
            # The date is read here, once, where it is used: after the job's
            # checks above (the date box exists only next to the job select,
            # and reading an input the browser has not sent stops the handler
            # without a message), and only for a run that has a restart STR.
            restart_until = input.restart_until()
            problem = text_problem(restart_until, "Continue until")
            if problem:
                logger.warning("Run page: refused a value: %s", problem)
                ui.notification_show(problem, type="error", duration=6)
                return
            try:
                validated_input = write_restart_str(
                    validated_input, restart_from, validated_workdir, restart_until or ""
                )
            except (FileNotFoundError, OSError, ValueError) as e:
                ui.notification_show(
                    f"Could not apply restart selection: {e}", type="error", duration=6
                )
                return

        # shypre writes its .bas next to its input: a grid outside the
        # write-checked working folder is copied in first (#348).
        try:
            validated_input = stage_tool_input(tool, validated_input, validated_workdir)
        except (ValueError, OSError) as e:
            ui.notification_show(f"Could not stage the input grid: {e}", type="error", duration=6)
            return

        # The model writes every output as <run name>.<ext> and reads the
        # basin and each file the STR names: check them for this user (after
        # the restart selection is applied), and run the server copy of the
        # bytes checked, so an edit of the STR while the job waits does not
        # reach the run.
        if tool in STR_TOOLS or validated_input.suffix == ".str":
            try:
                validated_input = checked_str_for_run(
                    validated_input,
                    validated_workdir,
                    lambda p, for_write=False: config.confine_path(p, _usr, for_write=for_write),
                )
            except (ValueError, OSError) as e:
                ui.notification_show(f"STR error: {e}", type="error", duration=10)
                return

        spec = build_job_spec(
            name=name,
            tool_name=tool,
            validated_input=validated_input,
            validated_workdir=validated_workdir,
            mpi_enabled=mpi_enabled,
            mpi_np=mpi_np,
            solver=solver,
            session_id=_session_id,
            # Owner from the WS-validated identity (_usr = current_user(), bound
            # above for the editor gate) — NOT the HTTP-scope _user_id, which is
            # None in the proxied Shiny WS and would persist owner=None, killing
            # the owner-cancel branch of job_cancel_denied_reason. Mirrors ensemble.
            user_id=_usr["id"] if _usr is not None else None,
            project_id=_proj["id"] if _proj is not None else None,
            restart_from=restart_from or None,
        )

        try:
            job_id = await job_queue.submit(spec)
            ui.notification_show(f"Job submitted: {job_id}", type="message", duration=4)
            selected_job_id.set(job_id)
            next_step_html.set(
                next_step_card(
                    title="Job submitted — what next?",
                    links=[
                        NextStepLink(
                            "Watch progress",
                            "Run",
                            "Live log + progress on this page",
                        ),
                        NextStepLink(
                            "Post-process results",
                            "Post-Process",
                            "Run shyelab on outputs once finished",
                        ),
                        NextStepLink(
                            "Visualize results",
                            "Visualize",
                            "Inspect grid + bathymetry + time series",
                        ),
                    ],
                )
            )
            await _refresh_jobs()
        except Exception as e:
            ui.notification_show(f"Failed to submit job: {e}", type="error", duration=6)

    @render.ui
    def next_step_html_out():
        """Render the contextual next-step card after job submit, or nothing."""
        return next_step_html.get() or ui.span()

    @reactive.effect
    def _reset_next_step_on_project_change():
        """Clear the next-step card when the active project changes."""
        if active_project is not None:
            active_project.get()  # establishes reactive dependency
        next_step_html.set(None)

    @render.ui
    def dashboard():
        """Live progress dashboard for all active jobs."""
        active = active_jobs_data.get()
        all_jobs = all_jobs_data.get()

        # Summary stats
        running = sum(1 for j in all_jobs if j.status == JobStatus.RUNNING)
        queued = sum(1 for j in all_jobs if j.status in (JobStatus.PENDING, JobStatus.QUEUED))
        completed = sum(1 for j in all_jobs if j.status == JobStatus.COMPLETED)
        failed = sum(1 for j in all_jobs if j.status == JobStatus.FAILED)

        stat_cards = ui.div(
            _stat_card("Running", str(running), "bg-primary"),
            _stat_card("Queued", str(queued), "bg-info"),
            _stat_card("Completed", str(completed), "bg-success"),
            _stat_card("Failed", str(failed), "bg-danger"),
            class_="d-flex gap-2 mb-3",
        )

        if not active:
            return ui.div(
                stat_cards,
                ui.p(
                    "No active jobs. Submit a new job to get started.",
                    class_="text-muted text-center mt-3",
                ),
            )

        # Build progress cards for each active job
        progress_cards = []
        for job in active:
            progress_pct = int(job.progress * 100)
            eta_str = _estimate_eta(job)

            progress_cards.append(
                ui.div(
                    ui.div(
                        ui.div(
                            ui.span(job.name, class_="fw-bold"),
                            ui.span(f"({job.tool_name})", class_="text-muted small ms-2"),
                            get_status_badge(job.status),
                            class_="d-flex align-items-center gap-2",
                        ),
                        ui.div(
                            ui.div(
                                ui.div(
                                    f"{progress_pct}%",
                                    class_="progress-bar progress-bar-striped progress-bar-animated"
                                    + (" bg-success" if progress_pct > 90 else ""),
                                    style=f"width: {max(progress_pct, 2)}%",
                                    role="progressbar",
                                ),
                                class_="progress mt-2",
                                style="height: 20px;",
                            ),
                        ),
                        ui.div(
                            ui.span(
                                job.progress_message or "Starting...",
                                class_="small text-muted",
                            ),
                            (
                                ui.span(f"ETA: {eta_str}", class_="small text-muted ms-auto")
                                if eta_str
                                else None
                            ),
                            class_="d-flex justify-content-between mt-1",
                        ),
                        ui.div(
                            ui.span(
                                f"Started: {format_datetime(job.started_at)}",
                                class_="small text-muted me-3",
                            ),
                            ui.span(f"ID: {job.id[:8]}...", class_="small text-muted"),
                            class_="mt-1",
                        ),
                        class_="card-body py-2",
                    ),
                    class_="card mb-2",
                    style="cursor: pointer;",
                )
            )

        return ui.div(
            stat_cards,
            *progress_cards,
        )

    @render.ui
    def active_jobs():
        jobs = active_jobs_data.get()
        if not jobs:
            return ui.div(
                ui.p("No active jobs", class_="text-muted text-center"),
                ui.p("Submit a new job to get started.", class_="text-center"),
            )

        # Build job selection dropdown + cards
        job_choices = {job.id: f"{job.name} ({job.tool_name})" for job in jobs}

        job_cards = []
        for job in jobs:
            progress_pct = int(job.progress * 100)
            is_selected = job.id == selected_job_id.get()

            job_cards.append(
                ui.div(
                    ui.div(
                        ui.div(
                            ui.span(job.name, class_="fw-bold"),
                            get_status_badge(job.status),
                            class_="d-flex justify-content-between",
                        ),
                        ui.div(
                            ui.div(
                                class_="progress-bar progress-bar-striped progress-bar-animated",
                                style=f"width: {progress_pct}%",
                                role="progressbar",
                            ),
                            class_="progress mt-2",
                            style="height: 10px;",
                        ),
                        ui.div(
                            ui.span(f"{progress_pct}%", class_="small text-muted"),
                            ui.span(job.progress_message or "", class_="small text-muted ms-2"),
                            class_="mt-1",
                        ),
                        class_="card-body",
                    ),
                    class_=f"card mb-2 {'border-primary' if is_selected else ''}",
                )
            )

        return ui.div(
            ui.div(
                ui.input_select(
                    "active_job_select",
                    "Select Job",
                    choices=job_choices,
                    selected=selected_job_id.get(),
                    width="100%",
                ),
                ui.div(
                    ui.input_action_button(
                        "view_active_job_btn",
                        "View Details",
                        class_="btn-sm btn-outline-primary me-2",
                    ),
                    ui.input_action_button(
                        "cancel_active_job_btn",
                        "Cancel",
                        class_="btn-sm btn-outline-danger",
                    ),
                    class_="mt-2 mb-3",
                ),
            ),
            *job_cards,
        )

    @reactive.effect
    @reactive.event(input.view_active_job_btn)
    async def _view_active_job():
        job_id = input.active_job_select()
        if job_id:
            selected_job_id.set(job_id)
            await _refresh_jobs()

    @reactive.effect
    @reactive.event(input.cancel_active_job_btn)
    async def _cancel_active_job():
        from shyfem_ui.services.access_control import job_cancel_denied_reason

        job_id = input.active_job_select()
        if not job_id:
            return
        # Authorize: only the job owner, a project editor, or an admin may
        # cancel. Fetch the job to read its server-side owner/project (the
        # job_id input is client-spoofable). Fail-closed in server mode.
        job = await job_queue.get_status(job_id)
        if job is None:
            ui.notification_show("Job not found", type="error", duration=6)
            return
        _denied = job_cancel_denied_reason(
            job_user_id=job.metadata.get("user_id"),
            job_project_id=job.metadata.get("project_id"),
            user=current_user() if current_user is not None else None,
        )
        if _denied:
            ui.notification_show(_denied, type="error", duration=6)
            return
        try:
            # Shielded: the queue marks the job cancelled, writes that to its
            # row and only then stops the tool. Shiny 1.9 cancels this effect
            # when the tab closes; cut at the write, the job was recorded as
            # cancelled while its tool ran on, and no end was announced (#411).
            success = await asyncio.shield(job_queue.cancel(job_id))
            if success:
                ui.notification_show("Job cancelled", type="message", duration=4)
            else:
                ui.notification_show("Failed to cancel job", type="error", duration=6)
            await _refresh_jobs()
        except Exception as e:
            ui.notification_show(f"Error: {e}", type="error", duration=6)

    @render.ui
    def job_history_note():
        if not any(not j.is_active for j in all_jobs_data.get()):
            return ui.p("No completed jobs", class_="text-muted text-center sf-no-completed-jobs")
        return None

    # Job History is a sortable, filterable grid. It renders ONCE (the job list
    # is read under isolate) and later changes go in through update_data, which
    # keeps the user's sort and filter; re-rendering on every job event would
    # reset them each time a job finished.
    _history_shown: list[pd.DataFrame] = []

    @render.data_frame
    def job_history():
        with reactive.isolate():
            jobs = all_jobs_data.get()
        frame = job_history_frame([j for j in jobs if not j.is_active])
        _history_shown[:] = [frame]
        return render.DataGrid(frame, filters=True, width="100%", summary=False)

    @reactive.effect
    def _update_job_history():
        try:
            frame = job_history_frame([j for j in all_jobs_data.get() if not j.is_active])
        except Exception:  # an effect error would close the session (Shiny 1.9)
            logger.warning("Job History grid update skipped", exc_info=True)
            return
        if _history_shown and _history_shown[0].equals(frame):
            return
        _history_shown[:] = [frame]

        async def _push() -> None:
            await job_history.update_data(frame)

        # After the flush, not now: update_data is a custom message, sent at
        # once, while output values go out at the END of a flush. Sent now, an
        # update made in the same flush as the grid's first render would reach
        # the browser before the grid exists and be dropped (and the dedup
        # above would then hide it until the next job change).
        session.on_flushed(_push, once=True)

    @render_widget
    def timeline_chart():
        """Plotly timeline/Gantt chart of job execution."""
        jobs = all_jobs_data.get()
        if not jobs:
            fig = go.Figure()
            fig.add_annotation(
                text="No jobs to display",
                xref="paper",
                yref="paper",
                x=0.5,
                y=0.5,
                showarrow=False,
                font_size=16,
                font_color="gray",
            )
            fig.update_layout(height=400)
            return fig

        try:
            # Build Gantt-style chart
            status_colors = {
                JobStatus.PENDING: "#6c757d",
                JobStatus.QUEUED: "#17a2b8",
                JobStatus.RUNNING: "#0d6efd",
                JobStatus.COMPLETED: "#198754",
                JobStatus.FAILED: "#dc3545",
                JobStatus.CANCELLED: "#ffc107",
            }

            fig = go.Figure()
            for _i, job in enumerate(reversed(jobs[:20])):  # Show last 20
                start = job.started_at or job.created_at
                end = job.completed_at or datetime.now()
                color = status_colors.get(job.status, "#6c757d")

                fig.add_trace(
                    go.Bar(
                        x=[(end - start).total_seconds()],
                        y=[job.name],
                        orientation="h",
                        marker_color=color,
                        text=f"{job.tool_name} - {job.status.value}",
                        textposition="inside",
                        hovertemplate=(
                            f"<b>{job.name}</b><br>"
                            f"Tool: {job.tool_name}<br>"
                            f"Status: {job.status.value}<br>"
                            f"Duration: {format_duration(job.duration)}<br>"
                            f"<extra></extra>"
                        ),
                        showlegend=False,
                    )
                )

            fig.update_layout(
                title="Job Timeline (last 20 jobs)",
                xaxis_title="Duration (seconds)",
                yaxis_title="",
                height=max(300, len(jobs[:20]) * 35 + 100),
                barmode="stack",
                showlegend=False,
            )
            return fig
        except Exception as exc:
            logger.exception("Error rendering timeline chart")
            fig = go.Figure()
            fig.add_annotation(
                text=f"Error: {exc}",
                xref="paper",
                yref="paper",
                x=0.5,
                y=0.5,
                showarrow=False,
                font_color="red",
            )
            fig.update_layout(height=400)
            return fig

    @render.ui
    def selected_job_details():
        job = selected_job.get()
        if job is None:
            return ui.p("Select a job to view details", class_="text-muted text-center")

        # IDOR fix: authorize read of this job (the "All jobs" list can surface
        # other users' jobs in server mode; reading must be gated like cancel).
        from shyfem_ui.services.access_control import job_read_denied_reason

        _denied = job_read_denied_reason(
            job_user_id=job.metadata.get("user_id"),
            job_project_id=job.metadata.get("project_id"),
            user=current_user() if current_user is not None else None,
        )
        if _denied:
            return ui.p(_denied, class_="text-danger text-center")

        eta_str = _estimate_eta(job)

        details = [
            ("Job ID", ui.code(job.id)),
            ("Name", job.name),
            ("Tool", ui.code(job.tool_name)),
            ("Status", get_status_badge(job.status)),
            ("Progress", f"{int(job.progress * 100)}%"),
            ("Working Dir", ui.code(job.working_dir, class_="small")),
            ("Created", format_datetime(job.created_at)),
        ]

        if job.started_at:
            details.append(("Started", format_datetime(job.started_at)))

        if eta_str:
            details.append(("ETA", eta_str))

        if job.completed_at:
            details.append(("Completed", format_datetime(job.completed_at)))
            details.append(("Duration", format_duration(job.duration)))

        if job.return_code is not None:
            details.append(("Return Code", str(job.return_code)))

        detail_rows = [
            ui.div(
                ui.span(label + ":", class_="fw-bold me-2", style="width: 120px;"),
                value if isinstance(value, ui.Tag) else ui.span(str(value)),
                class_="d-flex mb-1",
            )
            for label, value in details
        ]

        # Error message
        error_section = None
        if job.error_message:
            error_section = ui.div(
                ui.strong("Error:"),
                ui.pre(job.error_message, class_="text-danger small mt-1 p-2 bg-light"),
                class_="mt-3",
            )

        # Output files
        files_section = None
        if job.output_files:
            file_items = [ui.tags.li(ui.code(f, class_="small")) for f in job.output_files]
            files_section = ui.div(
                ui.strong("Output Files:"),
                ui.tags.ul(*file_items, class_="mb-0 mt-1"),
                class_="mt-3",
            )

        # Actions
        actions = ui.div(
            ui.input_action_button(
                "view_log_btn",
                "View Log",
                class_="btn-sm btn-outline-primary me-2",
            ),
            ui.input_action_button(
                "generate_report_btn",
                "Generate Report",
                class_="btn-sm btn-outline-success",
            ),
            class_="mt-3",
        )

        if job.is_active:
            actions = ui.div(
                ui.input_action_button(
                    "view_log_btn",
                    "View Log",
                    class_="btn-sm btn-outline-primary me-2",
                ),
                ui.input_action_button(
                    "generate_report_btn",
                    "Generate Report",
                    class_="btn-sm btn-outline-success me-2",
                ),
                ui.input_action_button(
                    "cancel_selected_btn",
                    "Cancel Job",
                    class_="btn-sm btn-outline-danger",
                ),
                class_="mt-3",
            )

        return ui.div(
            *detail_rows,
            error_section,
            files_section,
            actions,
        )

    @reactive.effect
    @reactive.event(input.view_log_btn)
    async def _view_job_log():
        job = selected_job.get()
        if job is None:
            return

        # IDOR fix: authorize read before serving stdout/stderr of any job.
        from shyfem_ui.services.access_control import job_read_denied_reason

        _denied = job_read_denied_reason(
            job_user_id=job.metadata.get("user_id"),
            job_project_id=job.metadata.get("project_id"),
            user=current_user() if current_user is not None else None,
        )
        if _denied:
            log_content.set(_denied)
            return

        try:
            stdout = await job_queue.get_output(job.id, "stdout", tail=500)
            stderr = await job_queue.get_output(job.id, "stderr", tail=100)

            log_text = f"=== STDOUT ===\n{stdout}\n\n=== STDERR ===\n{stderr}"
            log_content.set(log_text)
        except Exception as e:
            log_content.set(f"Error fetching log: {e}")

    @reactive.effect
    @reactive.event(input.cancel_selected_btn)
    async def _cancel_selected_job():
        from shyfem_ui.services.access_control import job_cancel_denied_reason

        job = selected_job.get()
        if job is None or not job.is_active:
            return
        # Authorize against the job's server-side owner/project (owner, project
        # editor, or admin). Fail-closed in server mode.
        _denied = job_cancel_denied_reason(
            job_user_id=job.metadata.get("user_id"),
            job_project_id=job.metadata.get("project_id"),
            user=current_user() if current_user is not None else None,
        )
        if _denied:
            ui.notification_show(_denied, type="error", duration=6)
            return
        try:
            # Shielded, as in _cancel_active_job (#411).
            success = await asyncio.shield(job_queue.cancel(job.id))
            if success:
                ui.notification_show("Job cancelled", type="message", duration=4)
            else:
                ui.notification_show("Failed to cancel job", type="error", duration=6)
            await _refresh_jobs()
        except Exception as e:
            ui.notification_show(f"Error: {e}", type="error", duration=6)

    # --- Generate Report handler ---

    @reactive.effect
    @reactive.event(input.generate_report_btn)
    def _generate_report():
        job = selected_job.get()
        if job is None:
            ui.notification_show("Select a job first", type="warning")
            return

        try:
            report_path = generate_job_report(job_info=job)
            ui.notification_show(
                f"Report generated: {report_path}",
                type="message",
                duration=8,
            )
        except Exception as e:
            ui.notification_show(f"Report generation failed: {e}", type="error", duration=6)

    # --- Workflow engine ---

    workflow_engine = WorkflowEngine(job_queue)
    active_workflow_id = reactive.value(None)
    # Bumped on every job/workflow event (push) or by the _auto_refresh poll
    # (fallback) to re-render wf_progress.
    _refresh_tick = reactive.value(0)

    if push_supported(session, job_queue):
        # This session's engine persists each workflow change on the loop;
        # the feed turns that into a re-render once the session is idle.
        def _on_workflow_events(events) -> None:
            with reactive.isolate():
                _refresh_tick.set(_refresh_tick.get() + 1)

        SessionEventFeed(session, _on_workflow_events, key=f"run-workflows:{session.id}").attach(
            workflow_engine.add_status_callback, workflow_engine.remove_status_callback
        )

    @render.ui
    def wf_template_info():
        try:
            key = input.wf_template()
        except Exception:
            logger.debug("Workflow template selection unavailable")
            return None

        tpl = workflow_engine.list_templates().get(key)
        if not tpl:
            return None

        steps_list = [
            ui.tags.li(
                ui.code(step["tool_name"]),
                ui.span(f" - {step['name']}", class_="text-muted"),
            )
            for step in tpl["steps"]
        ]

        return ui.div(
            ui.p(tpl["description"], class_="text-muted small"),
            ui.strong("Steps:"),
            ui.tags.ol(*steps_list, class_="small mb-0"),
            class_="p-2 bg-light rounded",
        )

    @reactive.effect
    @reactive.event(input.wf_launch_btn)
    async def _launch_workflow():
        # Access check: require editor role (fail-closed in server mode). A
        # workflow chains several SHYFEM tool runs, so it is as privileged as a
        # job submit and must be guarded the same way.
        from shyfem_ui.services.access_control import editor_denied_reason

        _usr = current_user() if current_user is not None else None
        _proj = active_project.get() if active_project is not None else None
        _denied = editor_denied_reason(
            _proj["id"] if _proj is not None else None, _usr, min_role="editor"
        )
        if _denied:
            ui.notification_show(_denied, type="error", duration=6)
            return

        template_key = input.wf_template()
        problem = choice_problem(template_key, WorkflowEngine.list_templates(), "workflow template")
        if problem:
            logger.warning("Run page: refused workflow template %.80r", template_key)
            ui.notification_show(problem, type="error", duration=6)
            return
        wf_name = input.wf_name() or None
        input_str = input.wf_input_str()
        working_dir = input.wf_working_dir()
        mpi_np = input.wf_mpi_np()
        # An empty box keeps each step's own count; any other value must be
        # one the box offers (SEC-4).
        if mpi_np is not None:
            problem = count_problem(mpi_np, "MPI Processes", WORKFLOW_PROCESSES)
            if problem:
                ui.notification_show(problem, type="error", duration=6)
                return

        if not working_dir:
            ui.notification_show("Working directory is required", type="error", duration=6)
            return

        try:
            validated_workdir = config.confine_path(working_dir, _usr, for_write=True)
        except ValueError as e:
            ui.notification_show(str(e), type="error", duration=6)
            return

        validated_workdir.mkdir(parents=True, exist_ok=True)

        # The STR/GRD values are substituted straight into the workflow's
        # subprocess args, so confine them to the requesting user's sandbox
        # like _submit_job does (a client can post any string as the select
        # value).
        params = {}
        try:
            if input_str:
                params["input_str"] = str(config.confine_path(input_str, _usr, must_exist=True))
            # Only for templates that use it: a hidden picker keeps its last
            # value on the server, and the full simulation takes its grid
            # from the STR (#352).
            if template_uses_input_grd(template_key):
                input_grd = input.wf_input_grd()
                if input_grd:
                    params["input_grd"] = str(config.confine_path(input_grd, _usr, must_exist=True))
        except (ValueError, FileNotFoundError) as e:
            ui.notification_show(str(e), type="error", duration=6)
            return
        # The simulation step runs the server copy of the checked STR (see
        # _submit_job). Only for templates that run it: a hidden picker keeps
        # its last value on the server.
        if "input_str" in params and template_uses_input_str(template_key):
            try:
                params["input_str"] = str(
                    checked_str_for_run(
                        Path(params["input_str"]),
                        validated_workdir,
                        lambda p, for_write=False: config.confine_path(
                            p, _usr, for_write=for_write
                        ),
                    )
                )
            except (ValueError, OSError) as e:
                ui.notification_show(f"STR error: {e}", type="error", duration=10)
                return
        if mpi_np is not None:
            params["mpi_np"] = str(mpi_np)

        try:
            wf_id = await workflow_engine.create_workflow(
                template_key=template_key,
                working_dir=validated_workdir,
                params=params,
                name=wf_name,
                user_id=_usr["id"] if _usr else None,
                project_id=_proj["id"] if _proj is not None else None,
            )
            active_workflow_id.set(wf_id)
            ui.notification_show(f"Workflow launched: {wf_id[:8]}", type="message", duration=4)
        except Exception as e:
            ui.notification_show(f"Failed to launch workflow: {e}", type="error", duration=6)

    @render.ui
    def wf_progress():
        _refresh_tick.get()  # subscribe to poll cycle for auto re-render
        wf_id = active_workflow_id.get()
        if not wf_id:
            return ui.p("Launch a workflow to see progress.", class_="text-muted small")

        wf = workflow_engine.get_workflow(wf_id)
        if not wf:
            return ui.p("Workflow not found.", class_="text-muted")

        # Re-render is triggered by the unified _auto_refresh poll loop
        # (reads active_workflow_id which changes on each refresh cycle)

        # Status badge
        status_colors = {
            WorkflowStatus.PENDING: "bg-secondary",
            WorkflowStatus.RUNNING: "bg-primary",
            WorkflowStatus.COMPLETED: "bg-success",
            WorkflowStatus.FAILED: "bg-danger",
            WorkflowStatus.CANCELLED: "bg-warning",
            WorkflowStatus.PAUSED: "bg-info",
        }
        badge_class = status_colors.get(wf.status, "bg-secondary")

        # Progress bar
        progress_pct = int(wf.progress * 100)

        # Step-by-step status
        step_items = []
        for i, step in enumerate(wf.steps):
            if i < wf.current_step_index:
                step_badge = ui.span("Done", class_="badge bg-success ms-2")
            elif i == wf.current_step_index and wf.status == WorkflowStatus.RUNNING:
                step_badge = ui.span("Running", class_="badge bg-primary ms-2")
            elif wf.status == WorkflowStatus.FAILED and i == wf.current_step_index:
                step_badge = ui.span("Failed", class_="badge bg-danger ms-2")
            else:
                step_badge = ui.span("Pending", class_="badge bg-secondary ms-2")

            step_items.append(
                ui.div(
                    ui.span(f"{i + 1}. ", class_="fw-bold"),
                    ui.code(step.tool_name),
                    ui.span(f" ({step.name})", class_="text-muted small"),
                    step_badge,
                    class_="mb-1",
                )
            )

        error_section = None
        if wf.error_message:
            error_section = ui.div(
                ui.strong("Error: ", class_="text-danger"),
                ui.span(wf.error_message, class_="text-danger small"),
                class_="mt-2",
            )

        cancel_section = None
        if wf.is_active:
            cancel_section = ui.div(
                ui.input_action_button(
                    "wf_cancel_btn",
                    "Cancel Workflow",
                    class_="btn-outline-danger btn-sm",
                ),
                class_="mt-2",
            )

        return ui.div(
            ui.h6("Active Workflow"),
            ui.div(
                ui.span(wf.name, class_="fw-bold me-2"),
                ui.span(wf.status.value.upper(), class_=f"badge {badge_class}"),
                class_="mb-2",
            ),
            ui.div(
                ui.div(
                    ui.div(
                        f"{progress_pct}%",
                        class_="progress-bar progress-bar-striped"
                        + (" progress-bar-animated" if wf.is_active else "")
                        + (" bg-success" if wf.status == WorkflowStatus.COMPLETED else ""),
                        style=f"width: {max(progress_pct, 2)}%",
                        role="progressbar",
                    ),
                    class_="progress mb-2",
                    style="height: 20px;",
                ),
            ),
            *step_items,
            error_section,
            cancel_section,
        )

    @reactive.effect
    @reactive.event(input.wf_cancel_btn)
    async def _cancel_workflow():
        # Same editor gate as launch: cancelling a workflow kills its running
        # job, so it is as privileged as submitting one (fail-closed in server
        # mode).
        from shyfem_ui.services.access_control import editor_denied_reason

        _usr = current_user() if current_user is not None else None
        _proj = active_project.get() if active_project is not None else None
        _denied = editor_denied_reason(
            _proj["id"] if _proj is not None else None, _usr, min_role="editor"
        )
        if _denied:
            ui.notification_show(_denied, type="error", duration=6)
            return

        wf_id = active_workflow_id.get()
        if not wf_id:
            return
        try:
            # Shielded: it records the workflow as cancelled and then cancels
            # the step's job (see _cancel_active_job, #411).
            ok = await asyncio.shield(workflow_engine.cancel_workflow(wf_id))
            if ok:
                ui.notification_show("Workflow cancelled", type="warning", duration=4)
            else:
                ui.notification_show("Workflow is no longer active", type="message", duration=4)
            # Nudge the panel to re-render with the final state
            active_workflow_id.set(wf_id)
        except StepJobNotStopped as e:
            # Cancelled, with no Cancel left on the panel: say where the step's
            # still-running job can be stopped.
            ui.notification_show(str(e), type="error", duration=10)
            active_workflow_id.set(wf_id)
        except Exception as e:
            ui.notification_show(f"Cancel failed: {e}", type="error", duration=6)

    @render.ui
    def wf_history():
        # Trigger re-render when workflow state changes
        active_workflow_id.get()

        from shyfem_ui.services.run_logic import list_scoped_workflows

        workflows = list_scoped_workflows(
            workflow_engine,
            _is_server_mode,
            current_user,
            show_all_fn=_show_all_requested if _is_server_mode else None,
            limit=10,
        )
        if not workflows:
            return ui.p("No workflows yet.", class_="text-muted small")

        rows = []
        for wf in workflows:
            status_colors = {
                WorkflowStatus.COMPLETED: "bg-success",
                WorkflowStatus.FAILED: "bg-danger",
                WorkflowStatus.RUNNING: "bg-primary",
                WorkflowStatus.CANCELLED: "bg-warning",
            }
            badge_class = status_colors.get(wf.status, "bg-secondary")

            rows.append(
                ui.tags.tr(
                    ui.tags.td(ui.code(wf.id[:8], class_="small")),
                    ui.tags.td(wf.name),
                    ui.tags.td(ui.span(wf.status.value, class_=f"badge {badge_class}")),
                    ui.tags.td(f"{int(wf.progress * 100)}%"),
                    ui.tags.td(format_duration(wf.duration) if wf.duration else "-"),
                )
            )

        return ui.tags.table(
            ui.tags.thead(
                ui.tags.tr(
                    ui.tags.th("ID"),
                    ui.tags.th("Name"),
                    ui.tags.th("Status"),
                    ui.tags.th("Progress"),
                    ui.tags.th("Duration"),
                ),
            ),
            ui.tags.tbody(*rows),
            class_="table table-sm table-bordered",
        )

    # Latest progress data from callbacks, polled by _auto_refresh
    _latest_progress: dict[str, tuple[float, str]] = {}

    def on_progress(job_id: str, progress: float, message: str):
        _latest_progress[job_id] = (progress, message)

    # Session ID for multi-user isolation and per-session callbacks
    _session_id = str(id(session))
    _is_server_mode = config.deployment_mode == "server"

    @render.ui
    def run_show_all_toggle_ui():
        if not _is_server_mode:
            return ui.span()  # hidden in local mode
        return ui.input_switch("show_all_run_jobs", "All jobs", value=False)

    job_queue.add_progress_callback(_session_id, on_progress)

    # Clean up callback when session ends
    @session.on_ended
    async def _cleanup_session():
        job_queue.remove_progress_callback(_session_id)

    return {
        "job_queue": job_queue,
        "selected_job": selected_job,
    }


# _stat_card and _estimate_eta moved to services/run_logic.py; re-exported above.

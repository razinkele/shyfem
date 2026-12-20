"""Ensemble / parameter sweep page - batch runs with varying parameters.

Features:
- Define parameter variations (single or multi-parameter sweeps)
- Batch submit jobs with parameter combinations
- Track ensemble progress as a group
- Aggregate results: mean, std, min/max envelope plots
"""

import asyncio
import itertools
import logging
import os
import re
import shutil
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

import plotly.graph_objects as go
from shiny import module, reactive, render, ui
from shinywidgets import output_widget

from shyfem_ui.components.job_feed import push_supported, subscribe_session_to_job_events
from shyfem_ui.components.job_status import format_datetime, format_duration, get_status_badge
from shyfem_ui.components.project_select import (
    default_project_file,
    project_dir_select,
    project_file_select,
)
from shyfem_ui.components.themed_widget import render_widget
from shyfem_ui.config import Config
from shyfem_ui.services.access_control import editor_denied_reason
from shyfem_ui.services.job_queue import JobInfo, JobQueue, JobQueueFactory, JobSpec, JobStatus
from shyfem_ui.services.parser_str import COMMON_PARAMS, StrFile, StrParser
from shyfem_ui.services.run_logic import MPI_PROCESSES, count_problem, tool_choice_problem
from shyfem_ui.services.str_paths import checked_str_for_run, core_title_line_indexes
from shyfem_ui.services.str_validator import validate_str

logger = logging.getLogger(__name__)

# The tools the Ensemble page submits; the select offers these and the
# submit handler refuses any other value (SEC-4).
ENSEMBLE_TOOL_CHOICES = {
    "shyfem": "shyfem (Simulation)",
    "shypre": "shypre (Grid Prep)",
    "shyelab": "shyelab (Post-process)",
}


@module.ui
def ensemble_ui() -> ui.Tag:
    """Ensemble / parameter sweep page UI."""
    return ui.div(
        ui.h3("Ensemble / Parameter Sweep"),
        ui.p(
            "Vary simulation parameters across multiple runs and compare results.",
            class_="text-muted",
        ),
        ui.layout_sidebar(
            ui.sidebar(
                ui.h5("Base Configuration"),
                ui.output_ui("base_str_file_picker"),
                ui.output_ui("working_dir_picker"),
                ui.input_text(
                    "ensemble_name",
                    "Ensemble Name",
                    placeholder="my_sweep",
                ),
                ui.input_select(
                    "tool_name",
                    "Tool",
                    choices=ENSEMBLE_TOOL_CHOICES,
                ),
                ui.hr(),
                # MPI options
                ui.h6("MPI Options"),
                ui.input_checkbox("mpi_enabled", "Enable MPI", value=False),
                ui.output_ui("mpi_np_control"),
                ui.hr(),
                # Sweep mode
                ui.h6("Sweep Mode"),
                ui.input_radio_buttons(
                    "sweep_mode",
                    None,
                    choices={
                        "grid": "Grid (all combinations)",
                        "zip": "Zip (parallel variations)",
                    },
                    selected="grid",
                ),
                ui.hr(),
                ui.input_action_button(
                    "preview_btn",
                    "Preview Runs",
                    class_="btn-outline-primary btn-sm w-100 mb-2",
                ),
                ui.input_action_button(
                    "submit_btn",
                    "Submit Ensemble",
                    class_="btn-primary w-100",
                ),
                width=320,
                # A form landmark (Shiny 1.9 sidebars have none by default).
                role="form",
                aria_label="Ensemble configuration",
            ),
            ui.navset_card_tab(
                ui.nav_panel(
                    "Parameters",
                    ui.output_ui("param_editor"),
                ),
                ui.nav_panel(
                    "Preview",
                    ui.output_ui("run_preview"),
                ),
                ui.nav_panel(
                    "Progress",
                    ui.output_ui("ensemble_progress"),
                ),
                ui.nav_panel(
                    "Results",
                    output_widget("results_plot"),
                ),
                ui.nav_panel(
                    "Summary",
                    ui.output_ui("ensemble_summary"),
                ),
            ),
        ),
    )


@module.server
def ensemble_server(
    input,
    output,
    session,
    config: Config,
    job_queue: JobQueue | None = None,
    active_project=None,
    tutorial_context=None,
    current_user=None,
) -> None:
    """Ensemble page server logic."""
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

    # Base STR / working directory are dropdowns over the active project;
    # option values are absolute paths, so the submit/preview handlers that
    # read ``input.base_str_file()`` / ``input.working_dir()`` and re-confine
    # them are unchanged.
    @render.ui
    def base_str_file_picker():
        proj, usr = _ctx()
        return project_file_select(
            "base_str_file",
            "Base STR File (.str)",
            (".str",),
            proj=proj,
            user=usr,
            config=config,
            selected=default_project_file(proj, "str"),
        )

    @render.ui
    def working_dir_picker():
        proj, usr = _ctx()
        # The empty default keeps the submit handler's fallback of
        # ``<base STR dir>/<ensemble name>``.
        return project_dir_select(
            "working_dir",
            "Working Directory",
            proj=proj,
            user=usr,
            config=config,
            default_label="— next to the base STR file, named after the ensemble —",
        )

    # State
    param_variations = reactive.value(
        [
            {"section": "para", "param": "", "values": ""},
        ]
    )
    preview_runs = reactive.value([])
    ensemble_state = reactive.value(None)  # {id, name, job_ids, submitted_at}
    ensemble_jobs = reactive.value([])

    # Dedup set for remove-var handlers — without this, _register_remove_var_handlers
    # would re-register a fresh _remove effect every time param_variations changed,
    # stacking listeners and causing one click to remove multiple rows.
    _remove_var_registered: set[int] = set()

    @render.ui
    def mpi_np_control():
        try:
            if input.mpi_enabled():
                return ui.input_numeric(
                    "mpi_np", "Processes", value=4, min=MPI_PROCESSES[0], max=MPI_PROCESSES[1]
                )
        except Exception:
            logger.debug("MPI input not yet available", exc_info=True)
        return ui.span()

    # ------- Parameter Editor -------

    @render.ui
    def param_editor():
        variations = param_variations.get()

        rows = []
        for i, var in enumerate(variations):
            rows.append(
                ui.div(
                    ui.div(
                        ui.input_text(
                            f"var_section_{i}",
                            "Section",
                            value=var["section"],
                            width="100%",
                        ),
                        class_="col-3",
                    ),
                    ui.div(
                        ui.input_text(
                            f"var_param_{i}",
                            "Parameter",
                            value=var["param"],
                            width="100%",
                        ),
                        class_="col-3",
                    ),
                    ui.div(
                        ui.input_text(
                            f"var_values_{i}",
                            "Values (comma-separated)",
                            value=var["values"],
                            width="100%",
                        ),
                        class_="col-5",
                    ),
                    ui.div(
                        (
                            ui.input_action_button(
                                f"remove_var_{i}",
                                "X",
                                class_="btn-sm btn-outline-danger mt-4",
                            )
                            if i > 0
                            else None
                        ),
                        class_="col-1",
                    ),
                    class_="row mb-2",
                )
            )

        return ui.div(
            ui.h5("Parameter Variations"),
            ui.p(
                "Specify which parameters to vary and their values. "
                "Use comma-separated values (e.g., 0.01, 0.02, 0.05).",
                class_="text-muted small",
            ),
            *rows,
            ui.div(
                ui.input_action_button(
                    "add_var_btn",
                    "+ Add Parameter",
                    class_="btn-sm btn-outline-secondary",
                ),
                class_="mt-2",
            ),
            ui.hr(),
            ui.h6("Quick Presets"),
            ui.div(
                ui.input_action_button(
                    "preset_friction",
                    "Friction Sweep",
                    class_="btn-sm btn-outline-info me-2",
                ),
                ui.input_action_button(
                    "preset_timestep",
                    "Timestep Sensitivity",
                    class_="btn-sm btn-outline-info me-2",
                ),
                ui.input_action_button(
                    "preset_viscosity",
                    "Viscosity Sweep",
                    class_="btn-sm btn-outline-info",
                ),
                class_="d-flex flex-wrap gap-1",
            ),
        )

    def _typed_rows() -> list[dict]:
        """The rows as the user sees them: stored rows with each typed value.

        The editor re-renders from ``param_variations``, which only holds what
        a preset or Add put there. Add and Remove must start from this, or
        every value typed into an existing row is wiped (R-07).
        """
        rows = []
        for i, var in enumerate(param_variations.get()):
            row = dict(var)
            for key in ("section", "param", "values"):
                try:
                    typed = input[f"var_{key}_{i}"]()
                except Exception:
                    logger.debug("Form field var_%s_%d unavailable, using stored value", key, i)
                    continue
                if typed is not None:
                    row[key] = typed
            rows.append(row)
        return rows

    @reactive.effect
    @reactive.event(input.add_var_btn)
    def _add_variation():
        updated = _typed_rows() + [{"section": "para", "param": "", "values": ""}]
        param_variations.set(updated)

    # Dynamic remove handlers for remove_var_{i} buttons
    @reactive.effect
    def _register_remove_var_handlers():
        variations = param_variations.get()
        for i in range(1, len(variations)):  # i=0 has no remove button
            _make_remove_var(i)

    def _make_remove_var(index: int):
        if index in _remove_var_registered:
            return
        _remove_var_registered.add(index)

        @reactive.effect
        @reactive.event(input[f"remove_var_{index}"])
        def _remove():
            current = _typed_rows()
            if index < len(current):
                current.pop(index)
                param_variations.set(current)

    @reactive.effect
    @reactive.event(input.preset_friction)
    def _preset_friction():
        param_variations.set(
            [
                {"section": "para", "param": "czdef", "values": "0.02, 0.025, 0.03, 0.035, 0.04"},
            ]
        )

    @reactive.effect
    @reactive.event(input.preset_timestep)
    def _preset_timestep():
        param_variations.set(
            [
                {"section": "para", "param": "idt", "values": "10, 30, 60, 120, 300"},
            ]
        )

    @reactive.effect
    @reactive.event(input.preset_viscosity)
    def _preset_viscosity():
        param_variations.set(
            [
                {"section": "para", "param": "ahpar", "values": "1, 5, 10, 50, 100"},
                {"section": "para", "param": "dhpar", "values": "1, 5, 10, 50, 100"},
            ]
        )

    def _read_current_variations() -> list[dict]:
        """Read the current variation values from the dynamic inputs."""
        result = []
        for row in _typed_rows():
            section, param, values_str = row["section"], row["param"], row["values"]
            if param and values_str:
                values = [v.strip() for v in values_str.split(",") if v.strip()]
                if values:
                    result.append(
                        {
                            "section": section or "para",
                            "param": param,
                            "values": values,
                        }
                    )
        return result

    def _build_combinations(variations: list[dict], mode: str) -> list[dict]:
        """Build parameter combinations from variations.

        Returns list of dicts, each mapping (section, param) -> value.
        """
        if not variations:
            return []

        if mode == "zip":
            # Parallel: zip all value lists (truncated to shortest)
            min_len = min(len(v["values"]) for v in variations)
            runs = []
            for i in range(min_len):
                combo = {}
                for var in variations:
                    combo[(var["section"], var["param"])] = var["values"][i]
                runs.append(combo)
            return runs
        else:
            # Grid: all combinations (cartesian product)
            keys = [(v["section"], v["param"]) for v in variations]
            value_lists = [v["values"] for v in variations]
            runs = []
            for combo_values in itertools.product(*value_lists):
                combo = dict(zip(keys, combo_values, strict=True))
                runs.append(combo)
            return runs

    # ------- Preview -------

    @reactive.effect
    @reactive.event(input.preview_btn)
    def _preview():
        variations = _read_current_variations()
        if not variations:
            ui.notification_show("Define at least one parameter variation", type="warning")
            preview_runs.set([])
            return

        mode = input.sweep_mode()
        combos = _build_combinations(variations, mode)

        if not combos:
            ui.notification_show("No valid parameter combinations", type="warning")
            preview_runs.set([])
            return

        if len(combos) > 200:
            ui.notification_show(
                f"Warning: {len(combos)} runs. Consider reducing parameters.",
                type="warning",
            )

        preview_runs.set(combos)

        _usr = current_user() if current_user is not None else None

        # Validate base STR if available
        base_str_path = input.base_str_file()
        if base_str_path:
            try:
                base_file = config.confine_path(base_str_path, _usr, must_exist=True)
                base_str = StrParser.parse_file(base_file)
                msgs = validate_str(base_str.sections)
                warnings = [m for m in msgs if m.level == "warning"]
                errors = [m for m in msgs if m.level == "error"]
                if errors:
                    for m in errors:
                        ui.notification_show(
                            f"Base STR error: {m.message}", type="error", duration=6
                        )
                if warnings:
                    for m in warnings:
                        ui.notification_show(
                            f"Base STR warning: {m.message}", type="warning", duration=5
                        )
            except Exception:
                pass  # base file not accessible during preview

        ui.notification_show(f"{len(combos)} runs configured", type="message", duration=4)

    @render.ui
    def run_preview():
        runs = preview_runs.get()
        if not runs:
            return ui.p(
                "Click 'Preview Runs' to see the parameter combinations.",
                class_="text-muted text-center mt-3",
            )

        # Build preview table
        if not runs:
            return ui.p("No runs to preview", class_="text-muted")

        # Get all parameter keys
        all_keys = []
        seen = set()
        for run in runs:
            for key in run:
                if key not in seen:
                    all_keys.append(key)
                    seen.add(key)

        header_cells = [ui.tags.th("#")]
        for section, param in all_keys:
            info = COMMON_PARAMS.get(section, {}).get(param)
            desc = info[0] if info else ""
            header_cells.append(
                ui.tags.th(
                    ui.div(
                        ui.code(param),
                        ui.br(),
                        ui.span(desc or f"${section}", class_="text-muted small"),
                    )
                )
            )

        rows = []
        for i, run in enumerate(runs[:50]):  # Show max 50
            cells = [ui.tags.td(str(i + 1))]
            for key in all_keys:
                val = run.get(key, "-")
                cells.append(ui.tags.td(val))
            rows.append(ui.tags.tr(*cells))

        truncation_note = None
        if len(runs) > 50:
            truncation_note = ui.p(
                f"Showing 50 of {len(runs)} runs",
                class_="text-muted small text-center",
            )

        return ui.div(
            ui.p(
                f"{len(runs)} runs total | Mode: {input.sweep_mode()}",
                class_="fw-bold",
            ),
            ui.tags.table(
                ui.tags.thead(ui.tags.tr(*header_cells)),
                ui.tags.tbody(*rows),
                class_="table table-sm table-bordered table-hover",
            ),
            truncation_note,
        )

    # ------- Submit -------

    @reactive.effect
    @reactive.event(input.submit_btn)
    async def _submit_ensemble():
        _usr = current_user() if current_user is not None else None
        _proj = active_project.get() if active_project is not None else None
        _denied = editor_denied_reason(
            _proj["id"] if _proj is not None else None, _usr, min_role="editor"
        )
        if _denied:
            ui.notification_show(_denied, type="error", duration=6)
            return

        # The select and the number box limit what the browser offers, not
        # what a client can send: check both first (SEC-4).
        tool = input.tool_name()
        problem = tool_choice_problem(tool, ENSEMBLE_TOOL_CHOICES)
        if problem:
            logger.warning("Ensemble page: refused tool %.80r", tool)
            ui.notification_show(problem, type="error", duration=6)
            return
        mpi_enabled = tool == "shyfem" and bool(input.mpi_enabled())
        mpi_np = input.mpi_np() if mpi_enabled else 1
        problem = count_problem(mpi_np, "Processes", MPI_PROCESSES) if mpi_enabled else None
        if problem:
            ui.notification_show(problem, type="error", duration=6)
            return

        base_str_path = input.base_str_file()
        working_dir_path = input.working_dir()
        name = input.ensemble_name() or f"ensemble_{datetime.now().strftime('%Y%m%d_%H%M%S')}"

        if not base_str_path:
            ui.notification_show("Base STR file is required", type="error", duration=6)
            return

        try:
            base_file = config.confine_path(base_str_path, _usr, must_exist=True)
        except (ValueError, FileNotFoundError) as e:
            ui.notification_show(str(e), type="error", duration=6)
            return

        if not working_dir_path:
            working_dir_path = str(base_file.parent / name)

        try:
            work_dir = config.confine_path(working_dir_path, _usr, for_write=True)
        except ValueError as e:
            ui.notification_show(str(e), type="error", duration=6)
            return

        variations = _read_current_variations()
        if not variations:
            ui.notification_show(
                "Define at least one parameter variation", type="error", duration=6
            )
            return
        name_problem = _variation_name_problem(variations)
        if name_problem:
            ui.notification_show(name_problem, type="error", duration=8)
            return

        mode = input.sweep_mode()
        combos = _build_combinations(variations, mode)
        if not combos:
            ui.notification_show("No valid parameter combinations", type="error", duration=6)
            return

        # Parse the base STR file
        try:
            base_str = StrParser.parse_file(base_file)
        except Exception as e:
            ui.notification_show(f"Failed to parse STR file: {e}", type="error", duration=6)
            return

        # Validate each variant before submitting
        validation_errors = 0
        for i, combo in enumerate(combos):
            variant = _apply_param_combo(base_str, combo)
            msgs = validate_str(variant.sections)
            errors = [m for m in msgs if m.level == "error"]
            if errors:
                validation_errors += 1
                combo_str = ", ".join(f"{p}={v}" for (s, p), v in combo.items())
                for m in errors:
                    ui.notification_show(
                        f"Run {i+1} ({combo_str}): {m.message}",
                        type="error",
                        duration=8,
                    )

        if validation_errors > 0:
            ui.notification_show(
                f"{validation_errors} of {len(combos)} variants have validation errors. Fix before submitting.",
                type="error",
                duration=8,
            )
            return

        ensemble_id = str(uuid.uuid4())[:8]
        job_ids = []

        work_dir_path = Path(work_dir)
        # Every member folder, each one directly inside the checked working
        # folder; everything below uses this list.
        try:
            member_dirs = _member_dirs(work_dir_path, combos)
        except ValueError as e:
            ui.notification_show(str(e), type="error", duration=10)
            return
        # Refuse before anything is created, copied or submitted: a member
        # folder that already holds files is a previous ensemble's (same name
        # or working directory), whose inputs and results this one would
        # overwrite -- while it may still be running (R-08).
        occupied = _occupied_member_dirs(member_dirs)
        if occupied:
            shown = ", ".join(d.name for d in occupied[:3])
            more = f" and {len(occupied) - 3} more" if len(occupied) > 3 else ""
            ui.notification_show(
                f"{work_dir_path} already holds runs of a previous ensemble "
                f"({shown}{more}). Choose another ensemble name or working "
                "directory, or remove those folders first.",
                type="error",
                duration=10,
            )
            return
        work_dir_path.mkdir(parents=True, exist_ok=True)

        notes: list[tuple[str, str, int]] = []

        async def _submit_all() -> None:
            # Prepares and submits every member, as one unit: shielded below,
            # because Shiny 1.9 cancels this effect when the tab closes while
            # it waits on a submit, which would strand prepared member folders
            # no job owns and a job the queue persisted but never started.
            # Messages are collected and shown afterwards, by the session.
            for i, (combo, run_dir) in enumerate(zip(combos, member_dirs, strict=True)):
                # Create a modified STR file for this run
                modified_str = _apply_param_combo(base_str, combo)

                # Create run subdirectory
                run_label = run_dir.name
                run_dir.mkdir(parents=True, exist_ok=True)

                # The member runs in run_dir, so its relative paths must point
                # back at the base folder; then check the STR as it will be run
                # (a relocated path can push a line past the core's 80 chars).
                _relocate_member_paths(modified_str, base_file.parent, run_dir)
                _copy_fixed_inputs(base_file.parent, run_dir)
                try:
                    member_msgs = validate_str(
                        StrParser.parse(StrParser.generate(modified_str)).sections
                    )
                except ValueError:
                    member_msgs = []  # serialization fails below and is reported there
                member_errors = [m.message for m in member_msgs if m.level == "error"]
                if member_errors:
                    notes.append(
                        (f"Skipped run {run_label}: {'; '.join(member_errors)}", "error", 8)
                    )
                    continue

                # Save modified STR file. A variation value the STR reader
                # cannot express (it has no escape for either quote
                # delimiter) makes serialization fail for this combo only —
                # the runs already submitted must not be stranded.
                str_filename = base_file.name
                run_str_path = run_dir / str_filename
                try:
                    StrParser.save(modified_str, run_str_path)
                except ValueError as e:
                    logger.exception("Writing STR for ensemble run %s failed", run_label)
                    notes.append((f"Skipped run {run_label}: {e}", "error", 8))
                    continue

                # The member runs the server copy of its checked STR (the run
                # name and every path it names; see run.py _submit_job).
                try:
                    run_input = checked_str_for_run(
                        run_str_path,
                        run_dir,
                        lambda p, for_write=False: config.confine_path(
                            p, _usr, for_write=for_write
                        ),
                    )
                except (ValueError, OSError) as e:
                    notes.append((f"Skipped run {run_label}: {e}", "error", 10))
                    continue

                # Submit job
                spec = JobSpec(
                    name=f"{name}/{run_label}",
                    tool_name=tool,
                    args=[str(run_input)],
                    working_dir=run_dir,
                    mpi_enabled=mpi_enabled,
                    mpi_np=mpi_np,
                    metadata={
                        "ensemble_id": ensemble_id,
                        "ensemble_name": name,
                        "run_index": i,
                        "param_combo": {f"{s}.{p}": v for (s, p), v in combo.items()},
                        # Ownership/project for cancel authorization (owner / admin /
                        # project-editor); _usr/_proj resolved at the editor gate above.
                        "user_id": _usr["id"] if _usr else None,
                        "project_id": _proj["id"] if _proj else None,
                    },
                )

                try:
                    job_id = await job_queue.submit(spec)
                    job_ids.append(job_id)
                except Exception as e:
                    notes.append((f"Failed to submit run {i}: {e}", "error", 6))

        await asyncio.shield(_submit_all())
        for msg, kind, duration in notes:
            ui.notification_show(msg, type=kind, duration=duration)

        if job_ids:
            ensemble_state.set(
                {
                    "id": ensemble_id,
                    "name": name,
                    "job_ids": job_ids,
                    "submitted_at": datetime.now(),
                    "total": len(combos),
                    "combos": combos,
                }
            )
            ui.notification_show(
                f"Submitted {len(job_ids)}/{len(combos)} ensemble runs",
                type="message",
                duration=4,
            )

    # ------- Progress Tracking -------

    _push = push_supported(session, job_queue)
    if _push:
        # Push (Shiny 1.9): re-read the members when one of them changes.
        _ensemble_tick = reactive.value(0)

        _member_ids: set[str] = set()  # plain mirror of ensemble_state's job ids

        @reactive.effect
        def _mirror_member_ids():
            state = ensemble_state.get()
            _member_ids.clear()
            _member_ids.update(state["job_ids"] if state else ())

        def _on_job_events(events) -> None:
            if any(e.job_id in _member_ids for e in events):
                with reactive.isolate():
                    _ensemble_tick.set(_ensemble_tick.get() + 1)

        subscribe_session_to_job_events(session, job_queue, _on_job_events, key="ensemble")

        @reactive.effect
        async def _load_ensemble_jobs():
            _ensemble_tick.get()
            state = ensemble_state.get()
            if not state:
                return
            try:
                jobs = []
                for jid in state["job_ids"]:
                    info = await job_queue.get_status(jid)
                    if info:
                        jobs.append(info)
                ensemble_jobs.set(jobs)
            except Exception:
                logger.warning("Ensemble status refresh failed; retrying in 5 s", exc_info=True)
                reactive.invalidate_later(5)

    if not _push:

        @reactive.effect
        async def _poll_ensemble():
            state = ensemble_state.get()
            if not state:
                return

            try:
                jobs = []
                any_active = False
                for jid in state["job_ids"]:
                    info = await job_queue.get_status(jid)
                    if info:
                        jobs.append(info)
                        if info.is_active:
                            any_active = True

                ensemble_jobs.set(jobs)

                if any_active:
                    reactive.invalidate_later(3)
            except Exception:
                logger.debug("Ensemble status poll failed, retrying in 5s", exc_info=True)
                reactive.invalidate_later(5)

    @reactive.effect
    @reactive.event(input.stop_all_btn)
    async def _stop_all_ensemble():
        state = ensemble_state.get()
        if not state:
            return
        # Authorize per-job (owner / admin / project-editor) against each job's
        # stored metadata — fail-closed in server mode. Gating on the job's own
        # project (not the live active project) means an owner can always stop
        # their own ensemble even after switching the active project.
        _usr = current_user() if current_user is not None else None
        # Every job, as one shielded unit: Shiny 1.9 cancels this effect when
        # the tab closes, and a stop cut at its first job left that job
        # recorded as cancelled with its tool running, and the others
        # untouched (#411). The message is shown afterwards, by the session.
        cancelled, denied = await asyncio.shield(
            _cancel_jobs(job_queue, state["job_ids"], user=_usr)
        )
        total = len(state["job_ids"])
        msg = f"Cancelled {cancelled} of {total} jobs"
        if denied:
            msg += f" ({denied} not authorized)"
        ui.notification_show(
            msg,
            type="message" if cancelled > 0 else "warning",
            duration=4,
        )

    @render.ui
    def ensemble_progress():
        state = ensemble_state.get()
        if not state:
            return ui.p(
                "Submit an ensemble to track progress.",
                class_="text-muted text-center mt-3",
            )

        jobs = ensemble_jobs.get()
        total = state["total"]

        # Count statuses
        completed = sum(1 for j in jobs if j.status == JobStatus.COMPLETED)
        failed = sum(1 for j in jobs if j.status == JobStatus.FAILED)
        running = sum(1 for j in jobs if j.status == JobStatus.RUNNING)
        queued = sum(1 for j in jobs if j.status in (JobStatus.PENDING, JobStatus.QUEUED))

        overall_pct = int((completed + failed) / total * 100) if total > 0 else 0

        # Build progress display
        status_bar = ui.div(
            ui.div(
                ui.div(
                    f"{overall_pct}% ({completed + failed}/{total})",
                    class_="progress-bar" + (" bg-success" if failed == 0 else " bg-warning"),
                    style=f"width: {max(overall_pct, 2)}%",
                    role="progressbar",
                ),
                class_="progress mb-3",
                style="height: 25px;",
            ),
        )

        stat_badges = ui.div(
            _badge(f"Completed: {completed}", "bg-success"),
            _badge(f"Failed: {failed}", "bg-danger") if failed > 0 else None,
            _badge(f"Running: {running}", "bg-primary") if running > 0 else None,
            _badge(f"Queued: {queued}", "bg-info") if queued > 0 else None,
            _badge(f"Total: {total}", "bg-secondary"),
            class_="d-flex gap-2 mb-3",
        )

        stop_btn = (
            ui.input_action_button(
                "stop_all_btn",
                "Stop All Jobs",
                class_="btn-danger btn-sm mb-3",
            )
            if running > 0 or queued > 0
            else None
        )

        # Per-run rows
        rows = []
        for j in jobs:
            combo_str = ""
            param_combo = j.metadata.get("param_combo", {})
            if param_combo:
                parts = [f"{k}={v}" for k, v in param_combo.items()]
                combo_str = ", ".join(parts)

            rows.append(
                ui.tags.tr(
                    ui.tags.td(str(j.metadata.get("run_index", "?")), class_="text-center"),
                    ui.tags.td(get_status_badge(j.status)),
                    ui.tags.td(f"{int(j.progress * 100)}%"),
                    ui.tags.td(ui.code(combo_str, class_="small") if combo_str else "-"),
                    ui.tags.td(format_duration(j.duration) if j.duration else "-"),
                    ui.tags.td(
                        ui.span(
                            (
                                j.error_message[:60] + "..."
                                if j.error_message and len(j.error_message) > 60
                                else j.error_message or ""
                            ),
                            class_="text-danger small",
                        )
                        if j.error_message
                        else "-"
                    ),
                )
            )

        job_table = ui.tags.table(
            ui.tags.thead(
                ui.tags.tr(
                    ui.tags.th("#", style="width: 40px;"),
                    ui.tags.th("Status"),
                    ui.tags.th("Progress"),
                    ui.tags.th("Parameters"),
                    ui.tags.th("Duration"),
                    ui.tags.th("Error"),
                ),
            ),
            ui.tags.tbody(*rows),
            class_="table table-sm table-bordered table-hover",
        )

        return ui.div(
            ui.h5(f"Ensemble: {state['name']}"),
            ui.p(
                f"ID: {state['id']} | Submitted: {format_datetime(state['submitted_at'])}",
                class_="text-muted small",
            ),
            status_bar,
            stat_badges,
            stop_btn,
            job_table,
        )

    # ------- Results -------

    @render_widget
    def results_plot():
        state = ensemble_state.get()
        jobs = ensemble_jobs.get()

        if not state or not jobs:
            fig = go.Figure()
            fig.add_annotation(
                text="Submit an ensemble and wait for results",
                xref="paper",
                yref="paper",
                x=0.5,
                y=0.5,
                showarrow=False,
                font_size=16,
                font_color="gray",
            )
            fig.update_layout(height=500)
            return fig

        completed_jobs = [j for j in jobs if j.status == JobStatus.COMPLETED]
        if not completed_jobs:
            fig = go.Figure()
            fig.add_annotation(
                text="Waiting for completed runs...",
                xref="paper",
                yref="paper",
                x=0.5,
                y=0.5,
                showarrow=False,
                font_size=16,
                font_color="gray",
            )
            fig.update_layout(height=500)
            return fig

        # Try to load time series from each completed run
        run_data = []
        for j in completed_jobs:
            ts_files = [f for f in j.output_files if f.endswith((".ts", ".ext", ".csv"))]
            if ts_files:
                data = _load_ts(Path(ts_files[0]))
                if data:
                    combo = j.metadata.get("param_combo", {})
                    label = ", ".join(f"{k}={v}" for k, v in combo.items()) or j.name
                    run_data.append({"data": data, "label": label, "job": j})

        # Count jobs whose only outputs are binary .shy (no time-series chart possible)
        shy_only_jobs = sum(
            1
            for j in completed_jobs
            if not any(f.endswith((".ts", ".ext", ".csv")) for f in j.output_files)
            and any(f.endswith(".shy") for f in j.output_files)
        )
        # Always warn when any job is shy-only — even if other runs DO have .ts data,
        # the shy-only runs are silently absent from the chart.
        if shy_only_jobs > 0:
            total = len(completed_jobs)
            detail = (
                "no time-series chart can be drawn"
                if not run_data
                else f"{shy_only_jobs}/{total} runs are missing from the chart"
            )
            ui.notification_show(
                f"{shy_only_jobs} run(s) produced .shy binary output only — "
                f"{detail}. Use the Visualize page to inspect binary output.",
                type="warning",
                duration=10,
            )

        if not run_data:
            # Fall back to duration comparison bar chart
            return _build_duration_chart(completed_jobs)

        # Build overlaid time series + envelope
        return _build_ensemble_ts_plot(run_data)

    @render.ui
    def ensemble_summary():
        state = ensemble_state.get()
        jobs = ensemble_jobs.get()

        if not state or not jobs:
            return ui.p(
                "Submit an ensemble to see a summary.",
                class_="text-muted text-center mt-3",
            )

        completed = [j for j in jobs if j.status == JobStatus.COMPLETED]
        failed = [j for j in jobs if j.status == JobStatus.FAILED]

        parts = [
            ui.h5(f"Ensemble: {state['name']}"),
            ui.p(f"{len(completed)} completed, {len(failed)} failed out of {state['total']} runs"),
        ]

        # Duration statistics
        durations = [j.duration for j in completed if j.duration is not None]
        if durations:
            avg_dur = sum(durations) / len(durations)
            min_dur = min(durations)
            max_dur = max(durations)
            parts.append(ui.hr())
            parts.append(ui.h6("Runtime Statistics"))
            parts.append(
                ui.tags.table(
                    ui.tags.tbody(
                        ui.tags.tr(ui.tags.th("Average"), ui.tags.td(format_duration(avg_dur))),
                        ui.tags.tr(ui.tags.th("Fastest"), ui.tags.td(format_duration(min_dur))),
                        ui.tags.tr(ui.tags.th("Slowest"), ui.tags.td(format_duration(max_dur))),
                        ui.tags.tr(
                            ui.tags.th("Speedup Range"),
                            ui.tags.td(f"{max_dur / min_dur:.1f}x" if min_dur > 0 else "-"),
                        ),
                    ),
                    class_="table table-sm table-bordered",
                )
            )

        # Failed runs info
        if failed:
            parts.append(ui.hr())
            parts.append(ui.h6("Failed Runs"))
            for j in failed:
                combo = j.metadata.get("param_combo", {})
                combo_str = ", ".join(f"{k}={v}" for k, v in combo.items()) or "?"
                parts.append(
                    ui.div(
                        ui.span(f"Run {j.metadata.get('run_index', '?')}: ", class_="fw-bold"),
                        ui.code(combo_str),
                        ui.br(),
                        ui.span(j.error_message or "Unknown error", class_="text-danger small"),
                        class_="mb-2",
                    )
                )

        return ui.div(*parts)

    return {}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _relocate_member_paths(str_file: StrFile, base_dir: Path, run_dir: Path) -> None:
    """Point a member STR's relative paths back at the base STR's folder (R-02).

    Members run in ``<base>/<ensemble>/<run>/`` so their outputs stay apart,
    and the core resolves a relative path against that folder: the basin
    (``$title`` line 3, ``.bas`` implied) and every file value -- forcing,
    boundary, restart -- stopped resolving and every member aborted. Each
    value that is a relative path existing next to the base STR is rewritten
    relative to ``run_dir``; absolute paths, missing files and non-path
    values are left exactly as they are.
    """
    base_dir = Path(base_dir).resolve()
    run_dir = Path(run_dir).resolve()

    def moved(value: str, *suffixes: str) -> str | None:
        v = value.strip().strip("'\"")
        if not v or Path(v).is_absolute():
            return None
        for sfx in ("", *suffixes):
            if (base_dir / (v + sfx)).exists():
                # The suffix is written out: the core takes the basin's type
                # from the text after the LAST dot, which in "../../name" is
                # inside "../" ("unknown extension").
                return os.path.relpath(base_dir / (v + sfx), run_dir)
        return None

    title = str_file.sections.get("title")
    if title is not None:
        lines = core_title_line_indexes(title.raw_lines)
        if len(lines) >= 3:
            k = lines[2]
            old = title.raw_lines[k]
            new = moved(old, ".bas")
            if new is not None:
                title.raw_lines[k] = old[: len(old) - len(old.lstrip())] + new

    for name, section in str_file.sections.items():
        if name == "title":
            continue
        for key, value in list(section.parameters.items()):
            if isinstance(value, str):
                new = moved(value)
                if new is not None:
                    # Pre-quoted: emitted verbatim, stripped again on read.
                    str_file.set_param(name, key, f"'{new}'")


# Inputs the core opens from the working folder under a fixed name, with no
# STR parameter to point elsewhere (boxes.f90: boxfile = 'boxes.txt').
_FIXED_NAME_INPUTS = ("boxes.txt",)


def _copy_fixed_inputs(base_dir: Path, run_dir: Path) -> None:
    """Copy fixed-name inputs next to a member's STR (R-02).

    A copy, not a link: a link could let a run write through into the base
    folder's file.
    """
    for name in _FIXED_NAME_INPUTS:
        src = Path(base_dir) / name
        if src.is_file():
            shutil.copy2(src, Path(run_dir) / name)


def _apply_param_combo(base_str: StrFile, combo: dict) -> StrFile:
    """Apply a parameter combination to a copy of the base STR file.

    Creates a deep-enough copy so the original is not modified.
    """
    # Re-generate and re-parse to get a clean copy
    content = StrParser.generate(base_str)
    modified = StrParser.parse(content)
    modified.file_path = base_str.file_path

    for (section, param), value in combo.items():
        modified.set_param(section, param, _try_convert(value))

    return modified


def _try_convert(value: str) -> Any:
    """Try to convert a string value to int or float."""
    try:
        return int(value)
    except ValueError:
        pass
    try:
        return float(value)
    except ValueError:
        logger.debug("Value '%s' is not numeric, keeping as string", value)
    return value


def _occupied_member_dirs(member_dirs: list[Path]) -> list[Path]:
    """The member folders that already exist and hold files. Empty or absent
    folders are free; other content of the working folder is not a conflict."""
    return [d for d in member_dirs if d.is_dir() and any(d.iterdir())]


# A section or parameter name as the STR writes it (para, bound1, czdef).
_STR_NAME = re.compile(r"[A-Za-z][A-Za-z0-9_]*")


def _variation_name_problem(variations: list[dict]) -> str | None:
    """A message for the first section or parameter that is not an STR name,
    else None. Both are typed by the user and become an STR line and part of
    the member folder's name."""
    for var in variations:
        for what in ("section", "param"):
            name = var.get(what) or ""
            if not _STR_NAME.fullmatch(name):
                kind = "Section" if what == "section" else "Parameter"
                return (
                    f"{kind} '{name}' is not an STR name: use letters, digits "
                    "and _, starting with a letter."
                )
    return None


def _member_dirs(work_dir: Path, combos: list[dict]) -> list[Path]:
    """The run folder of each member: ``work_dir/<label>``, one per combo.

    Raises ValueError when a folder would not be a folder of its own directly
    inside ``work_dir``: two members with the same label, or a label folder
    that already exists as a link (to anywhere, another member's folder too).
    """
    root = Path(work_dir).resolve()
    dirs: list[Path] = []
    seen: dict[str, int] = {}
    for i, combo in enumerate(combos):
        label = _combo_label(combo, i)
        if label in seen:
            raise ValueError(
                f"Runs {seen[label] + 1} and {i + 1} would share the folder {label}: "
                "give the values names that differ in letters or digits."
            )
        seen[label] = i
        run_dir = Path(work_dir) / label
        if run_dir.is_symlink() or run_dir.resolve().parent != root:
            raise ValueError(f"The run folder {label} is not a folder of the working folder.")
        dirs.append(run_dir)
    return dirs


def _combo_label(combo: dict, index: int) -> str:
    """Generate a short label for a parameter combination: one folder name of
    letters, digits and _."""
    if not combo:
        return f"run_{index:03d}"

    parts = []
    for (_section, param), value in combo.items():
        # Shorten: use param name + value
        parts.append(f"{param}_{value}")

    label = "_".join(parts)
    # Sanitize for directory name
    label = label.replace(".", "p").replace("-", "m").replace(" ", "_")
    label = re.sub(r"[^A-Za-z0-9_]", "_", label)
    if len(label) > 60:
        label = label[:57] + f"_{index:03d}"
    return label


def _badge(text: str, bg_class: str) -> ui.Tag:
    """Create a small badge."""
    return ui.span(text, class_=f"badge {bg_class}")


async def _cancel_jobs(
    job_queue: JobQueue,
    job_ids: list[str],
    *,
    user: dict | None = None,
    is_server_mode: bool | None = None,
    session_factory=None,
) -> tuple[int, int]:
    """Cancel the jobs the actor is authorized to cancel.

    Each job is gated per-job via ``job_cancel_denied_reason`` against the job's
    OWN stored owner/project metadata (owner / admin / project-editor),
    fail-closed in server mode — not against any live active-project state. This
    lets an owner stop their own ensemble regardless of which project is
    currently active, and never cancels a job the actor is not entitled to.

    Returns ``(cancelled, denied)`` counts.
    """
    from shyfem_ui.services.access_control import job_cancel_denied_reason

    cancelled = 0
    denied = 0
    for job_id in job_ids:
        try:
            job = await job_queue.get_status(job_id)
            if job is None:
                continue
            if (
                job_cancel_denied_reason(
                    job_user_id=job.metadata.get("user_id"),
                    job_project_id=job.metadata.get("project_id"),
                    user=user,
                    is_server_mode=is_server_mode,
                    session_factory=session_factory,
                )
                is not None
            ):
                denied += 1
                continue
            if await job_queue.cancel(job_id):
                cancelled += 1
        except Exception:
            logger.debug("Failed to cancel job %s", job_id, exc_info=True)
    return cancelled, denied


def _load_ts(path: Path) -> list[list[float]]:
    """Load time series data as list of float rows."""
    from shyfem_ui.services.timeseries_loader import load_timeseries_raw

    return load_timeseries_raw(path)


def _build_duration_chart(jobs: list[JobInfo]) -> go.Figure:
    """Build a bar chart comparing run durations."""
    fig = go.Figure()

    labels = []
    durations = []
    colors = []
    for j in jobs:
        combo = j.metadata.get("param_combo", {})
        label = ", ".join(f"{v}" for v in combo.values()) or j.name
        labels.append(label)
        durations.append(j.duration or 0)
        colors.append("#3DB8A0" if j.status == JobStatus.COMPLETED else "#E8725A")

    fig.add_trace(
        go.Bar(
            x=labels,
            y=durations,
            marker_color=colors,
            text=[format_duration(d) for d in durations],
            textposition="outside",
        )
    )

    fig.update_layout(
        title="Run Duration Comparison",
        xaxis_title="Parameter Values",
        yaxis_title="Duration (seconds)",
        height=500,
        showlegend=False,
    )
    return fig


def _build_ensemble_ts_plot(run_data: list[dict]) -> go.Figure:
    """Build overlaid time series with envelope (min/max shading)."""
    fig = go.Figure()

    # Plot individual runs
    for rd in run_data:
        data = rd["data"]
        if not data or len(data[0]) < 2:
            continue

        x = [row[0] for row in data]
        y = [row[1] for row in data]

        fig.add_trace(
            go.Scattergl(
                x=x,
                y=y,
                mode="lines",
                name=rd["label"],
                line=dict(width=1),
                opacity=0.7,
            )
        )

    # Compute and plot envelope if multiple runs with same time axis
    if len(run_data) >= 2:
        try:
            # Use the first run's x-axis as reference
            ref_x = [row[0] for row in run_data[0]["data"]]
            all_y = []
            for rd in run_data:
                y = [row[1] for row in rd["data"]]
                if len(y) == len(ref_x):
                    all_y.append(y)

            if len(all_y) >= 2:
                y_min = [min(vals) for vals in zip(*all_y, strict=True)]
                y_max = [max(vals) for vals in zip(*all_y, strict=True)]
                y_mean = [sum(vals) / len(vals) for vals in zip(*all_y, strict=True)]

                # Envelope shading
                fig.add_trace(
                    go.Scatter(
                        x=ref_x + ref_x[::-1],
                        y=y_max + y_min[::-1],
                        fill="toself",
                        fillcolor="rgba(100,100,200,0.15)",
                        line=dict(width=0),
                        name="Min/Max Envelope",
                        showlegend=True,
                        hoverinfo="skip",
                    )
                )

                # Mean line
                fig.add_trace(
                    go.Scattergl(
                        x=ref_x,
                        y=y_mean,
                        mode="lines",
                        name="Ensemble Mean",
                        line=dict(color="black", width=2, dash="dash"),
                    )
                )
        except Exception:
            logger.warning("Ensemble envelope computation failed", exc_info=True)

    fig.update_layout(
        title="Ensemble Time Series",
        xaxis_title="Time",
        yaxis_title="Value",
        height=500,
        hovermode="x unified",
        legend=dict(orientation="h", yanchor="bottom", y=1.02),
    )
    fig.update_xaxes(rangeslider_visible=True)
    return fig

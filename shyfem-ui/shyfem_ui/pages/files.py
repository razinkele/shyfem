"""Project file management page -- upload, browse, download, delete."""

import asyncio
import logging
from pathlib import Path

from shiny import module, reactive, render, ui

from shyfem_ui.components.project_select import project_rel_dir_choices, str_file_selectize
from shyfem_ui.config import Config, get_config
from shyfem_ui.services.downloads import SessionDownloads
from shyfem_ui.services.file_service import FileService

logger = logging.getLogger(__name__)

# File type badge colors
_TYPE_COLORS = {
    "grid": "bg-primary",
    "basin": "bg-info",
    "str": "bg-success",
    "forcing": "bg-warning text-dark",
    "boundary": "bg-danger",
    "initial_condition": "bg-secondary",
    "restart": "bg-dark",
    "config": "bg-light text-dark",
    "output": "bg-primary",
    "other": "bg-secondary",
}


def _format_size(size: int) -> str:
    """Format byte count as human-readable string."""
    if size < 1024:
        return f"{size} B"
    if size < 1024 * 1024:
        return f"{size / 1024:.1f} KB"
    return f"{size / 1024 / 1024:.1f} MB"


def _build_file_table_data(
    project_id: int,
    file_type: str | None = None,
) -> list[dict]:
    """Build file table rows from FileService."""
    files = FileService.list_files(project_id, file_type=file_type)
    return [
        {
            "id": f["id"],
            "filename": f["filename"],
            "file_type": f["file_type"],
            "rel_path": f["rel_path"],
            "size_str": _format_size(f["size_bytes"]),
            "size_bytes": f["size_bytes"],
            "uploaded_at": f.get("uploaded_at", ""),
        }
        for f in files
    ]


def _storage_summary(project_id: int) -> dict:
    """Get storage usage summary for a project."""
    config = get_config()
    storage = FileService.get_project_storage(project_id)
    limit_bytes = config.max_project_storage_mb * 1024 * 1024
    used = storage["used_bytes"]
    pct = round(used / limit_bytes * 100, 1) if limit_bytes > 0 else 0
    return {
        "used_bytes": used,
        "used_str": _format_size(used),
        "limit_bytes": limit_bytes,
        "limit_str": _format_size(limit_bytes),
        "file_count": storage["file_count"],
        "usage_pct": min(pct, 100),
    }


def _has_tutorial_data() -> bool:
    """Check if Mar Menor tutorial data exists on the server."""
    config = get_config()
    tutorial_dir = config.shyfem_dir / "testcases" / "examples" / "mar_menor"
    return tutorial_dir.exists()


@module.ui
def files_ui() -> ui.Tag:
    """Project files page UI."""
    return ui.div(
        ui.h3("Project Files"),
        ui.p(
            "Upload, browse, and manage data files for the active project.",
            class_="text-muted",
        ),
        # The upload inputs sit outside files_content, which re-renders on
        # every upload, filter and delete: inside it they were reset after
        # each upload and the next file went to the root (F-10).
        ui.layout_sidebar(
            ui.sidebar(
                ui.output_ui("storage_ui"),
                ui.output_ui("upload_panel"),
                ui.output_ui("seed_ui"),
                width=350,
                # A form landmark (Shiny 1.9 sidebars have none by default).
                role="form",
                aria_label="Storage and upload",
            ),
            ui.output_ui("files_content"),
        ),
    )


@module.server
def files_server(
    input,
    output,
    session,
    config: Config,
    active_project=None,
    tutorial_context=None,
    current_user=None,
) -> None:
    """Project files page server logic."""
    refresh_trigger = reactive.value(0)
    current_filter = reactive.value(None)

    # Dedup sets — handlers are registered once per file_id and persist for
    # the session. Without this, every re-render of files_content() (and
    # every click on a delete button) would stack additional listeners,
    # causing one user action to fire N times.
    _dl_registered: set[int] = set()
    _rm_registered: set[int] = set()
    downloads = SessionDownloads(session)
    # The active project's id, set only when it changes: the upload panel
    # re-renders (and so resets its inputs) on a project switch, never on a
    # fresh-but-equal project dict.
    upload_pid: reactive.Value[int | None] = reactive.value(None)

    def _active():
        return active_project.get() if active_project is not None else None

    @reactive.effect
    def _track_upload_project():
        proj = _active()
        pid = proj["id"] if proj is not None else None
        with reactive.isolate():
            if pid == upload_pid.get():
                return
        upload_pid.set(pid)

    @render.ui
    def storage_ui():
        _ = refresh_trigger.get()
        proj = _active()
        if proj is None:
            return None
        summary = _storage_summary(proj["id"])
        storage_bar = ui.div(
            ui.div(
                ui.span(
                    f"Storage: {summary['used_str']} / {summary['limit_str']}",
                    class_="small fw-bold",
                ),
                ui.span(
                    f" ({summary['file_count']} files)",
                    class_="small text-muted",
                ),
            ),
            ui.div(
                ui.div(
                    ui.div(
                        class_="progress-bar",
                        style=f"width: {summary['usage_pct']}%",
                        role="progressbar",
                    ),
                    class_="progress",
                    style="height: 8px;",
                ),
                class_="mt-1",
            ),
            class_="mb-3",
        )
        return storage_bar

    @render.ui
    def upload_panel():
        if upload_pid.get() is None:
            return None
        with reactive.isolate():
            proj = _active()
        if proj is None:
            return None
        from shyfem_ui.components.file_browser import file_browser_ui

        return ui.div(
            ui.h5("Upload File"),
            ui.input_select(
                "upload_type",
                "File Type",
                choices={
                    "": "Auto-detect",
                    "grid": "Grid (.grd)",
                    "basin": "Basin (.bas)",
                    "str": "STR (.str)",
                    "forcing": "Forcing",
                    "boundary": "Boundary",
                    "initial_condition": "Initial Condition",
                    "restart": "Restart",
                    "config": "Config (.nml)",
                    "other": "Other",
                },
            ),
            str_file_selectize(
                "upload_subdir",
                "Subdirectory (optional)",
                "",
                project_rel_dir_choices(
                    proj, current_user() if current_user is not None else None, config
                ),
                placeholder="project root; pick a folder or type a new one",
            ),
            file_browser_ui("file_upload"),
            class_="card p-3 mb-3",
        )

    @render.ui
    def seed_ui():
        _ = refresh_trigger.get()
        proj = _active()
        # Seeding refuses a project with files (F-01); the button follows that rule.
        if proj is None or not _has_tutorial_data() or FileService.has_project_files(proj["id"]):
            return None
        return ui.div(
            ui.input_action_button(
                "seed_tutorial_btn",
                "Seed Tutorial Files (Mar Menor)",
                class_="btn-outline-info btn-sm w-100",
            ),
            class_="mb-3",
        )

    @render.ui
    def files_content():
        _ = refresh_trigger.get()
        proj = _active()
        if proj is None:
            return ui.div(
                ui.p(
                    "No project selected. Go to Dashboard and select or create a project.",
                    class_="text-muted text-center p-5",
                ),
            )

        pid = proj["id"]
        ft = current_filter.get()

        # Type filter buttons
        type_buttons = []
        for label, type_val in [
            ("All", None),
            ("Grid", "grid"),
            ("Forcing", "forcing"),
            ("Boundary", "boundary"),
            ("STR", "str"),
            ("Config", "config"),
            ("Other", "other"),
        ]:
            active = "btn-primary" if ft == type_val else "btn-outline-secondary"
            type_buttons.append(
                ui.input_action_button(
                    f"filter_{label.lower()}",
                    label,
                    class_=f"btn-sm {active} me-1",
                ),
            )

        # File table
        rows_data = _build_file_table_data(pid, file_type=ft)
        if rows_data:
            table_rows = []
            for row in rows_data:
                badge_class = _TYPE_COLORS.get(row["file_type"], "bg-secondary")
                table_rows.append(
                    ui.tags.tr(
                        ui.tags.td(row["filename"]),
                        ui.tags.td(ui.span(row["file_type"], class_=f"badge {badge_class}")),
                        ui.tags.td(ui.code(row["rel_path"], class_="small")),
                        ui.tags.td(row["size_str"]),
                        ui.tags.td(
                            ui.input_action_button(
                                f"dl_{row['id']}",
                                ui.tags.i(class_="bi bi-download"),
                                class_="btn-sm btn-outline-primary me-1",
                            ),
                            ui.input_action_button(
                                f"rm_{row['id']}",
                                ui.tags.i(class_="bi bi-trash"),
                                class_="btn-sm btn-outline-danger",
                            ),
                        ),
                    )
                )

            file_table = ui.tags.table(
                ui.tags.thead(
                    ui.tags.tr(
                        ui.tags.th("Name"),
                        ui.tags.th("Type"),
                        ui.tags.th("Path"),
                        ui.tags.th("Size"),
                        ui.tags.th("Actions"),
                    )
                ),
                ui.tags.tbody(*table_rows),
                class_="table table-sm table-hover",
            )

            for row in rows_data:
                _register_download_handler(row["id"])
                _register_delete_handler(row["id"], row["filename"])
        else:
            file_table = ui.p("No files found.", class_="text-muted text-center p-4")

        return ui.div(
            ui.div(*type_buttons, class_="mb-3"),
            file_table,
        )

    # File upload handler
    from shyfem_ui.components.file_browser import (
        UploadError,
        file_browser_server,
        persist_upload,
    )

    async def _handle_upload(files):
        if not files or active_project is None:
            return
        proj = active_project.get()
        if proj is None:
            return

        # Access check: require editor role to upload (fail-closed in server mode)
        from shyfem_ui.services.access_control import editor_denied_reason

        user = current_user() if current_user is not None else None
        _denied = editor_denied_reason(proj["id"], user, min_role="editor")
        if _denied:
            ui.notification_show(_denied, type="error", duration=6)
            return

        # Read the inputs once, before the first await.
        file_type = input.upload_type() or None
        subdir = input.upload_subdir() or None
        for f in files:
            # Read, checksum and write in a thread: an upload may be 500 MB.
            try:
                result = await asyncio.to_thread(
                    persist_upload,
                    temp_path=Path(f["datapath"]),
                    filename=f["name"],
                    project_id=proj["id"],
                    file_type=file_type,
                    subdir=subdir,
                )
            except UploadError as e:
                # Say why (F-09): quota, invalid or reserved name, bad folder.
                ui.notification_show(f"Failed to upload {f['name']}: {e}", type="error", duration=8)
                continue
            if result:
                ui.notification_show(f"Uploaded: {result['filename']}", type="message", duration=4)
            else:
                ui.notification_show(f"Failed to upload: {f['name']}", type="error", duration=6)

        if subdir:
            # The panel is not redrawn after an upload, so list a folder the
            # upload just created; it stays picked.
            dirs = await asyncio.to_thread(project_rel_dir_choices, proj, user, config)
            choices = {"": ""} | {d: d for d in dirs}
            choices.setdefault(subdir, subdir)
            ui.update_selectize("upload_subdir", choices=choices, selected=subdir)
        refresh_trigger.set(refresh_trigger.get() + 1)

    file_browser_server("file_upload", on_file_selected=_handle_upload)

    # Type filter handlers
    for label, type_val in [
        ("all", None),
        ("grid", "grid"),
        ("forcing", "forcing"),
        ("boundary", "boundary"),
        ("str", "str"),
        ("config", "config"),
        ("other", "other"),
    ]:
        _register_filter_handler(label, type_val, current_filter, refresh_trigger, input)

    # Seed tutorial handler
    @reactive.effect
    @reactive.event(input.seed_tutorial_btn)
    def _seed_tutorial():
        proj = active_project.get() if active_project else None
        if proj is None:
            return
        # Access check: seeding mutates the active project — require editor.
        from shyfem_ui.services.access_control import editor_denied_reason

        _denied = editor_denied_reason(
            proj["id"],
            current_user() if current_user is not None else None,
            min_role="editor",
        )
        if _denied:
            ui.notification_show(_denied, type="error", duration=6)
            return
        try:
            FileService.seed_tutorial_files(proj["id"])
            ui.notification_show("Tutorial files seeded successfully!", type="message", duration=4)
            refresh_trigger.set(refresh_trigger.get() + 1)
        except Exception as e:
            ui.notification_show(f"Error seeding tutorial files: {e}", type="error", duration=6)

    def _register_download_handler(file_id: int):
        if file_id in _dl_registered:
            return
        _dl_registered.add(file_id)
        btn_id = f"dl_{file_id}"

        @reactive.effect
        @reactive.event(getattr(input, btn_id))
        async def _download():
            # Access check: viewer role on the file's *actual* project (not
            # active_project — defense-in-depth against crafted file_ids).
            from shyfem_ui.services.access_control import (
                _ACCESS_CHECK_FAILED_MSG,
                editor_denied_reason,
            )

            try:
                file_project_id = FileService.get_file_project_id(file_id)
            except Exception:
                # A failed read (a locked database, a missing table) must not
                # leave the effect: Shiny would close the session.
                logger.exception("Could not look up the project of file %s", file_id)
                ui.notification_show(_ACCESS_CHECK_FAILED_MSG, type="error", duration=6)
                return
            if file_project_id is None:
                ui.notification_show("File not found", type="error", duration=4)
                return
            user = current_user() if current_user is not None else None
            _denied = editor_denied_reason(file_project_id, user, min_role="viewer")
            if _denied:
                ui.notification_show(_denied, type="error", duration=6)
                return
            try:
                path = FileService.get_file_path(file_id)
                if not path.is_file():
                    ui.notification_show("File not found on disk", type="error", duration=6)
                    return
                # The browser fetches the file over HTTP: nothing is read here.
                await session.send_custom_message(
                    "download_file",
                    {"href": downloads.offer_file(path, path.name), "filename": path.name},
                )
            except Exception as e:
                ui.notification_show(f"Download error: {e}", type="error", duration=6)

    def _register_delete_handler(file_id: int, filename: str):
        if file_id in _rm_registered:
            return
        _rm_registered.add(file_id)
        rm_btn = f"rm_{file_id}"
        confirm_btn = f"confirm_rm_{file_id}"

        @reactive.effect
        @reactive.event(getattr(input, rm_btn))
        def _confirm_delete():
            m = ui.modal(
                ui.p(f"Delete '{filename}'? This cannot be undone."),
                title="Confirm Delete",
                easy_close=True,
                footer=ui.div(
                    ui.input_action_button(
                        confirm_btn,
                        "Delete",
                        class_="btn-danger",
                    ),
                    ui.modal_button("Cancel"),
                ),
            )
            ui.modal_show(m)

        @reactive.effect
        @reactive.event(getattr(input, confirm_btn))
        def _do_delete():
            # Access check: require editor role on the file's *actual* project
            # (not active_project — defense-in-depth against crafted file_ids,
            # and so the guard still runs when no project is active). Fail-closed
            # in server mode.
            from shyfem_ui.services.access_control import (
                _ACCESS_CHECK_FAILED_MSG,
                editor_denied_reason,
            )

            user = current_user() if current_user is not None else None
            try:
                file_project_id = FileService.get_file_project_id(file_id)
            except Exception:
                # A failed read (a locked database, a missing table) must not
                # leave the effect: Shiny would close the session.
                logger.exception("Could not look up the project of file %s", file_id)
                ui.notification_show(_ACCESS_CHECK_FAILED_MSG, type="error", duration=6)
                ui.modal_remove()
                return
            if file_project_id is None:
                ui.notification_show("File not found", type="error", duration=4)
                ui.modal_remove()
                return
            _denied = editor_denied_reason(file_project_id, user, min_role="editor")
            if _denied:
                ui.notification_show(_denied, type="error", duration=6)
                ui.modal_remove()
                return
            try:
                FileService.delete_file(file_id)
                ui.notification_show(f"Deleted: {filename}", type="message", duration=4)
                refresh_trigger.set(refresh_trigger.get() + 1)
            except Exception as e:
                ui.notification_show(f"Delete error: {e}", type="error", duration=6)
            ui.modal_remove()


def _register_filter_handler(label, type_val, current_filter, refresh_trigger, input) -> None:
    btn_id = f"filter_{label}"

    @reactive.effect
    @reactive.event(getattr(input, btn_id))
    def _set_filter():
        current_filter.set(type_val)
        refresh_trigger.set(refresh_trigger.get() + 1)

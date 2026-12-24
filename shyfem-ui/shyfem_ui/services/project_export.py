"""Project export, import, and clone operations."""

import asyncio
import json
import logging
import os
import posixpath
import shutil
import stat
import threading
import zipfile
import zlib
from datetime import UTC, datetime
from io import BytesIO
from pathlib import Path, PurePosixPath

from shyfem_ui.config import get_config

logger = logging.getLogger(__name__)

MANIFEST_VERSION = "1.0"

# File extensions to exclude from export (job logs)
# Job logs and the detached-job bookkeeping files (J-01) are not project data.
_EXCLUDE_EXTENSIONS = frozenset({".stdout", ".stderr", ".job", ".pid", ".exit"})
# Directory names excluded from export, with everything below them (spec §9).
# ``.boxmodel_cache`` is a derived Parquet cache that is rebuilt from the run
# output on demand, so shipping it only inflates the archive (and the export
# size cap) with bytes the importing project would regenerate anyway. Kept as
# a literal rather than imported from ``services.boxmodel_cache`` to avoid
# pulling that module (and pandas) into every export; ``file_service.py`` sets
# the same precedent for ``boxmodel_cache.CACHE_DIRNAME``.
_EXCLUDE_DIRNAMES = frozenset({".boxmodel_cache"})
# App bookkeeping kept in the work-dir root (services/project_summary.py
# SUMMARY_NAME); rewritten whenever the project is opened, so not user data.
_EXCLUDE_ROOT_FILES = frozenset({".project_summary.json"})
MAX_IMPORT_FILES = 10000
# A hard ceiling on the number of archive ENTRIES, checked before any per-member
# work. MAX_IMPORT_FILES counts only the members that survive filtering (bare
# directory entries have always been excluded; the box-model cache is excluded
# too), so on its own it does not bound the traversal check, which must run over
# every name. Without this cap an archive of millions of bare directory entries
# would keep one worker thread resolving paths for minutes. Generous enough that
# no real project trips it: MAX_IMPORT_FILES is 10 000.
MAX_IMPORT_ENTRIES = 200000
MAX_IMPORT_UNCOMPRESSED_BYTES = 2 * 1024 * 1024 * 1024
MAX_IMPORT_COMPRESSION_RATIO = 100
# Only apply the per-member ratio (zip-bomb) check to members whose UNCOMPRESSED
# size exceeds this floor. Legitimately tiny but highly compressible files (a
# weutro_box CSV deflates ~164:1; a small zero-filled grid) otherwise fail the
# app's OWN export->import round-trip with a false "suspicious ratio". The
# 2 GiB total + file-count caps still bound resource use for small members.
MIN_RATIO_CHECK_BYTES = 4 * 1024 * 1024


async def export_project(
    work_dir: Path, project_meta: dict, max_export_bytes: int | None = None
) -> BytesIO:
    """Export a project as a ZIP archive with manifest.

    Runs the CPU/disk-bound ZIP build in a worker thread (via asyncio.to_thread)
    so the Shiny event loop stays responsive while a large project is compressed.

    Args:
        work_dir: Absolute path to the project's work directory.
        project_meta: Dict with keys: name, description, grids, simulations, files.
        max_export_bytes: Cap on total uncompressed size of exported files.
            Defaults to config.max_export_bytes when not given.

    Returns:
        BytesIO containing the ZIP archive.

    Raises:
        ValueError: If the project's files exceed max_export_bytes.
    """
    if max_export_bytes is None:
        max_export_bytes = get_config().max_export_bytes
    return await asyncio.to_thread(_export_project_sync, work_dir, project_meta, max_export_bytes)


def _export_project_sync(work_dir: Path, project_meta: dict, max_export_bytes: int) -> BytesIO:
    """Synchronous ZIP-build body for export_project. Call via asyncio.to_thread,
    not directly, so the blocking compression/disk work never runs on the event
    loop thread."""
    buf = BytesIO()
    work_dir = Path(work_dir).resolve()

    # Pre-sum file sizes (and collect the filtered file list) before writing
    # any bytes to the ZIP, so an oversized project is rejected without ever
    # starting compression.
    files_to_export: list[Path] = []
    total_size = 0
    for file_path in sorted(work_dir.rglob("*")):
        if file_path.is_symlink():
            continue
        if not file_path.is_file():
            continue
        resolved = file_path.resolve()
        try:
            resolved.relative_to(work_dir)
        except ValueError:
            continue
        if file_path.suffix in _EXCLUDE_EXTENSIONS:
            continue
        # Before the size accounting, so excluded bytes never count toward
        # (or trip) the export cap.
        if _EXCLUDE_DIRNAMES.intersection(file_path.relative_to(work_dir).parts):
            continue
        total_size += file_path.stat().st_size
        if total_size > max_export_bytes:
            max_mb = max_export_bytes // (1024 * 1024)
            raise ValueError(
                f"project export exceeds {max_mb} MB limit "
                f"(work dir contains at least {total_size} bytes)"
            )
        files_to_export.append(file_path)

    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        # Write project files
        for file_path in files_to_export:
            arcname = str(file_path.relative_to(work_dir))
            zf.write(file_path, arcname)

        # Write manifest
        manifest = {
            "version": MANIFEST_VERSION,
            "exported_at": datetime.now(UTC).isoformat(),
            "project": {
                "name": project_meta["name"],
                "description": project_meta.get("description"),
            },
            "grids": project_meta.get("grids", []),
            "simulations": project_meta.get("simulations", []),
            "files": project_meta.get("files", []),
        }
        zf.writestr("manifest.json", json.dumps(manifest, indent=2))

    buf.seek(0)
    return buf


async def import_project(zip_data: BytesIO, base_dir: Path) -> dict:
    """Import a project from a ZIP archive.

    Runs the disk-bound extraction in a worker thread (via asyncio.to_thread)
    so the Shiny event loop stays responsive while a large archive is unpacked.

    Args:
        zip_data: BytesIO containing the ZIP archive.
        base_dir: Base directory where the project will be extracted.

    Returns:
        Dict with keys: name, description, work_dir (Path), grids, simulations,
        files (each {rel_path, file_type}; feed it to create_project_records).

    Raises:
        ValueError: If the archive is invalid, or zipfile cannot read it.
    """
    try:
        return await asyncio.to_thread(_import_project_sync, zip_data, base_dir)
    except (zipfile.BadZipFile, zlib.error, NotImplementedError) as e:
        # zipfile cannot read the archive: not a ZIP, damaged, or a feature it
        # does not support. It reads from memory, so its text names only the
        # archive's own members, never a server folder.
        raise ValueError(f"the archive cannot be read: {e}") from e


def _import_project_sync(zip_data: BytesIO, base_dir: Path) -> dict:
    """Synchronous extraction body for import_project. Call via
    asyncio.to_thread, not directly, so the blocking disk I/O never runs on
    the event loop thread."""
    base_dir = Path(base_dir)

    with zipfile.ZipFile(zip_data, "r") as zf:
        infos = zf.infolist()
        names = [info.filename for info in infos]
        if len(names) > MAX_IMPORT_ENTRIES:
            raise ValueError(f"archive contains too many entries (max {MAX_IMPORT_ENTRIES})")
        # Encrypted members, among those the import reads, are refused here
        # with the reason, before anything is made: reading one raises
        # RuntimeError, which the page cannot tell from any other failure.
        # (What else zipfile cannot read, such as a compression method this
        # Python lacks, raises an error import_project shows.) A member the
        # import skips unread (a job file, the cache) may be encrypted: it
        # never reaches zipfile's reader. A read by name gets the last entry
        # of a repeated name, so that is the one judged.
        for member in dict.fromkeys(names):
            if not _read_by_import(member):
                continue
            info = zf.getinfo(member)
            if info.flag_bits & 0x1:
                raise ValueError(
                    f"the archive has encrypted files ({info.filename!r}), "
                    "which cannot be imported"
                )
        if "manifest.json" not in names:
            raise ValueError("Invalid archive: missing manifest.json")
        # Our exports never write a ".." component. Refused before any check
        # reads a name, so every check sees the path that would be written:
        # ".boxmodel_cache/../big.str" passed as a cache member (exempt from
        # the limits below) yet normalises to a project file.
        for member in names:
            if ".." in member.split("/"):
                raise ValueError(f"path traversal in archive: {member!r}")
        # Cache members are dropped before the limits are computed, so a stale
        # cache cannot push a legitimate archive over the file-count or size
        # budget (spec §9). The traversal check below still runs over EVERY
        # member, so a traversal attempt disguised under the cache prefix is
        # rejected rather than silently skipped.
        cache_members = {name for name in names if _is_cache_member(name)}
        _validate_archive_limits([i for i in infos if i.filename not in cache_members])

        try:
            manifest = json.loads(zf.read("manifest.json"))
        except (json.JSONDecodeError, KeyError) as e:
            raise ValueError(f"Invalid manifest: {e}") from e

        if "version" not in manifest:
            raise ValueError("Invalid manifest: missing version")

        project_info = manifest.get("project", {})
        name = project_info.get("name", "imported_project")

        # Determine unique directory name
        project_dir = base_dir / _sanitize_dirname(name)
        if project_dir.exists():
            suffix = datetime.now().strftime("%Y%m%d_%H%M%S")
            name = f"{name}_{suffix}"
            project_dir = base_dir / _sanitize_dirname(name)

        # Check traversal against the actual extraction root, not just base_dir.
        project_dir_resolved = project_dir.resolve()
        for member in names:
            if member == "manifest.json":
                continue
            if Path(member).is_absolute():
                raise ValueError(f"path traversal in archive (absolute): {member!r}")
            target = (project_dir / member).resolve()
            try:
                target.relative_to(project_dir_resolved)
            except ValueError as e:
                raise ValueError(
                    f"path traversal in archive: {member!r} resolves outside {project_dir_resolved}"
                ) from e

        # Not exist_ok: this call must create the directory, because a failed
        # extraction below removes it.
        project_dir.mkdir(parents=True)

        try:
            # Extract files (skip manifest)
            for member in names:
                if member == "manifest.json":
                    continue
                if not _read_by_import(member):
                    # Directories; and job files, cache and bookkeeping, which get
                    # no file row, so they would sit on disk uncounted by the
                    # storage limit (F-01).
                    continue
                # Without ".." (refused above) this is the path written; "./x" and
                # "a//x" are the forms it still collapses.
                rel = PurePosixPath(posixpath.normpath(member))
                target = project_dir / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(member) as src, open(target, "wb") as dst:
                    shutil.copyfileobj(src, dst, length=1024 * 1024)
        except BaseException:
            # A corrupt member (bad CRC), an encrypted one, or a full disk
            # stops the extraction part-way. No project row will point at the
            # partial directory, so nothing could delete it later and it would
            # sit outside the storage limit (F-03): remove it here.
            shutil.rmtree(project_dir, ignore_errors=True)
            raise

    return {
        "name": name,
        "description": project_info.get("description"),
        "work_dir": project_dir,
        "grids": manifest.get("grids", []),
        "simulations": manifest.get("simulations", []),
        "files": manifest.get("files", []),
    }


def _validate_archive_limits(infos: list[zipfile.ZipInfo]) -> None:
    """Reject archives that are too large or suspiciously compressed."""
    file_infos = [info for info in infos if not info.filename.endswith("/")]
    if len(file_infos) > MAX_IMPORT_FILES:
        raise ValueError(f"archive contains too many files (max {MAX_IMPORT_FILES})")

    total_uncompressed = sum(info.file_size for info in file_infos)
    if total_uncompressed > MAX_IMPORT_UNCOMPRESSED_BYTES:
        max_mb = MAX_IMPORT_UNCOMPRESSED_BYTES // (1024 * 1024)
        raise ValueError(f"archive uncompressed size exceeds {max_mb} MB")

    for info in file_infos:
        # Skip the ratio check below the floor: a small file's high ratio is
        # harmless (bounded absolute size) and legit round-trip data trips it.
        if info.file_size < MIN_RATIO_CHECK_BYTES:
            continue
        compressed_size = max(info.compress_size, 1)
        ratio = info.file_size / compressed_size
        if ratio > MAX_IMPORT_COMPRESSION_RATIO:
            raise ValueError(f"archive member {info.filename!r} has suspicious compression ratio")


def is_project_file(rel: PurePosixPath) -> bool:
    """True for a work-dir file that is project data: one that gets a file row
    and counts against the storage limit. ``rel`` is relative to the work dir."""
    if rel.suffix in _EXCLUDE_EXTENSIONS or _EXCLUDE_DIRNAMES.intersection(rel.parts):
        return False
    return str(rel) not in _EXCLUDE_ROOT_FILES


def _read_by_import(member: str) -> bool:
    """Whether an import reads this archive member: the manifest, and each
    project file the extraction loop extracts (it asks this function)."""
    if member == "manifest.json":
        return True
    if member.endswith("/"):
        return False
    return is_project_file(PurePosixPath(posixpath.normpath(member)))


def _is_cache_member(name: str) -> bool:
    """True when an archive member lies under an excluded cache directory.

    Spec §9: import skips every member under ``.boxmodel_cache/`` so such
    files never touch disk or the size budget, forcing a rebuild from the run
    output. Exports written by this app never contain them; a hand-built
    bundle, or an archive from a version that predates the export rule, can.
    """
    return bool(_EXCLUDE_DIRNAMES.intersection(Path(name).parts))


def _sanitize_dirname(name: str) -> str:
    """Convert a project name to a safe directory name."""
    safe = "".join(c if c.isalnum() or c in "-_ " else "_" for c in name)
    return safe.strip().replace(" ", "_") or "project"


# The bytes of the clone copies running in this process, held back from the
# free disk space until each copy ends (``clone_project``).
_clone_lock = threading.Lock()
_clone_in_flight = 0


def _remove_tree(path: Path) -> None:
    """Remove a folder this process made, also when the copy gave a folder in
    it a read-only mode (copytree copies the modes). Links are not followed.
    What still cannot be removed is logged."""
    if os.path.islink(path):
        # Not the folder this process made: leave it, and its target, alone.
        logger.warning("Not removing %s: it is a link, not the clone folder", path)
        return
    shutil.rmtree(path, ignore_errors=True)
    if not os.path.lexists(path):
        return
    try:
        os.chmod(path, stat.S_IRWXU)
        for dirpath, dirnames, _files in os.walk(path):
            for d in dirnames:
                p = os.path.join(dirpath, d)
                if not os.path.islink(p):
                    os.chmod(p, stat.S_IRWXU)
    except OSError:
        pass
    shutil.rmtree(path, ignore_errors=True)
    if os.path.lexists(path):
        logger.warning("Could not remove the partial clone folder %s", path)


def clone_failure_message(exc: BaseException) -> str:
    """What the page tells the user about a failed clone. It names no server
    folder: a refusal (ValueError) says why in its own words, anything else
    points to the server log, where the details are."""
    if isinstance(exc, ValueError):
        return str(exc)
    if isinstance(exc, FileExistsError):
        return "a file or folder of the same name is in the way; please try again"
    return "the copy could not be made; the details are in the server log"


def _clone_ignore(directory, names) -> list[str]:
    """The names a clone does not copy: job logs and bookkeeping files, and the
    box-model cache (rebuilt on demand). The copy and its measurement
    (``_clone_copy_bytes``) both use this one rule."""
    return [n for n in names if Path(n).suffix in _EXCLUDE_EXTENSIONS or n in _EXCLUDE_DIRNAMES]


def _clone_files(work_dir: Path):
    """Yield (rel_path, size) for every regular file the copy takes, walked as
    ``copytree(..., ignore=_clone_ignore, symlinks=True)`` walks: skipped
    names and folders are left out, links neither followed nor counted. A
    directory that cannot be listed raises."""

    def _raise(err: OSError):
        raise err

    for dirpath, dirnames, filenames in os.walk(work_dir, onerror=_raise):
        skipped = set(_clone_ignore(dirpath, dirnames + filenames))
        dirnames[:] = [d for d in dirnames if d not in skipped]
        for name in filenames:
            if name in skipped:
                continue
            path = os.path.join(dirpath, name)
            st = os.lstat(path)
            if stat.S_ISREG(st.st_mode):
                yield PurePosixPath(Path(path).relative_to(work_dir).as_posix()), st.st_size


def _clone_copy_bytes(work_dir: Path) -> int:
    """The bytes a clone writes."""
    return sum(size for _rel, size in _clone_files(work_dir))


def _clone_counted_bytes(work_dir: Path) -> int:
    """The bytes of the clone that count against the project storage limit:
    the project files among those the copy takes, as ``create_project_records``
    counts the clone afterwards (``is_project_file``)."""
    return sum(size for rel, size in _clone_files(work_dir) if is_project_file(rel))


def clone_project(
    work_dir: Path,
    project_meta: dict,
    base_dir: Path,
    new_name: str | None = None,
    *,
    max_bytes: int | None = None,
    min_free_bytes: int = 0,
) -> dict:
    """Clone a project by copying its work directory.

    The copy is measured first. A clone whose project files exceed
    ``max_bytes`` (the project storage limit), or whose copy would leave less
    than ``min_free_bytes`` free on the disk, is refused with ValueError before
    anything is written. The box-model cache is not copied, links are copied
    as links, and a copy that fails removes the folder it made (never a folder
    that was there before).

    Args:
        work_dir: Source project's work directory.
        project_meta: Dict with keys: name, description, grids, simulations, files.
        base_dir: Base directory where the clone will be created.
        new_name: Optional name for the clone. Defaults to "Original (Copy)".
        max_bytes: The project storage limit in bytes; None checks no limit.
        min_free_bytes: The free disk space the copy must leave.

    Returns:
        Dict with keys: name, description, work_dir (Path), grids, simulations,
        files (each {rel_path, file_type}; feed it to create_project_records).
    """
    work_dir = Path(work_dir)
    base_dir = Path(base_dir)
    mb = 1024 * 1024

    counted = _clone_counted_bytes(work_dir)
    if max_bytes is not None and counted > max_bytes:
        raise ValueError(
            f"the project's files ({counted // mb} MB) exceed the project "
            f"storage limit ({max_bytes // mb} MB)"
        )
    needed = _clone_copy_bytes(work_dir)
    # The disk is asked through the nearest folder that exists: a refusal
    # must not leave a base folder it made.
    on_disk = base_dir
    while not on_disk.exists() and on_disk != on_disk.parent:
        on_disk = on_disk.parent
    global _clone_in_flight
    with _clone_lock:
        # The clones still copying in this process have not used all their
        # bytes yet: count them, or two clones at once both pass.
        free = shutil.disk_usage(on_disk).free
        if needed + min_free_bytes + _clone_in_flight > free:
            logger.warning(
                "Clone refused: needs %d B, reserve %d B, in flight %d B, free %d B",
                needed,
                min_free_bytes,
                _clone_in_flight,
                free,
            )
            raise ValueError(
                f"not enough free disk space for this copy: it needs {needed // mb} MB, "
                f"and {min_free_bytes // mb} MB of the disk must stay free"
            )
        _clone_in_flight += needed
    try:
        base_dir.mkdir(parents=True, exist_ok=True)
        name = new_name or f"{project_meta['name']} (Copy)"
        clone_dir = base_dir / _sanitize_dirname(name)
        if clone_dir.exists():
            suffix = datetime.now().strftime("%Y%m%d_%H%M%S")
            name = f"{name}_{suffix}"
            clone_dir = base_dir / _sanitize_dirname(name)

        # Made here, so that a failed copy removes only a folder of its own: a
        # name taken meanwhile raises FileExistsError before anything is copied.
        clone_dir.mkdir()

        def _is_clone_dir(directory, name) -> bool:
            if name != clone_dir.name:
                return False
            try:
                return os.path.samefile(os.path.join(directory, name), clone_dir)
            except OSError:  # e.g. a dangling link of that name: not the clone
                return False

        def _ignore(directory, names):
            # A clone made inside the source folder (local mode: the source is
            # the work folder) is not copied into itself.
            own = [n for n in names if _is_clone_dir(directory, n)]
            return _clone_ignore(directory, names) + own

        try:
            shutil.copytree(work_dir, clone_dir, ignore=_ignore, symlinks=True, dirs_exist_ok=True)
        except BaseException:
            _remove_tree(clone_dir)
            raise
    finally:
        with _clone_lock:
            _clone_in_flight -= needed

    return {
        "name": name,
        "description": project_meta.get("description"),
        "work_dir": clone_dir,
        "grids": project_meta.get("grids", []),
        "simulations": project_meta.get("simulations", []),
        "files": project_meta.get("files", []),
    }


def export_meta(ctx: dict) -> dict:
    """The project_meta that export and clone take, from load_project_context.

    Each file row is reduced to its rel_path and file_type: the type the
    user chose is what a new project cannot infer, and a row id means
    nothing in another database.
    """
    return {
        "name": ctx["name"],
        "description": ctx.get("description"),
        "grids": ctx.get("grids", []),
        "simulations": ctx.get("simulations", []),
        "files": [
            {"rel_path": f["rel_path"], "file_type": f["file_type"]} for f in ctx.get("files", [])
        ],
    }


def _type_hints(files) -> dict[str, str]:
    """rel_path -> file_type from a manifest's (untrusted) file list."""
    hints = {}
    for f in files if isinstance(files, list) else []:
        if isinstance(f, dict):
            rel, file_type = f.get("rel_path"), f.get("file_type")
            if isinstance(rel, str) and isinstance(file_type, str):
                hints[rel] = file_type
    return hints


def folder_in_use(db, work_dir: Path) -> bool:
    """Whether a project row names ``work_dir``, also when the folder is not
    on disk. A row may name it in another spelling (through a link, with a
    trailing slash): the rows that contain the folder's name are compared
    resolved."""
    from shyfem_ui.models.project import Project

    target = os.path.realpath(work_dir)
    stored = db.query(Project.work_dir).filter(
        Project.work_dir.contains(Path(work_dir).name, autoescape=True)
    )
    return any(row and os.path.realpath(row) == target for (row,) in stored)


def create_project_records(result: dict, owner_id: int | None) -> int:
    """Create the Project, Grid, Simulation and file rows for an import or clone.

    ``result`` is what import_project or clone_project returned; its files are
    already in ``result["work_dir"]``. All rows go in one transaction, which
    is rolled back (and ValueError raised) when the files exceed the project
    storage limit. Returns the new project id.

    Project names are unique across all users: when ``result["name"]`` is
    taken, the next free one is recorded ('x (Copy 2)', 'x (2)'), and
    ``result["name"]`` is set to the name recorded, which the notes show.

    A folder that another project's row names is refused (ValueError), also
    when that folder is not on disk: the copy was made there because the
    folder was missing, and two projects in one folder would each show the
    other's files to whoever it is shared with.
    """
    from shyfem_ui.db.base import db_session
    from shyfem_ui.models.project import Grid, Project, Simulation
    from shyfem_ui.services.file_service import FileService, _sum_project_bytes
    from shyfem_ui.services.project_names import free_project_name

    config = get_config()
    work_dir = Path(result["work_dir"])
    with db_session() as db:
        if folder_in_use(db, work_dir):
            raise ValueError(f"another project already uses the folder {work_dir.name!r}")
        name = free_project_name(db, result["name"])
        project = Project(
            name=name,
            description=result.get("description"),
            work_dir=str(result["work_dir"]),
            owner_id=owner_id,
        )
        db.add(project)
        db.flush()

        grid_name_to_id = {}
        for g in result.get("grids", []):
            grid = Grid(
                project_id=project.id,
                name=g["name"],
                description=g.get("description"),
                grd_file=g.get("grd_file"),
                bas_file=g.get("bas_file"),
                num_nodes=g.get("num_nodes"),
                num_elements=g.get("num_elements"),
                num_layers=g.get("num_layers"),
                min_depth=g.get("min_depth"),
                max_depth=g.get("max_depth"),
            )
            db.add(grid)
            db.flush()
            grid_name_to_id[g["name"]] = grid.id

        for s in result.get("simulations", []):
            db.add(
                Simulation(
                    project_id=project.id,
                    grid_id=grid_name_to_id.get(s.get("grid_name")),
                    name=s["name"],
                    description=s.get("description"),
                    str_file=s.get("str_file"),
                    start_time=s.get("start_time"),
                    end_time=s.get("end_time"),
                    time_step=s.get("time_step"),
                    mpi_enabled=s.get("mpi_enabled", False),
                    mpi_np=s.get("mpi_np", 1),
                )
            )

        FileService.register_existing_files(
            project.id, db=db, type_hints=_type_hints(result.get("files"))
        )
        used = _sum_project_bytes(db, project.id, work_dir=project.work_dir)
        if used > config.max_project_storage_mb * 1024 * 1024:
            raise ValueError(
                f"the project's files ({used // (1024 * 1024)} MB) exceed the project "
                f"storage limit ({config.max_project_storage_mb} MB)"
            )
        result["name"] = name
        return project.id


async def import_and_register(zip_data: BytesIO, base_dir: Path, owner_id: int | None) -> dict:
    """Extract a project ZIP and write its database records, as one unit.

    The two belong together: an extracted folder without records is a
    project nobody can open, records without a folder one nobody can run. A
    caller that may be cancelled while it waits (a Shiny effect whose session
    ends, which Shiny 1.9 cancels at its current ``await``) awaits this
    through ``asyncio.shield`` so both steps still happen. When the records
    fail, the folder is removed again and the error is raised.
    """
    result = await import_project(zip_data, base_dir)
    try:
        create_project_records(result, owner_id=owner_id)
    except Exception:
        wd = result.get("work_dir")
        if wd and Path(wd).exists():
            shutil.rmtree(wd, ignore_errors=True)
        logger.exception("Failed to save imported project to database")
        raise
    return result


async def clone_and_register(
    work_dir: Path,
    project_meta: dict,
    base_dir: Path,
    owner_id: int | None,
    new_name: str | None = None,
) -> dict:
    """Copy a project and write the clone's database records, as one unit.

    As ``import_and_register``: a caller that may be cancelled while it waits
    awaits this through ``asyncio.shield``, so the copy and the records land
    together. The copy runs in a worker thread and is checked first against
    the project storage limit and the free disk space the settings ask to
    keep (``clone_project`` raises ValueError and writes nothing). When the
    records fail, the folder is removed again and the error is raised.
    """
    config = get_config()
    mb = 1024 * 1024
    # Logged here: when the caller's tab is gone, no page is left to log it.
    try:
        result = await asyncio.to_thread(
            clone_project,
            work_dir,
            project_meta,
            base_dir,
            new_name,
            max_bytes=config.max_project_storage_mb * mb,
            min_free_bytes=config.min_free_disk_mb * mb,
        )
    except ValueError as e:
        logger.warning("Clone of %s refused: %s", work_dir, e)
        raise
    except asyncio.CancelledError:
        # E.g. the worker shutting down: the copy thread runs on, but no
        # records follow, so its folder may stay without a project row.
        logger.warning("Clone of %s cancelled while copying; no project records written", work_dir)
        raise
    except Exception:
        logger.exception("Copying %s for a clone failed", work_dir)
        raise
    try:
        create_project_records(result, owner_id=owner_id)
    except Exception:
        wd = result.get("work_dir")
        if wd and Path(wd).exists():
            _remove_tree(Path(wd))
        logger.exception("Failed to save cloned project to database")
        raise
    return result

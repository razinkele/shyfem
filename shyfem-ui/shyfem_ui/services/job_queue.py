"""Abstract job queue interface and job management."""

import logging
import uuid
from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Any

# Error recorded on a row that a previous process left in an active state: its
# driving asyncio task died with that process (crash, deploy, restart), so the
# row is reconciled to FAILED at startup. Shared by jobs (N46) and workflows
# (L37) so both surface the same wording.
ORPHANED_ERROR = "orphaned at server restart"
#: The end of a job whose worker stopped while the job waited for a free slot
#: (SVC-1): nothing of it ran.
QUEUED_LOST_ERROR = "the server stopped before the job started: submit it again"


class JobStatus(Enum):
    """Job execution status."""

    PENDING = "pending"
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


@dataclass
class JobSpec:
    """Specification for a job to be submitted."""

    name: str
    tool_name: str  # shypre, shybas, shyparts, shyfem, shyelab, shyplot
    args: list[str]
    working_dir: Path
    simulation_id: int | None = None
    mpi_enabled: bool = False
    mpi_np: int = 1
    env: dict[str, str] | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class JobInfo:
    """Information about a job."""

    id: str
    name: str
    tool_name: str
    args: list[str]
    working_dir: str
    status: JobStatus
    progress: float = 0.0
    progress_message: str = ""
    created_at: datetime = field(default_factory=datetime.now)
    queued_at: datetime | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None
    return_code: int | None = None
    error_message: str | None = None
    stdout_file: str | None = None
    stderr_file: str | None = None
    output_files: list[str] = field(default_factory=list)
    simulation_id: int | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def is_active(self) -> bool:
        """Check if job is currently active."""
        return self.status in (JobStatus.PENDING, JobStatus.QUEUED, JobStatus.RUNNING)

    @property
    def duration(self) -> float | None:
        """Calculate job duration in seconds."""
        if self.started_at and self.completed_at:
            return (self.completed_at - self.started_at).total_seconds()
        return None


def job_identity_metadata(row) -> dict[str, Any]:
    """Extract the identity/ownership fields from a Job ORM row into a metadata
    dict, omitting absent values.

    session_id, user_id and project_id drive job cancel authorization
    (job_cancel_denied_reason). They must be restored from the DB on reload —
    earlier code restored only session_id, silently dropping ownership after a
    server restart.
    """
    meta: dict[str, Any] = {}
    for key in ("session_id", "user_id", "project_id"):
        val = getattr(row, key, None)
        if val is not None:
            meta[key] = val
    return meta


_TERMINAL_STATUSES = frozenset({JobStatus.COMPLETED, JobStatus.FAILED, JobStatus.CANCELLED})


@dataclass(frozen=True)
class JobEvent:
    """One change of a job, as the queue publishes it to its subscribers.

    ``kind`` is ``"status"`` for a status change (``previous`` is the status
    before it, None for a job's first event) or ``"progress"`` for a progress
    update of a running job. ``user_id`` and ``project_id`` are the job's
    owner and project from its metadata, so a subscriber can scope what it
    shows the way :func:`~shyfem_ui.services.run_logic.list_scoped_jobs` does.
    """

    job_id: str
    name: str
    status: JobStatus
    previous: JobStatus | None
    user_id: int | None
    project_id: int | None
    kind: str = "status"
    progress: float = 0.0
    message: str = ""

    @property
    def is_terminal(self) -> bool:
        return self.status in _TERMINAL_STATUSES


class JobQueue(ABC):
    """Abstract base class for job queues."""

    @abstractmethod
    async def submit(self, spec: JobSpec) -> str:
        """Submit a job and return job ID."""
        pass

    @abstractmethod
    async def cancel(self, job_id: str) -> bool:
        """Cancel a job. Returns True if successful."""
        pass

    @abstractmethod
    async def get_status(self, job_id: str) -> JobInfo | None:
        """Get current status of a job."""
        pass

    @abstractmethod
    async def list_jobs(
        self,
        status: JobStatus | None = None,
        simulation_id: int | None = None,
        limit: int = 100,
        session_id: str | None = None,
        user_id: int | None = None,
    ) -> list[JobInfo]:
        """List jobs, optionally filtered by status, simulation, session, or
        owning user. ``user_id`` is the server-validated identity's id — the
        basis for per-user job listing in server mode (never a client-pushed
        signal, and distinct from ``session_id`` which is an ephemeral
        per-WS-connection value)."""
        pass

    @abstractmethod
    async def get_output(self, job_id: str, stream: str = "stdout", tail: int = 100) -> str:
        """Get job output (stdout or stderr), optionally limited to last N lines."""
        pass

    def add_progress_callback(
        self,
        callback_id: str,
        callback: Callable[[str, float, str], None],
    ) -> None:
        """Register a named progress callback (multi-session safe).

        Args:
            callback_id: Unique identifier (e.g. session id).
            callback: Called with (job_id, progress, message).
        """
        if not hasattr(self, "_progress_callbacks"):
            self._progress_callbacks: dict[str, Callable[[str, float, str], None]] = {}
        self._progress_callbacks[callback_id] = callback

    def remove_progress_callback(self, callback_id: str) -> None:
        """Remove a previously registered progress callback."""
        if hasattr(self, "_progress_callbacks"):
            self._progress_callbacks.pop(callback_id, None)

    def _notify_progress(self, job_id: str, progress: float, message: str) -> None:
        """Invoke all registered progress callbacks."""
        if hasattr(self, "_progress_callbacks"):
            for cb in list(self._progress_callbacks.values()):
                try:
                    cb(job_id, progress, message)
                except Exception:
                    logging.getLogger(__name__).warning("Progress callback error", exc_info=True)

    @property
    def supports_events(self) -> bool:
        """Whether this queue publishes a :class:`JobEvent` for every change.

        A session then subscribes (``add_event_callback``) and is woken
        through ``session.run_once_when_idle`` instead of polling. A queue
        whose jobs change in other processes (Celery) does not publish, and
        its pages keep their polls.
        """
        return False

    def add_event_callback(self, callback_id: str, callback: Callable[[JobEvent], None]) -> None:
        """Register a named job-event callback (multi-session safe)."""
        if not hasattr(self, "_event_callbacks"):
            self._event_callbacks: dict[str, Callable[[JobEvent], None]] = {}
        self._event_callbacks[callback_id] = callback

    def remove_event_callback(self, callback_id: str) -> None:
        """Remove a previously registered job-event callback."""
        if hasattr(self, "_event_callbacks"):
            self._event_callbacks.pop(callback_id, None)

    def _notify_event(self, event: JobEvent) -> None:
        """Invoke all registered job-event callbacks; one failing does not stop the rest."""
        if hasattr(self, "_event_callbacks"):
            for cb in list(self._event_callbacks.values()):
                try:
                    cb(event)
                except Exception:
                    logging.getLogger(__name__).warning("Job event callback error", exc_info=True)

    @abstractmethod
    async def cleanup_old_jobs(self, days: int = 7) -> int:
        """Remove jobs older than N days. Returns count removed."""
        pass

    def forget_user(self, user_id: int) -> int:
        """Drop the owner ``user_id`` from the jobs this process keeps.

        Called after the account is deleted (``AuthService.on_user_deleted``),
        when its job rows have already lost their owner in the database, so
        that no job kept here names an account that is gone (and an id deleted
        before dc4f049e0a19 can still go to the next account, once). Returns
        how many jobs changed. This
        base changes nothing. ``LocalJobQueue`` overrides it; the Celery
        queue, which keeps its jobs' owners in Redis, does not yet (#478).
        """
        return 0

    def forget_project(self, project_id: int) -> int:
        """Drop the project ``project_id`` from the jobs this process keeps.

        Called after its record is removed (``ProjectRecordService.
        on_record_removed``), when its job rows have already lost the project
        in the database, so that no job kept here still names a record that is
        gone (no id is given out twice since migration f088f3abfc03, #487).
        Returns how many jobs changed. This base changes nothing; ``LocalJobQueue`` overrides it (the
        Celery queue does not yet, #481).
        """
        return 0

    def active_jobs_of_project(self, project_id: int) -> int:
        """How many jobs of the project ``project_id`` this process keeps not
        finished (pending, queued or running). A project record is not removed
        while it has any. This base knows of none; ``LocalJobQueue`` overrides it.
        """
        return 0

    @staticmethod
    def generate_job_id() -> str:
        """Generate a unique job ID."""
        return str(uuid.uuid4())


class JobQueueFactory:
    """Factory for creating job queue instances."""

    @staticmethod
    def create(
        mode: str = "local",
        shyfem_dir: Path | None = None,
        max_workers: int = 4,
        redis_url: str | None = None,
        notification_service=None,
        session_factory=None,
        config=None,
    ) -> JobQueue:
        """Create a job queue instance.

        Args:
            mode: "local" or "celery"
            shyfem_dir: Path to SHYFEM installation
            max_workers: Max concurrent jobs (local mode)
            redis_url: Redis URL (celery mode)
            notification_service: Optional NotificationService for job completion emails
            session_factory: Optional DB session factory for job persistence
            config: Optional config object (used for celery mode to extract redis_url/shyfem_dir)
        """
        if mode == "local":
            from shyfem_ui.services.job_local import LocalJobQueue

            return LocalJobQueue(
                shyfem_dir=shyfem_dir,
                max_workers=max_workers,
                notification_service=notification_service,
            )
        elif mode == "celery":
            from shyfem_ui.services.job_celery import CeleryJobQueue

            effective_shyfem_dir = shyfem_dir
            effective_redis_url = redis_url
            if config is not None:
                if effective_shyfem_dir is None and hasattr(config, "shyfem_dir"):
                    effective_shyfem_dir = config.shyfem_dir
                if effective_redis_url is None and hasattr(config, "redis_url"):
                    effective_redis_url = config.redis_url

            return CeleryJobQueue(
                shyfem_dir=effective_shyfem_dir,
                redis_url=effective_redis_url,
                session_factory=session_factory,
                notification_service=notification_service,
            )
        else:
            raise ValueError(f"Unknown job queue mode: {mode}")

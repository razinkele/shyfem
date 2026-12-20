# uisvc findings (shyfem-ui services, job life cycle, DB, caches)

Probes: /tmp/claude-1000/s/612974136047/scratchpad/review/uisvc/probe*.py
Run: cd /tmp/claude-1000/s/612974136047/scratchpad/review/uisvc && PYTHONNOUSERSITE=1 prlimit --core=1:1 /opt/micromamba/envs/shiny/bin/python -B probeN.py

## SVC-1 (medium) A QUEUED job lives only in its worker's memory: it is lost when that worker stops, and a second worker's first history load fails it while the first worker still holds it (then RUNNING for ever there)
- file:line: shyfem_ui/services/job_local.py:261-263 and 293-297 (`_reconcile_active_row` orphans any active row without a launch record or live supervisor), against 690 (semaphore wait), 699-701 and 773-775, 784-790 (`run()` returns None -> CancelledError -> taken as a worker stop)
- new since baseline (J-01/J-08 detached jobs, after d011fd9f)
- What: J-01 made a RUNNING job survive its worker, but a job waiting for a slot (QUEUED, > max_workers=4 active) has no supervisor, no launch record and no owner mark in the row. (a) When its worker stops (the idle timeout after the last tab closes; the loop cancels the task at the semaphore wait), the row stays QUEUED and the next worker fails it 'orphaned at server restart': the job never runs. (b) During a restart.txt deploy the old worker A keeps serving (workflow.py:446-451 relies on that overlap) and the new worker B loads history at once (maintenance runs at lifespan startup, maintenance.py:111-114 -> cleanup_old_jobs -> _ensure_history_loaded): B fails A's queued job; when A's slot frees, `_advance_row(RUNNING)` finds the row ended, `run()` returns None, `_run_to_end` raises it as a shutdown (`stopping = True`): nothing is recorded or announced and A's in-memory job stays RUNNING with no task.
- Failure: an ensemble of 6 members (4 run, 2 queue), tab closed -> after the idle timeout the 2 queued members are FAILED 'orphaned at server restart' and never ran. Same ensemble during a deploy -> the 2 queued never run, the old worker's pages show them RUNNING for ever (active_job_count counts them), the new worker shows FAILED.
- Evidence: probe6.py (max_workers=1; worker stops with one running, one queued; then B loads):
  rows when A has stopped : [('running', 'running', None), ('queued', 'queued', None)]
  rows after B ran 3 s    : [('running', 'completed', None), ('queued', 'failed', 'orphaned at server restart')]
  tool starts             : 1 (2 submitted)
  probe1.py (max_workers=1; 'second' submitted after 'first' is RUNNING; B loads while A is alive), stable over 3 runs:
  after B loaded : [('first', 'running', None), ('second', 'failed', 'orphaned at server restart')]
  A memory second : running | task: False | running_count: 0
  tool starts    : 1 (2 submitted)
- Read, not run: the same orphaning applies to a RUNNING row in the ~start-up time of its supervisor (launch record written, pid record not yet), which would make A adopt 'orphaned' for a run that then completed.
- Pinned by a test: tests/test_job_reconciliation.py:115-141 asserts that QUEUED and PENDING rows become FAILED 'orphaned at server restart' at load, so a fix must change that test.
- Rule 5: CHANGELOG.md:357 (J-08) states the rule 'Only a job with no live supervisor and no record is marked orphaned'; no entry or issue says that a queued job is lost at a worker stop or failed under a still-serving worker (gh issue search 'queued worker': only #415, #342).
- Fix: give a queued job a durable owner (the worker's pid in the row or a state record, checked like supervisor_alive) so B leaves it alone, and either hand queued jobs to a supervisor-side queue or let the next worker re-submit a QUEUED row whose owner is dead instead of failing it. In `_run_to_end`, a `run()` that returns None because the row ended must adopt the row and emit its end, not raise as a shutdown.
- Confidence: high for both mechanisms (probes); (a) needs > 4 active jobs when the worker idles out, (b) a deploy at that moment.
- Check: cd /tmp/claude-1000/s/612974136047/scratchpad/review/uisvc && rm -f p6.db* work6/* && PYTHONNOUSERSITE=1 /opt/micromamba/envs/shiny/bin/python -B probe6.py 2>&1 | tail -2  -> "('queued', 'failed', 'orphaned at server restart')" and "tool starts : 1 (2 submitted)"; and: rm -f p1.db work1/* && PYTHONNOUSERSITE=1 /opt/micromamba/envs/shiny/bin/python -B probe1.py 2>&1 | grep "A memory second"  -> "running | task: False"

## SVC-2 (medium) When the end record cannot be written (disk full), `_adopt_row` puts RUNNING back on a job this worker knows has ended; no end event, RUNNING for ever (extends #415)
- file:line: shyfem_ui/services/job_local.py:432-439 (`_finalize_row` except branch returns False when a pid record exists) with 482-493 (`_adopt_row` copies the row's status, whatever it is) and 806-810, 841-846 (callers)
- new since baseline (J-01)
- What: `_finalize_row` returns False both for "someone else recorded the end" and for "my write raised and a supervisor exists". The caller then always calls `_adopt_row`, which copies the row's status onto the in-memory job even when the row is still RUNNING. When the supervisor could not write either (same full disk / same failing database), the job that this worker has just seen end (COMPLETED, FAILED or CANCELLED) is set back to RUNNING; the one terminal event is never published (`_emit` publishes RUNNING with previous RUNNING).
- Failure: (a) normal end, both the supervisor's and the worker's row write fail -> memory RUNNING, no task, active_job_count 1, Run page never told. (b) user cancel with the write failing -> cancel() answers False ("Failed to cancel"), the tool IS dead, memory and row RUNNING. Both stay so until the worker restarts (read, not run: the exit record then fixes the row, job_local.py:265-289).
- Evidence: probe2b.py (exit 0 run; supervisor given an unopenable DB URL, worker's finalize_job_row raises OperationalError 'database or disk is full'):
  exit record      : {'return_code': 0, 'timed_out': False, 'cancelled': False, ...}
  memory           : running None | task: False
  row              : [('end', 'running', None)]
  events           : [('pending', None), ('queued', 'pending'), ('running', 'queued'), ('running', 'running')]
  probe2.py (cancel): cancel() answered: False / tool alive: False / memory: running / row: running / events ... ('running', 'running')
- Fix: `_adopt_row` must not adopt an active status (keep the in-memory end); `_finalize_row` should return a three-way result (won / lost / write failed) so a failed write keeps the job's own end in memory and announces it.
- Confidence: high (probe). Settled.
- Check: cd /tmp/claude-1000/s/612974136047/scratchpad/review/uisvc && rm -f p2b.db* && PYTHONNOUSERSITE=1 /opt/micromamba/envs/shiny/bin/python -B probe2b.py 2>&1 | grep -E "^memory|^events"  -> "memory : running None | task: False" and the last event ('running', 'running')

## SVC-3 (medium) Supervisor: a failed write of the pid record leaves the tool running unsupervised and uncancellable while the job is recorded FAILED
- file:line: shyfem_ui/job_runner.py:83-99 (Popen, then write_json_atomic(files.pid) unguarded) against 225-235 (main's except records FAILED and returns)
- new since baseline (job_runner.py is new)
- What: the tool is started in its own session first, then the pid record is written. If that write raises (ENOSPC at the flush of mkstemp's file, or any OSError), `run()` propagates, `main()` records FAILED 'Job runner failed: [Errno 28] ...' and exits; the tool keeps running in its own process group with nobody waiting on it, no timeout, no exit record. Read, not run: the worker adopts FAILED and cancel() refuses a terminal job (job_local.py:820-821), so the user cannot stop it (a multi-hour MPI run keeps its ranks). A re-submit starts a second run in the same folder. Same exit path (probed): a failed exit-record write (line 120) records a run that exited 0 as 'Job runner failed: [Errno 28] ...'. Read, not run: an exception inside `_finalize` (line 130, e.g. a DB error) takes the same path.
- Evidence: probe3.py (write_json_atomic made to raise ENOSPC for the .pid / .exit path):
  [pid] supervisor main() returned 1 after 0.0 s; tool's marker exists now: False
  [pid] row: 'failed' "Job runner failed: [Errno 28] No space left on device: '.../probe3-pid.pid'"
  [pid] 3 s later the tool's marker exists: True  (the tool ran on after its supervisor ended)
  [exit] row: 'failed' "Job runner failed: [Errno 28] ..."  (the tool had exited 0)
- Fix: treat the pid record as best effort (log and keep supervising), or on any exception after Popen kill the group before recording the failure (a try/finally around the wait loop). Keep `_finalize`'s DB errors separate from "the job could not be run".
- Confidence: high for the mechanism; trigger needs the disk to fill between the worker's spec write and the supervisor's pid write (narrow) or another OSError there.
- Check: cd /tmp/claude-1000/s/612974136047/scratchpad/review/uisvc && rm -f p3.db* work3/* && PYTHONNOUSERSITE=1 /opt/micromamba/envs/shiny/bin/python -B probe3.py pid 2>&1 | grep '^\[pid\]'  -> row 'failed' "Job runner failed: [Errno 28]..." and "3 s later the tool's marker exists: True"

## SVC-4 (low) A failed commit of the first history load drops the re-attach list: a running job is never watched again by that worker (RUNNING for ever in memory; read, not run: a cancel then finds no task and cannot reach its tool)
- file:line: shyfem_ui/services/job_local.py:209-225 (`self._reattach_ids = reattach` after the `with db_session()` whose commit writes the orphan corrections) and 245-248 (the except returns the rows already converted), 331 (`_history_loaded = True`, never retried)
- new since baseline (J-01)
- Precondition: the commit writes (and so can fail) only when at least one orphan correction is pending, i.e. the previous worker left a phantom active row besides the running job.
- What: the commit at the end of the `with` writes the orphan corrections. If it raises (database or disk full), the except returns `loaded` (built before the commit, so with the in-memory FAILED of the uncommitted orphans) and `_reattach_ids` is never set; `_ensure_history_loaded` marks the history loaded for good. Jobs still running under a live supervisor get no watcher; the finished ones are not finalized.
- Failure: a worker started while the database cannot be written (full disk) and one job still running from the previous worker: that job's supervisor later records COMPLETED, but this worker shows it RUNNING until it is restarted; the orphan rows stay active in the DB while memory says FAILED.
- Evidence: probe4.py (Session.commit fails once at B's load):
  rows after B : [('live', 'running', None), ('phantom', 'running', None)]
  B after load : watcher task for live job: False | memory: running
  rows         : [('live', 'completed', None), ('phantom', 'running', None)]
  B memory live: running | B active_job_count: 1
- Fix: set `_reattach_ids` (and finalize the finished ones) independently of the orphan commit: decide reattach/finished first, commit the orphan corrections in their own session and tolerate its failure.
- Confidence: high (probe); trigger needs a failing commit at the first load.
- Check: cd /tmp/claude-1000/s/612974136047/scratchpad/review/uisvc && rm -f p4.db* work4/* && PYTHONNOUSERSITE=1 /opt/micromamba/envs/shiny/bin/python -B probe4.py 2>&1 | tail -2  -> "B memory live: running | B active_job_count: 1"

READ: shyfem_ui/services/job_local.py (whole)
READ: shyfem_ui/services/job_detached.py (whole)
READ: shyfem_ui/job_runner.py (whole)
READ: shyfem_ui/services/shyfem_wrapper.py (whole)

## SVC-5 (medium) Once its worker stops (idle timeout, deploy), a workflow's later steps never run; on a graceful stop the row is recorded CANCELLED, so startup reconciliation never sees it
- file:line: shyfem_ui/services/workflow.py:887-889 (`except asyncio.CancelledError: wf.status = CANCELLED; break`, the cancel is swallowed) then 899-900 (saved); 426-488 (`reconcile_orphaned_workflows` looks only at PENDING/RUNNING rows)
- older pattern, made reachable by J-01 (since baseline a step job survives its worker, job_local.py:784-790, but the driver was not changed to match)
- What: the driver is a plain asyncio task. When the worker stops, the loop cancels every task: the job's watcher treats that as "worker stopping" and leaves the tool running (J-01), but `_run_steps` treats it as a user cancel, writes CANCELLED (no error message) and ends. The step job then completes under its supervisor; the next steps are never submitted, and since the row is terminal, `reconcile_orphaned_workflows` (which would mark it FAILED 'orphaned') skips it.
- Failure: Full Simulation Pipeline launched, browser closed during the simulation; after the idle timeout the worker stops -> workflow CANCELLED though nobody cancelled, simulation completes, post-process never runs, no message says why.
- Evidence: probe5.py (two shybas steps; the driver and watcher tasks cancelled as asyncio.run's shutdown does):
  workflow row after the stop : cancelled
  job rows 4 s later          : [('probe/one', 'completed')]
  tool starts                 : 1 (2 steps)
  reconcile at next start     : 0
- Fix: distinguish a user cancel from a shutdown in the driver (as job_local does with `_user_cancelled`): on a shutdown re-raise without saving, so the row stays RUNNING and the next worker's reconciliation records it (or, better, resumes the driver from `current_step_index` once the step job's row is terminal).
- Rule 5: CHANGELOG.md:494 (#104) records that workflow rows a restarted server left 'running' are reconciled to failed; this finding extends that: a graceful stop writes CANCELLED, which that reconcile skips, and since J-01 the step job outlives the driver, so the pipeline stops half-done. No issue found (gh issue search 'workflow worker stop'). Also: no shutdown/lifespan hook touches workflows (grep lifespan|shutdown|_polling_tasks in shyfem_ui: only maintenance.py's own task). A worker killed without a graceful shutdown leaves the row RUNNING instead; then reconciliation marks it FAILED 'orphaned' once the step's job row is terminal, and the later steps still never run.
- Confidence: high for the mechanism (probe); the CANCELLED label relies on the J-01 statement that uvicorn's shutdown cancels every task (job_detached.py:4-7).
- Check: cd /tmp/claude-1000/s/612974136047/scratchpad/review/uisvc && rm -f p5.db* work5/* && PYTHONNOUSERSITE=1 /opt/micromamba/envs/shiny/bin/python -B probe5.py 2>&1 | grep -E "after the stop|tool starts"  -> "cancelled" and "1 (2 steps)"
READ: shyfem_ui/services/workflow.py (whole)
READ: shyfem_ui/services/maintenance.py (whole)

## SVC-6 (low) A PETSc run is judged under the tool name 'shyfem-petsc', which has no output extensions and no progress pattern: the job lists no output files and its progress stays 0
- file:line: shyfem_ui/services/shyfem_wrapper.py:227-241 (OUTPUT_EXTENSIONS) and 253-258 (PROGRESS_PATTERNS) have only 'shyfem'; 1051 (`tool_name = SOLVER_EXECUTABLES.get(solver)` -> 'shyfem-petsc') passed on to 352 (snapshot), 576 (launch record tool_name -> supervisor's result_fields, job_runner.py:171-177), 612 (watcher)
- older (the dicts had only 'shyfem' at d011fd9f too); the re-attach path added since (job_local.py:752, 274-275 use the row's job_type 'shyfem') makes the result depend on whether a worker restart happened during the run
- What: the Run page's Solver select (pages/run.py:891) sends 'petsc'; run_shyfem then runs and judges the tool as 'shyfem-petsc'. `_find_output_files` and `_parse_progress` look the name up in dicts keyed 'shyfem' only. tool_failure uses startswith('shyfem'), so the success verdict itself is right.
- Failure: a PETSc run that writes run.hydro.shy completes with output_files [] (Run page shows no outputs, the report omits them, Compare counts 0) and a progress bar that never moves; if a worker restart re-attached during the run and the watcher won the record, the outputs are listed.
- Evidence: probe7.py (work7 holds run.hydro.shy and run.ext; a real progress line):
  shyfem        outputs=['run.hydro.shy', 'run.ext'] progress=0.15625 ...
  shyfem-petsc  outputs=[] progress=None ...
  run_shyfem(solver='petsc') runs tool: shyfem-petsc
  bin/shyfem-petsc exists on the host (Jul 19 build), so the choice is live.
- Fix: look up both dicts by the logical tool (strip the solver suffix: `tool_name.split("-")[0]` for shyfem*), or add 'shyfem-petsc' entries that alias 'shyfem'.
- Confidence: high.
- Check: cd /tmp/claude-1000/s/612974136047/scratchpad/review/uisvc && PYTHONNOUSERSITE=1 /opt/micromamba/envs/shiny/bin/python -B probe7.py  -> the 'shyfem-petsc' line shows outputs=[] progress=None

## SVC-7 (low) Any SIGTERM to a supervisor is taken as a user's cancel: a job stopped by a host shutdown is recorded CANCELLED 'Job was cancelled' and nobody is emailed
- file:line: shyfem_ui/job_runner.py:50-52, 109-112, 125, 129 (SIGTERM -> `_cancel_requested`, exit record `cancelled: True`, row left to "the worker that asked"); job_local.py:285-288 (next worker turns cancelled into CANCELLED); job_local.py:79-82 (no email for CANCELLED)
- new since baseline (job_runner.py)
- What: the supervisor cannot tell the worker's cancel SIGTERM from any other. The unit has KillMode=process (systemctl show shiny-server), so a service restart does not reach supervisors; a host shutdown/reboot (systemd's final SIGTERM to leftover processes) or an admin's kill does. The tool is killed (it would be anyway at shutdown), but the record says the user cancelled it, and CANCELLED sends no failure email.
- Failure: the host reboots with a 2-day run in progress -> the run is killed and recorded CANCELLED 'Job was cancelled', the owner gets no email and thinks someone cancelled it.
- Evidence: probe8.py (worker tasks cancelled, then SIGTERM to the probe's own supervisor, then a fresh queue loads history):
  exit record : {'return_code': -15, 'timed_out': False, 'cancelled': True, ...}
  row at next start: [('long', 'cancelled', 'Job was cancelled')]
- Fix: have the worker's cancel leave a mark the supervisor checks (e.g. a `<job>.cancel` record in the state dir written before the SIGTERM, or use SIGUSR1 for a cancel) and record any other SIGTERM as FAILED 'stopped by a server shutdown'.
- Confidence: high for the mechanism; the real trigger is a reboot with jobs running.
- Check: cd /tmp/claude-1000/s/612974136047/scratchpad/review/uisvc && rm -f p8.db* work8/* && PYTHONNOUSERSITE=1 /opt/micromamba/envs/shiny/bin/python -B probe8.py 2>&1 | tail -1  -> [('long', 'cancelled', 'Job was cancelled')]

## SVC-8 (medium) Clone copies the whole project (outputs and box-model cache included) before any size or free-space check, and a copy that fails part-way (disk full) leaves the partial folder on disk with no project row
- file:line: shyfem_ui/services/project_export.py:336-339 (`shutil.copytree(work_dir, clone_dir, ignore=_ignore_logs)`, ignores only job-log extensions, so `.boxmodel_cache` is copied; no cleanup on failure); caller pages/home.py:1474-1482 (except: notification and return, no rmtree) and 1484-1497 (the storage-limit check comes only after the copy, in create_project_records, project_export.py:440-445)
- older (copytree and the page's handling predate d011fd9f; the F-03 fix 48ef732c gave the ZIP import a cleanup for exactly this case and left clone without it)
- What: (a) `shutil.copytree` collects per-file errors and raises shutil.Error at the end, so on ENOSPC the clone folder stays with whatever was copied; nothing removes it, it has no row, so the user cannot see or delete it and it is outside every quota. (b) The 5000 MB project limit is checked after the copy, so a clone of a large project first writes all of it. No code in shyfem_ui checks free space (grep disk_usage|statvfs: 0 hits).
- Failure: on the production disk (about 4 GB free) one click on Clone of a project with more than 4 GB of outputs fills the disk to 0, leaves the partial copy there, and every concurrent write (SQLite WAL, running jobs' .shy/.stdout, other users' uploads) fails with ENOSPC until an admin finds and removes the folder by hand.
- Evidence: probe9.py (shutil.copyfile made to raise ENOSPC on the 3rd file of 5):
  clone raised: Error [('.../clonesrc/b.shy', ...
  left on disk: ['src__Copy_/.boxmodel_cache/run1/state_daily.parquet', 'src__Copy_/a.shy', 'src__Copy_/c.shy', 'src__Copy_/d.shy']
  a full clone copies the cache too: True
  On the host: du -sh gives 702M for both '/home/razinka/.shyfem-ui/users/admin/Curonian 29-box/.boxmodel_cache' and '/home/razinka/.shyfem-ui/projects/Curonian_29-box__Copy_/.boxmodel_cache' (same file times; consistent with a clone carrying the cache).
- Fix: in clone_project, sum the sizes first (as export does) and refuse over the project limit or over the free space (shutil.disk_usage) with a margin; wrap copytree in try/except that rmtree's the new folder before re-raising; add `.boxmodel_cache` to the ignore (it is excluded from export and import for the same reason).
- Confidence: high (probe for the leftover; reading for the order of the limit check).
- Check: cd /tmp/claude-1000/s/612974136047/scratchpad/review/uisvc && PYTHONNOUSERSITE=1 /opt/micromamba/envs/shiny/bin/python -B probe9.py  -> "left on disk: [...a.shy, c.shy, d.shy ...]" after "clone raised: Error"
READ: shyfem_ui/services/project_export.py (whole)
READ: shyfem_ui/services/file_service.py (whole)

## SVC-9 (medium) Saving a STR (or GRD) rewrites the user's file in place: a write that fails part-way (disk full) leaves it cut short, the original gone
- file:line: shyfem_ui/services/parser_str.py:596-601 (`StrParser.save` -> `file_path.write_text(content)`), parser_grd.py:578 (same for grids); callers pages/physics.py:1488-1489, pages/simulation.py:452, pages/ensemble.py:688, and components/str_editor.py:281 (`path.write_text(text)`)
- older pattern (save has always been write_text); the upload path got an atomic write (file_service.py:72-88 `_write_keeping_backup`, tmp + os.replace) and the editors did not
- What: `write_text` opens with truncation and then writes; on ENOSPC (or any write error) the exception reaches the page, which shows "Save error: ..." but the file on disk is already truncated to what fitted. The model then reads a STR that ends mid-section. The user still has the text in the session, but nothing tells them their file on disk is now broken.
- Failure: on the full production disk, Physics -> Save of an STR that grows by one block (or whose freed blocks a running job's output takes first) -> the user's STR is cut; a later run, or another session, reads the broken file.
- Evidence: probe11.py (RLIMIT_FSIZE=1000 bytes with SIGXFSZ ignored, a stand-in for ENOSPC: the write fails after the truncation):
  save raised: [Errno 27] File too large
  user.str before: 6472 bytes; after the failed save: 1000 bytes; has $end of the last section: False
- Related (read, not run): pages/ensemble.py:686-691 catches only ValueError around StrParser.save, so an OSError there escapes the shielded unit after some members were submitted (their ids never reach ensemble_state); partitioning_logic.stage_grid's shutil.copy2 (line 83) leaves a partial grid that makes every later staging refuse 'already has a different X.grd'.
- Fix: write through a temporary file in the same folder and os.replace it (reuse file_service._write_keeping_backup or a shared atomic_write helper) in StrParser.save, GrdParser.save and str_editor.
- Confidence: high (the mechanism is the standard truncate-then-write; probe shows it with EFBIG in place of ENOSPC).
- Check: cd /tmp/claude-1000/s/612974136047/scratchpad/review/uisvc && PYTHONNOUSERSITE=1 /opt/micromamba/envs/shiny/bin/python -B probe11.py  -> "after the failed save: 1000 bytes; has $end ...: False"

## SVC-10 (low) A failed shyelab run is renamed over the earlier result of the same operation: the file named as the result holds a partial output
- file:line: shyfem_ui/services/postprocess_logic.py:230-250 (`name_outputs`: `p.replace(target)` with no success check) called unconditionally at 285-287 (`run_shyelab_and_name`); callers pages/postprocess.py:524 (_run_shyelab), 651, 815, 1148
- new since baseline (c83ac89e, V-02/V-03)
- What: shyelab writes `out.<ext>`; the UI renames it to `<input>.<operation>.<ext>`, replacing any file of that name, whatever the exit status. Real shyelab on a .shy that ends in a cut record (a run still writing it, or a run that died on a full disk) writes out.shy, then stops with exit 7 'error stop read_records: reading file'; the UI renames that partial out.shy over the earlier good result. (The run_command timeout and exception branches return no output files, so a timeout kill renames nothing.)
- Failure: Post-process 'Time Average' of X.hydro.shy once (good X.hydro.temporal_avg.shy); later the same operation on X.hydro.shy while a re-run of the simulation is rewriting it -> the page reports the failure, but X.hydro.temporal_avg.shy now holds the failed run's partial average and nothing marks it.
- Evidence: probe13.py (real ShyfemWrapper and /home/razinka/shyfem/bin/shyelab, flags of SHYELAB_OPERATIONS['temporal_avg'] = -aver -out, input venlag_smoke.ts.shy cut in half, target pre-created):
  success: False rc: 7 | reason: error stop read_records: reading file
  output_files: ['X.temporal_avg.shy']
  X.temporal_avg.shy: 369960 bytes; still the earlier result: False
- Fix: rename only when `result.success`; on a failure delete the run's out.* (or leave it under a name that says failed) and never replace an existing target.
- Confidence: high (real tool).
- Check: cd /tmp/claude-1000/s/612974136047/scratchpad/review/uisvc && PYTHONNOUSERSITE=1 prlimit --core=1:1 /opt/micromamba/envs/shiny/bin/python -B probe13.py  -> "success: False rc: 7" and "still the earlier result: False"
READ: shyfem_ui/services/results_cache.py (whole) - nothing found (key, atomic os.replace, eviction OK; tmp-* dirs of a killed worker are never reaped, minor)
READ: shyfem_ui/services/results_data.py (whole) - nothing found
READ: shyfem_ui/services/partitioning_logic.py (whole) - stage_grid copy2 not atomic: a partial copy (ENOSPC) makes every later stage refuse 'already has a different X.grd' (read, not run; folded into SVC-9 class)
READ: shyfem_ui/services/postprocess_logic.py (part: 190-288)
READ: shyfem_ui/services/parser_str.py (part: generate/save 380-640) + round trip of all 80 testcase STRs: 0 changed, 0 errors, 0 new >80 lines after an edit (probe12.py)
READ: shyfem_ui/services/run_logic.py (part: 285-530) - write_restart_str OK (relative restrt, validated before write)
READ: shyfem_ui/services/boxmodel_cache.py (part: 160-870) - keys by size+mtime_ns, flock'd publish, tmp reaping OK; no cap across run ids (702 MB per Curonian project measured; a clone doubles it)

## SVC-11 (low) Mesh Builder "shybas" method writes the points and the mesh, and parses the result, on the event loop: seconds of freeze for every session of the worker
- file:line: shyfem_ui/services/mesh_builder.py:1500-1526 (`interpolate_bathymetry_shybas`, async: GrdParser.save of the mesh, a Python loop writing every point, GrdParser.parse_file of basbathy.grd, all synchronous between its awaits); caller pages/mesh_builder.py:1330-1331 awaits it directly, while the other methods go through asyncio.to_thread (1341-1343)
- new since baseline (9eefe9f4, M-03)
- What: only the shybas subprocess is awaited; the three file passes around it run on the loop thread. The point loop alone costs about 1.75 s per million points here; the cap for contour sampling is 5,000,000 points (config.mesh_max_bathy_points) and a mesh may have 2,000,000 elements (mesh_max_elements), so one click can stall every session of the worker (Run page events, job watchers' polls) for 10 s or more.
- Failure: a user samples a large contour set (millions of points) and clicks Interpolate with method shybas -> every other open session of the worker (Run page progress, job end notices, other users' clicks) freezes for seconds while the points are written and the result parsed.
- Evidence: the loop of lines 1509-1511 timed on 1,000,000 random points writing to /dev/null: "1.75 s on the event loop" (shiny env python).
- Fix: build mesh.grd and bathy.grd, and parse basbathy.grd, in one `asyncio.to_thread` helper before/after the awaited run (or np.savetxt for the points).
- Confidence: high for the blocking; the size depends on the user's data.
- Check: sed -n 1500,1526p /home/razinka/wt-review-1215/shyfem-ui/shyfem_ui/services/mesh_builder.py  -> no to_thread around GrdParser.save / the write loop / parse_file
READ: shyfem_ui/services/mesh_builder.py (part: 1480-1590)

## Item answers (brief questions)
- Free space checked before a run, an upload, an export, a cache build: NO, nowhere (grep -rn "disk_usage|statvfs" shyfem_ui: 0 hits). Upload is atomic with rollback (file_service.py:72-99, 276-279) and ZIP import removes its partial folder (project_export.py:241-247); export builds the ZIP in RAM (BytesIO, up to max_export_bytes = 2 GiB uncompressed), not on disk; box-model cache build checks only the project quota (boxmodel_cache.py:522-552).
- Worst three on ENOSPC / 'database or disk is full': SVC-8 (clone fills the disk and leaves the partial copy), SVC-9 (STR/GRD saves truncate the user's file), SVC-2 + SVC-3 + SVC-4 (job records: a finished job RUNNING for ever, an unsupervised tool, a lost re-attach).
- tool_failure vs real tool texts (probe10.py, real bin/ tools on bad input): in the about ten cases tried, every failure was judged failed (shypre/shybas/shyelab/shyparts missing or unreadable input -> rc 7 + 'error stop ...'; shypre 1-node grid -> rc 0 + 'STOP error stop shypre: no nodes...' -> failed). No success recorded as failure found: 'simulation end:' is printed 2 lines before the end (shyfem_subs.f90:750-752), far inside TAIL_CHARS. Note for the core reviewer: shybas and shyelab on a file of 3000 random bytes ran more than 60 s (shybas) and more than 10 s (shyelab) with no output before my timeout killed them (how long they would run is not measured), while a real .shy cut in half fails cleanly with exit 7; command_timeout_seconds defaults to None (config.py), so nothing in the UI bounds such a run.
- parser_str round trip: 80/80 testcase STRs byte-identical, none gains a > 80-char line after an edit (probe12.py).
- Shield guard (tests/test_effect_units_shielded.py): checks a fixed list of 5 effects plus every awaited cancel by name. Concrete gap: pages/postprocess.py `_run_shyelab` (483; shielded at 524) is not in SHIELDED_EFFECTS (28-34), and `pytest --collect-only tests/test_effect_units_shielded.py | grep -c _run_shyelab` gives 0, so removing that shield passes the guard (the only other check, test_the_unit_functions_are_what_the_pages_call, 437-441, is a substring-in-source test). Not covered either: submits (#420 already lists run.py _submit_job and _launch_workflow), and bare awaits of tool runs whose result is recorded after (pages/grid_prep.py:375 _run_shypre, :476 _run_shybas, pages/partitioning.py:249 _run_shyparts: a tab close kills the tool mid-write; read, not run). Scan output: scan_await.py.
- Tests that skip the whole case in CI: ui-ci.yml builds no Fortran, so every test gated on bin/<tool> (test_shyelab_contract 7, test_shyparts_contract 12, test_tool_contracts_m02_v07_r05 7, test_shybas_bathymetry 4, test_partitioning 3, test_results_map_real_run 1, the real-binary part of test_results_cache) skips in CI. The 3 tests of test_results_cache.py and test_results_map_real_run.py gate on shutil.which('shyelab'), not bin/: with the documented local call (no bin on PATH) they skip too ('21 passed, 3 skipped'); with PATH=/home/razinka/shyfem/bin they pass ('4 passed'). So they run only when someone sets PATH by hand.
- Retention (cleanup_old_jobs, _delete_old_db_rows, cleanup_old_workflows): nothing found; zones consistent (completed_at local vs local cutoff, created_at UTC vs UTC cutoff); active rows are not deleted.

## Coordinator notes (not findings)
- shiny-server.service has CPUQuota=50% (systemctl show: CPUQuotaPerSecUSec=500ms) and KillMode=process; supervisors started with start_new_session stay in that cgroup, so all UI model runs together probably get half of one CPU (not verified with a live job: none was running).

READ: tests/test_effect_units_shielded.py (whole)
READ: tests/test_job_detached.py (part), tests/test_job_reconciliation.py (part), tests/test_results_cache.py (part)
READ: migrations/versions/3b483e11a899_hash_session_tokens.py (whole) - nothing found
READ: shyfem_ui/db/base.py (part: engine, init_db, db_session) - nothing found
READ: shyfem_ui/services/timeseries_loader.py (diff since d011fd9f) - nothing found
NOT READ: shyfem_ui/services/job_queue.py, parser_grd.py (only save at 578), boxmodel_skill.py, shyfem_ui/config.py beyond 14-135 and 355-380, mesh_builder.py beyond 1480-1590 (of 2070 lines), migrations other than 3b483e11a899, job_celery.py

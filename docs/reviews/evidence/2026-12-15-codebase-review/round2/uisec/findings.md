# uisec findings (shyfem-ui security / reactive), 2026-12-15

## SEC-1 (high) Ensemble member folder escapes the confined working folder: a parameter name that starts with "/" writes and runs in another user's home
- file:line: shyfem-ui/shyfem_ui/pages/ensemble.py:1198-1213 (`_combo_label`), used at 630-631 and 659-667, 686-699
- older (label code is at baseline d011fd9f:1017); the R-02 change (#?) added `_copy_fixed_inputs` at 667, which now copies files into the escaped folder before any member check
- What: `_submit_ensemble` confines `working_dir` (line 569, for_write=True), then builds every member folder as `work_dir_path / _combo_label(combo, i)` and never confines it again. `_combo_label` is `f"{param}_{value}"` with only "."->"p", "-"->"m", " "->"_" replaced; "/" survives. The Parameter field is a free text input (line 228-235), so a parameter typed as `/data/shyfem/bob/loot` makes the label absolute, and pathlib's `/` drops the confined left side.
- Failure: user alice, editor on her own active project, Parameter `/data/shyfem/bob/loot`, Values `1` -> run_dir = `/data/shyfem/bob/loot_1`; `mkdir(parents=True)` (661), `_copy_fixed_inputs` copies the base folder's fixed-name inputs there (667), `StrParser.save` writes the member STR there (688), and a job is submitted with working_dir in bob's home (695-715), so its `<job>.stdout/.stderr` and any outputs land there too. Any directory the service account can write whose path has no "." or "-" is reachable (other users' homes under /data/shyfem, /tmp, ...). The only limit is `_occupied_member_dirs`: the target must be absent or empty (which is also an existence oracle).
- Evidence (probe, shiny env python, testcase mm_hyd_00.str):
    label: '/data/shyfem/bob/loot_1'
    run_dir: /data/shyfem/bob/loot_1
    validate errors: []        (validate_str gives no error and no warning for the key)
    generated line: ['        /data/shyfem/bob/loot = 1']
    member errors: []
- Fix: reduce the label to `[A-Za-z0-9_=]` (or a plain `run_{i:03d}` plus a name map), and confine each member folder (`config.confine_path(run_dir, _usr, for_write=True)` and `run_dir.parent == work_dir_path`) before mkdir; refuse a parameter name that is not `[A-Za-z_][A-Za-z0-9_]*`.
- Confidence: high for the path (probe); the job outcome itself does not matter, the folder, the copies and the STR are written before the job starts.
- Check: PYTHONNOUSERSITE=1 /opt/micromamba/envs/shiny/bin/python -B -c "import sys;sys.path.insert(0,'/home/razinka/wt-review-1215/shyfem-ui');from pathlib import Path;from shyfem_ui.pages.ensemble import _combo_label;print(Path('/data/shyfem/alice/p/sweep')/_combo_label({('para','/data/shyfem/bob/loot'):'1'},0))"  -> prints /data/shyfem/bob/loot_1

READ: shyfem_ui/config.py (part: 14-420 fields, 428-810 path functions whole)
READ: shyfem_ui/job_runner.py (whole)
READ: shyfem_ui/services/job_detached.py (part: 1-191)
READ: shyfem_ui/services/access_control.py (whole)
READ: shyfem_ui/services/downloads.py (whole)
READ: shyfem_ui/services/ws_identity.py (whole)
READ: shyfem_ui/pages/partitioning.py (whole)
READ: shyfem_ui/pages/files.py (part: 100-518)
READ: shyfem_ui/services/file_service.py (part: 30-370)
READ: shyfem_ui/services/project_export.py (part: 60-469)
READ: shyfem_ui/services/project_context.py (whole)
READ: shyfem_ui/pages/home.py (part: 1025-1756)
READ: shyfem_ui/services/auth_service.py (part: 160-540)

LEADS (unverified, being checked):
- Run page _submit_job (run.py:836) never checks input.tool_select() against RUN_TOOL_CHOICES; ALLOWED_TOOLS has shyparts, rstinf, lgrelab, shyfem-petsc. ensemble.py:618 same.
- $title line 2 (runnam) is used verbatim as the output path prefix by the core (iostr.f90:562 putfnm('runnam'), defnames.f90 mkname concatenation); no UI check -> shyfem writes <runnam>.<ext> wherever runnam points.
- confine_path raises OSError (ENAMETOOLONG) on a >255-byte name (probe, python 3.13.18); most handlers catch (ValueError, FileNotFoundError) only -> unhandled -> Shiny closes the session (self only).

SEC-1 amendment (precondition, checked):
- The label's "."->"p" and "-"->"m" apply to the whole label, so the target path must contain no "." and no "-". The live host's root is SHYFEM_UI_USER_DATA_ROOT=/home/razinka/.shyfem-ui/users (has "." and "-"), so on laguna another user's home is NOT reachable; what is reachable there is /tmp, /var/tmp and any other dot/dash-free folder the `shiny` account can write (outside both storage roots). With the config default user_data_root=/data/shyfem (no dot/dash) every other user's home is reachable. Severity: medium on laguna, high on a default deployment.
- JobLocal.submit (job_local.py ~566-570) does not re-validate working_dir: it mkdirs it and puts <job>.stdout there; so the job does run in the escaped folder.
- R-02 commit that added the copy: d00f5475. Not in the 2026-10-19 report.
- Same shape the PATH_SAVE_HANDLERS ordering test cannot see: the confine precedes the sink, but the sink writes to a path derived AFTER the confine.

## SEC-2 (high) The STR's run name and file names are never confined: a user's run writes (and reads) wherever its STR points, e.g. into another user's project
- file:line: shyfem-ui/shyfem_ui/pages/run.py:845-880 (only the STR file and the working folder are confined); shyfem-ui/shyfem_ui/services/str_validator.py (no check on $title or on file values); core: src/shyfem/iostr.f90:562 `putfnm('runnam',line)`, src/utils/shyutil/defnames.f90:76-113 `mkname` (plain concatenation)
- older (core design; the UI never checked it). Not in the 2026-10-19 report (J-02 there is the same-folder overwrite only).
- What: `$title` line 2 is the run name and every output is `<runnam>.<ext>` relative to the job's cwd; line 3 (basin) and every `$name`/forcing value are read the same way. confine_path covers the STR path and the working folder only, so a run name `../../bob/proj/run1` (or an absolute one) makes shyfem write outside the confined folder, and `ifileo` maps status 'new' to 'unknown' (see J-02), so existing files are overwritten. The STR text is user-written through the STR editor inline save (components/str_editor.py:268 `path.write_text(text)`), the Files upload, or Simulation, so no crafted message is needed.
- Failure: on laguna (data root /home/razinka/.shyfem-ui/users), alice runs an STR whose $title line 2 is `../../bob/proj/run1` with working folder ~/proj -> shyfem creates/overwrites /home/razinka/.shyfem-ui/users/bob/proj/run1.inf, run1.hydro.shy, run1.rst ... (bob's results and restart files). The read side is the same finding: basin `../../bob/proj/GRID/x.bas` or a forcing/`restrt` path makes alice's run consume bob's inputs that confine_path would refuse her (the N42 allowlist guards only the Run page's restart picker, not a `restrt` typed into the STR).
- Evidence: one run of /home/razinka/shyfem/bin/shyfem in <uisec>/runnam/cwd with `$title` lines `../elsewhere/escaped` and `../b.bas`: exit 0; cwd holds only run.log and t.str; ../elsewhere holds escaped.hydro.shy (176732 B) and escaped.inf (5274 B). Side effect in the UI: a run name that is absolute makes the "Continue from job" path raise NotImplementedError ("Non-relative patterns are unsupported", run_logic.py:344 `dest_dir.glob(f"{runnam}_c{n}.*")`), which run.py:925 does not catch (FileNotFoundError, OSError, ValueError) -> the session closes.
- Fix: before any submit (Run, Ensemble, Workflow) and in validate_str as an error: the run name must be one plain name (no "/", no leading "."); every file value ($title line 3, $name, $bound file keys, restrt) is resolved against the working folder and passed through `config.confine_path(..., must_exist=True)` (read) -- the same rule as a picked file.
- Confidence: high for the core behaviour (run above); the UI has no other check (grep of str_validator.py for title/runnam/"/" finds none). Settle: submit such an STR on a test instance and list the target folder.
- Check: ls /tmp/claude-1000/s/612974136047/scratchpad/review/uisec/runnam/elsewhere  -> escaped.hydro.shy  escaped.inf   (cwd/ holds no output)

READ: shyfem_ui/components/str_editor.py (part: 200-330)
READ: shyfem_ui/pages/ensemble.py (part: 200-250, 300-420, 530-790, 1093-1220)
READ: shyfem_ui/pages/run.py (part: 60-110, 440-1000)

## SEC-3 (low) confine_path raises OSError (not ValueError) for a name over 255 bytes; 40+ handlers catch only ValueError/FileNotFoundError, so the session closes
- file:line: shyfem-ui/shyfem_ui/config.py:654 (`if resolved.exists():`; same shape at 455 validate_path and 525 validate_save_path). Typed-input sites: pages/mesh_builder.py:1618-1633 (Output Filename is a create-able selectize; `except ValueError`), pages/ensemble.py:553,566-572 (Ensemble Name feeds the working folder; `except ValueError`).
- older (confine_path predates the baseline; Python 3.13's pathlib `exists()` re-raises ENAMETOOLONG)
- What: the docstring contract is ValueError/FileNotFoundError and every caller is written to it, but `Path.exists()` on a 300-byte component raises OSError(36). The AST scan of call sites (probe/confine.txt) lists 47 calls whose enclosing try does not catch OSError. Uncaught in an effect, Shiny's `_unhandled_error` calls `session.close()` (shiny/session/_session.py:2040-2048).
- Failure: typing a 300-character file name in Mesh Builder > Output Filename and pressing Save closes the user's own session (all outputs stop). Only the session that sent it is hit.
- Evidence (shiny env, Python 3.13.18): confine_path(<home>/proj/'e'*300, alice, for_write=True) -> OSError [Errno 36] File name too long, raised at config.py:654 `resolved.exists()`; isinstance(e, ValueError) False.
- Fix: in confine_path / validate_path / validate_save_path wrap the resolve/exists in `try ... except OSError as e: raise ValueError(...) from e` (one place, honours the documented contract), instead of touching 47 callers.
- Confidence: high. Check: cd /tmp/claude-1000/s/612974136047/scratchpad/review/uisec/probe && PYTHONNOUSERSITE=1 /opt/micromamba/envs/shiny/bin/python -B probe_long.py 2>&1 | tail -2  -> "OSError: [Errno 36] File name too long ..." then "OSError False"

## SEC-4 (low) Run and Ensemble submit any tool of the wrapper's allowlist, not the page's list (answers the 2026-12-08 shyparts remark)
- file:line: shyfem-ui/shyfem_ui/pages/run.py:836 (`tool = input.tool_select()`, never checked against RUN_TOOL_CHOICES at 76-84); pages/ensemble.py:618 (`input.tool_name()` vs the three choices at 60-67); the only server-side list is ShyfemWrapper.ALLOWED_TOOLS (services/shyfem_wrapper.py:210-224: adds shyparts, shyfem-petsc, rstinf, lgrelab).
- older
- What: the Partitioning page's own `_run_shyparts` IS gated (editor check, read-confined input, write-confined output, staged copy). The remark is true of the Run page: `Shiny.setInputValue('run-tool_select','shyparts')` submits a shyparts job. Same for ensemble (`ensemble-tool_name`). The numeric bounds (mpi_np 2..128, num_partitions 2..1024) exist only in the browser too (run.py:945, ensemble.py:620, partitioning.py:230).
- Failure: harmless today: shyparts without -np stops before writing (probe: `shyparts <copy of MM_coarse.grd>` -> exit 7 "error stop shyparts_init: no np given", nothing created next to the input); mpirun refuses -np above the slot count. It becomes a write next to a read-only input the day a tool that writes beside its input (shyparts, shypre) is reached with arguments: `stage_tool_input` (run_logic.py:259) stages only shypre.
- Fix: refuse `tool not in RUN_TOOL_CHOICES` (and the ensemble's three) in the handler, and clamp mpi_np / num_partitions server-side.
- Confidence: high. Check: grep -n "RUN_TOOL_CHOICES" /home/razinka/wt-review-1215/shyfem-ui/shyfem_ui/pages/run.py  -> only the definition (76) and the select (108), no use in _submit_job.

## SEC-5 (medium) Clone leaves an orphan copy, outside every quota, when the copy fails part-way or the tab closes during it; the shield guard's fixed list missed it
- file:line: shyfem-ui/shyfem_ui/pages/home.py:1473-1498 (`_do_clone`); services/project_export.py:339 (`shutil.copytree`); tests/test_effect_units_shielded.py:31-35 (SHIELDED_EFFECTS)
- new since the baseline, from two changes that are each right: 20a811de (2026-10-29) moved the clone into `await asyncio.to_thread(clone_project, ...)` (a cancellation point between copy and records); 2129c958 (2026-11-01) made "extract-then-record" units shielded, by a fixed list (`_do_import_project` yes, `_do_clone` no). At the baseline the clone was synchronous and could not be cut.
- What: (a) `copytree` that fails part-way (ENOSPC on this full disk, a permission error) copies what it can and raises shutil.Error at the end; `except Exception` (1479) only notifies and returns, so the partial `<home>/<name>_<stamp>/` stays. Import removes its partial folder (project_export.py:241-247, F-03); clone does not. (b) Shiny 1.9 cancels the effect at its await when the tab closes; the thread finishes the copy and `create_project_records` never runs. Either way the folder has no project row, so `_sum_project_bytes` never counts it and nothing deletes it.
- Failure: a user clones a 4 GB project (or the shared tutorial) and closes the tab, or the disk fills mid-copy -> up to `max_project_storage_mb` (5000 MB) per attempt left in their home with no row; repeatable. On laguna (root disk 100%, ~4 GB free) one attempt can fill the disk for every user and job.
- Evidence: home.py:1476-1482 `result = await asyncio.to_thread(clone_project, ...)` / `except Exception as e: ... return` (no rmtree); compare home.py:1580 `await asyncio.shield(import_and_register(...))` and project_export.py:241-247.
- Fix: one unit like import: `clone_and_register` that copies, records, and removes the folder on any failure, awaited through `asyncio.shield`; add `_do_clone` (or better, every async effect that awaits a to_thread with side effects) to the guard. Check the size against the quota before copying.
- Confidence: high for (a) and (b) by reading; not run. Settle: clone with the tab closed mid-copy on a test instance, then list the home for a folder no project row points at.
- Check: grep -n "_do_clone\|_do_import_project" /home/razinka/wt-review-1215/shyfem-ui/tests/test_effect_units_shielded.py  -> only _do_import_project

## SEC-6 (high; report FIRST) Post-process "Custom Options" pass any shyelab option, and `-ncglobal <file>` prints a line of ANY file the service can read into the user's log -- on laguna the first such line of shyfem-ui/.env is the admin password
- file:line: shyfem-ui/shyfem_ui/services/postprocess_logic.py:210-211 (`if operation == "custom": return custom_options.split()`); pages/postprocess.py:89-93 ("custom" operation), 387-394 (free-text field), 465-468 `_build_options`, 518-562 (`_run_shyelab` shows the run's whole stdout in the log); also `_batch_run` (592) and `_batch_convert` (760) use `_build_options`. Core: src/tools/shyelab/elabutil.f90:428 (`-ncglobal file`), src/tools/shynetcdf/netcdf.f90:2902-2958 (`nc_user_defined_global`: opens the file, and for the first line with no ":" writes `cannot parse string: <line>` to stdout, then error stop).
- older (custom options at baseline d011fd9f postprocess_logic.py:198; -ncglobal upstream 2024)
- What: the input .shy and the output folder are confined, but the option list is free text split on spaces and handed to shyelab, which runs as the server account. shyelab options that take a FILE (`-ncglobal`, `-nodes`, `-areas`, `-dates`) are read with no confinement. `-ncglobal` is a ready read primitive: its parser echoes the first line lacking ":" to stdout, and the page puts the full stdout of a failed run in the log viewer (`=== STDOUT ===\n{result.stdout}`); lines WITH ":" become NetCDF global attributes of out.nc.
- Failure: any regular user (editor of their own project; every user can create one) picks Operation "Custom Options", types `-outformat nc -ncglobal /home/razinka/shyfem/shyfem-ui/.env`, any .shy they can read (e.g. one in the tutorial copy), Output = their project -> the log shows `cannot parse string: SHYFEM_UI_DEFAULT_ADMIN_PASSWORD=<secret>`. Laguna's .env is mode 664 (razinka:razinka, other-readable) and its line 1 (DATABASE_URL) contains ":" while line 2 (DEFAULT_ADMIN_PASSWORD) does not (checked by key names and a has-colon flag only, no value read). Same primitive reads the first colon-less line of any other user's file. Tutorial accounts are refused by editor_denied_reason; every other account is not.
- Evidence (probe, live bin/shyelab, a FAKE env file in my folder; the real .env was not used):
    printf 'SHYFEM_UI_DATABASE_URL=sqlite:////x/y.db\nSHYFEM_UI_DEFAULT_ADMIN_PASSWORD=hunter2-not-real\n' > fake.env
    shyelab -outformat nc -ncglobal <abs>/fake.env in.shy  -> exit 0; out.log line 51: ` cannot parse string: SHYFEM_UI_DEFAULT_ADMIN_PASSWORD=hunter2-not-real`, line 36: `STOP error stop nc_user_defined_global: cannot parse`
- Fix: replace the free-text field by an allowlist of flag options (no option that takes a file or path argument; refuse `-ncglobal`, `-nodes`, `-areas`, `-dates`, and any token not in the list), or confine every file argument with confine_path; rotate the bootstrap admin password; make shyfem-ui/.env 0640 with group shiny (not world-readable). Longer term: run tools under an account that cannot read the app's config.
- Confidence: high (core behaviour proven with the probe; the UI path is by reading: no filter between input.custom_options() and the argv). Settle without exposing the secret: run Custom Options with `-outformat nc -ncglobal <a test file>` on a test instance and read the log.
- Check: cd /tmp/claude-1000/s/612974136047/scratchpad/review/uisec/ncg && grep -n "cannot parse string" out.log   -> 51: cannot parse string: SHYFEM_UI_DEFAULT_ADMIN_PASSWORD=hunter2-not-real

READ: shyfem_ui/pages/postprocess.py (part: 85-95, 383-400, 460-590)
READ: shyfem_ui/services/postprocess_logic.py (part: 184-260)

## SEC-7 (low) Deleting a user keeps their home; a new account created later with the same username inherits every file in it
- file:line: shyfem-ui/shyfem_ui/services/auth_service.py:209-247 (`delete_user`: "Does NOT delete the user's home directory"; projects get owner_id NULL), 140-143 (`create_user`: `home.mkdir(parents=True, exist_ok=True)`); config.py:634-651 (confine_path grants `<root>/<username>` by NAME)
- older
- What: confinement is by username, not by user id. After an admin deletes "bob", `<root>/bob/` and bob's project folders stay; the projects are orphaned (owner NULL, visible to admins only). Creating a new "bob" (another person, or the same name reused) succeeds and confine_path gives the new account read AND write on everything under `<root>/bob/`, i.e. the old projects' files, through every path picker and the Files/Run pages, while the old project rows stay ownerless.
- Failure: admin deletes bob (left the institute), later creates "bob" for a new student -> the student can open, run in, overwrite and post-process the old bob's data.
- Evidence: the lines above; no check of an existing non-empty home in create_user.
- Fix: on delete, move the home aside (e.g. `<root>/.deleted/<name>-<id>-<date>`) or refuse to create a user whose home exists and is not empty; better, key homes by user id.
- Confidence: high by reading. Check: grep -n "exist_ok=True" /home/razinka/wt-review-1215/shyfem-ui/shyfem_ui/services/auth_service.py  -> the home mkdir in create_user

SEC-2 corroboration: the workflow engine already refuses a basin outside the working folder for the Full Simulation Pipeline (services/workflow.py:207-285 `basin_grid_for_str`: "The grid ... is outside the working folder"), so the rule exists in one place; the Run page, Ensemble and the run name ($title line 2) have no such check.
READ: shyfem_ui/pages/boxmodel.py (part: 1290-1660, 1860-2160)
READ: shyfem_ui/services/boxmodel_manifest.py (part: 200-240)
READ: shyfem_ui/services/boxmodel_cache.py (part: start_build 555-650 by grep)
READ: shyfem_ui/pages/physics.py (part: 1395-1570)
READ: shyfem_ui/pages/mesh_builder.py (part: 1585-1669)
READ: shyfem_ui/pages/grid_prep.py (part: 199-240, 300-420)
READ: shyfem_ui/pages/compare.py (part: 125-232, 485-600)
READ: shyfem_ui/pages/visualize.py (part: 240-300, 495-530)
READ: shyfem_ui/components/grid_map.py (part: 184-300, 2060-2200)
READ: shyfem_ui/components/results_map.py (part: 140-150, 345-375, 575-632)
READ: shyfem_ui/components/results_map_layers.py (part: 42-67, 195-214)
READ: shyfem_ui/components/log_viewer.py (part: 150-312)
READ: shyfem_ui/services/results_cache.py (whole)
READ: shyfem_ui/services/lgr_service.py (part: 45-95)
READ: shyfem_ui/services/workflow.py (part: 207-300)
READ: shyfem_ui/app.py (part: 560-600, 735-800, 905-935, 983-1135, diff since baseline)
READ: shyfem_ui/middleware/session_auth.py (part: 585-720, diff)
READ: shyfem_ui/pages/admin.py (part: 83-130, 236-300, 455-640 by grep, 740-775)
READ: shyfem_ui/pages/tutorial.py (part: 340-385)
READ: shyfem_ui/pages/simulation.py (part: 300-330)
READ: shyfem_ui/services/project_relocation.py (diff only)
READ: tests/test_pages_access_control.py (part), tests/test_effect_units_shielded.py (1-80), tests/test_custom_messages.py (1-60)
SCANS (probe/): handlers.txt (effects with guards/sinks), confine.txt (confine sites without OSError), unawaited.py (no unawaited session coroutine besides the create_task helper), selfwrite.py (only tutorial_context consume-and-clear effects, terminate), selfinput.py (no render.ui reads+rebuilds its own input)

## SEC-8 (low) Dashboard "Import Grid" silently overwrites a different GRID/<name>.grd (the #350 no-overwrite rule lives only in stage_grid)
- file:line: shyfem-ui/shyfem_ui/pages/home.py:1326-1339 (`dest_path = grid_dir / src_path.name`; `if not (dest_path.exists() and dest_path.samefile(src_path)): shutil.copy2(src_path, dest_path)`)
- older (the samefile guard is newer; the overwrite itself predates it)
- What: the picker lists every .grd under the target project, so picking `INPUT/x.grd` (or, by a crafted value, any read-confined x.grd: a shared project, a bundled sample) while `GRID/x.grd` exists with other content replaces GRID/x.grd with no question; its .bas and any Grid row that pointed at it now disagree with it. For an editor of a shared project this replaces the owner's grid. Grid Prep and Partitioning refuse exactly this case (`stage_grid`: "already has a different <name>; choose another folder", #350).
- Fix: reuse `stage_grid(src_path, grid_dir, folder="GRID folder")` (refuses a different same-named file, copies otherwise).
- Confidence: high by reading. Check: sed -n 1334,1340p /home/razinka/wt-review-1215/shyfem-ui/shyfem_ui/pages/home.py  -> the unconditional copy2 when the files differ

SEC-3 addendum (other self-closing exceptions of the same class, all by reading): home.py:1636 `int(input.share_user_id())` uncaught; grid_map.py `_update_map` `int(input.grid_epsg())` and `_handle_click` `int(obj["box"])` on client data; run_logic.py:344 NotImplementedError for an absolute run name (see SEC-2); boxmodel `write_manifest` json-encodes a lone surrogate from a text input -> UnicodeEncodeError (a ValueError, not ManifestError/OSError). Each closes only the session that sent it.

SEC-4 correction: drop "mpirun refuses -np above the slot count" (not run).
SEC-2 note: the `restrt`/forcing read side is by reading (the run proved the write side and the basin read).

SEC-5 addendum (same guard gap, by reading): the tool runs on Grid Prep (`_run_shypre` grid_prep.py:375, `_run_shybas` :476) and Partitioning (`_run_shyparts` partitioning.py:249) await `wrapper.run_*` unshielded; on a closed tab Shiny cancels the await and run_command's CancelledError branch (shyfem_wrapper.py:479-486) kills the tool's group half-way, leaving a partial .bas / .grd in the project -- the exact case for which the Post-process runs were shielded (postprocess.py:519-526). Two guards pull apart: tests/test_home_work_off_loop.py:30 REQUIRES `_do_clone` to be async with `asyncio.to_thread(clone_project)` (the cancellation point), while tests/test_effect_units_shielded.py:31-35 does not list it.

## LIST: write handlers vs PATH_SAVE_HANDLERS (tests/test_pages_access_control.py:392-397 has 4 rows)
Gate kinds: W = confine_path(for_write=True) on the written path; P = confine(W) on a parent, written path derived after (SEC-1 shape); S = inside a service the test cannot see; E = editor grant on the project's STORED work_dir, no confine (editor-grant writes).
- components/str_editor.py:233 _handle_save  CHANGED  W (cannot be a row: the test scans pages/ only)
- pages/ensemble.py:541 _submit_ensemble  CHANGED  P  -> SEC-1
- pages/run.py:815 _submit_job  CHANGED  W on workdir; the tool then writes where the STR says -> SEC-2
- pages/run.py:1562 _launch_workflow  CHANGED  W
- pages/grid_prep.py:306 _run_shypre / :419 _run_shybas  CHANGED  W (+ staged copy)
- pages/partitioning.py:192 _run_shyparts  CHANGED  W (+ staged copy)
- pages/postprocess.py:483/592/760/1090 _run_shyelab/_batch_run/_batch_convert/_run_preset  CHANGED  W (but the option list is free text -> SEC-6)
- pages/home.py:777 _create_project / :903 _create_tutorial_project  CHANGED  new_project_path (W); tutorial create leaves a partial copy on a failed copytree (945-955 returns without rmtree), same as SEC-5(a)
- pages/home.py:1436 _do_clone  CHANGED  user_projects_root (W) -> SEC-5
- pages/home.py:1527 _do_import_project  CHANGED  user_projects_root (W) + member checks; shielded
- pages/boxmodel.py:2093 _save_manifest  unchanged  S (write_manifest confines W)
- pages/boxmodel.py:1564 _build  unchanged  S (start_build confines W before any registry write)
- pages/files.py:334 _handle_upload  CHANGED  E (FileService.upload_file: resolved-containment check in the stored work_dir)
- pages/files.py:483 _do_delete / :399 _seed_tutorial  unchanged  E
- pages/home.py:1281 _do_import_grid  unchanged  E -> SEC-8
- pages/compare.py:489 _generate_comparison_report  CHANGED  E (active project's stored work_dir)
Group E is an inconsistency, not a defect found: an editor grant lets these write into the owner's folder while every W handler refuses the same editor (home-only). No E write escapes the stored work_dir (upload resolves and re-checks; delete/seed use DB rel_paths written by checked code).

## LIST: what each AST guard cannot see
- PATH_SAVE_HANDLERS (test_pages_access_control.py:400-425): fixed 4 rows, pages/ only; checks only the ORDER of the first confine/validate call vs the sink: not `for_write=True` (a read confine before a write passes), not that the sink writes the confined name (SEC-1), not sinks inside services.
- WRITE_HANDLERS editor gate: checks the gate is consumed; the gate is the ACTIVE project's role, unrelated to the written path (safe only because W writes are home-only).
- test_effect_units_shielded.py: fixed list of 5 effects; misses _do_clone and the Grid Prep / Partitioning tool runs (SEC-5).
- test_custom_messages.py: only `.send_custom_message` by attribute name (my extended scan over every package `async def` and the map widget's update/set_controls/fit_bounds found no bare call).
- test_home_work_off_loop / test_loaders_off_loop / test_upload_off_loop: fixed (handler, blocking call) pairs; they made _do_clone async without asking for a shielded unit.
- My own scans (probe/selfwrite.py, selfinput.py) see only direct `.get/.set` and literal input ids; a loop through a helper/calc, an f-string id or getattr(input, id) is not seen.

SEC-3 addendum correction: the box-model surrogate case raises at services/boxmodel_manifest.py:234 `payload.encode("utf-8")` (before the atomic write) -> UnicodeEncodeError, a ValueError; the page catches only (ManifestError, OSError) (pages/boxmodel.py:2122-2124). Probe: encoding json.dumps({"a": "x\udcff"}, ensure_ascii=False) as UTF-8 printed `UnicodeEncodeError True False` (ValueError yes, OSError no). Self-only.

## Answers to the caller's 8 asks (short)
1 for_write at point of use: see LIST above; gaps = SEC-1 (derived path), SEC-2 (tool writes where the STR says), group E (editor grant, no confine).
2 hidden-but-not-rechecked: tool choice (SEC-4), mpi_np/num_partitions bounds (SEC-4), Custom Options (SEC-6, visible to every editor, not hidden). Admin page: every mutation re-checks `_is_admin` on the live identity (admin.py 103-127) -- nothing. Files/Box model: gated server-side -- nothing.
3 writes outside the roots: yes via SEC-1 (ensemble label) and SEC-2 (run name / STR file names); an editor grant reaches only the owner's stored work_dir (group E, SEC-8). Another user's job state: state records sit in job_state_dir (0700, outside user roots unless an operator points it inside -- not checked, improvement); the stdout/stderr names are reserved in uploads (`_JOB_FILE_NAME`).
4 downloads: token = secrets.token_urlsafe(16) per session registry, TTL 300 s, max 16; the route needs a valid cookie of ANY user, token not bound to the user; served path is not re-confined and follows symlinks at serve time; survives an unshare or a role change within the TTL; logout ends the session (registry is per session). No app primitive creates a symlink in a project (only temp-dir symlinks in lgr_service.py:65 and results_cache.py:115), so the swap needs shell access -- not a finding.
5 identity: live identity (LiveWSIdentity revalidating `_wsauth` per call) is used by every gate I read; the handshake snapshot (app.py:983-984) feeds only the cosmetic role fallback (app.py:1042); `current_user_role` cosmetic only; audit rows take the live user. Checked, nothing.
6 reactive: connect-time setInputValue all deferred (app.py 555-600, 735-760); dynamic handlers use _registered_handlers dedup (home, files); no unawaited coroutine (extended scan); no self-write loop besides terminating consume-and-clear; physics selects all go through `_select` (stored value injected) except the assimil mode select, which injects the stored value itself (physics.py:771-779). Guard blind spots: LIST above.
7 session-closing exceptions: SEC-3 (+ addendum).
8 HTML: legend, tooltips, log lines, badges escaped or fixed strings. Checked, nothing.
job_runner.py: read whole; spec on stdin, guarded finalize UPDATE -- nothing.

## IMPROVEMENTS
I-1 Make confine_path keep its contract: catch OSError (ENAMETOOLONG, ELOOP, EACCES) inside and re-raise ValueError -> closes SEC-3 at 47 sites at once.
I-2 Run SHYFEM tools under an account (or a sandbox: bubblewrap/landlock, cwd-only) that cannot read the app's .env/DB, and chmod 640 the .env -> SEC-6 and SEC-2 lose their reach even if a new flag or STR key slips through.
I-3 One `resolve_tool_path(name, workdir)` helper used by the Run validator, Ensemble and the workflow engine (which already has the rule, workflow.py:257-285) -> SEC-2 closed in one place.
I-4 Bind download tokens to the user id and re-confine + O_NOFOLLOW at serve time -> a token or a path change after registration can no longer serve a file the user lost access to.
I-5 Make the shield and PATH_SAVE guards derive their lists (every async effect that awaits a tool run or to_thread write; every handler that writes) instead of fixed rows; check `for_write=True` and that the sink's path is the confined name -> SEC-1/SEC-5 shapes caught by CI.
I-6 Per-user quota (or count clones/imports against the user) and validate job_state_dir is outside the user roots at startup -> no orphaned unquota'd copies, no state files reachable from a user home.

## FINAL CORRECTIONS (supersede text above)
- SEC-6: ShyfemWrapper.run_shyelab (shyfem_wrapper.py:1085 `args = list(options)`) and run_command (shyfem_wrapper.py ~363 `cmd = [str(exe)] + args`) do no filtering -- the chain input.custom_options() -> split() -> argv is proven unfiltered by reading. The parse message is `write(6,*) 'cannot parse string: ',trim(string)` (netcdf.f90 ~2956) = stdout; gfortran `stop 'msg'` exits 0; the page shows `=== STDOUT ===\n{result.stdout}` in BOTH branches (postprocess.py:527-560, success and failure). So the leak does not depend on how the run is marked.
- SEC-8: re-read home.py:1281-1343, quote confirmed (1330 `dest_path = grid_dir / src_path.name`, 1338-1339 copy2 unless samefile). Nothing refuses or warns first. The whole handler is unchanged since the baseline -> "older" (drop "samefile guard is newer").
- SEC-5: #420 covers only `_submit_job`/`_launch_workflow` submits (gh issue view 420: "finds two bare ones, both in pages/run.py"); #411 covers cancel(). Clone and the Grid Prep / Partitioning tool runs (grid_prep.py:375, :476; partitioning.py:249, confirmed by grep) are not in either. Quota confirmed: per project, `_sum_project_bytes` = sum(ProjectFile.size_bytes) + cache (file_service.py:623-632), default 5000 MB (config.py:357-358) -> a folder with no project row is never counted. Correct ref: tests/test_home_work_off_loop.py:31.
- SEC-7 route (no crafted message): the new "bob" opens New Project and picks the old folder name; `_create_project` calls `new_project_path(input.project_dir(), user, allow_existing=True)` (home.py:811-814, "A picked existing folder is reused") -> a new project row over the old folder, and every page lists its files. The kept home is documented (auth_service.py:213); the finding is the username reuse.
- SEC-4: mpirun sentence removed (not run).
- SEC-1 title severity: medium on laguna (root has "." and "-"), high on the default root /data/shyfem. R-02 commit d00f5475.
- Audit (ask 5): read audit_service.py (whole, 143 lines): the actor is an argument. Callers: admin `_audit` takes current_user() first, the handshake get_current_user() only as fallback (admin.py:251-265); home `_audit_sharing` gets `actor = _user()` = current_user() (home.py:492-494, 1631); middleware passes the HTTP user. Nothing.
- Sharing (sharing_service.py whole): role allow-listed in the service (SHAREABLE_ROLES, :25-36); ownership is checked only in the page (`_sharing_denied_reason`), the service has no owner check -- fine while the page is the only caller.
- grid_map `_handle_click` calls on_box_click bare from a sync effect: the only callers pass boxmodel.py:2345 `def _on_box` (sync). Nothing.
- Handler list W labels verified by AST print: _run_shypre 330 W; _run_shybas 440 W + 459 R; _batch_run 619 R + 633 W; _batch_convert 785 R + 799 W; _run_preset 1108 R + 1115 W; compare _generate_comparison_report: no confine call (group E).
- Ask 8 rests on a package-wide grep of `ui.HTML(`: 6 sinks; results_map legend and log_viewer escape; admin badges are fixed strings; admin.py:765 puts `e["action"]` raw into HTML but every audit action string is a code literal (admin, home, auth_service, middleware) -> hardening only; tutorial `_md_to_html` renders static tutorial text.
- Ask 4 "logout ends the download": by reading (logout deletes the session row; the route needs a valid cookie).
- Ask 3 admin: confine_path's admin roots are user_data_root and work_dir (config.py:650), so an administrator may write into any user's home BY DESIGN; outside both roots only through SEC-1/SEC-2 like any user.
- Ask 2: Mesh Builder `_on_save` and Grid Prep runs are write-confined server-side (only SEC-3's OSError gap); nothing hidden-only there.
READ: shyfem_ui/services/audit_service.py (whole)
READ: shyfem_ui/services/sharing_service.py (whole by grep of every def/check; 155 lines)
NOT READ: visualize.py diff (only 240-300, 495-530), most of physics.py (only 1395-1570 + select grep), file_browser, timeseries, project_select (part), simulation.py (only 300-330), ibm.py, boundary_editor (grep only), most of boxmodel.py and mesh_builder.py

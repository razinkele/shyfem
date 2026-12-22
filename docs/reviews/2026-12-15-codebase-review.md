# Codebase review, 2026-12-15

Code reviewed: `main` = 3b98f241 (core v8.7.0, shyfem-ui 0.8.5). Read only:
nothing in the live tree was changed, nothing was built.

Method: eight reviewers, one per area, each told to look hardest at what a
review of one pull request at a time cannot see (two changes that are right
alone and wrong together, a guard that does not reach the decision, a check
that cannot fail, an error path that reports success). The coordinator then
re-checked every finding before it went in here: **probe** means the
coordinator re-ran a probe and saw the failure; **read** means the lines
were read and the path holds, but nothing was run. Evidence, probes and the
verification log are in `docs/reviews/evidence/2026-12-15-codebase-review/`
(`round2/VERIFY.md` lists each verdict).

A first attempt at this review stopped at a usage limit at 01:04 with no
report; its raw material is in the same evidence folder.

**Result: 56 findings, all re-checked: 3 high, 20 medium, 33 low**, plus
improvements. The areas: UI security (8), UI services (11), the coordinator's
own (2), restart (9), MPI (2), Lagrangian (3), physics (4), tools (6),
build/CI/gates/documents (12); SVC-8 and SEC-5 are one fault, counted once. 
Where the defects are new: in the UI, most job findings come from the
detached-job work since the 2026-10-20 baseline (J-01/J-08: SVC-1, 2, 3, 4,
7; SVC-5 became reachable through it), plus SVC-10, SVC-11 and SEC-5. The
three high findings and almost all core and tool findings are in older code;
the core changes since July held up wherever the reviewers probed them.

**Status when this report was published (2026-12-20).** The report was
held back until the three high findings were fixed on the live server; the
text below is as written on 2026-12-15.

- SEC-6: fixed by #442, SEC-1 by #443, SEC-2 by #444 (merged and deployed
  2026-12-15).
- The UI's `.env` is no longer world-readable (`-rw-r-----`, group `shiny`,
  2026-12-20), and the bootstrap admin password was changed on 2026-12-20.
- Act first, item 3: 165 GB free on 2026-12-20.
- Act first, item 4: TOOL-5 and TOOL-6 by #446; TOOL-4, TOOL-1 and the
  tools' endless file-type probes of TOOL-2 by #447; RST-1, RST-2 and
  PHYS-2 by #448 (merged and deployed 2026-12-18).
- Fixed after publication, each merged and deployed on laguna by
  2026-12-22: SVC-8 / SEC-5 by #470 (a clone is checked against the
  storage limit and the free disk space first, leaves out the box-model
  cache, and removes its folder when the copy or the records fail; a
  worker that stops during the copy can still leave the copied folder
  without a project record, which is logged); the rest of TOOL-2 by
  #471 (a time limit on tool runs started from the UI); SEC-4 by #472,
  and its Post-process part by #473; SEC-8 by #474; SEC-3 by #475 (paths
  the server cannot resolve) and #476 (forged field values); SEC-7 by
  #477. Follow-ups that came out of SEC-7 are #478 to #481.
- The other findings are as they were on 2026-12-15 unless a later pull
  request says otherwise.

## Act first

1. **SEC-6: any user can read one line of any file the service can read,
   through Post-process → Custom Options.** On laguna that includes the
   UI's `.env`, which is world-readable (`-rw-rw-r--`, checked with `stat`)
   and, by the reviewer's key-name check, holds the bootstrap admin password
   on a line that the trick prints (the coordinator showed the leak with a
   fake file only and did not open the real one). The tools run
   as the same user (`shiny`) that must read the `.env`, so tightening its
   mode (0640, group `shiny`) keeps other local accounts out but does not
   stop this. The fix is in the code: replace the free-text options with a
   list. Until then, rotate that password if it is still the admin's.
2. **SEC-2 and SEC-1: a run can write outside the user's folders.** The STR's
   run name (and basin, `restrt`) is never confined, and an Ensemble
   parameter name that starts with `/` moves a member's run folder anywhere
   the service can write.
3. **The disk is full (about 4 GB free)**, and several findings below turn
   that into lost or wrong data: a failed STR save cuts the file (SVC-9), a
   failed clone leaves an orphan copy outside every quota (SVC-8), failed job
   records leave jobs running for ever or tools running unsupervised
   (SVC-2, SVC-3, SVC-4).
4. **Results that are silently wrong (exit 0, no warning).** TOOL-5 (basin
   and node averages of a 2D variable in a 3D file, 9.5× too small), TOOL-6
   (NetCDF writes 0.0 below the bed, read as water), TOOL-4 (a long node
   list loses nodes), TOOL-1 ("identical" files that are not), RST-1 and
   RST-2 (the ice model, the sediment-transport state and AQUABC restart
   from their initial state), PHYS-2 (the
   simple-sediment bed mass lost at a restart). Anyone with results from
   these paths should re-check them. TOOL-2 belongs here too: a valid grid
   whose title has a Lithuanian letter makes eight tools spin for ever, and
   the UI sets no timeout on tool runs.

## Findings

Severity is the reviewer's, adjusted by the coordinator where noted.

| ID | Sev. | Area | Finding | Checked |
|---|---|---|---|---|
| SEC-6 | high | UI | Custom Options reach any shyelab flag; `-ncglobal <file>` prints a line of any readable file | probe (fake file, through the page's option builder and `run_shyelab`) |
| SEC-2 | high | UI + core | STR run name / basin / `restrt` not confined; the model writes where the STR points | probe (live model) |
| SEC-1 | high | UI | Ensemble member folder escapes through a parameter name starting with `/` | probe (folder name); copy + submit read |
| COORD-1 | medium | UI | 9 of 17 simulation templates are refused by the model; a test requires the faulty key | probe (live model) |
| COORD-2 | medium | UI | Physics → Wave Coupling saves `iwave`/`dtwave` in `$para`; the model stops (exit 7) | probe (live model) |
| SVC-8 / SEC-5 | medium | UI | Clone: no size or free-space check, partial copy left on failure or closed tab, outside every quota | probe |
| SVC-1 | medium | UI | A queued job lives only in its worker's memory: lost at worker stop, failed by a second worker | probe |
| SVC-9 | medium | UI | STR/GRD saves rewrite in place; a failed write cuts the user's file | probe |
| SVC-5 | medium | UI | A workflow is recorded CANCELLED at a worker stop; later steps never run | probe |
| SVC-2 | medium | UI | After a failed end write a finished job is set back to RUNNING for ever (extends #415) | probe |
| SVC-3 | medium | UI | A failed pid write leaves the tool running unsupervised while the job says FAILED | probe |
| RST-1 | medium | core | A restart silently re-initialises the ice model and the sediment-transport state | read |
| RST-2 | medium | core | AQUABC: restart table says ecology restored; the restart routines are empty stubs | read |
| RST-3 | medium | CI | The CI restart rows pass on a cold start (no restart file read) | read |
| MPI-2 | medium | CI | Seven MPI gates from November are run by nothing automated | read |
| RST-6 | low | core | Restart with another tracer count ends in an unguarded `deallocate` | read |
| RST-4 | low | core | `flgrst` read in single precision: ids 9/10 knock out lower ids | probe (float32) |
| RST-5 | low | gates | No v18/v19 restart fixture; skipped fidelity cases still exit 0 | read |
| RST-7 | low | core | No upper bound on the restart version; a v21 file is read as v20 | probe |
| RST-8 | low | tools | `rstinf -checkval` checks nothing, exit 0 | probe |
| RST-9 | low | core | `ityrst = 2` logs the requested time, not the record used | read |
| SVC-10 | low | UI | A failed shyelab run is renamed over the earlier result | probe (real tool) |
| SVC-4 | low | UI | A failed first history commit drops the re-attach list | probe |
| SVC-6 | low | UI | PETSc runs: no outputs listed, progress stays 0 | probe |
| SVC-7 | low | UI | Any SIGTERM to a supervisor (reboot) is recorded as a user's cancel, no email | probe |
| SVC-11 | low | UI | Mesh Builder "shybas" writes and parses on the event loop (seconds per million points) | read |
| SEC-7 | low | UI | A deleted user's home is inherited by a new account of the same name | read |
| SEC-8 | low | UI | Import Grid overwrites a different `GRID/<name>.grd` | read |
| SEC-3 | low | UI | A name over 255 bytes raises OSError past 47 ValueError-only handlers; the session closes | probe |
| SEC-4 | low | UI | Run/Ensemble accept any allowlisted tool, not the page's list (the shyparts remark is true for Run) | read |
| MPI-1 | low | build | `mpi_dummy.f90` is compiled by nothing and no longer compiles | read |
| LGR-1 | medium | core | Connectivity (`icnn > 0`): negative release element used as an index; default `idtcnn = 0` divides by zero | read |
| LGR-2 | low | core | Under MPI only `ilagr = 3` is refused; `ilagr = 4` or `< 0` runs the refused 3D path | read |
| LGR-3 | low | core | `lintop` is ignored by the regular and random vertical releases | read |
| PHYS-1 | medium | core | OpenMP loops of toxi, mercury, AQUABC make MPI collectives from worker threads (the July btask fix does not reach them) | read |
| PHYS-2 | low | core | Simple sediment (`issedi = 1`) restart restores `conza` only; bed mass and height restart from 0 | read + July run log |
| PHYS-3 | low | core | WW3 coupling passes Sxy and Syy to `diffxy` swapped (WWM path is right) | read |
| PHYS-4 | low | core | Simple-sediment sinking moves concentration, not mass, between layers (3D) | read |
| TOOL-5 | medium | tools | `shyelab -averbas` / `-node` average a 2D variable of a multi-layer file over the whole column (ulva quota 9.5× too small), exit 0 | probe |
| TOOL-4 | medium | tools | `shyelab -node` list over 256 characters is cut inside a number: wrong last node, rest dropped, exit 0 | probe |
| TOOL-2 | medium | tools | Eight tools never end on a file that starts with a negative record marker, e.g. a valid GRD whose first comment has a non-ASCII letter | probe |
| TOOL-1 | medium | tools | `shyelab -diff` says "files are identical" when the second file has more records | probe |
| TOOL-3 | low | tools | An option after the file name is ignored: `shyelab FILE -split` does nothing, exit 0 | probe |
| TOOL-6 | low | tools | NetCDF output writes 0.0 below the bottom instead of the declared `_FillValue` | probe |

| GATE-1 | medium | CI | CI never compiles a non-default build: not production's `NETCDF=true`, not EUTRO, MERCURY or PETSC | read |
| GATE-2 | medium | gates | weutro `check_eco.sh`: the NaN and Inf rows cannot fail with gawk; the pipe hides a shyelab crash | probe (the awk); shyelab runs: reviewer's |
| GATE-3 | low | build | "Clean build" `make clean && make fem` keeps every compiled module (`cleanall` is needed) | read |
| GATE-4 | low | CI | CI's first model test judges the exit status only (an error stop exits 0) | read |
| GATE-5 | low | build | `OMP=false` changes nothing (`-fopenmp` is always on), yet CI and CLAUDE.md pass it | probe |
| GATE-6 | low | build | `bin/shyfem-petsc` is version 8.2.0; the Run page offers it in an 8.7.0 deployment | probe |
| GATE-7 | low | docs | Documents out of date (constants path, build variables, versions, the Intel MPI note) | read |
| GATE-8 | low | docs | Three "complete" claims of `CODEBASE_ANALYSIS.md` are false | probe (counts) |
| GATE-9 | low | repo | Two unused root scripts rewrite the live tree's sources by hard-coded path when run | read |
| GATE-10 | low | gates | weutro `check_omp.sh` says "bit-identical" but compares 6-digit means; never checks the thread count | read |
| GATE-11 | low | gates | `check_iheat8.sh` cleanup glob also matches another run's files | read |
| GATE-12 | low | gates | `check_lgr_bounds.sh` leaves a registered work tree on three error exits, and its scratch always | read |

## Details

### UI: security

**SEC-6 (high) Custom Options.** `postprocess_logic.py:210-211` returns
`custom_options.split()` as the argument list; `shyfem_wrapper.run_shyelab`
filters nothing. shyelab options that take a file (`-ncglobal`, `-nodes`,
`-areas`, `-dates`) open it without confinement, and `-ncglobal` prints the
first line without a `:` as `cannot parse string: <line>`
(`src/tools/shynetcdf/netcdf.f90:2956`) and exits 0. The page shows the
tool's stdout in its log on success and on failure. The only gate is the
editor role, which every user has on a project of their own.
*Fix:* a fixed list of flag-only options, or confine every file argument.
Also: rotate the bootstrap admin password if it is still in use; `.env` to
0640 with group `shiny` (`shyfem-ui/` is already `razinka:shiny` setgid),
which stops other local accounts but not this path, because the tools run
as `shiny`; for that, run the tools under an account that cannot read the
`.env` (improvement below).

**SEC-2 (high) STR paths.** Line 2 of `$title` is the run name and every
output is `<runnam>.<ext>`; line 3 (basin), `$name` files and `restrt` are
read the same way. `pages/run.py:845-880` confines the STR and the working
folder only; `str_validator.py` checks none of these. A live run with run
name `../elsewhere/escaped` wrote `escaped.hydro.shy` and `escaped.inf`
outside its folder. The workflow engine already refuses an outside basin
(`workflow.py:257-285`). An absolute run name also makes "Continue from
job" raise `NotImplementedError` (`run_logic.py:344`), which closes the
session. *Fix:* one helper used by the validator, Run, Ensemble and the
workflow: the run name is one plain name, every file value resolves inside
the working folder through `confine_path`.

**SEC-1 (high on the default data root, medium on laguna) Ensemble.**
`_combo_label` (`pages/ensemble.py:1198-1213`) keeps `/`, and the member
folder is `work_dir / label`, so a parameter named `/data/shyfem/bob/loot`
gives the run folder `/data/shyfem/bob/loot_1`; the inputs are copied there
and the job runs there. Only `.` and `-` are rewritten, so on laguna (root
`/home/razinka/.shyfem-ui/users`) only dot- and dash-free folders are
reachable. *Fix:* labels from `[A-Za-z0-9_=]` or `run_NNN`; assert the
member folder's parent is the confined folder.

**SEC-7, SEC-8, SEC-3, SEC-4 (low)** as in the table. SEC-3's fix belongs in
one place: `confine_path`, `validate_path` and `validate_save_path` turn
`OSError` into `ValueError`.

### UI: templates and the Physics page (coordinator)

**COORD-1 (medium: the run fails at once with a clear message, nothing is lost).** `generate_template` (`services/simulation_logic.py`)
writes nine of its seventeen templates in a form the model refuses while
reading the STR: `nlv` in `$para` (basic_3d, baroclinic,
sediment_transport, water_quality, tidal_estuary), `tempn` in `$name`
(thermal, ice_model), `iwave` in `$para` (wave_coupled), unnumbered
`$bound` (tidal, and tidal_estuary once `nlv` is removed). The UI validator
flags only the two `$bound` ones, and `tests/test_str_templates.py:60-62`
asserts that `nlv` is present: the test requires the fault. *Fix:* correct
the nine; add a test that feeds every template to the real model where a
build exists, and a key/section table check where it does not.

**COORD-2 (medium).** The Wave Coupling panel files `iwave`, `dtwave` under
`para` (`pages/physics.py:210`); `def_para.f90:1964-1991` defines them in
`$waves`; the model stops with "parameter is in wrong section" (exit 7).
Of the 107 parameter/section pairs the page writes, these are the only
wrong ones. `physics.py:1603` reads `iwave` from `para` for the Waves
indicator, so writer and reader must move together.

### UI: jobs, saves, caches

**SVC-8 / SEC-5 (medium) Clone.** `project_export.py:336-339` copies the
whole project (`.boxmodel_cache` included, 702 MB for the Curonian project)
with `shutil.copytree` before the 5000 MB limit is checked (440-445), with
no free-space check and no cleanup; `home.py:1474-1482` only notifies. A
closed tab cancels the awaited copy (`_do_clone` is not in the shield list,
`tests/test_effect_units_shielded.py:34`), and the project row is never
written. A folder without a row is counted by no quota and seen by no page.
*Fix:* one shielded clone-and-register unit that checks size against limit
and free space, ignores `.boxmodel_cache`, and removes the folder on any
failure.

**SVC-1 (medium) Queued jobs.** A job waiting for one of the
`max_workers` slots has no supervisor, launch record or owner mark. When
its worker stops (idle timeout), the next worker fails it 'orphaned at
server restart'; during a `restart.txt` deploy the new worker fails it
while the old one still holds it, and the old one then shows it RUNNING for
ever. Probe: 2 submitted, 1 tool start. `tests/test_job_reconciliation.py:115-141`
asserts the current behaviour. *Fix:* a durable owner for a queued row,
re-submitted when its owner is dead.

**SVC-9 (medium) In-place saves.** `StrParser.save` (`parser_str.py:596-601`),
`GrdParser.save` (`parser_grd.py:578`) and the STR editor
(`str_editor.py:281`) truncate the user's file, then write. Probe: a failed
save left 1000 of 6472 bytes, last `$end` gone, while the page said "Save
error". Upload already writes atomically. *Fix:* one `atomic_write` helper
(temporary file + `os.replace`) for all of them and `stage_grid`.

**SVC-5 (medium) Workflows.** `workflow.py:887-889` takes the shutdown
cancel for a user's cancel, records CANCELLED and ends; the step's job
completes under its supervisor, later steps are never submitted, and
`reconcile_orphaned_workflows` looks only at PENDING/RUNNING. Extends #104.

**SVC-2 (medium), SVC-3 (medium), SVC-4 (low) Job records on write
failure.** `_finalize_row` returns False both for "another writer won" and
for "my write failed", and `_adopt_row` (`job_local.py:482-493`) then
copies RUNNING back (extends #415). In the supervisor, a failed pid write
(`job_runner.py:83-99`) records FAILED and returns while the tool runs on,
uncancellable. A failed commit of the first history load drops the
re-attach list (`job_local.py:209-225`).

**SVC-10, SVC-6, SVC-7, SVC-11 (low)** as in the table.

### Core: restart

**RST-1 (medium).** No restart record holds the ice state (`icevars`, 23
values per node) or the sediment-transport state; both are initialised at
their first call whatever the restart did, and the old sediment restart
read (`sedim_admin.f90:3923-3953`) is dead (`icall` starts at 1). The log
still says "A restart has been performed". The 8.7.0 CHANGELOG lists these
models as "not made exact"; in fact they are reset whole. *Fix:* warn or
abort for `icemod > 0` / `isedi > 0` now; version 21 records later.

**RST-2 (medium).** `restart.f90:737-738` writes `ieco = ibio`; the AQUABC
`read/write/skip_restart_eco` (`aquabc_II_fem_interface.f90:4815-4829`)
are empty, so the table shows id 6 restored and AQUABC starts from its
initial conditions. A file written by EUTRO and read by AQUABC loses sync.
*Fix:* make the stubs abort as the NONE dummy does, or write `ieco = 0`.

**RST-3 (medium).** The two restart rows CI runs (feature battery,
`check_mpi.sh` check 3) read with `ityrst = 1` and test only "simulation
end"; a missing file gives a cold start with exit 0 (`restart.f90:236-245`).
*Fix:* require "A restart has been performed" once per process, and delete
the `.rst` before the write run.

**RST-4 … RST-9 (low)** as in the table. RST-4's fix is one word:
`dgetpar('flgrst')`.

### Core: MPI layer

**MPI-2 (medium).** `check_ghost_gather_mpi`, `check_subset_order_mpi`,
`check_mpi_venlag`, `check_wetdry_mpi`, `check_sedimt_mpi`,
`check_partition_areas`, `check_partition_file` are referenced by no
workflow, Makefile or `check_mpi.sh`. Each gate itself can fail. *Fix:*
add the fast ones to `check_mpi.sh` as sub-checks 15 and up.

**MPI-1 (low).** `PARALLEL_MPI` is fixed to `NODE`, so `mpi_dummy.f90` is
never built, and `mpi_basin.f90:1222` calls `shympi_env_is_set`, which only
`mpi_node.f90` defines. *Fix:* delete the dummy and the Makefile branch.

The reviewer found the main MPI changes of November (#238, #263, #268)
sound: the ghost check is reached by every process, colouring is global,
and no MPI call is reachable from a deferred OpenMP task.

### Core: Lagrangian module

**LGR-1 (medium) Connectivity.** A particle's release element is stored
negative until its release record is written (`lagrange_inout.f90:159`),
and the sign is turned only in `lgr_output`, at output steps (1019).
`lagr_connect_count`, called by the trackers every step, uses the element
unchanged as an index (`lagrange_connect.f90:559`,
`i_connect_elems(ie_orig)`), so a fresh particle reads outside the array:
a garbage value stops the run with a misleading "no source", a positive
one lets the atomic counters write out of bounds. Separately the default
`idtcnn = 0` (`def_para.f90:2095`) gives `mod(it,0)` at
`lagrange_connect.f90:227`, an integer division by zero. The UI's Physics
page offers `icnn`. No gate runs connectivity on one process.
*Fix:* `abs()` of the stored element, as `lgr_release_depth` already does;
refuse `idtcnn <= 0`. Not run.

**LGR-2, LGR-3 (low)** as in the table.

The reviewer checked every field of the particle record against pack and
unpack, the particle file, the restart reader, copy, remove and insert,
and found no gap; no shared `save` or unprotected counter in the OpenMP
particle loop; no argument-count mismatch in `src/` (a probe over every
call). The MPI reviewer's open question (a cut node ring at a ghost node in
`find_elems_to_segment`) is not reachable: the only release that uses it
(`lgrpps`) is refused under MPI before the first release.

### Core: physics and ecology

All four findings are in code older than July; the reviewer read every
change since July in these files (k-epsilon wall conditions, turbulence
initialisation, TVD, `iheat = 8`, the `sedimt` reduction, the ring
rotation, the mercury diffs) and found nothing wrong in them.

**PHYS-1 (medium) Threads making MPI calls.** July's N11 fix put
`TASK IF(btask)` on the scalar tasks so that, on several processes, they run
on the master thread. Four older loops have no such guard:
`toxical.f90:310`, `mercury.f90:590` and `:608`,
`aquabc_II_fem_interface.f90:1157`. Each is an `!$OMP PARALLEL` loop over
state variables calling `scal_adv`, which reaches `shympi_exchange_3d_node`,
`shympi_max` and `shympi_sum`; MPI is initialised `MPI_THREAD_FUNNELED`.
With a hybrid build (the live binary is one), several processes and
`nomp != 0`, threads of one rank run collectives of different variables at
once: a hang, or one variable's stability maximum or halo used for another.
Only toxi is built into the live binary. weutro's loop was removed for the
same reason in June (50aa62a6). *Fix:* `IF(.not. shympi_is_parallel())` on
the four regions, or serial loops as weutro. Not run; one 2-rank × 4-thread
toxi run against `nomp = 0` settles it.

**PHYS-2 (low) Simple-sediment restart.** `read_restart_ssedi`
(`simple_sedi.f90:670-679`) initialises, which zeroes `conzs`, `conza`,
`conzh`, then reads `conza` only; nothing rebuilds the other two
(`convert_bottom_sediments` has no caller). In the July restart runs in the
live tree the bed mass of the `sedimt:` line falls from 0.575525E+10 to
0.206175E+07 at the restart. Erosion is still limited correctly (it uses
`conza`), but the `.ssed.shy` variables 851 and 853 and the mass balance
restart from zero. The MPI gates compare serial with MPI, which lose it the
same way. *Fix:* write all three, or rebuild at the first step after a
restart.

**PHYS-3 (low; WW3 is not compiled here).** `ww3.f90:568-569` passes
`(sxx, sxy, syy)` to `diffxy(SXX3D, SYY3D, SXY3D, …)` (`:831`), so with
`iwave = 11` the force uses Syy where Sxy belongs; the WWM call
(`waves_admin.f90:542`) has the right order. The same code is upstream. A
matching swap inside the WW3 library cannot be ruled out without its
source: check that before changing the call (the #395 lesson).

**PHYS-4 (low).** `simple_sedi.f90:246-247` moves the sinking concentration
`dc` from layer `l` to `l+1` unchanged; mass is conserved only if both
layers have the same thickness. 2D runs are not affected. *Fix:* scale by
`h_l / h_(l+1)`.

### Tools

**TOOL-5 (medium) Averages of 2D variables in 3D files.** A 2D record
(`lmax = 1`) in a file with several layers arrives with zeros in layers
2..n. `shy_make_basin_aver` (`shy_util1.f90:281-296`) sends every variable
except the water level to `make_aver_3d` with the node's layer count, so
the average is the surface value times top-layer volume over column
volume; the `-2d` path has the `lmax == 1` guard this one lacks (206-207).
The `-node` vertical averages (`shyelab_nodes.f90:587-596`) do the same.
On the weutro 3D case the ulva quota (742) averages 0.019 against an
area-weighted surface average of 0.1812, and one node's vertical average
is 1.538 where the field is 35.0 at every layer it has. Exit 0, no message.
The UI's Basin Average runs on any `.shy`. *Fix:* `make_aver_2d` for
`lmax == 1`, the same in the node series; a `check_averbas.sh` row on a file
with a 2D and a 3D variable.

**TOOL-4 (medium) Long node lists.** `clo` accepts string values up to 1024
characters, the receiving variables are shorter (`elabutil.f90:140`,
`character*256 nodelist`; also `-nodes`, `-areas`, `-dates`, and 10 for
`-outformat`), and the assignment cuts silently. `-node 1,2,…,100` (291
characters) extracts 89 nodes, the last of them node 8, exit 0. The UI's
node-list check has no length limit, so about 52 four-digit nodes reach
this. *Fix:* one length check in `clo_get_option_s` (exit 7) covers every
string option of every tool, and with `length=` in `clo_get_file` the
file names of #431 too.

**TOOL-2 (medium) Tools that never end.** The file-type probes do an
unformatted read on a file of unknown type (`basin.f90:645`,
`io_shy.f90:842`, `femfile.f90:782`, `io_ext.f90:264`, `io_flx.f90:272`).
When the first 4-byte record marker is negative and its continuation is
missing, libgfortran loops in `read`/`lseek` and none of `iostat=`, `err=`,
`end=` fires. A valid GRD whose first line is `0 Ążuolas test grid` makes
`shybas` and `shyparts` run until killed (the same grid with "Azuolas"
exits 0); `shyelab`, `shyplot`, `femelab`, `lgrelab`, `extelab`, `flxelab`
hang the same way on such files. The UI runs `shybas` and `shyparts` on
user grids and has no tool timeout by default
(`command_timeout_seconds = None`): such a job holds a CPU until cancelled.
`check_tool_exit.sh`'s wrong-file rows all start with a positive marker.
*Fix:* one helper reads the first marker with `access='stream'` and answers
"not this type" when it is ≤ 0 or larger than the file.

**TOOL-1 (medium) `shyelab -diff`.** The loop is driven by the first file
(`shyelab1.f90:415-445`); when it ends with no difference the verdict is
"files are identical" and `exit(99)`, so extra records in the second file
are never seen, and record times are not compared (the check at :440 is
commented out). `rstinf diff` got the record-count fix in #332; this did
not. `check_stress_wind.sh` uses this verdict but first checks that both
runs ended, so it is not affected today.

**TOOL-3, TOOL-6 (low)** as in the table. TOOL-6: below the bottom, and in
layers 2..n of a 2D variable, the NetCDF output holds 0.0 while
`_FillValue` is -999, so readers that mask by `_FillValue` (xarray, CDO,
ncview) take those zeros as water values.

### Build, CI, gates, documents

**GATE-1 (medium) What CI compiles.** CI installs the NetCDF libraries but
both builds use the default `NETCDF = false` (`fortran-ci.yml:46`, `:145`;
`Rules.make:281`), so `elab_nc.f90`, `nc2fem`, `ts2nc` and everything under
`ECOLOGICAL=EUTRO`, `MERCURY=true`, `SOLVER=PETSC` reach `main` uncompiled.
Production is built with NetCDF (the UI's map viewer needs it). This has
happened: `ts2nc.f90` was broken from March to October (45834b6c: "only
compiled with NetCDF, which is why nobody saw it"). *Fix:* a compile-only
step with `NETCDF=true … ECOLOGICAL=EUTRO`, and one with `MERCURY=true`
(owner's decision: it is a workflow change).

**GATE-2 (medium) `weutro_box/check_eco.sh`.** The awk converts each value
with `+0` before testing it for `NaN` (`:54-61`); gawk, this host's awk,
turns "NaN" and "Infinity" into 0, so the "no NaN" and "DO in range" rows
pass on a field that has gone NaN or Inf. The status is awk's, so a
shyelab that dies part way also passes. The reviewer ran the gate's lines
on a file with one NaN (shyelab died with SIGFPE after 168 records: PASS)
and one Inf (PASS). *Fix:* test the text before converting; `pipefail`.

**GATE-3 … GATE-12 (low)** as in the table. Worth knowing:

- GATE-7 corrects `CLAUDE.md`: since 73e03b20 the top-level `make fem` runs
  `check_mpi_vendor` and refuses Intel MPI; only builds started in a
  sub-folder (`cd src && make`) still skip that check.
- GATE-8: of the 1061 `stop` statements counted in `src/shyfem`, 1030 are
  `stop 'error stop …'` lines, which is the known #338 class; the finding is
  that the document says "all replaced", "0 remaining" (there are 119
  numbered `go to`, 96 of them in `matrix_inv.f90`) and "100 %" (12
  `allocate` without `stat=`).
- GATE-9: `add_allocate_checks.py` and `fix_allocate.py` are not used by
  anything; running either one from any checkout edits the live tree.

The reviewer's table of every gate script against CI is in
`evidence/…/round2/gates/report.txt`. The cheapest additions that would
have caught a fix commit of the last two months: `test_lgr_drivers.sh`
(fake programs, seconds), `bin/test_convert_error_stop.py` (run by
nothing), `check_make_init.sh`, the NetCDF/EUTRO compile step, and
`grep "simulation end"` in `util.sh`'s `Run`; plus, from the other
reviewers, the seven MPI gates (MPI-2) and a restart row that requires
"A restart has been performed" (RST-3).

## Improvements (not defects)

- One `atomic_write` helper and a free-space check (`shutil.disk_usage` with
  a margin) before run submit, clone, upload and cache build.
- Guards that build their lists from the code: the shield test and
  `PATH_SAVE_HANDLERS` are fixed lists and missed `_do_clone`,
  `_run_shyelab`, the Grid Prep and Partitioning tool runs, and the
  Ensemble folder.
- Run the SHYFEM tools under an account or sandbox that cannot read the
  app's `.env` and database.
- Restart: a cheap end-state check per fidelity case (`rstinf c.rst r.rst`
  must report no difference); gate the `mm_rst_*trunc*`, `conflict`,
  `periodic`, `repeat` STRs that nothing runs.
- `shympi_exit` claims not to call a barrier but does (no callers; remove).

## For the owner

- SEC-6: `.env` permissions and the bootstrap admin password (see Act first).
- shiny-server runs with `CPUQuota=50%` (a drop-in outside
  `override.conf`) and `KillMode=process`; UI job supervisors stay in that
  cgroup, so all model runs started from the UI share half a CPU. Intended?
- `.boxmodel_cache` has no size limit (702 MB per Curonian project).
- GATE-1: a NetCDF + EUTRO (and MERCURY) compile step in `fortran-ci.yml`;
  a workflow change, so yours to approve.
- `CLAUDE.md` is out of date in four places: "clean build" needs
  `make cleanall` (GATE-3), `OMP=false` does nothing (GATE-5), the constants
  path and the Intel MPI note (GATE-7: the top-level `make fem` now refuses
  Intel MPI). Production also needs `NETCDF=true …`, which its build
  commands leave out (GATE-1).
- `bin/shyfem-petsc` is 8.2.0 while the Run page offers it (GATE-6): rebuild
  with `make petsc`, or hide PETSc.
- PHYS-3 (WW3 argument order): someone with the WW3 sources should check
  for a matching swap inside the library before it is changed (the #395
  lesson).
- Disclosure: no public issue for SEC-6, SEC-2 or SEC-1 until the fix is
  live; this report stays off GitHub until then.

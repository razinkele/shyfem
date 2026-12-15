# Coordinator's verification log, 2026-12-15 (second attempt)

Times are EET, taken from the session transcript (report = when the
reviewer's report arrived; checked = when the coordinator ran the checks).

Each reviewer finding, re-checked by the coordinator before it goes into the
report. CONFIRMED = the coordinator ran the check or read the lines and the
claim holds; PLAUSIBLE = the code path reads as claimed, not run.

## mpi (report 09:18 EET)
- MPI-2 medium, 7 MPI gates run by nothing automated: CONFIRMED (grep of the 7 names in workflows, check_mpi.sh, Makefile = none; other refs are CHANGELOG, a plan, comments).
- MPI-1 low, mpi_dummy.f90 compiled by nothing and no longer compilable: CONFIRMED (Rules.make fixes PARALLEL_MPI = NODE, MPI=false is $(error); mpi_basin.f90:1222 calls shympi_env_is_set, defined only in mpi_node.f90:795).
- I-1 shympi_exit reaches MPI_BARRIER despite "do not call barrier": CONFIRMED, no callers (cleanup only).

## rst (report 09:27 EET)
- RST-1 ice + sediment-transport state silently re-initialised on restart: CONFIRMED by reading (no restart refs in ice.f90/icemodel.f90; restart.f90 has no block; sedim_admin.f90:3923 icall=1 makes the bed_change read dead).
- RST-2 AQUABC restart stubs empty while ieco = ibio is written: CONFIRMED (aquabc_II_fem_interface.f90:4815-4829; restart.f90:737-738, 805-808).
- RST-3 CI restart rows pass on a cold start: CONFIRMED (fortran-ci.yml:64-73 and check_mpi.sh:183-190 test only "simulation end"; both read STRs ityrst = 1; restart.f90:236-245 continues cold with exit 0).
- RST-4 flgrst through real getpar: CONFIRMED (restart.f90:215; float32 of 1000000001 = 1000000000, 1011111111 = 1011111104).
- RST-5 no v18/v19 fixture, skipped cases exit 0: CONFIRMED (0 tracked .rst; lines 860/1997 SKIPPED; tally prints PASS with skips).
- RST-6 tracer-count mismatch -> unguarded deallocate: CONFIRMED by reading (restart read at shyfem_subs.f90:423 before tracer_init at 486; baccum fixed .false.; conz_common.f90:118 deallocates conz_aver allocated only under baccum). Not run.
- RST-7 no upper bound on restart version: CONFIRMED (reviewer probe: rstinf reads a v21 file with the v20 layout, exit 0; restart.f90 checks only nvers < 3).
- RST-8 rstinf -checkval checks nothing: CONFIRMED (probe: NaN file, no NaN mentioned, exit 0).
- RST-9 ityrst = 2 logs the requested time: CONFIRMED by reading (only atrst = alast in the blast branch).

## coordinator's own (re-run 09:03 EET on the live binary; files in ../coord-verify/)
- COORD-1 9/17 UI simulation templates refused by the model while reading the STR: CONFIRMED (nlv in $para: basic_3d, baroclinic, sediment_transport, water_quality, tidal_estuary; tempn in $name: thermal, ice_model; iwave in $para: wave_coupled; unnumbered $bound: tidal, and tidal_estuary once nlv is removed). UI validator flags only the 2 $bound ones.
- COORD-1b tests/test_str_templates.py:60-62 asserts "nlv" in the 3D templates: the test requires the faulty key.
- COORD-2 Physics Wave Coupling saves iwave/dtwave under $para (physics.py:210); model: "parameter is in wrong section", exit 7. physics.py:1603 also reads iwave from $para for the Waves indicator, so writer and reader must move to $waves together.

## uisvc (report 09:30 EET; probes re-run by the coordinator 09:31-09:32, same output; no stand-in tool left running)
- SVC-8 medium, clone copies everything (cache included) before any size/free-space check, partial folder left on failure: CONFIRMED (probe9 on the real clone_project with copyfile raising ENOSPC on file 3; project_export.py:336-339, home.py:1474-1482).
- SVC-1 medium, a queued job lives only in its worker's memory; lost at worker stop, failed by a second worker: CONFIRMED (probe6, probe1: 1 tool start of 2 submitted, row 'orphaned at server restart'). Pinned by tests/test_job_reconciliation.py:115-141.
- SVC-9 medium, STR/GRD saves rewrite in place, a failed write cuts the file: CONFIRMED (probe11: 6472 -> 1000 bytes, last $end gone; parser_str.py:596-601, parser_grd.py:578, str_editor.py:281).
- SVC-5 medium, workflow driver records CANCELLED at a worker stop, later steps never run, escapes reconcile: CONFIRMED (probe5: row cancelled, 1 tool start of 2 steps, reconcile 0). Extends #104.
- SVC-2 medium, _adopt_row puts RUNNING back after a failed end write: CONFIRMED (probe2b, probe2: memory running, no task, last event running->running). Extends #415.
- SVC-3 medium, failed pid write leaves the tool running unsupervised, row FAILED: CONFIRMED (probe3 pid: marker appears 3 s after the supervisor returned 1).
- SVC-10 low, failed shyelab output renamed over the earlier result: CONFIRMED (probe13, real bin/shyelab, rc 7, target replaced).
- SVC-4 low, failed commit of the first history load drops the re-attach list: CONFIRMED (probe4).
- SVC-6 low, PETSc runs judged as 'shyfem-petsc' with no outputs/progress keys: CONFIRMED (probe7).
- SVC-7 low, any SIGTERM to a supervisor recorded as a user's cancel: CONFIRMED (probe8: exit record cancelled True, row 'Job was cancelled').
- SVC-11 low, Mesh Builder shybas method writes/parses on the event loop: CONFIRMED by reading (mesh_builder.py:1500-1526, no to_thread).
- Ops note, not a defect: shiny-server runs with CPUQuota=50% (CPUQuotaPerSecUSec=500ms, from a drop-in outside override.conf) and KillMode=process; UI job supervisors stay in that cgroup. Owner to say whether intended.

## uisec (report 09:32 EET; checked 09:33-09:34; no secret was read: .env checked by stat only)
- SEC-6 high, Post-process Custom Options passes any shyelab option; -ncglobal <file> echoes a colon-less line of any readable file into the page log: CONFIRMED (postprocess_logic.py:210-211 custom_options.split(); netcdf.f90:2956 'cannot parse string:'; postprocess.py shows result.stdout on success and failure; gate is editor role = any user on own project; probe on a fake .env, line 51 shows the fake password). Live .env is -rw-rw-r-- razinka:razinka (world-readable); shiny-server run_as shiny.
- SEC-2 high, STR run name / basin / restrt never confined; the core writes where the STR points: CONFIRMED (live shyfem run with runnam ../elsewhere/escaped wrote escaped.hydro.shy + .inf outside cwd; run.py confines only the STR and the work dir; str_validator has no runnam check; workflow.py:257-285 has the rule for the basin only).
- SEC-1 high/medium, Ensemble member folder escapes via a parameter name starting with '/': CONFIRMED (_combo_label keeps '/', probe prints /data/shyfem/bob/loot_1).
- SEC-5 medium, clone cut by a closed tab or a failed copy leaves an orphan outside quota; _do_clone not in the shield list: CONFIRMED (test_effect_units_shielded.py:34 lists only _do_import_project). Same fault as SVC-8: merge in the report.
- SEC-7 low, a deleted user's home is inherited by a new account of the same name: CONFIRMED by reading (auth_service.py:143 exist_ok=True; delete_user keeps the home).
- SEC-8 low, Import Grid overwrites a different GRID/<name>.grd: CONFIRMED by reading (home.py:1338-1339).
- SEC-3 low, OSError from confine_path (name > 255 bytes) closes the session at 47 ValueError-only call sites: CONFIRMED (probe_long: OSError Errno 36, not a ValueError).
- SEC-4 low, Run/Ensemble accept any tool of the wrapper's allowlist (answers the shyparts remark: true for the Run page): CONFIRMED (RUN_TOOL_CHOICES used only for the select; run.py:836 takes input.tool_select() unchecked).

## lgr (report 09:38 EET; checked 09:38-09:39)
- LGR-1 medium, connectivity (icnn > 0) indexes i_connect_elems with the negative release element; idtcnn = 0 divides by zero: CONFIRMED by reading (lagrange_inout.f90:159 init%ie = -ie, flipped only in lgr_output at 1019, which runs only at output steps (lagrange_main.f90:417-424); lagr_connect_count is called from the trackers every step (main:1115/1307/1320/1349) and does i_connect_elems(ie_orig) unchanged at connect.f90:559; idtcnn default 0 (def_para.f90:2095), mod(it,itout) at connect.f90:227). Correction to the reviewer: idtcnn is read in seconds (connect.f90:112), not days*86400. Not run.
- LGR-2 low, the MPI refusal tests ilagr == 3 only, while ilagr = 4 or < 0 runs the 3D path: CONFIRMED by reading (lagrange_mpi.f90:425; main.f90:502-506; bvdiff default .true.). The UI offers only 0-3.
- LGR-3 low, lintop is ignored by the regular and random vertical releases: CONFIRMED by reading (lsrf used only at inout.f90:381).
- Hand-over question from mpi (find_elems_to_segment at a cut ring): settled, not reachable under MPI (lgrpps refused at lagrange_mpi.f90:434-440 before the first release).

## phys (report 09:46 EET; checked 09:46-09:47)
- PHYS-1 medium, the N11 btask fix does not reach the OpenMP loops of toxi, mercury, aquabc; worker threads make MPI collectives under MPI_THREAD_FUNNELED: CONFIRMED by reading (toxical.f90:310 bare !$OMP PARALLEL around scal_adv per state variable; scal_adv reaches shympi_exchange_3d_node, shympi_max x5, shympi_sum in concentration.f90; mpi_node_internal.f90:240 FUNNELED; nomp < 0 gives all threads per rank, iostr.f90:765-774, nothing forces 1 thread under MPI). Live binary is hybrid (reviewer: nm shows atoxi3d_._omp_fn.0); only toxi is built in. Not run.
- PHYS-2 low-medium, simple-sediment (issedi=1) restart restores conza only; conzs, conzh and the sedimt bed total restart from 0: CONFIRMED (simple_sedi.f90:670-679 init then conza only; init zeroes all three; convert_bottom_sediments has no caller; July run logs mm_rst_ssedi_write/read.inf: bed mass 0.575525E+10 -> 0.206175E+07 across the restart; in July the routine was called with bcheck = .true., check-only, so July's behaviour equals today's).
- PHYS-3 low, WW3 coupling passes Sxy/Syy swapped to diffxy: CONFIRMED by reading (ww3.f90:568-569 sxx,sxy,syy vs dummy SXX3D,SYY3D,SXY3D at 831; WWM call waves_admin.f90:542 in the right order). Medium confidence: a compensating swap in the WW3 library (not on this host) cannot be excluded (#395 lesson).
- PHYS-4 low, simple-sediment sinking moves concentration, not mass, between layers (3D only): CONFIRMED by reading (simple_sedi.f90:246-247, no thickness factor).

## tools (report 09:59 EET; probes re-run by the coordinator 10:00, same results; no tool left running)
- TOOL-5 medium, shyelab -averbas and -node average a 2D variable of a multi-layer file over the whole column (zeros below layer 1): CONFIRMED (eco_3d_light ulva quota 742: basin average 0.019 vs area-weighted surface oracle 0.1812; -node vertical average 1.538 vs surface 35.000; shy_util1.f90:281-296 sends every non-zeta variable to make_aver_3d without the lmax == 1 guard the -2d path has at 206-207).
- TOOL-4 medium, -node list over 256 characters cut inside a number, exit 0: CONFIRMED (fresh run: seq 1..100 = 291 chars -> "Nodes to be extracted: 89", exit 0; elabutil.f90:140 character*256 nodelist; clo accepts 1024). UI regex has no length limit.
- TOOL-2 medium, unformatted file-type probes never return on a file that starts with a negative record marker, e.g. a valid GRD whose first comment has a non-ASCII letter: CONFIRMED (shybas lt.grd killed by timeout 5, exit 124; same grid with an ASCII title exit 0; files differ only in line 1). UI default command_timeout_seconds = None.
- TOOL-1 medium, shyelab -diff says "files are identical" (exit 99) when the second file has more records: CONFIRMED (exit 99, "files are identical").
- TOOL-3 low, an option after the file name is ignored without a word: CONFIRMED (shyelab FILE -split: exit 0, 8 lines, 0 files).
- TOOL-6 low, -outformat nc writes 0.0 below the bottom and in layers 2..n of a 2D variable instead of _FillValue -999: CONFIRMED (regenerated: node 241 [0.02005, 0.0 x11], node 340 ten values then 0.0 x2; _FillValue -999, 0 masked cells).

## gates (report 10:04 EET; checked 10:04-10:05)
- GATE-1 medium, CI never compiles NETCDF=true (production's build), EUTRO, MERCURY or PETSC: CONFIRMED (fortran-ci.yml:46 and :145 pass no NETCDF=; Rules.make:281 NETCDF = false; 45834b6c's message: "only compiled with NetCDF, which is why nobody saw it").
- GATE-2 medium, check_eco.sh NaN/Inf rows cannot fail with gawk, and the pipe hides a shyelab crash: CONFIRMED (the gate's awk on "NaN"/"Infinity" lines prints no FAIL, exit 0; GNU Awk 5.2.1; check_eco.sh:54-61 converts with +0 before the regex).
- GATE-3 low, "make clean && make fem" keeps lib/mod/*.mod: CONFIRMED (lib/Makefile:26 clean: nothing; only cleanall removes mod).
- GATE-4 low, CI's first model test (util.sh Run) judges exit status only: CONFIRMED (no "simulation end" in util.sh:15-27).
- GATE-5 low, OMP=false changes nothing (-fopenmp always in FFLAGS): CONFIRMED (make print-FFLAGS OMP=false shows -fopenmp).
- GATE-6 low (known item, new evidence), bin/shyfem-petsc is 8.2.0 while bin/shyfem is 8.7.0, and the Run page offers PETSc: CONFIRMED (both -version banners).
- GATE-7 low, documents out of date: CONFIRMED for the checked items (mod_physical_constants moved; Makefile:142-143 fem -> shyfem -> check_mpi_vendor, so CLAUDE.md's "bare make fem silently links Intel MPI" is out of date for the top-level build).
- GATE-8 low, three CODEBASE_ANALYSIS.md claims false: CONFIRMED with a caveat: the 1061 "bare stop statements" in src/shyfem include 1030 `stop 'error stop ...'` lines (the known #338 class); 119 numeric go to (96 in matrix_inv.f90) against "0 remaining"; 12 allocate without stat=.
- GATE-9 low, add_allocate_checks.py and fix_allocate.py rewrite the live tree's sources by hard-coded path: CONFIRMED (1 and 5 hard-coded /home/razinka/shyfem paths; not run).
- GATE-10 low, weutro check_omp.sh promises bit-identical but compares 6-digit means, never checks the thread count: CONFIRMED (:10, :40, no "used OMP").
- GATE-11 low, check_iheat8.sh cleanup glob ih8$$ also matches a longer PID: CONFIRMED (check_stress_wind.sh already uses sw$$_ with the reason).
- GATE-12 low, check_lgr_bounds.sh leaves its work tree on three error exits and its scratch always: CONFIRMED by reading (worktree remove only at :49 and :85, no trap).

## Second pass after the advisor's review (10:10 EET): claims re-run in the coordinator's own folders (review/coord/)
- SEC-6 through the UI's own code: build_shyelab_options(operation="custom", custom="-outformat nc -ncglobal <fake .env>") then ShyfemWrapper.run_shyelab: stdout carries "cannot parse string: SHYFEM_UI_DEFAULT_ADMIN_PASSWORD=fake-not-a-secret-42". That line 2 of the REAL .env holds the admin password is the reviewer's statement (key names and a has-colon flag only); the coordinator did not open it.
- SEC-2 re-run with the live shyfem: run name ../elsewhere/escaped, exit 0, "simulation end"; cwd holds only run.log and t.str, ../elsewhere holds escaped.hydro.shy and escaped.inf.
- SEC-1: the probe shows the label (/data/shyfem/bob/loot_1); mkdir, copy and submit are by reading (pages/ensemble.py:630-715).
- RST-7 / RST-8 re-run with the reviewer's mkrst.py: rstinf on a v21 file exit 0, listed with the v20 layout; rstinf -checkval on a file with a NaN in znv: exit 0, no mention of NaN.
- TOOL-5 re-run on the original eco_3d_light.eutro.shy: 742.0d.0 average 0.019; the 0.1812 oracle was run by the coordinator on the reviewer's GIS extract.
- COORD-2 "107 pairs, 2 wrong": params2.py re-run, "107 pairs, 2 in a wrong section, 0 not found by the scan".
- GATE-7 Intel note: with /opt/intel/oneapi/mpi/2021.12/bin first in PATH, make check_mpi_vendor exits 2 with "ERROR: mpif90 appears to be Intel MPI".
- RST-1's CHANGELOG reference: CHANGELOG.md:125 ends "Not made exact (not tested): the ice model, waves, the sediment-transport bed, fluid mud, ...".
- PHYS-1 refuter tried: no start-up refusal of itoxi, mercury or AQUABC on several processes (grep of the three files and shyfem_subs.f90); stays medium.
- GATE-2: only the awk part was run by the coordinator; the shyelab NaN/Inf runs are the reviewer's.

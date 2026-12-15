# gates reviewer findings (key: gates)

## Draft findings (survived first refutation pass)

### GATE-a (medium) CI builds without NetCDF although it installs it; the live build compiles code CI never compiles
- .github/workflows/fortran-ci.yml:40-46 (installs libnetcdf-dev libnetcdff-dev, builds `make fem PARTS=METIS METISDIR=/usr`) and :141-145; Rules.make:281 `NETCDF = false`; src/tools/shynetcdf/Makefile:40-49 (elab_nc.o netcdf.o netcdf_util.o, nc2fem, ts2nc only when NETCDF=true)
- older (workflow), but 5 commits since baseline changed shynetcdf (#222 x3, #292)
- evidence: 45834b6c (2026-10-26) "ts2nc.f90 compiles again ... NetCDF builds (NETCDF=true) stopped on it; the file is only compiled with NetCDF, which is why nobody saw it" - broken by 9f4f2f52 (2026-03-01), 8 months unseen.
- fix: add NETCDF=true NETCDFDIR=/usr NETCDFFDIR=/usr to one CI build (serial job) — packages are already installed.

### GATE-b (medium) weutro_box/check_eco.sh: the NaN/Inf rows cannot fail with gawk; a shyelab crash is masked by the pipe
- testcases/examples/weutro_box/check_eco.sh:54-61 (and :51)
- `mn=$5+0` converts first; gawk (the system awk, /etc/alternatives/awk -> gawk) turns "NaN", "Infinity", "-Infinity" into 0, so `mn ~ /nan/`, `mn < -tol`, `mx > domax` all false. Probe (copy of lines 55-61): gawk value=NaN/nan/Infinity/-Infinity -> awk exit 0, no FAIL line; mawk catches all.
- with a trapping build shyelab -write dies with SIGFPE in mimar (vec_util.f90:107) at the first NaN record (first-attempt log elab/write_nan.log); no pipefail, status is awk's -> records after the crash never judged, PASS.
- fix: test the field text before +0 (`$5 ~ /[Nn][Aa][Nn]|[Ii]nf/`), `set -o pipefail` and check shyelab's status (as check_itlin.sh recmax does).

### GATE-c (low/medium) OMP=false is inert for gfortran; CI's MPI job passes it and check_tvd_omp.sh needs OpenMP
- Rules.make:792-793: LFLAGS has `-fopenmp` unconditionally and FFLAGS = $(LFLAGS) ..., so every gfortran compile has -fopenmp. `make print-FFLAGS OMP=false` -> "-O2 -fopenmp -g ..." (PARALLEL_OMP = false). Rules.make:118-121 comment says the mapping fixed flags that "were inert".
- fortran-ci.yml:145 builds `OMP=false MPI=true`, then check_mpi.sh check 11 = check_tvd_omp.sh rows 3, 6, 7 require "used OMP threads: 4" (check_tvd_omp.sh:144,173,205) - they pass only because OMP=false does nothing. Fixing the flag breaks CI.
- older (initial commit) + new interaction (check 11 added in this window).

### GATE-d (medium) CI "Run Mar Menor test" judges only the exit status; error stops exit 0
- fortran-ci.yml:53-58 -> mm_hyd_00.sh -> util.sh:15-27 Run(): `shyfem $str.str; status=$?` only; no "simulation end" grep (every other CI step greps it, e.g. :71,:86,:99). Same for the MPI smoke fortran-ci.yml:157 (mpirun returns non-zero when ranks exit without finalize, so less exposed).
- #338: ~3500 error stops still exit 0 -> a run that dies on one of them passes this step. Extends #338 (gate angle).
READ: .github/workflows/fortran-ci.yml (whole)
READ: .github/workflows/ui-ci.yml (whole)
READ: testcases/examples/mar_menor/util.sh (whole)
READ: testcases/examples/channel_turb/run_all.sh (whole)
READ: testcases/examples/mar_menor/check_geo_bas.sh (whole)
READ: testcases/examples/mar_menor/check_flux_sections_mpi.sh (whole)
READ: testcases/examples/mar_menor/check_itlin.sh (whole)
READ: testcases/examples/mar_menor/check_iheat8.sh (whole)
READ: testcases/examples/mar_menor/check_tvd_omp.sh (whole)
READ: testcases/examples/mar_menor/check_stress_wind.sh (whole)
READ: weutro_box check_eco check_light check_mercury check_omp check_settle check_nc (whole)
READ: Makefile (lines 1-360), Rules.make (100-800), .gitignore (whole)

## Table: gates vs CI (CI run 48142622480 on 22e49997, 2026-12-08; times from its job logs)
CI serial job (7m15s): build 2m20s; mm_hyd_00.sh 3s (exit status only); battery 4 STRs 6s; mm_hyd_41 6h 2s; venlag + keps 2m; channel_turb/run_all.sh 2m10s.
CI mpi-build job (5m23s): np=2 mm_hyd_00 smoke (exit status only); check_mpi.sh 4 = 2m16s total:
  check 1-4 ~9s; check 5 = check_geo_bas.sh --build-missing + check_lgr_mpi.sh mm_lgr_w 4 {pos,ids,handover} ~28s;
  6 check_mpi_3d.sh 34s (other reviewer); 7 check_setnod_mpi.sh 3s (other); 8 check_flux_sections_mpi.sh 4s; 9 check_itlin.sh 18s;
  10 check_iheat8.sh 6s; 11 check_tvd_omp.sh 9s; 12 check_stress_wind.sh 5s; 13 check_averbas.sh 4s (other); 14 check_str_errors.sh 16s (other); venlag np4.
NOTE: fortran-ci.yml:168-172 comment lists checks 6-9 only; script runs 10-14 too. CI's apt gives openmpi 5.0.10, libmetis 5.1.0.
Hand-run only (my files): check_lgr_fixes.sh (22 modes), check_lgr_bed.sh (~4 min), check_lgr_wellmixed.sh (~25 s per mode), check_lgr_serial.sh, check_lgr_random.sh, check_lgr_bounds.sh (full bounds build in a git worktree), test_lgr_compare.sh, test_lgr_dbg_compare.sh, test_lgr_drivers.sh, measure_lgr_floors.sh, check_ssedi_mpi.sh (~17 s), check_vistur.sh, check_setup_order.sh, check_make_init.sh, check_merc_side_files.sh (~20 s, MERCURY build), test_geo_bas.sh, all weutro_box/check_*.sh (need ECOLOGICAL=EUTRO / MERCURY=true / NETCDF=true builds).
Not compiled by CI at all: NETCDF=true sources (GATE-a), ECOLOGICAL=EUTRO, MERCURY=true, SOLVER=PETSC (to verify).
READ: check_lgr_mpi.sh (part: 650-790 + grep of pass/skip), check_lgr_fixes.sh (header 1-60, 740-900, modes grow-fail/int-fail/nbdymax/small-export/node-sink-run part = 7 of 22 modes; helpers run/threads/finish/with_line), check_lgr_serial.sh (whole 1-60,100-244), check_make_init.sh (1-75,170-207), check_lgr_bounds.sh (30-92), measure_lgr_floors.sh (100-155), check_mpi.sh (80-288 for the table)

## Probe results (p1/)
- p1/eco_gate_probe.sh = check_eco.sh:50-61 verbatim, live bin on PATH:
  clean eco_2d.eutro.shy -> 176 records, PASS; nan_late (one NaN in var 704, 8th-last data record) -> shyelab SIGFPE (exit 136, mimar vec_util.f90:107) after 168 records, row PASS; inf_late (Inf in 704) -> shyelab exit 0 prints "Infinity", row PASS.
- gawk vs mawk on the awk program: gawk passes NaN/nan/Infinity/-Infinity, mawk fails them.
- bin/shyfem-petsc -version: "shyfem version 8.2.0 - 2026-06-13"; bin/shyfem: "8.7.0 - 2026-12-08". UI SOLVER_EXECUTABLES petsc -> shyfem-petsc, check_solver_available = presence only (shyfem_wrapper.py:294-306).
- CI job log 48142622480: check 11 (check_tvd_omp.sh, 4-thread rows) exit 0 on the OMP=false build.

### GATE-e (low/medium) `make clean` keeps lib/mod/*.mod and lib/*.a; CLAUDE.md calls `make clean && make fem` a clean build
- Makefile:239-240 clean -> recursivemake clean src lib; lib/Makefile:26 `clean: nothing` (only cleanall :28-30 removes *.a and mod/*.mod); src/shyfem/Makefile:365-372 removes $(MODDIR)/*.mod only in cleanall. Root cleanlocal (Makefile:229-237) leaves root *.o/*.mod (live tree has 10: bnd.o, taylor_test.o, dts.mod, femtime*.mod, hash.mod, legend.mod, scan_string.mod, stab.mod, mod_custom_channel_units.mod; gitignore *.o/*.mod hide them; no tracked command writes them there - a gfortran -c / -fsyntax-only run from the root without -J does).
- evidence: 372af7e4 (#10) "Fortran CI (never passed before) ... moved mod_physical_constants to src/utils/generic so the clean build's module ordering resolves" - the dev box kept passing on stale lib/mod.
- CLAUDE.md "Clean build: make clean && make fem"; Makefile help :270 "clean, cleanall cleans installation from tmp and obj files".

### GATE-f (low/medium) stale bin/shyfem-petsc (8.2.0) offered by the UI; nothing compares versions
- Makefile:146-163 only `make petsc` writes it; `make fem` never touches or warns; .gitignore:58 hides it; shyfem_wrapper.py SOLVER_EXECUTABLES petsc->shyfem-petsc, check_solver_available() = file presence. Known: July build. New angle: its banner is 8.2.0 (2026-06-13), so a PETSc run from the UI lacks every fix since (exit 7/33 of #338/#378 that the UI's failure reason #335 reads, #217 ...).
READ: CODEBASE_ANALYSIS.md (part 1-20, 335-394), DEVELOPER_GUIDE.md (part 1-5, 320-370 + path grep), MANUAL.md (diff since baseline), CLAUDE.md (whole, in context), shyfem-ui/README.md (grep), RELEASE_NOTES (head), VERSION (head), add_allocate_checks.py + fix_allocate.py (head/tail), bin/convert_error_stop_*.decide (whole), bin/test_convert_error_stop.py (part), src/Makefile (whole), bin/recursivemake (whole), lib/Makefile (part), Dockerfile (head)

### GATE-g (low) documents that are no longer true (quotes + facts)
- CLAUDE.md:63-66 "A bare `make fem` ... silently links Intel MPI ... compiles and links cleanly but crashes at startup" - since 2026-07-18 (73e03b20) `shyfem: checkv check_mpi_vendor libmod` (Makefile:143) refuses it: `PATH=/opt/intel/oneapi/mpi/2021.13/bin:$PATH make -s check_mpi_vendor` -> "ERROR: mpif90 appears to be Intel MPI; use PATH=/usr/bin:$PATH for OpenMPI", make exit 2. (Bypassed only by building in a subfolder: `cd src && make`, DEVELOPER_GUIDE.md:342 `cd src/tools/shyelab && make`.)
- CLAUDE.md:33 and DEVELOPER_GUIDE.md:220,831 `src/shyfem/mod_physical_constants.f90` - moved to src/utils/generic/ by 372af7e4 (2026-06-13).
- CLAUDE.md:34 "src/utils/shympi/ (18 files)" - 20 .f90 + Makefile + README.
- DEVELOPER_GUIDE.md:333,336 `make fem PARALLEL=MPI` / `PARALLEL=OMP`; :358-367 `FORTRAN_COMPILER = GFORTRAN`, `PARALLEL = NONE`, `NETCDF = true`, `PETSC = false` - no variable PARALLEL or PETSC exists (grep of Rules.make/Makefile/src/Makefile empty), the value is GNU_GFORTRAN, the default NETCDF is false (Rules.make:281), PETSc is SOLVER=PETSC. `make fem PARALLEL=OMP` is silently ignored. DEVELOPER_GUIDE.md:3 and MANUAL.md:4 still say v8.1.1 (VERSION: 8.7.0).
- CODEBASE_ANALYSIS.md (CLAUDE.md: "all phases complete"): :346 "`stop` -> `MPI_ABORT` | 205 bare stops | All replaced" vs 1061 bare stop statements in src/shyfem (#338: ~3500); :347,:361 "GOTO ... 0 remaining / Fully eliminated" vs 119 `goto <label>` in src/shyfem (matrix_inv.f90 96, rstinf.f90 7, assimil_admin.f90 6, rst2shy.f90 5, assimil.f90 3) and CLAUDE.md "Don't use GOTO"; :343,:366 "allocate with stat= ... (100%)" vs 12 single-line allocate without stat= in src/shyfem (assimil.f90:159,271,272 ...).
- shyfem-ui/README.md:493 "tests/ # Test suite (201 tests)" (from 0a9dadbb, 2026-02-12) vs 3984 test functions in 252 files; ui-ci.yml:95 "Suite passes 190/190 locally" vs 231 Playwright test functions.
- fortran-ci.yml:168-172 describes checks 6-9; check_mpi.sh runs 10-14 too.
- Rules.make:104-106 "MPI is highly experimental and not recommended" while :114 makes NODE the default and :138 says no MPI-free build exists.

### GATE-h (low) two unreferenced root scripts rewrite the LIVE tree when run
- add_allocate_checks.py main(): src_dir = '/home/razinka/shyfem/src/shyfem', rewrites every .f90 with an allocate( in place (open(filepath,'w')); fix_allocate.py __main__ rewrites 5 hardcoded /home/razinka/shyfem/src/utils/shympi files. No args, no dry run, from any checkout/cwd. Tracked since the initial commit 2ef96410; no file references them (grep). One-shot Phase-2 tools.

## FINAL ORDER (2026-12-15)
GATE-1 med  CI compiles no NETCDF=true / EUTRO / MERCURY / PETSC build (fortran-ci.yml:40-41,46,145; Rules.make:281); ts2nc broken 9f4f2f52 (03-01) -> 45834b6c (10-26)
GATE-2 med  check_eco.sh:54-61 NaN/Inf rows dead under gawk + pipe hides shyelab SIGFPE (probes p1/: nan_late PASS after SIGFPE at rec 168; inf706_late PASS; new since base: need() added 151d2539 never called)
GATE-3 low  make clean keeps lib/mod/*.mod + lib/*.a (lib/Makefile:26; src/shyfem/Makefile:365-372); CLAUDE.md "Clean build: make clean && make fem"; #10 evidence
GATE-4 low  util.sh:15-27 Run (CI "Run Mar Menor test") judges exit only; mm_hyd_00 serial gets no other "simulation end" check (check_mpi.sh:136 uses mm_hyd_01)
GATE-5 low  OMP= knob inert (Rules.make:118-121 vs 792-793); fortran-ci.yml:145 + CLAUDE.md pass OMP=false; check 11 passed with 4 threads on it
GATE-6 low  CODEBASE_ANALYSIS.md 3 claims false (1061 bare stops; 117 numeric goto; 12 allocate w/o stat)
GATE-7 low  CLAUDE.md / DEVELOPER_GUIDE / MANUAL / UI README / ui-ci / fortran-ci comments stale
GATE-8 low  add_allocate_checks.py + fix_allocate.py rewrite LIVE tree paths
GATE-9 low  weutro check_omp.sh / check_mercury.sh "bit-identical" on 6-digit layer-1 means; no thread assert
GATE-10 low check_iheat8.sh:84 TAG without separator
GATE-11 low check_lgr_bounds.sh:53,55,56 exit after worktree add (:41) without remove; $P always kept
# Reviewer `gates`: final report (2026-12-15)

Work tree: /home/razinka/wt-review-1215 (main 3b98f241 + evidence commit). My folder: /tmp/claude-1000/s/612974136047/scratchpad/review/gates/ (findings.md, probes in p1/, count_stops.py, count_alloc.py, CI job logs serial_job.log / mpi_job.log). Nothing written outside it. `git status` of the review tree is clean.

## Gate table (one row per script)

CI times come from run 48142622480 (22e49997, 2026-12-08). I made no hand runs (the rules allowed none), so hand-only rows have no measured time. "Limit" is the script's own timeout.

| script | run by CI (job / step) | CI time | can it fail? (notes) |
|---|---|---|---|
| mar_menor/util.sh (`Run`, via mm_hyd_00.sh) | serial-build-and-test / "Run Mar Menor test" | 3 s | exit status only (GATE-4) |
| channel_turb/run_all.sh (+ analyse.py) | serial-build-and-test / channel_turb step | 2m10s | yes; in CI every `flip` was 0.0 |
| check_geo_bas.sh | mpi-build / check_mpi.sh check 5 | ~28 s together with check_lgr_mpi | yes; built the missing MM_geo.bas in CI |
| check_lgr_mpi.sh (modes pos, ids, handover) | mpi-build / check 5 | (in the 28 s) | yes (crc=2 on missing files); other modes (stops, perturb, ...) hand only |
| check_flux_sections_mpi.sh | mpi-build / check 8 | 4 s | cannot fail when no listed node is on a border; admitted at :40-43, node list tied to the dev box's METIS partition |
| check_itlin.sh | mpi-build / check 9 | 18 s | yes; its `recmax` is the model for fixing GATE-2 |
| check_iheat8.sh | mpi-build / check 10 | 6 s | yes (cleanup glob: GATE-11) |
| check_tvd_omp.sh | mpi-build / check 11 | 9 s | yes; rows 3, 6 and 7 require "used OMP threads: 4" |
| check_stress_wind.sh | mpi-build / check 12 | 5 s | yes |
| check_lgr_fixes.sh (22 modes) | hand only | not measured (limit 300 s per run) | I read 7 of 22 modes. stk-omp says in its header that it "cannot fail on the data race". node-sink-run prints "skipped" and passes when REF_BIN_DIR is unset |
| check_lgr_serial.sh | hand only | not measured | a setup or reference failure gives "SKIPPED" and then "PASS (1 check skipped)" (documented) |
| check_lgr_bed.sh, check_lgr_wellmixed.sh, check_lgr_random.sh | hand only | not measured (limits 7200 s / 300 s) | grep triage only |
| check_lgr_bounds.sh | hand only | not measured (limit 1500 s) | yes; leaves scratch (GATE-12) |
| test_lgr_drivers.sh | hand only | header says "a few seconds" (fakes, no model run) | yes. CI candidate: it sets its own git identity at :276-277 |
| test_lgr_compare.sh, test_lgr_dbg_compare.sh | hand only | not measured | grep triage; I did not check what they need in CI |
| measure_lgr_floors.sh | hand only (measurement, not a gate) | not measured | keeps scratch `$W` on purpose; its `while read` body is only `cp`, so stdin is safe |
| check_ssedi_mpi.sh | hand only | not measured | fails without numpy (correct) |
| check_vistur.sh, check_setup_order.sh, check_merc_side_files.sh | hand only | not measured | grep triage; nothing found |
| check_make_init.sh | hand only | not measured | a skipped row (no shypre on PATH) still gives "PASS (N skipped)" |
| test_geo_bas.sh | hand only | not measured | :126 defaults to a live-tree path (read only, overridable with MM_GEO_STALE_FILE) |
| weutro_box/check_eco.sh | hand only (EUTRO build) | not measured | NaN/Inf rows cannot fail (GATE-2) |
| weutro_box/check_omp.sh | hand only (EUTRO build) | not measured | does not assert the thread count; claims "bit-identical" (GATE-10) |
| weutro_box/check_mercury.sh, check_light.sh, check_settle.sh | hand only | not measured | sound; mercury tolerance is rel < 1e-5, as stated |
| weutro_box/check_nc.sh | hand only (NETCDF build) | not measured | sound; writes and removes out.nc |
| bin/test_convert_error_stop.py | nothing | not measured | 416 lines; gfortran calls run in a temp folder |

Totals for comparison: serial job 7m15s (build 2m20s), mpi-build 5m23s, of which check_mpi.sh takes 2m16s.

## Findings (most severe first)

### GATE-1 (medium): CI never compiles any non-default build, including production's NETCDF=true
- Where: .github/workflows/fortran-ci.yml:40-41, :46, :145; Rules.make:281; src/tools/shynetcdf/Makefile:40-45; src/shyfem/Makefile:30, 108-116, 179-187.
- Age: older (CI exists since #10, 2026-06-13, and has never built with NetCDF).
- What is wrong:
  - CI installs `libnetcdf-dev libnetcdff-dev` (:40-41), but both builds use the default `NETCDF = false`:
    - `make fem PARTS=METIS METISDIR=/usr` (:46)
    - `make clean && make fem OMP=false MPI=true …` (:145)
  - With NETCDF=false, shynetcdf links `elab_nc_dummy.o`, and nc2fem and ts2nc are not built.
  - Production is NETCDF=true: `ldd bin/shyelab` shows libnetcdff from /usr/local.
  - The UI's results viewer needs NetCDF output (`results_cache.py:117` runs `shyelab -outformat nc`).
  - ECOLOGICAL=EUTRO, MERCURY=true and SOLVER=PETSC are likewise chosen only by make flags. CI never compiles them; the UI and the weutro gates use them.
  - The build commands in CLAUDE.md also omit NETCDF=true. A rebuild that follows them gives a shyelab that prints "NETCDF support has not been enabled" and stops (`elab_nc_dummy.f90:47-52`). The UI does catch that line (`shyfem_wrapper.py:49-51`), so the viewer shows an error, not wrong data.
- Failure: a compile error in these files reaches main and the live build unseen.
  - It has happened: ts2nc.f90 broke with 9f4f2f52 (2026-03-01) and was fixed by 45834b6c (2026-10-26). The fix's message says "only compiled with NetCDF, which is why nobody saw it".
  - Since the baseline, 5 shynetcdf commits and 3 src/contrib/ecological commits went through CI without being compiled.
- Fix: add a compile-only step:
  `make clean && make fem PARTS=METIS METISDIR=/usr NETCDF=true NETCDFDIR=/usr NETCDFFDIR=/usr ECOLOGICAL=EUTRO`
  plus a MERCURY=true variant. These lines are untested. The NetCDF include path must be checked on the runner: only src/shyfem/Makefile:36 adds `-I$(NETCDFDIR)/include`.
- Confidence: high for the gap; medium that the suggested step works as written.
- Check: `cd /home/razinka/wt-review-1215 && grep -n "make fem" .github/workflows/fortran-ci.yml; grep -n "^NETCDF = " Rules.make; git show -s --format=%B 45834b6c | grep -i nobody`
  - Prints two `make fem` lines with no NETCDF=, `281:NETCDF = false`, and "only compiled with NetCDF, which is why nobody saw it".

### GATE-2 (medium): check_eco.sh's NaN and Inf rows cannot fail with the system awk, and the pipe hides a crash of shyelab
- Where: testcases/examples/weutro_box/check_eco.sh:54-61 (also :28-29 and :44).
- Age: the rows are older (0fde2b28, 2026-06-03). `need()` at :28-29 is new (151d2539, 2026-11-28) and is never called.
- What is wrong:
  - The awk program converts each value to a number first (`mn=$5+0`) and only then tests `mn ~ /[Nn][Aa][Nn]/`.
  - gawk, the system awk here, turns the text "NaN", "nan" and "Infinity" into 0. So the NaN row never fires, and the DO row (`mx > domax`) never sees an Infinity.
  - The pipeline's exit status is awk's. A shyelab that dies part way passes, as long as the records it printed before the crash are fine.
  - The `.inf` check at :44 does not cover this: the live eco_2d.inf holds only hydro lines (energy, timestep, …) and no eutro value.
- Failure: the gate's headline checks ("no NaN", "DO within range") pass on a bio field that has gone NaN or Inf.
  - Reachable through SHYFEM_BIN set to a SPEED or PGO build, which has no traps (`make -s print-FFLAGS COMPILER_PROFILE=SPEED | grep -c ffpe-trap` gives 0). That run writes NaN, and shyelab from the same bin prints it.
  - In the default NORMAL build (`-ffpe-trap=zero,invalid,overflow`, `-finit-real=inf`), the model traps first and :40 catches that.
  - But if a NaN does reach the file, the NORMAL shyelab crashes on it, and the gate still passes.
- Evidence: I ran check_eco.sh:50-61 verbatim with the live bin (p1/eco_gate_probe.sh):
  - Clean eco_2d.eutro.shy: 176 records, PASS.
  - One NaN in var 704: shyelab dies with SIGFPE (exit 136) in `mimar` (vec_util.f90:107) after 168 records. The row passes.
  - One Inf in var 706: shyelab exits 0 and prints `1 706 7.41478 Infinity Infinity`. The row passes.
  - With mawk instead of gawk, all of these fail as they should.
- Fix: test the field text before converting it (`$5 ~ /[Nn][Aa][Nn]|[Ii]nf/`, the same for $7), and add `set -o pipefail` or check `${PIPESTATUS[0]}` as check_itlin.sh's `recmax` does. Call `need "$shy"` or delete `need()`.
- Confidence: high (reproduced).
- Check: `printf 'l,ivar,min,aver,max : 1 706 7.4 Infinity Infinity\nl,ivar,min,aver,max : 1 704 NaN NaN NaN\n' | awk '{l=$3; ivar=$4; mn=$5+0; mx=$7+0; if (mn ~ /[Nn][Aa][Nn]/ || mx ~ /[Nn][Aa][Nn]/) {print "FAIL NaN"; bad=1}; if (ivar==706 && mx > 25.0) {print "FAIL DO"; bad=1}} END{if(bad) exit 1}'; echo "awk exit=$?"`
  - Prints only `awk exit=0` (no FAIL line).

### GATE-3 (low): the documented "clean build", `make clean && make fem`, keeps every compiled module
- Where: Makefile:239-240; lib/Makefile:26-30; src/shyfem/Makefile:365-372; CLAUDE.md:15-16 ("# Clean build / make clean && make fem"); .claude/skills/build-and-test/SKILL.md:28-58.
- Age: older.
- What is wrong:
  - `clean` recurses into src and lib, and `lib/Makefile:26` is `clean: nothing`.
  - Modules live in lib/mod, and only `cleanall` removes them (src/shyfem/Makefile:370-371, lib/Makefile:28-30). So a "clean" build compiles against the previous build's .mod files.
  - DEVELOPER_GUIDE.md:339 already gives the right command, `make cleanall && make fem`.
- Failure: a module-order error, or a module that moved, passes on the dev box and fails only on CI's fresh checkout.
  - It has happened: 372af7e4 (#10) says "Fortran CI (never passed before) … moved mod_physical_constants to src/utils/generic so the clean build's module ordering resolves".
  - Nothing is stale today: the live lib/mod has 170 .mod files and each has a matching module in src. So this is the mechanism plus #10, not a current break.
- Fix: use `make cleanall && make fem` in CLAUDE.md and the build-and-test skill, or have `clean` remove `$(MODDIR)/*.mod`.
- Confidence: medium-high.
- Check: `cd /home/razinka/wt-review-1215 && sed -n 26,30p lib/Makefile; sed -n 365,372p src/shyfem/Makefile`
  - Prints `clean: nothing`, then the `cleanall:` lines removing `*.a` and `mod/*.mod`; `$(MODDIR)/*.mod` is removed only under `cleanall:`.

### GATE-4 (low): CI's first model test passes a run that ended in an error stop
- Where: testcases/examples/mar_menor/util.sh:15-27 (`Run`); fortran-ci.yml:53-58.
- Age: older (util.sh last changed in 372af7e4).
- What is wrong:
  - `Run` judges `shyfem $str.str` by its exit status only. gfortran's `stop 'error stop …'` exits 0 (the #338 class).
  - No CI step checks "simulation end" for a serial mm_hyd_00 run: check_mpi.sh:136 uses mm_hyd_01, and the battery at :64-73 covers other STR files.
- Failure: an error stop on mm_hyd_00's code path gives a green "Run Mar Menor test".
- Fix: in `Run`, also require `grep -q "simulation end"` on the run's output, as the battery does.
- Confidence: high on the mechanism; impact is low, and it shrinks as #338 converts the stops.
- Check: `sed -n 15,27p /home/razinka/wt-review-1215/testcases/examples/mar_menor/util.sh | grep -c "simulation end"` prints `0`.

### GATE-5 (low): `OMP=false` does nothing, yet CI and CLAUDE.md pass it
- Where: Rules.make:118-121 against :792-793; fortran-ci.yml:145; CLAUDE.md:12.
- Age: older (the unconditional `-fopenmp` dates from the initial commit 2ef96410).
- What is wrong:
  - `OMP=` sets PARALLEL_OMP, but `LFLAGS` always carries `-fopenmp` and `FFLAGS = $(LFLAGS) …`, so for gfortran the switch changes nothing.
  - The flag itself is known (CLAUDE.md: "-fopenmp must be in LFLAGS unconditionally"; check_lgr_fixes.sh:13-15).
  - Not stated anywhere: the documented MPI command and the CI MPI build both pass `OMP=false` as if it produced a build without OpenMP.
- Failure: no build without OpenMP exists or is tested.
  - CI's "OMP=false" build passed check 11 (check_tvd_omp.sh, whose rows require "used OMP threads: 4") on 2026-12-08.
  - Anyone who uses OMP=false to rule out OpenMP is misled.
- Fix: drop `OMP=false` from fortran-ci.yml:145 and CLAUDE.md, or make Rules.make refuse it with a message.
- Confidence: high.
- Check: `cd /home/razinka/wt-review-1215 && make -s print-FFLAGS OMP=false | grep -o -- -fopenmp` prints `-fopenmp`.

### GATE-6 (low; known item, new evidence): bin/shyfem-petsc is version 8.2.0, and the Run page always offers it
- Where: Makefile:146-163; shyfem-ui/shyfem_ui/pages/run.py:451-459 and :483-486; services/run_logic.py:139-146; services/shyfem_wrapper.py:294-306.
- Age: the stale July build is on the known list. New here: its version banner, and how the UI reaches it.
- What is wrong:
  - `bin/shyfem-petsc -version` prints "shyfem version 8.2.0 - 2026-06-13"; `bin/shyfem -version` prints "8.7.0 - 2026-12-08".
  - Only `make petsc` writes the file; `make fem` neither rebuilds it nor warns.
  - The solver picker always lists "Iterative Solver (PETSc)".
  - The hint recommends PETSc for meshes above a size threshold.
  - The UI checks availability by file presence only.
- Failure: a user who follows the hint runs 8.2.0 model code inside an 8.7.0 deployment. Which fixes it lacks I have not checked; only the banner is shown.
- Fix: rebuild it with `make petsc` as a release step, or have the UI compare the `-version` banners and hide PETSc when they differ.
- Confidence: high.
- Check: `cd /tmp && prlimit --core=1:1 /home/razinka/shyfem/bin/shyfem-petsc -version 2>&1 | head -1` prints ` shyfem version 8.2.0 - 2026-06-13`.

### GATE-7 (low): documents that no longer match the code
Each item gives the sentence, then the contradicting fact.
- CLAUDE.md:33 and DEVELOPER_GUIDE.md:220, :831 give `src/shyfem/mod_physical_constants.f90`. The file moved to src/utils/generic/ in 372af7e4.
- CLAUDE.md:34 says "src/utils/shympi/ (18 files)". The folder now holds 20 .f90 files plus Makefile and README.
- CLAUDE.md:63-66 says "A bare `make fem` … silently links Intel MPI … compiles and links cleanly but crashes at startup".
  - Since 73e03b20 (2026-07-18), `fem: shyfem` and `shyfem: checkv check_mpi_vendor libmod` (Makefile:142-143) refuse that build.
  - With Intel's mpif90 first on PATH, `make check_mpi_vendor` prints "ERROR: mpif90 appears to be Intel MPI; use PATH=/usr/bin:$PATH for OpenMPI" and make exits 2.
  - **This corrects an entry on the known list.** The top-level build now refuses Intel MPI. Builds started in a subfolder still bypass the guard: `cd src && make`, or DEVELOPER_GUIDE.md:342 `cd src/tools/shyelab && make`.
- DEVELOPER_GUIDE.md:333 and :336 say `make fem PARALLEL=MPI` / `PARALLEL=OMP`; :358-367 say `FORTRAN_COMPILER = GFORTRAN`, `PARALLEL = NONE`, `NETCDF = true`, `PETSC = false`.
  - No variable `PARALLEL` exists (grep of every Makefile and Rules.make: 0 hits), so `make fem PARALLEL=OMP` is silently ignored.
  - The real names: `FORTRAN_COMPILER = GNU_GFORTRAN` (Rules.make:65), default `NETCDF = false` (:281), PETSc chosen by `SOLVER = PETSC` (:205-206).
- DEVELOPER_GUIDE.md:3 and MANUAL.md:4 say v8.1.1. VERSION says 8.7.0.
- shyfem-ui/README.md:493 says "tests/ # Test suite (201 tests)" (text from 0a9dadbb, 2026-02-12). The folder has 252 test files. ui-ci.yml:95 "Suite passes 190/190 locally" is likewise a stale count. Neither number was collected by me.
- fortran-ci.yml:168-172 describes checks 6-9 only; check_mpi.sh also runs checks 10-14.
- Rules.make:104-106 calls MPI "highly experimental and not recommended". Yet :114 makes NODE the default, and :138 says no build without MPI exists.
- Fix: update the documents. Confidence: high.
- Check: `cd /home/razinka/wt-review-1215 && ls src/shyfem/mod_physical_constants.f90 src/utils/generic/mod_physical_constants.f90; grep -rn "PARALLEL\b" --include=Makefile --include=Rules.make . | grep -vc PARALLEL_`
  - The first path is missing, the second exists, and the count is `0`.

### GATE-8 (low): three claims in CODEBASE_ANALYSIS.md are false (CLAUDE.md calls it "all phases complete")
- Where: CODEBASE_ANALYSIS.md:343/366, :346, :347/361.
- Age: older.
- The claims against the code:
  - :346 says "`stop` → `MPI_ABORT` | 205 bare stops | All replaced". There are 1061 bare stop statements in src/shyfem, in 97 files.
  - :347 and :361 say "GOTO … 0 remaining / Fully eliminated". There are 117 numeric `go to` statements in src/shyfem: matrix_inv.f90 96, rstinf.f90 7, assimil_admin.f90 6, rst2shy.f90 5, assimil.f90 3. CLAUDE.md itself says "Don't use GOTO".
  - :343 and :366 say "allocate with stat= … (100%)". There are 12 allocate statements without stat= in src/shyfem (assimil.f90:159, :271, :272, :394; assimil_admin.f90:186, :362-368).
- Failure: readers take the document's status as fact; #338 had to rediscover the stops.
- Fix: replace the three rows with the current counts, or mark the document historical.
- Confidence: high on the counts. They come from my scripts, which skip comments and `error stop`.
- Check: `cd /home/razinka/wt-review-1215 && python3 -B /tmp/claude-1000/s/612974136047/scratchpad/review/gates/count_stops.py src/shyfem; python3 -B /tmp/claude-1000/s/612974136047/scratchpad/review/gates/count_alloc.py src/shyfem | head -1`
  - Prints `bare stop statements: 1061 in 97 files` and `allocate without stat=: 12`.

### GATE-9 (low): two unreferenced root scripts rewrite the live tree's sources when run
- Where: /home/razinka/wt-review-1215/add_allocate_checks.py and fix_allocate.py (main blocks).
- Age: older (initial commit 2ef96410).
- What is wrong:
  - add_allocate_checks.py sets `src_dir = '/home/razinka/shyfem/src/shyfem'` and rewrites in place every .f90 file containing `allocate(`.
  - fix_allocate.py rewrites five hard-coded `/home/razinka/shyfem/src/utils/shympi/…` files.
  - Neither takes arguments or has a dry run.
  - Nothing references either script. They are one-shot tools from an old phase.
- Failure: running either one from any checkout, a review tree for example, edits the production tree.
- Fix: delete them, or move them under bin/ with a required path argument and a dry-run default.
- Confidence: high.
- Check: `grep -c "/home/razinka/shyfem" /home/razinka/wt-review-1215/add_allocate_checks.py /home/razinka/wt-review-1215/fix_allocate.py`
  - Prints a non-zero count for each file. Read only: do not run the scripts.

### GATE-10 (low): weutro check_omp.sh promises "bit-identical" results but compares rounded means, and never checks the thread count
- Where: testcases/examples/weutro_box/check_omp.sh:10, :40.
- Age: older (50aa62a6, 2026-06-04).
- What is wrong:
  - The header promises "(b) bit-identical final bio".
  - The test is `ad>1e-6` on six-digit printed layer-1 basin averages of vars 701-709.
  - The 4-thread case does set `nomp = 4` (eco_2d_mt.str:27), but the script never checks the log line "used OMP threads: 4".
- Failure:
  - A thread-dependent difference below print precision, or one that is not in a layer-1 mean, passes.
  - If the OMP setting stops taking effect, the gate compares 1 thread against 1 thread and passes.
  - (check_mercury.sh states its tolerance honestly, rel < 1e-5, so it is not part of this finding.)
- Fix: compare the .eutro.shy files with `cmp`, or say "agree to 1e-6"; require "used OMP threads: 4" as check_tvd_omp.sh does.
- Confidence: high.
- Check: `grep -n "bit-identical\|1e-6\|used OMP" /home/razinka/wt-review-1215/testcases/examples/weutro_box/check_omp.sh`
  - Shows :10 and :40 and no "used OMP" line.

### GATE-11 (low): check_iheat8.sh's cleanup glob can delete another run's files
- Where: testcases/examples/mar_menor/check_iheat8.sh:84-87.
- Age: new (716876c0, 2026-11-27; CI check 10).
- What is wrong: `TAG="ih8$$"` and `for f in "$HERE/${TAG}"*`. Nothing marks the end of the PID, so PID 123's cleanup also matches PID 1234's files. check_stress_wind.sh:78 fixed exactly this with `TAG="sw$$_"` and a comment.
- Failure: two runs in the same folder (parallel gate runs, two checkouts sharing a build) delete each other's STR and outputs, and one fails for no model reason.
- Fix: `TAG="ih8$$_"`.
- Confidence: high on the glob; it bites only with concurrent runs.
- Check: `grep -n 'TAG=' /home/razinka/wt-review-1215/testcases/examples/mar_menor/check_iheat8.sh /home/razinka/wt-review-1215/testcases/examples/mar_menor/check_stress_wind.sh`
  - Shows `ih8$$` against `sw$$_` with its "the _ ends the PID" comment.

### GATE-12 (low): check_lgr_bounds.sh can leave a registered git work tree behind, and always leaves its scratch folder
- Where: testcases/examples/mar_menor/check_lgr_bounds.sh:39-56, :85.
- Age: new (e4da5233, 2026-11-22).
- What is wrong:
  - `git worktree add` (:41) creates a work tree in `$P` under `${TMPDIR:-/tmp}`.
  - Only the build failure (:49) and the normal end (:85) remove it.
  - The exits at :53 (git archive), :55 (shypre) and :56 (cd) leave it registered in the repository, with its bounds build in place. The source alone is about 61 MB; the live tree's built src+lib is 131 MB.
  - `$P` itself, with the mm/ copy and the logs, is never removed, even on PASS. The script has no trap.
- Failure: the bounds work trees pile up on a full disk (root has about 4 GB free), and `git worktree list` keeps prunable entries.
- Fix: add `trap 'git -C "$W" worktree remove --force "$P/wt" 2>/dev/null' EXIT` right after :41; remove `$P/mm` on PASS.
- Confidence: high from reading the code. None is left today: `git -C /home/razinka/shyfem worktree list | grep -c lgrbounds` prints 0, and /tmp has no lgrbounds.* folders.
- Check: `grep -n "worktree remove\|trap" /home/razinka/wt-review-1215/testcases/examples/mar_menor/check_lgr_bounds.sh`
  - Prints only :49 and :85, with no trap.

## Improvements (at most 6)

1. **Cheapest CI additions.** None of these workflow lines are tested. Each would have caught a fix commit from the last two months:
   - `bash testcases/examples/mar_menor/test_lgr_drivers.sh`: fakes only, "a few seconds", and it sets its own git identity at :276-277. It would have caught 1d0b1a8e (#217: the drivers passed a run that exited with an error after "simulation end") and the rank-count checks dacfa6ef/c0580112 (#230/#238).
   - `python3 -B bin/test_convert_error_stop.py`: needs only gfortran. It covers the four converter fixes of 2026-11-28 (1b2324a9, 48d7db6e, 8559042e, bac600cd; #338).
   - `bash testcases/examples/mar_menor/check_make_init.sh` after the build, with bin/ on PATH: #251 (9147b517, `make init` overwrote the tracked basin) and #280 (stale MM_geo.bas).
   - The NETCDF=true / EUTRO compile step of GATE-1: 45834b6c.
   - Also add `grep "simulation end"` to `Run` (GATE-4).
2. **Recursive make.** Makefile:144 (`cd src; make`) and bin/recursivemake:111 call plain `make`, not `$(MAKE)`. `make -j2 -s info` warns "jobserver unavailable: using -j1. Add '+' to parent make rule.", and `-n` is not passed down either. Use `$(MAKE)`.
3. **Dead Makefile targets.** Fix or remove these:
   - `check_compilation`: bin/check/check_compilation.sh checks `./fem3d/shyfem`, so it reports every tool as "not installed" on a good build.
   - `test_executable` and `make_executable` (fembin/), `nompi` and `compat` (fem3d/), and `links` (every recipe line commented out).
   - src/Makefile's `regress` and `status`, which succeed without doing anything.
   - The folders fem3d, fembin and femcheck do not exist.
4. **Hygiene.**
   - The live tree's root holds 10 stray build files: bnd.o, taylor_test.o, dts.mod, femtime.mod, femtime1.mod, hash.mod, legend.mod, scan_string.mod, stab.mod, mod_custom_channel_units.mod (dated Feb to Jul). I could not attribute them: no tracked script compiles from the root without `-J`, and .claude/settings.json allows `Bash(gfortran:*)`, so an ad-hoc `gfortran -c` or `-fsyntax-only` run from the root would write them. `.gitignore` hides them and `cleanlocal` (Makefile:229-237) leaves them. Add `*.o *.mod` to `cleanlocal`.
   - `.gitignore` has unanchored folder patterns (`test tmp mod private bugs stable arc Output`) that match at any depth. Anchor them with `/`. No tracked file is hidden by them today.
   - The root Dockerfile has no UNSUPPORTED notice, although shyfem-ui/Dockerfile has one. ui-ci.yml:100-106 still builds the unsupported image.
5. **Skipped rows that print PASS.** In check_lgr_serial.sh, check_make_init.sh and check_lgr_fixes.sh node-sink-run (without REF_BIN_DIR), a skipped row still ends in PASS. Print a distinct verdict, for example "PASS-WITH-SKIPS", or use exit 77, so a run that tested nothing cannot be read as green. The rows that say they cannot fail (check_lgr_fixes stk-omp; check_flux_sections_mpi.sh:40-43 on another partition) should print that limit in their result line.
6. **`PARALLEL_MPI=NONE` is accepted.** `make -s print-F77 PARALLEL_MPI=NONE` gives `gfortran` and skips the Intel guard, although Rules.make:138 says no MPI-free build exists and `MPI=false` is refused. Refuse NONE the same way.

## Coverage

**Whole:**
- .github/workflows/fortran-ci.yml and ui-ci.yml
- mar_menor: util.sh, check_geo_bas.sh, check_flux_sections_mpi.sh, check_itlin.sh, check_iheat8.sh, check_tvd_omp.sh, check_stress_wind.sh
- channel_turb: run_all.sh, analyse.py
- every weutro_box check_*.sh in scope
- .gitignore, src/Makefile, bin/recursivemake, the bin/convert_error_stop_*.decide files

**Part:**
- Makefile: 1-619 (all targets)
- Rules.make: 100-800 (1-99 and 800 onward unread)
- check_lgr_mpi.sh: 650-790 plus greps
- check_lgr_fixes.sh: 1-60 and 7 of 22 modes
- check_lgr_serial.sh: 1-60, 100-244
- check_make_init.sh: 1-75, 170-207
- check_lgr_bounds.sh: 30-92
- measure_lgr_floors.sh: 100-155
- test_lgr_drivers.sh: header
- check_mpi.sh: 80-288 (another reviewer owns it)
- lib/Makefile and src/shyfem/Makefile: clean sections
- bin/test_convert_error_stop.py: part
- add_allocate_checks.py, fix_allocate.py: head and tail
- CODEBASE_ANALYSIS.md: 1-20, 335-394
- DEVELOPER_GUIDE.md: 1-5, 320-370 plus a check of every path it names
- MANUAL.md: its diff since the baseline, all checked against the source
- CLAUDE.md: whole
- README.md: its diff since the baseline
- shyfem-ui/README.md: grep only
- CHANGELOG.md: 60-214
- RELEASE_NOTES and VERSION: head
- Dockerfile: head
- shyfem-ui run.py, run_logic.py, shyfem_wrapper.py: the solver and NetCDF lines only

**Grep triage only** (`|| true`, `while read`, `/home/razinka`, `sed -i`, git, pipefail):
- check_lgr_bed.sh, check_lgr_wellmixed.sh, check_lgr_random.sh
- test_lgr_compare.sh, test_lgr_dbg_compare.sh, test_geo_bas.sh
- check_ssedi_mpi.sh, check_vistur.sh, check_setup_order.sh, check_merc_side_files.sh
- other sub-Makefiles (their `clean` recipes)

**Not read:** the src/ sub-Makefiles beyond their clean recipes, and the bodies of the other 15 check_lgr_fixes.sh modes.

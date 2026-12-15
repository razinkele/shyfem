# RST findings (reviewer key rst)

Started 2026-12-15. Working notes + findings.

## Notes (in progress)
- restart.f90 writer/reader/skip v20 block: symmetric (7 records, same kinds). k-eps 4x(nlv+1)*nkn real: symmetric in writer/reader/skip/rstinf.
- candidate A: tracer count mismatch (file iconz != run iconz): read_restart_conz allocates with file ic, tracer_init mod_conz_init(iconz) reallocs+zeroes, has_restart(4) true -> conz_init_file skipped -> tracers start at 0 silently. conz_admin.f90:195, conz_common.f90:106/235.
- candidate B: AQUABC write/read/skip_restart_eco are empty dummies but writer writes ieco=ibio>0; reader marks flag 6 available -> eco state silently cold-started; EUTRO-file read by AQUABC build desyncs (imerc read from e record).
- candidate C: rstinf -checkval does nothing (bread only triggers open_for_read alloc); no NaN check; exit 0.
- mercury read_restart_mercury: read(iunit) nvers/narray without iostat (minor).
READ: src/shyfem/restart.f90 (whole)
READ: src/utils/shyutilmpi/mod_restart.f90 (whole)
READ: src/shyfem/rstinf.f90 (whole)
READ: src/shyfem/rst2shy.f90 (whole)

## Notes 2
- candidate A revised: tracer count mismatch -> NOT silent: tracer_init mod_conz_init(iconz) with other ncs -> deallocate(conz_aver) unallocated (baccum false) -> Fortran runtime error, exit 2 (conz_common.f90:115-120). Cryptic crash instead of clear stop. low.
- candidate D: ice model state (icevars, shyice) not in restart, shyice_init re-inits at restart -> silent fresh ice (ice.f90:96-137; restart.f90 writer has no ice block). older.
- candidate E: sediment transport (isedi, sedim_admin.f90 sedi: scn, bed layers) not in restart -> silent fresh start; dead 'restart bed elevation' read (icall=1 initially, sedim_admin.f90:3921-3950). older.
- candidate F: g2l/l2g (mpi_node.f90:3186.., 2704..) decide node vs element by size==nkn_global first, ignoring belem that mod_restart passes; nkn_global==nel_global (mesh with exactly 2 interior nodes and no island, e.g. 3x4 node grid) -> element arrays mapped with node map. low, mostly shympi.
- heat/v20 logic: heat_flux_active (ibarcl>0, qflux|iatm, iheat|icemod) agrees with barocl->compute_heat_flux (unconditional after boff return). meteo_init (evap_init/windcd_init) is in sp111(1) before the restart read: OK.
- gates read: weutro_box/check_restart.sh (whole), restart_strip/check_restart.sh (whole), check_rst3d_mpi.sh (whole), fidelity 1-1550 + shy_maxdiff.py (NaN handled).

## FINDINGS (report format; survived rule 5)

### RST-1 medium: the ice model's state is not in the restart; a restart silently starts the ice from its initial values
- file:line: src/shyfem/heat_admin2.f90:366 (qflux3d first call -> shyice_init), src/shyfem/ice.f90:96-137 (shyice_init -> ice_init_vars(icevars(:,k)) for every node), src/shyfem/icemodel.f90:494-520 (icevars = Tmix, ice thickness hi, snow hs, brine, ...); writer src/shyfem/restart.f90:740-823 has no ice block
- older code (ice model), but the gap sits next to #304's version 20, which added "what the next step needs" of qflux3d (tws, dtw, windcd, evapv, heat flag) and lists icemod in heat_flux_active (heat_admin2.f90:153,178), yet leaves out qflux3d's ice state
- what: with icemod > 0 the ice model carries prognostic state per node (23 doubles: ice and snow thickness, temperatures, salinities). Nothing writes it to the restart record and nothing consults rst_has_restart: qflux3d's first call in the read run calls shyice_init, which sets every node to the model's initial values. The restart table and log say nothing about it.
- failure: a winter run with icemod = 1 restarted at a time with ice cover continues with no ice (or the default initial ice) at every node; heat flux, T and S then diverge from the continuous run with no message.
- evidence: heat_admin2.f90:366 `call shyice_init` inside `if( icall .eq. 0 )` of qflux3d; ice.f90:129-131 `do k=1,nkn; call ice_init_vars(icevars(:,k)); end do`; `grep -n "restart\|rst" src/shyfem/ice.f90 src/shyfem/icemodel.f90` finds no restart handling.
- fix: add icevars (fix_r record of nvars x nkn) to the version 20+ heat block (gated by the writer's icemod), or until then abort/warn in rst_perform_restart when icemod > 0.
- confidence: high on the code path; not run (needs an ice case).
- check: `grep -rn "icevars\|shyice" /home/razinka/wt-review-1215/src/shyfem/restart.f90 /home/razinka/wt-review-1215/src/utils/shyutilmpi/mod_restart.f90 | wc -l` prints 0.

### RST-2 medium: AQUABC: the writer stores ieco > 0 with no records, the reader reports the ecological state as restored, and AQUABC starts from its initial conditions
- file:line: src/shyfem/restart.f90:737-738 and 805-808 (writer: ieco = ibio, then write_restart_eco), 1451-1464 (reader: ieco > 0 sets flag 6, calls read_restart_eco), 335-341 (table prints buse = T); src/contrib/ecological/aquabc/aquabc_II_fem_interface.f90:4811-4829 (read/write/skip_restart_eco are empty "fixme" stubs)
- older code
- what: an ECOLOGICAL=AQUABC build with ibio = 1 or 2 writes ieco = ibio and no eco record; the reader sees ieco > 0, adds id 6 to iflag, calls the empty read_restart_eco, and rst_perform_restart prints id 6 "ecological model" as wanted, available and used. AQUABC (ecological_module first call) then initializes from its initial-condition input. ECOLOGICAL=NONE's dummy aborts in the same situation (ecological_dummy.f90:82-91); the AQUABC dummy does not. A file written by an EUTRO build and read by an AQUABC build also desynchronises: the empty read leaves the EUTRO records in the stream and the next read (imerc) takes the first word of e(:,:,1).
- failure: any AQUABC run restarted from a restart file: pelagic and sediment state silently back to initial conditions while the log claims a restore.
- evidence: code lines above; restart.f90:738 `ieco = ibio`; aquabc stubs `subroutine read_restart_eco(iunit) ... integer iunit ... end`.
- fix: until AQUABC has restart routines, make its read_restart_eco abort with a clear message unless flgrst excludes id 6 (as the NONE dummy does), or have the writer write ieco = 0 when the linked model stores nothing so table and rstinf show "not available".
- confidence: high (read); not run (needs an AQUABC build).
- check: `sed -n 4811,4829p /home/razinka/wt-review-1215/src/contrib/ecological/aquabc/aquabc_II_fem_interface.f90` shows three empty routines.

### RST-3 low: a restart with ityrst = 2 and no record at the requested time logs the requested time as the time used
- file:line: src/shyfem/restart.f90:396-422 (rst_read_restart_file sets its atrst argument only for the last record, line 399; on the ierr = 97 path it returns the requested time unchanged), 274-279 ("Looking for time" and "Finding time" print the same value), 323-324 ("used restart time")
- older code
- what: rst_perform_restart passes atime = atrst; on ierr = 97 (a record after the requested time, or EOF with records), the record actually read is another, but atime is never set to its time. "*** Finding time" and " used restart time" then print the requested time.
- failure: itrst = '2009-01-01::05' with records at 03:00 and 06:00 and ityrst = 2: the state of 06:00 is used, the log says 05:00 in both lines. Nobody can see from the log which state the run started from.
- fix: before `ierr = 97` set `atrst = atime` (the time of the record whose state is in memory), so both lines report it.
- confidence: high (read).
- check: `sed -n 396,422p /home/razinka/wt-review-1215/src/shyfem/restart.f90 | grep -n "atrst ="` prints only the line `atrst = alast` (blast branch).

### RST-4 low (extends #441): no upper bound on the restart version: a version 21 file is read as version 20
- file:line: src/shyfem/restart.f90:1247 (rst_read_record refuses only nvers < 3), 890-929 (rst_skip_record: no version check), 2104-2108 (rst_is_rst_file), rstinf.f90:238 (rst_info_v20 prints the v20 records for any nvers >= 20); only rstinf's diff mode checks nvmax (rstinf.f90:690)
- older check, made relevant by #303 (nvmax 20) and #441
- what: a file of any version above nvmax is parsed with the newest layout known.
- failure: probe: a synthetic 2D record with nvers = 21 -> `rstinf -checkval v21nan.rst` exit 0, lists "version 21", "records of version 21 (#303 #304)". The model's rst_read_record would read it as version 20 likewise.
- fix: abort in rst_read_record and rst_skip_record (and return false in rst_is_rst_file) when nvers > nvmax.
- confidence: high. check: run probe (mkrst.py, then rstinf).

### RST-5 low: rstinf -checkval ("check NaNs in file") checks nothing and exits 0
- file:line: src/shyfem/rstinf.f90:157-159 (bread = bcheckval only calls open_for_read, which allocates arrays), 783 (option text), rst_skip_record (restart.f90:857-1195) never looks at values
- older code (upstream)
- failure: probe above: znv(1) = NaN -> exit 0, no mention of NaN.
- fix: implement it (read each float record and count non-finite values, exit 1 if any) or remove the option.
- check: python3 -B -I mkrst.py v20nan.rst 20 && rstinf -checkval v20nan.rst; echo $? -> 0, no NaN line.

### RST-6 low: a restart file with another tracer count than the run stops in a Fortran runtime error
- file:line: src/shyfem/conz_common.f90:235-239 (read_restart_conz calls mod_conz_init(ic of the file)), 106-120 (mod_conz_init: other ncs -> deallocate(conzv,cnv,conz_aver,conz_min,conz_max)); conz_admin.f90:132 (tracer_init calls mod_conz_init(iconz of the run)); conz_aver etc. are allocated only if baccum (conz_common.f90:137), and baccum is .false. (conz_common.f90:67, conz_admin.f90:154)
- older code
- what: file iconz /= run iconz (both > 0): the second mod_conz_init deallocates conz_aver, which was never allocated -> "Attempt to DEALLOCATE unallocated 'conz_aver'", exit 2, on every rank. No message names the cause. (If baccum were on, the tracers would instead be reallocated to 0 and, has_restart(4) being true, not initialized from conz_init_file.)
- fix: compare iconz_rst with the run's iconz in tracer_init (or rst_perform_restart) and stop with a clear message (shympi_abort_internal), or restore min(ic, iconz) tracers.
- confidence: high on the code path (standard DEALLOCATE semantics); not run.

### RST-1 addendum (sediment transport; CHANGELOG)
- isedi > 0 (sedim_admin.f90:258-330, sedi's first call when dtime >= itmsed): scn (suspended classes), the bed layers and totbed are allocated and initialised from the STR/sedconst files at every start, restart included; no restart record holds them, nothing consults rst_has_restart. hm3v (id 2) IS restored, so a morphodynamic run continues with the restored depth over a re-initialised bed. Dead "restart bed elevation" read at sedim_admin.f90:3921-3950 (icall = 1 from the start).
- CHANGELOG.md:125 (8.7.0, #303/#304) lists "the ice model, waves, the sediment-transport bed" under "Not made exact (not tested)"; at run time nothing is printed, and the state is not inexact but reset whole.

### RST-7 medium: the restart rows of CI and of check_mpi.sh pass when the restart file is never read
- file:line: .github/workflows/fortran-ci.yml:64-73 (feature battery: mm_rst_cycle_write, mm_rst_cycle_read, success = "simulation end"); testcases/examples/mar_menor/check_mpi.sh:183-190 (check 3: mm_rst_write, mm_rst_read on NP processes, success = "simulation end" + ranks); mm_rst_cycle_read.str:28-29 and mm_rst_read.str:25-26 (`itrst = -1`, `ityrst = 1`); restart.f90:128-135, 236-246 (ityrst = 1 and no file -> "Continuing with cold start", exit 0)
- CI battery older (0cd57b93, 2026-07-22); check_mpi.sh check 3 new (da8907d6, 2026-11-21)
- what: both read runs use ityrst = 1, which cold-starts when the restart file does not exist. Neither row checks "A restart has been performed", the restart time, or any result; they are the only restart checks CI runs (check_restart_fidelity.sh, check_rst3d*_mpi.sh, restart_strip and weutro_box are run by hand only). The STR comment says the case "guards the restart write/read path (format version 19)" (stale: the format is 20).
- failure: a regression in which the writer writes no file (or writes it under another name) turns the read into a cold start; both rows stay green. A wrong restore (e.g. a desynchronised but non-aborting read) also passes. Locally a stale .rst of an earlier run is read instead.
- fix: in both places require `grep -c 'A restart has been performed'` = NP (1 serially) and delete the .rst before the write run; better, use ityrst = 0 in the read STRs (a missing file then stops the run) and run check_restart_fidelity.sh's serial cases in CI.
- confidence: high (read). check: `grep -n "A restart has been performed\|ityrst" /home/razinka/wt-review-1215/.github/workflows/fortran-ci.yml /home/razinka/wt-review-1215/testcases/examples/mar_menor/check_mpi.sh /home/razinka/wt-review-1215/testcases/examples/mar_menor/mm_rst_read.str /home/razinka/wt-review-1215/testcases/examples/mar_menor/mm_rst_cycle_read.str` -> only the two `ityrst = 1` lines.

### RST-8 low: flgrst is read in single precision: with id 9 or 10 set, other ids are silently dropped or added
- file:line: src/shyfem/restart.f90:215 `iflag_want_rst = nint(getpar('flgrst'))`; para.f90:970-977 (getpar is real); ids 9/10 make flgrst >= 1e8 > 2^24 (mod_restart.f90:108-109, id 10 added 6a470f96, 2026-07-21)
- older (fork, just before the baseline)
- what: float32 spacing is 8 at 1e8 and 64 at 1e9, so the low decimal digits (ids 1-3) are rounded.
- failure (probe, numpy float32 = getpar's conversion): flgrst = 1000000001 (hydro + sediment bed) -> 1000000000: hydro not restored; 1011111111 (all but BFM) -> 1011111104: depth (id 2) not restored; 1000001111 -> 1000001088: T/S (id 3) not restored. The run continues; only the bwant column of the restart table shows it.
- fix: `iflag_want_rst = nint(dgetpar('flgrst'))`.
- confidence: high. check: `python3 -c "import numpy as np; print(int(np.float32(1000000001)))"` prints 1000000000; `sed -n 215p /home/razinka/wt-review-1215/src/shyfem/restart.f90` shows getpar.
READ: testcases/examples/mar_menor/check_restart_fidelity.sh (whole: 1-1550 earlier, 1550-2090 now; tally at 2066-2075: missing .line = FAIL, SKIPPED counted apart, exit 0 with skips; case functions that `return 1` before writing .line show "did not run (no result) -> FAIL", so no silent pass found)
READ: testcases/examples/mar_menor/check_rst3d_ma_mpi.sh (whole; requires 'A restart has been performed' NP times, byte cmp vs serial read; same binary = consistency gate, as check_rst3d_mpi.sh)
READ: .github/workflows/fortran-ci.yml (restart rows 64-73, MPI gate 158-180); testcases/examples/mar_menor/check_mpi.sh 183-190; mm_rst_read.str, mm_rst_cycle_read.str
NOTE: no version 18/19 .rst fixture in git (git ls-files | grep .rst$ -> none); old-file reads are tested only by old_v19/tools_v19 with REF_BIN_DIR (skipped otherwise, exit 0)
REVIEWER rst: restart (restart.f90, mod_restart.f90, rstinf.f90, rst2shy.f90, callers, restart gates)
Code: /home/razinka/wt-review-1215 (main 3b98f241). W=/home/razinka/wt-review-1215, R=/tmp/claude-1000/s/612974136047/scratchpad/review/rst

FINDINGS (most severe first)

RST-1 medium: a restart silently resets the ice model and the sediment-transport state to their initial values
- where: ice: W/src/shyfem/heat_admin2.f90:366 (qflux3d's first call runs shyice_init), W/src/shyfem/ice.f90:96-137 (sets every node with ice_init_vars), W/src/shyfem/icemodel.f90:494-523 (23 prognostic values per node: ice and snow thickness, temperatures, ...). Sediment: W/src/shyfem/sedim_admin.f90:258-330 (sedi's first call allocates and initialises scn, the bed layers and totbed from the STR/sedconst data). Writer W/src/shyfem/restart.f90:740-823 has no block for either.
- age: older code. New angle on a documented limit: CHANGELOG.md:125 (8.7.0) lists "the ice model, waves, the sediment-transport bed, fluid mud" under "Not made exact (not tested)", and the N25 "known restart gaps" list of 6a470f96 (removed by 2ec2f3b1) named only k-epsilon. In fact the state is reset whole, not approximately restored, and the run prints nothing.
- what: with icemod > 0 or isedi > 0, the prognostic state is in no restart record, and nothing checks rst_has_restart before setting it up. Depth hm3v (id 2) is restored, so a morphodynamic run goes on with the restored depth on top of a re-initialised bed. Sediment transport has an old restart read for "bed_change_time0.dat" (sedim_admin.f90:3923-3953), but it cannot run, because `integer, save :: icall = 1` and the block runs only `if( icall .eq. 0 )`.
- failure: a winter run with icemod = 1 restarted while ice covers the lagoon continues with no ice (the model's initial ice) at every node. A sediment run continues with initial suspended concentrations and the initial bed. Heat flux, T, S and depth then move away from the continuous run, and the log says "A restart has been performed".
- evidence: `grep -c -i "restart\|rst_"` gives ice.f90:0, icemodel.f90:0. In sedim_admin.f90 the only 2 hits are the dead block. Waves were checked and are not affected: iwave = 1 (parwaves) is recomputed from wind every step, and iwave 2-5 keep their state in WWM. Lagrangian particles restart through their own lgrini file, which is a separate design.
- fix: in rst_write_record, warn (master only, as 6a470f96 did for k-epsilon) when icemod > 0 or isedi > 0. In rst_perform_restart, abort or warn clearly for the same settings, unless flgrst says the user accepts it. Better: add icevars (nvars x nkn) and the sediment arrays as version 21 records.
- confidence: high on the code paths. Not run (no ice or sediment case in the gates).
- check: `grep -c -i "restart\|rst_" /home/razinka/wt-review-1215/src/shyfem/ice.f90 /home/razinka/wt-review-1215/src/shyfem/icemodel.f90; sed -n 3923p /home/razinka/wt-review-1215/src/shyfem/sedim_admin.f90` prints ":0" twice, then "integer, save :: icall = 1".

RST-2 medium: AQUABC: the writer stores ieco > 0 with no ecological records, the reader reports the ecological state as restored, and AQUABC starts from its initial conditions
- where: W/src/shyfem/restart.f90:737-738 (`ieco = ibio`), 805-808 (writes ieco, then calls write_restart_eco), 1451-1464 (reader: ieco > 0 sets flag 6 and calls read_restart_eco), 335-341 (the restart table prints id 6 with buse = T). W/src/contrib/ecological/aquabc/aquabc_II_fem_interface.f90:4811-4829: read/write/skip_restart_eco are empty "fixme" stubs.
- age: older code.
- what: an ECOLOGICAL=AQUABC build with ibio > 0 writes ieco = ibio and no records. The reader marks "ecological model" as available and used, runs the empty read, and AQUABC then starts from its initial-condition input. The ECOLOGICAL=NONE dummy stops in the same situation (ecological_dummy.f90:79-93: skip_restart_eco calls shympi_abort_internal, and read_restart_eco calls skip). The AQUABC stubs do not. Also, an EUTRO-written file read by an AQUABC build loses sync: the e records stay in the stream, and the next read (imerc) takes eco data as the next record.
- failure: every AQUABC restart silently restarts the ecology (pelagic and sediment state) from its initial conditions, while the table claims id 6 was restored.
- fix: until AQUABC has restart routines, have its read/skip stubs abort with a clear message, as the NONE dummy does. Have its write stub warn, or have the writer write ieco = 0 for a model that stores nothing, so that the table and rstinf show "not available".
- confidence: high (read). Not run: the live build is not AQUABC.
- check: `sed -n 4811,4829p /home/razinka/wt-review-1215/src/contrib/ecological/aquabc/aquabc_II_fem_interface.f90` shows three routines whose only statement is `integer iunit`.

RST-3 medium: the only restart checks CI runs pass when no restart file is read
- where: W/.github/workflows/fortran-ci.yml:64-73 (feature battery runs mm_rst_cycle_write and then mm_rst_cycle_read; success = exit 0 and "simulation end"). W/testcases/examples/mar_menor/check_mpi.sh:183-190 (check 3: mm_rst_write and mm_rst_read on NP processes; success = "simulation end" plus the rank lines). The read STRs mm_rst_cycle_read.str:28-29 and mm_rst_read.str:25-26 both use `itrst = -1`, `ityrst = 1`. With ityrst = 1 a missing file means "*** Continuing with cold start..." and exit 0 (restart.f90:236-245).
- age: the CI battery is older (0cd57b93, 2026-07-22). check_mpi.sh check 3 is new (da8907d6, 2026-11-21).
- what: neither row checks "A restart has been performed", the record time, or any result. None of check_mpi.sh's sub-checks 6-14 contains "restart", "itrst" or "restrt". check_restart_fidelity.sh, check_rst3d_mpi.sh, check_rst3d_ma_mpi.sh, check_ssedi_mpi.sh, restart_strip and weutro_box/check_restart.sh are not run by CI (CI runs only check_mpi.sh). The comment in mm_rst_cycle_read.str still says "format version 19".
- failure: a regression in which the writer writes no file, or writes it under another name, turns both reads into cold starts, and CI stays green. A wrong but non-aborting restore also passes. Run locally, a stale .rst from an earlier run is read instead.
- fix: in both places require `grep -c 'A restart has been performed'` = NP (1 serially), and delete the .rst before the write run. Or set ityrst = 0 in the read STRs, so that a missing file stops the run. Run the serial cases of check_restart_fidelity.sh in CI.
- confidence: high (read).
- check: `grep -n "A restart has been performed\|ityrst" /home/razinka/wt-review-1215/.github/workflows/fortran-ci.yml /home/razinka/wt-review-1215/testcases/examples/mar_menor/check_mpi.sh /home/razinka/wt-review-1215/testcases/examples/mar_menor/mm_rst_read.str /home/razinka/wt-review-1215/testcases/examples/mar_menor/mm_rst_cycle_read.str` prints only the two "ityrst = 1" lines of the STRs.

RST-4 low: flgrst is read in single precision, so with id 9 or 10 set, lower ids are silently dropped
- where: W/src/shyfem/restart.f90:215 `iflag_want_rst = nint(getpar('flgrst'))`. getpar returns real (para.f90:970-977). The value is stored as a double (para.f90:106 `double precision :: value`). With id 9 or 10, flgrst >= 1e8, beyond float32's exact range (2^24). Id 10 was added by 6a470f96 (2026-07-21, just before the baseline).
- age: older.
- failure (numpy float32, the same conversion as getpar's): flgrst = 1000000001 (hydro and bed mass) becomes 1000000000, so hydro is not restored. 1011111111 (all but BFM) becomes 1011111104, so depth (id 2) is not restored. 1000001111 becomes 1000001088, so T/S (id 3) is not restored. The run continues; only the bwant column of the restart table shows it.
- fix: `iflag_want_rst = nint(dgetpar('flgrst'))`. The value is already double in para, so this is enough.
- confidence: high.
- check: `python3 -B -I -c "import numpy as np; print(int(np.float32(1000000001)), int(np.float32(1011111111)))"; sed -n 215p /home/razinka/wt-review-1215/src/shyfem/restart.f90` prints "1000000000 1011111104", then the getpar line.

RST-5 low: the read paths of versions 18 and 19 run in no routine check; the cases that would cover them are skipped and exit 0
- where: no .rst fixture in git (`git ls-files | grep '\.rst$'` prints nothing). W/testcases/examples/mar_menor/check_restart_fidelity.sh:860 (old_v19) and 1996-1998 (tools_v19): SKIPPED without REF_BIN_DIR, 2066-2083 (skips are counted apart, the gate prints "RESTART FIDELITY: PASS (n cases skipped ...)" and exits 0). The upstream v18 branch (restart.f90:991-1000 skip, 1337-1360 read; added 8c816cf2, 2026-07-22) is read by no script, with or without REF_BIN_DIR: REF_BIN_DIR writes v19.
- age: the gate is new (#303/#304). The v18 reader is older.
- what: CHANGELOG.md:125 says "Version 17, 18 and 19 files are read as before (a version 19 file continues byte for byte...)". Nothing checks that in a default run, and nothing ever checks the upstream v18 layout. What new variables get from old files (my item 2 check) is fine by reading: iwetv comes from the setweg cold start, evapv = 0, windcd = dragco, tws/dtw come from qflux3d's init, and k-epsilon state from keps_init. But a regression in the version branches would pass every gate.
- fix: commit small fixtures (a 2D Mar Menor v19 record and an upstream v18 record, a few tens of KB). Read them in the default run of the fidelity gate: rstinf listing, plus a shyfem read with ityrst = 0, plus "nvers = 19/18" in the log.
- confidence: high (read).
- check: `cd /home/razinka/wt-review-1215 && git ls-files | grep -c '\.rst$'; grep -n "SKIPPED\" > \"\$d.line\"" testcases/examples/mar_menor/check_restart_fidelity.sh` prints 0, then the skip lines.

RST-6 low: a restart file with a different tracer count than the run stops in a Fortran runtime error
- where: W/src/shyfem/conz_common.f90:235-239 (read_restart_conz calls mod_conz_init with the file's ic), 106-120 (for a different ncs, mod_conz_init deallocates conzv, cnv, conz_aver, conz_min, conz_max), 137-138 (conz_aver is allocated only if baccum). W/src/shyfem/conz_admin.f90:132 (tracer_init then calls mod_conz_init with the run's iconz) and :154 (`baccum = .false.`).
- age: older.
- failure: a file with iconz = 2, read by a run with iconz = 1 and tracers wanted (id 4). The second mod_conz_init executes `deallocate(conz_aver)` on an array that was never allocated. gfortran stops with "Attempt to DEALLOCATE unallocated 'conz_aver'" (exit 2) on every rank, and no message names the cause. With flgrst excluding id 4 the records are skipped and nothing breaks.
- fix: in tracer_init, compare iconz_rst with iconz and stop through shympi_abort_internal with a clear message, or restore min(ic, iconz) tracers. Guard each deallocate with allocated().
- confidence: high on the path (standard DEALLOCATE semantics). Not run, because a model run is outside the probe rule.
- check: `grep -n "conz_aver" /home/razinka/wt-review-1215/src/shyfem/conz_common.f90` prints 70 (declaration), 118 (deallocate, unguarded) and 138 (allocate, inside `if( baccum )` at 137).

RST-7 low (new angle on #441): no upper bound on the restart version, so a version 21 file is read as version 20
- where: W/src/shyfem/restart.f90:1247 (rst_read_record refuses only nvers < 3), rst_skip_record 890-929 (no version check), rst_is_rst_file 2104-2108. W/src/shyfem/rstinf.f90:238 (rst_info_v20 prints the v20 records for any nvers >= 20). Only rstinf's diff mode checks nvmax (rstinf.f90:690). nvmax = 20 (mod_restart.f90:97).
- age: the check is older. It matters now because #441 shows version numbers can collide, and because the next format change makes v21.
- failure: a file of a later or foreign version is parsed with the v20 layout. A v21 with an extra record desyncs, and the error shows up as a misleading record error, or not at all.
- fix: in rst_read_record and rst_skip_record abort when nvers > nvmax ("restart version N is newer than this program reads (nvmax)"); rst_is_rst_file returns false.
- confidence: high (probe).
- check: `R=/tmp/claude-1000/s/612974136047/scratchpad/review/rst; cd $R/probe && python3 -B -I $R/mkrst.py $R/probe/v21.rst 21 && prlimit --core=1:1 timeout 30 /home/razinka/shyfem/bin/rstinf $R/probe/v21.rst; echo exit=$?` prints a table with version 21, "records of version 21 (#303 #304), in the last record read:" and exit=0 (run, output in $R/probe/cmd_rst4.txt).

RST-8 low: `rstinf -checkval` ("check NaNs in file") checks nothing and exits 0
- where: W/src/shyfem/rstinf.f90:157-159 (`bread = bcheckval`; then only open_for_read, which allocates arrays), 783 (the option text). The listing goes through rst_skip_record (restart.f90:857-1195), which never looks at values.
- age: older (upstream).
- failure: a v20 file with znv(1) = NaN gives exit 0 and no mention of NaN.
- fix: implement it (read each float record and count non-finite values; exit 1 if any), or remove the option.
- confidence: high (probe).
- check: `R=/tmp/claude-1000/s/612974136047/scratchpad/review/rst; cd $R/probe && python3 -B -I $R/mkrst.py $R/probe/v20nan.rst 20 && prlimit --core=1:1 timeout 30 /home/razinka/shyfem/bin/rstinf -checkval $R/probe/v20nan.rst | grep -ci nan; echo exit=${PIPESTATUS[0]}` prints 0 and exit=0 (run, output in $R/probe/cmd_rst5.txt).

RST-9 low: with ityrst = 2 and no record at the requested time, the summary lines log the requested time as the time used
- where: W/src/shyfem/restart.f90:396-422 (rst_read_restart_file sets its atrst argument only for the last record, line 399; on the ierr = 97 path it returns without setting it), 274-278 ("Looking for time" and "Finding time" print the same value), 323-324 (" used restart time").
- age: older.
- what: on ierr = 97 the state in memory comes from another record: the first one after the requested time, or the last one at EOF. The inner line "last record read at time =" (line 414) is right. But "*** Finding time" and " used restart time" print the requested time.
- failure: itrst = '2009-01-01::05' with records at 03:00 and 06:00 and ityrst = 2: the 06:00 state is used, and both summary lines say 05:00.
- fix: before `ierr = 97`, set `atrst = atime` (the time of the record in memory).
- confidence: high (read).
- check: `sed -n 390,423p /home/razinka/wt-review-1215/src/shyfem/restart.f90 | grep -n "atrst"` shows an assignment to atrst only in `atrst = alast` (the blast branch).

IMPROVEMENTS
1. Run the Task 2 restart STRs in a gate. No script runs mm_rst_read_trunc.str, mm_rst_read_trunc72.str, mm_rst_conflict.str, mm_rst_periodic.str, mm_rst_read_periodic.str or mm_rst_read_repeat.str: the truncated-tail abort (N24) and the atomic and multi-record write paths (N27) have no routine check. Add them as cases of check_restart_fidelity.sh, each with its expected exit code and log line.
2. A cheap end-state check per fidelity case: both the continuous run and the read run write a final restart record (idtrst = -1), and `rstinf c.rst r.rst` must report "Differences found: 0". This compares every restart variable (tws, dtw, k-eps, GOTM, tracers), not only the .shy/.ext outputs.
3. Truncated last record: today any truncated payload aborts, also for ityrst = 1 or a "last record" read (N24 design). A pre-scan that falls back to the last complete record, with a loud warning, would let a run killed during a multi-record write still restart.
4. Read errors in the eco/mercury paths: read_restart_mercury reads nvers and narray without iostat and allocates without stat (mercury.f90:926-1010), and read_restart_conz's nvers < 16 branch reads conz_aux without iostat. Use rst_check_read as the rest of the reader does, so that a truncated file stops with exit 33 and a message, not a Fortran runtime error.
5. weutro_box/check_restart.sh compares only the min/aver/max of 9 variables (vars 701-709, TOL = 0) on a 2D case. A restore that puts the right values on the wrong nodes, or that misses a variable outside that set, passes. Compare the .shy records with shy_maxdiff.py, as the mar_menor gates do.
6. check_rst3d_mpi.sh and check_rst3d_ma_mpi.sh compare MPI reads with the serial read of the same binary. They prove consistency, not correctness. One serial row against the continuous run (as check_restart_fidelity.sh does) would make them catch a wrong restore too.

COVERAGE
- Read whole: src/shyfem/restart.f90 (2175 lines), src/utils/shyutilmpi/mod_restart.f90, src/shyfem/rstinf.f90, src/shyfem/rst2shy.f90 (nothing wrong found in rst2shy), testcases/examples/mar_menor/check_restart_fidelity.sh (2090 lines), check_rst3d_mpi.sh, check_rst3d_ma_mpi.sh, restart_strip/check_restart.sh, weutro_box/check_restart.sh.
- Read in part: shyfem_subs.f90 360-529 (set-up order), conz_common.f90 / conz_admin.f90 (restart and init), gotm_aux.f90, turbulence.f90 (handle_gotm_init, keps_init), weutro.f90 2637-2706, aquabc interface 4805-4830, ecological_dummy.f90, mercury.f90 926-1010, simple_sedi.f90 638-679, ice.f90, icemodel.f90 494-523, sedim_admin.f90 258-330 and 3910-3953, heat_admin2.f90 147-186 and 355-398, offline_data.f90 295-327, mod_meteo.f90, waves_admin.f90 (init_wave, parwaves), mpi_node.f90 l2g/g2l, para.f90 (getpar), check_mpi.sh (sub-checks), fortran-ci.yml, shy_maxdiff.py (~250 of 265 lines).
- Not read: mud_admin.f90 (fluid mud, which CHANGELOG lists as not exact, not checked), nohydro.f90, BFM.
- Symmetry (item 1): writer, skip, reader, rstinf diff and rst2shy agree record by record for every accepted version 3-20: v18 upstream iwetv/zov/zeov, v19 ssedi block, v20 seven hydro records and k-eps 4 records, GOTM 5 double arrays, tracers per ic, wlnv (nlv+1)*nkn. No desynchronisation found (apart from the AQUABC stubs, RST-2).
- MPI (item 3): every rank opens and reads the whole record and scatters it (g2l), and writes go through the master after the l2g gather. No master-only read without broadcast was found, and reads with fewer levels are handled since #278 (global hlv). l2g and g2l pick node or element by size (== nkn_global first), which would only matter if nkn_global == nel_global. I did not report this.
- Old files (item 2): new v20 variables get defined values from v17-v19 files (see RST-5). Checked by reading only.
- Gates (item 6): check_restart_fidelity.sh's tally counts a missing .line as FAIL. A case function that returns 1 before writing its .line shows "did not run (no result) -> FAIL", so I found no silent pass there. SKIPPED reaches exit 0 (RST-5). The rstinf/rst2shy rows of restart_strip/check_restart.sh only fail reliably in a bounds-checked build, as its own header says.
- Probes (all in R/probe): synthetic v20/v21 2D records with a NaN, rstinf on them, and a float32 conversion of flgrst. Nothing was built and no model was run.
READ: final report written 2026-12-15 09:26:25

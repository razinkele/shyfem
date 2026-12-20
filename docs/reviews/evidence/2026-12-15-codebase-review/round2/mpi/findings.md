# MPI reviewer (key mpi) findings, 2026-12-15

(done: 2 findings, 5 improvements)

## MPI-1 (low) mpi_dummy.f90 is compiled by nothing and no longer compiles against the tree
- file:line: src/utils/shympi/mpi_dummy.f90 (whole); src/utils/shympi/Makefile:39-45; Rules.make:113-114,134-142; src/utils/shympi/mpi_basin.f90:1222
- older (dummy dead since NONE was retired) + new (#290 made it uncompilable, #268 kept editing it)
- what: the shympi Makefile selects mpi_dummy.o only when PARALLEL_MPI /= NODE, but Rules.make fixes PARALLEL_MPI = NODE, MPI=false is an $(error) ("no MPI-free SHYFEM build exists"), and fortran-ci.yml builds only MPI=true. Since #290 mpi_basin.f90:1222 (compiled in both configurations, OBJ list) calls shympi_env_is_set, which exists only in mpi_node.f90:795, so a PARALLEL_MPI=NONE build fails to compile. The dummy also drifted in meaning: shympi_stop ends with a bare stop (exit 0) where mpi_node ends with 33; shympi_bdebug is a plain routine that always prints where mpi_node's is a generic that prints only with blocal_shympi_debug; shympi_max lacks the _d specifics; ghost-check, find_elem, l2g_index etc. are absent. #268 still spent edits on it (optional text, shympi_check_owner_order, shympi_ghost_check_on), i.e. it is maintained but never checked.
- failure: anyone who builds with PARALLEL_MPI=NONE (the Makefile still offers it) gets a compile error in mpi_basin.f90; any future reliance on the dummy gets exit 0 from shympi_stop.
- evidence: `grep -n shympi_env_is_set src/utils/shympi/mpi_dummy.f90` prints nothing; Makefile:39-45 `ifeq ($(PARALLEL_MPI),NODE) MOD = mpi_node.o mpi_node_internal.o else MOD = mpi_dummy.o`; Rules.make:138 `$(error no MPI-free SHYFEM build exists ...)`.
- fix: delete mpi_dummy.f90 and the else branch of the shympi Makefile (make PARALLEL_MPI=NONE an error like MPI=false), or add a compile-only CI step for it; do not keep a stand-in nothing compiles.
- confidence: high (static); settle with `make -C src/utils/shympi PARALLEL_MPI=NONE mpi_dummy.o mpi_basin.o` in a scratch tree.
- check: `cd /home/razinka/wt-review-1215 && grep -c shympi_env_is_set src/utils/shympi/mpi_dummy.f90; grep -n "shympi_env_is_set" src/utils/shympi/mpi_basin.f90` -> prints `0` then `1222: ...`

READ: src/utils/shympi/mpi_dummy.f90 (part: diff + parity probe + abort/stop/exit)
## MPI-2 (medium) Seven of the ten MPI gates of this layer are run by nothing (not CI, not check_mpi.sh)
- file:line: .github/workflows/fortran-ci.yml:159-179 (runs only `bash check_mpi.sh 4`); testcases/examples/mar_menor/check_mpi.sh:260-285 (sub_check list: mpi_3d, setnod, flux_sections, itlin, iheat8, tvd_omp, stress_wind, averbas, str_errors)
- new (all seven gates were added 2026-11-24/25, with #263 #268 #274 #279 #290 #295)
- what: check_ghost_gather_mpi.sh (#268, owner-only copy + desync hook), check_subset_order_mpi.sh (#263 global colouring), check_mpi_venlag.sh (#263 end-to-end), check_wetdry_mpi.sh (#295 setweg(-1) on every process), check_sedimt_mpi.sh (#274), check_partition_areas.sh (#290), check_partition_file.sh (#279) are referenced by no workflow, no Makefile and no other gate script (grep over the repo finds only the scripts themselves, CHANGELOG, subset.f90's comment and check_geo_bas.sh's comment). Each gate is well built (it can fail: rank check, missing-file check, "nothing tested" guard), but a regression of the fix it guards would reach main unnoticed: CI only sees check_mpi_3d.sh's "no GHOST CHECK line" (a weaker form of #268) and the byte identity of 3D runs, which catches a colouring regression (#263) only when a rounding happens to flip.
- failure: e.g. a change that makes domain_clusterization colour the local mesh again (subset.f90) or skips setweg(-1) under MPI passes CI.
- evidence: `grep -rln check_subset_order_mpi .github testcases/examples/mar_menor/check_mpi.sh` prints nothing; check_mpi.sh:261-285 list only 9 sub-checks.
- fix: add the fast ones (subset_order ~3 s, partition_areas, wetdry ~2 s/run, sedimt, ghost_gather) as sub_checks 15+ of check_mpi.sh, or as their own CI step; keep venlag/partition_file (K runs) for the release gate list.
- confidence: high that nothing runs them; whether the owner runs them by hand at release is not in the repo.
- check: `cd /home/razinka/wt-review-1215 && for g in check_ghost_gather_mpi check_subset_order_mpi check_mpi_venlag check_wetdry_mpi check_sedimt_mpi check_partition_areas check_partition_file; do grep -l "$g" .github/workflows/*.yml testcases/examples/mar_menor/check_mpi.sh; done | wc -l` -> prints 0

READ: testcases/examples/mar_menor/check_mpi.sh (whole)
READ: testcases/examples/mar_menor/check_mpi_3d.sh (whole)
READ: testcases/examples/mar_menor/check_mpi_venlag.sh (whole)
READ: testcases/examples/mar_menor/check_setnod_mpi.sh (whole)
READ: testcases/examples/mar_menor/check_ghost_gather_mpi.sh (whole)
READ: testcases/examples/mar_menor/check_subset_order_mpi.sh (whole)
READ: testcases/examples/mar_menor/check_partition_areas.sh (whole)
READ: testcases/examples/mar_menor/check_partition_file.sh (whole)
READ: testcases/examples/mar_menor/check_wetdry_mpi.sh (whole)
READ: testcases/examples/mar_menor/check_sedimt_mpi.sh (whole)
READ: src/shyfem/subset.f90 (whole)
READ: src/utils/shyutilmpi/topo_update.f90 (whole)
READ: src/utils/shympi/mpi_node.f90 (part: diff whole, 100-870, 1193-1530, 1925-2880, 3149-3300, 4588-4860)

## Improvements
- I-1 shympi_exit (src/utils/shympi/mpi_node.f90:1204-1215) says "called on error - do not call barrier" but calls shympi_finalize_internal, which does MPI_BARRIER + MPI_FINALIZE (mpi_node_internal.f90:336-337): a call from one process hangs. No caller today (grep finds only the two definitions). Remove it from node + dummy, or make it shympi_abort_internal.
- I-2 MPI_INIT_THREAD (mpi_node_internal.f90:258) never checks provided >= MPI_THREAD_FUNNELED (the debug write at 259 is commented out). OMP+MPI relies on FUNNELED (MPI calls stay on the master thread because btask = .not. shympi_is_parallel(), shyfem_subs.f90). One line: if( provided < required ) write a warning (older code).
- I-3 Add the fast gates of MPI-2 to check_mpi.sh as sub_checks 15+ (see MPI-2).
- I-4 mpi_dummy.f90: either delete it (no build selects it; Rules.make:138 refuses MPI=false) or add a CI compile step for it; also drop its bare `stop` in shympi_stop (exit 0) if kept (see MPI-1).
- I-5 l2g/g2l decide node vs elem by size (bnode tested first, mpi_node.f90:3165-3166 and in the l2g routines); mpi_basin.f90:128-131 aborts when nkn_global == nel_global, so this is guarded at start-up; a comment at the l2g routines pointing to that guard would save the next reviewer the search.
READ: src/utils/shympi/mpi_node_internal.f90 (part: 1-340, 556-1050)
READ: src/utils/shympi/mpi_basin.f90 (part: diff, 100-320, 950-1060, 1161-1287)
READ: src/utils/shympi/mpi_tripple.f90 mpi_tvd.f90 mpi_debug.f90 shyparts_basutil.f90 shyparts_util.f90 (diff only)
READ: src/utils/shympi/mpi_buffer.f90 (part: 133-199)
READ: src/utils/shyutilmpi/io_off.f90 (part: 255-440), info_output.f90 (whole), shy_util.f90 (part: diff + 1020-1125), shy_util1.f90 bnd_admin.f90 (diff), depth_util.f90 (part: 304-350)
READ: src/utils/shyutil/lnku.f90 (part: diff + 616-705), evgeom.f90 (diff + 688-780), basin.f90 (diff)
NOT READ: mpi_ghost.f90, mpi_general.f90, mpi_check.f90, mpi_custom.f90 (except grep), coordinates.f90, intp_fem_file.f90, trace_point.f90

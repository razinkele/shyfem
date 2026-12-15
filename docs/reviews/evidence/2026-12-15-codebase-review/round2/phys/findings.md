# phys findings (in progress)

READ: src/shyfem/tvd_admin.f90 (whole) - nothing new found; tvd error record/check logic ok
READ: src/shyfem/kepsilon.f90 (whole)
READ: src/shyfem/turbulence.f90 (part: turb_closure, munk_anderson_shell, gotm_shell, handle_gotm_init, setm2n2, turb_wall_roughness, model_bottom_z0, bnstress, keps_shell, keps_init)
READ: src/shyfem/simple_sedi.f90 (whole)
READ: src/shyfem/heat_admin2.f90 (part: qflux3d, heat_flux_active)

## LEADS (unverified)
- a. simple_sedi.f90:662-679 read_restart_ssedi restores only conza; conzs/conzh zeroed by simple_sediments_init; convert_bottom_sediments (594) not called -> after restart conzs (851), conzh (853) and sedimt bed total restart from 0. Older (6a470f96, N25 fix incomplete). issedi, not isedi.
- b. heat_admin2.f90:406,571,668 shympi_abort_internal inside barocl task (first qflux3d call at step 1 inside OMP TASK) -> MPI_Abort off main thread. Low / improvement.
- c. iheat=8: meteo_get_heat_extra methum as RH for all ihtype? ppv vs p same quantity?
- d. lgrseed (def_para new) read with getpar single precision? seeds > 2^24 collapse.
- e. def_para: no default changed (doc text + lgrseed only).
- f. simple_sedi.f90:238-248 sinking moves concentration dc from layer l to l+1 (not mass) -> not conserved with unequal layer thickness. Older.
- lead c (iheat=8 methum/pressure): DROPPED - methum is RH for every ihtype (meteo_convert_vapor), pp = 0.01*ppv same as p of meteo_get_heat_values.
- lead d (lgrseed): DROPPED - read with dgetpar (lagrange_main.f90:480).
- OpenMP mechanical scan: every save/initialised local added since 598c9656 in my files (turb_wall_roughness icall/ireib/bwave, ireib in gotm_shell/keps_shell, ie_serial in compute_bottom_flux, tvd.f90 error record under critical) is reached only from serial code (turb_closure, simple_sedi) or is lock-protected. Negative result.
- g. mercury.f90:590,608 / toxical.f90:310 / aquabc_II_fem_interface.f90:1157: OMP PARALLEL DO over state vars -> scal_adv -> scal3sh shympi_exchange_3d_node (concentration.f90:782,787), conzstab shympi_max x5 (2111-2119), massconc shympi_sum (2204) from worker threads; no IF(.not.shympi_is_parallel()) as N11 fix put on run_scalar (shyfem_subs:1024), conz_admin:455 and sedim_admin (btask). Hybrid MPI + nomp>1 with imerc/itoxi/aquabc -> FUNNELED violation, mismatched collectives. Older.
- h. ww3.f90:568-569 call diffxy(sxx3dlshyfem,sxy3dlshyfem,syy3dlshyfem,...) into subroutine diffxy(SXX3D,SYY3D,SXY3D,...) (ww3.f90:831): Sxy lands in SYY3D, Syy in SXY3D -> wave force x = dSxx/dx + dSyy/dy, y = dSyy/dx + dSxy/dy. Older (initial commit). waves_admin.f90:542 passes them in the right order. Also decl comments 75-76 swapped. ww3 read only, not compiled.
- ww3 minor: lines 250, 285 still assign before the stat check (65dd040b said fixed).
READ: src/shyfem/ww3.f90 (whole, read only - cannot compile here)
READ: src/contrib/ecological/mercury/* (diff only: debug-file removals and restart skip; mercury.f90 lines 455-650)

## FINDINGS (survived refutation)

PHYS-A (medium) Hybrid MPI+OpenMP: the per-variable OMP loops of mercury, toxi and aquabc call the scalar transport (MPI collectives) from worker threads; the N11 guard (btask) does not reach them
- mercury.f90:590-604 and 608-624, toxical.f90:310-325, aquabc_II_fem_interface.f90:1157-1171 (ecological/aquabc)
- older (not touched since baseline), N11 of the July review fixed run_scalar (shyfem_subs.f90:1024,1032-1042), conz_admin.f90:455 and sedim_admin.f90 (TASK IF(btask)) only
- what: `!$OMP PARALLEL` + `!$OMP DO SCHEDULE(DYNAMIC)` over state variables, each iteration `call scal_adv(...)`. scal_adv -> scal3sh exchanges with shympi_exchange_3d_node (concentration.f90:782,787), conzstab reduces with shympi_max five times (concentration.f90:2111-2119), and with itvd=2 conz3d_omp calls tvd_mpi_run (concentration_omp.f90:223) which fills module buffers. MPI is initialised MPI_THREAD_FUNNELED (mpi_node_internal.f90:240). No IF(.not. shympi_is_parallel()) on these regions.
- failure: mpirun -np N with nomp > 1 (or -1) and imerc>0 / itoxi>0 / aquabc: threads of one rank issue collectives of different variables concurrently on one communicator, in an order that differs between ranks -> mismatched allreduce (stability index of one variable used for another, wrong substep count istot) or a deadlock; with itvd=2 the upwind buffers of one variable are overwritten by another. With nomp=0 (default, 1 thread) nothing happens.
- fix: add `IF(.not. shympi_is_parallel())` to the three PARALLEL directives (as btask), or make the loops serial as weutro did (bio3d.f90:633-638).
- confidence medium (by reading; no hybrid run made). Settle: one hybrid run of weutro_box/merc_2d.str with -np 2, nomp=-1, OMP_NUM_THREADS=4, compare with nomp=0.
- check: grep -n 'OMP PARALLEL' src/contrib/ecological/mercury/mercury.f90 src/shyfem/toxical.f90 src/contrib/ecological/aquabc/aquabc_II_fem_interface.f90; grep -n 'btask' src/shyfem/shyfem_subs.f90 src/shyfem/conz_admin.f90 src/shyfem/sedim_admin.f90  -> the first shows 4 bare PARALLEL lines, the second shows btask only in the other three files

PHYS-B (low) ww3 coupling passes Sxy and Syy to diffxy in swapped positions
- ww3.f90:568-569 (call) vs ww3.f90:831 (subroutine diffxy(SXX3D,SYY3D,SXY3D,...))
- older (initial commit; ww3 restored 03.12.2024)
- call diffxy(sxx3dlshyfem,sxy3dlshyfem,syy3dlshyfem,wavefx,wavefy): Sxy goes into SYY3D, Syy into SXY3D. Body: radsx = -(SXX3D*b + SXY3D*c), radsy = -(SXY3D*b + SYY3D*c). So wavefx = dSxx/dx + dSyy/dy and wavefy = dSyy/dx + dSxy/dy instead of dSxx/dx + dSxy/dy, dSxy/dx + dSyy/dy. waves_admin.f90:542 (WWM) passes (SXX3D,SYY3D,SXY3D) in the right order. Declaration comments ww3.f90:75-76 are swapped too (sxy "yy", syy "xy") but the arrays are filled by name (SXY3DLWW3 -> SXY3DGL -> SXY3DLSHYFEM, 507,530).
- failure: iwave=11 with WW3: radiation-stress force wrong wherever Sxy != Syy (any oblique or anisotropic wave field); longshore current from oblique waves driven by Syy.
- fix: call diffxy(sxx3dlshyfem,syy3dlshyfem,sxy3dlshyfem,wavefx,wavefy).
- confidence high on the swap (reading); ww3 is not compiled here (no WW3 library).
- check: sed -n '568,569p;831p' src/shyfem/ww3.f90 -> call order sxx,sxy,syy against dummy order SXX3D,SYY3D,SXY3D

PHYS-C (low) simple sediment restart restores conza only: conzs, conzh and the sedimt bed total restart from 0
- simple_sedi.f90:662-679 (read_restart_ssedi), 638-652 (write), 95-133 (init zeroes), 594-632 (convert_bottom_sediments, not called)
- older (N25 fix 6a470f96, 2026-07-21, before baseline) - an incomplete fix
- write_restart_ssedi writes conza only; read_restart_ssedi calls simple_sediments_init (conzs=conzh=0) then reads conza; the first simple_sedi call then skips init (nkn == nkn_ssedi). Nothing rebuilds conzs/conzh (convert_bottom_sediments has no caller). Not the restart reviewer's isedi item: this is issedi.
- failure: issedi=1 run continued from a restart: .ssed.shy var 851 [kg] and 853 [m] start again from 0 while 852 [kg/m2] continues; the info line "sedimt: mass masss mass+masss" (masss = sum conzs) drops by the whole bed mass at the restart, so the mass balance of a run in restart segments is broken.
- fix: call convert_bottom_sediments at the end of read_restart_ssedi (conzs, conzh are functions of conza and the bottom layer), or write all three arrays.
- confidence high (reading). check: grep -n 'conzs\|conzh\|convert_bottom' src/shyfem/simple_sedi.f90 src/shyfem/restart.f90 -> only zeroing, increments and the uncalled converter; restart.f90 822 / 1504 handle conza only
- EVIDENCE PHYS-C (existing files, read only): /home/razinka/shyfem/testcases/examples/mar_menor/mm_rst_ssedi_{write,read}.inf (2026-07-22, after the N25 fix):
  write last: sedimt: 2009-01-03::00:00:00  0.595914E+09  0.575525E+10  0.635116E+10
  read first: sedimt: 2009-01-03::00:05:00  0.593853E+09  0.206175E+07  0.595914E+09
  -> bed mass 5.755e9 -> 2.06e6, total 6.351e9 -> 5.959e8 across the restart. check_ssedi_mpi.sh / check_sedimt_mpi.sh compare serial vs MPI (both lose it the same way), so no gate sees it.

PHYS-D (low) simple sediment sinking moves concentration, not mass, between layers; the clip after it creates mass
- simple_sedi.f90:238-248 and 277; older
- dc = conz*(1-exp(-wsink/h_l*dt)) is subtracted from caux(l) and added to caux(l+1) unchanged; mass lost in l is vol_l*dc, mass gained in l+1 is vol_(l+1)*dc. With layers 1 m over 5 m, the sinking mass is multiplied by 5 in one step. Line 277 `where( cnv < 0. ) cnv = 0.` sets negative bottom concentrations (deposition larger than what is there) to 0 after conzs/conza were already credited.
- failure: 3D issedi=1 runs with unequal layers: suspended sediment mass grows/shrinks with no source; the sedimt total (mass+masss) is not constant. 2D (lmax=1) not affected.
- fix: dc_(l+1) = dc*h(l)/h(l+1) (mass flux), and limit deposition f*dt to the bottom-layer mass instead of clipping.
- confidence high by reading (no 3D probe run). check: sed -n '238,248p;277p' src/shyfem/simple_sedi.f90
READ: src/shyfem/custom_admin.f90 (part: sedimt diff #274, nothing found)
READ: src/shyfem/lnkmpi.f90 (part: set_geom_rings_mpi #238, nothing found)
READ: src/shyfem/offline_data.f90 (part: offline_reads_ts, nothing found)
READ: src/shyfem/simsys_spkaux.f90 (part: diff + system_solve explicit path, nothing found)
READ: src/shyfem/sedim_admin.f90 (diff only: readsed checks, nothing found)
READ: iostr.f90, extra.f90, outputd.f90, ecological_dummy.f90, bfm_dummy.f90, weutro.f90, Makefile (diff only, nothing found)

## REVISIONS after refutation pass (supersede the text above)
- PHYS-A: precondition = OpenMP compiled in (OMP=true; README.md:55 documents `make fem OMP=true MPI=true`), mpirun -np > 1, nomp != 0. Live binary /home/razinka/shyfem/src/shyfem/shyfem has atoxi3d_._omp_fn.0 (nm) -> the toxi region is a real parallel region there; mercury is the dummy and aquabc not built in the live tree (MERCURY=false, ECOLOGICAL=NONE). Known-ness: July N11 described exactly this mechanism for the scalar tasks; the fix (btask) reached run_scalar, conz_admin, sedim_admin only -> "N11 fix incomplete". Also 50aa62a6 (weutro) removed the same loop for a race in serial OMP. tvd_mpi_run on the path verified: scal3sh -> conz3d_omp (concentration.f90:763) -> tvd_mpi_run (concentration_omp.f90:223) if itvd=2.
- PHYS-B: WW3 coupling module w3cplshyfem (defines SXX3DLWW3/SXY3DLWW3/SYY3DLWW3) is not on this host; cannot exclude a crossed name in the library that would cancel the swap -> confidence medium. Same call in upstream ismar/develop ww3.f90:511 and signature :758.
- PHYS-C evidence = a July run in the live tree; code unchanged since by reading. Fix hedged.
- PHYS-D: mm_rst_ssedi is 2D (no hlv in the STR; total constant over all 576 sedimt lines), so no existing run exercises it. Clip clause cut.
- qflux3d improvement reduced to "validate at set-up".

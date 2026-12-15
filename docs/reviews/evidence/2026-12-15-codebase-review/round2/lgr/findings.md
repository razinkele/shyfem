# LGR findings (lagrange_*.f90), 2026-12-15

## Handed-over question (from MPI reviewer): find_elems_to_segment at a ghost node

Settled: NOT reachable for a release under MPI. In the model, find_elems_to_segment
(src/utils/shyutil/lnku.f90:616) is called only through lgr_segment_elem
(lagrange_cont.f90:589), whose callers are lagr_continuous_release_pps_ppv (:259),
create_parts (:378), get_bflux_ppv (:420) and lgr_release_line (:630): the
continuous boundary release, entered only for a boundary with lgrpps > 0
(lagrange_cont.f90:249). lgr_mpi_check_supported refuses lgrpps /= 0 on any
boundary at start-up (lagrange_mpi.f90:434-440), before the first release
(lagrange_main.f90:197 vs :343). The line release (lgrlin, lagrange_init.f90)
does not call it. The old lagr_continuous_release_ppv (reads lgrppv) is dead
(commented out at lagrange_cont.f90:61). The only MPI path is the self-test
lgr_selftest_segments (lagrange_mpi.f90:546, levdbg >= 3), which only writes a
line and never stops: at worst a false "wrong N" count in the log.
(Other callers: tools/shyplot/suplin.f90:1399, serial tool.)

READ: src/shyfem/lagrange_data.f90 (whole)
READ: src/shyfem/lagrange_decay.f90 (whole)
READ: src/shyfem/lagrange_cont.f90 (whole)
READ: src/shyfem/lagrange_main.f90 (whole)
READ: src/shyfem/lagrange_inout.f90 (whole)
READ: src/shyfem/lagrange_vertical.f90 (whole)
READ: src/shyfem/lagrange_dif.f90 (whole)
READ: src/shyfem/lagrange_random.f90 (whole)
READ: src/shyfem/lagrange_sedim.f90 (whole)
READ: src/shyfem/lagrange_connect.f90 (part: 60-620)
READ: src/shyfem/lagrange_init.f90 (whole)
READ: src/shyfem/lagrange_stk.f90 (whole)
READ: src/shyfem/lagrange_util.f90 (whole)
READ: src/shyfem/lagrange_back.f90 (whole)
READ: src/shyfem/lagrange_flux.f90 (whole)
READ: src/shyfem/lagrange_larve.f90 (whole)
READ: src/shyfem/lagrange_utils.f90 (whole)
READ: src/shyfem/lagrange_track.f90 (part: diff since baseline, header of track_orig; old 2D tracker reached only via track_body = back_trace)

LGR-1  medium  Connectivity (icnn > 0) indexes i_connect_elems with the negative release element, and idtcnn = 0 (default) divides by zero
  where: src/shyfem/lagrange_connect.f90:558-559 (ip_orig = i_connect_elems(ie_orig)); :226-227 (mod(it,itout)); with lagrange_inout.f90:159, lagrange_utils.f90:46, lagrange_main.f90:346/364/421-423
  age: older (initial import 2ef96410; the #256 guard after it only catches ip_orig <= 0)
  what: insert_particle stores the release element as init%ie = -ie (negative = "release record not yet written"); it turns positive only in lgr_output, which runs after drogue and only at output steps. lagr_connect_count (called from track_body_xi for every track_xi call when bconnect) reads ie_orig = init%ie raw through lagr_get_initial_vals and indexes i_connect_elems(1:nel) with it. Every particle released at a station (lagr_connect_continuous_points -> release_on_point -> insert_particle_3d, line 346) is advected in the same step (drogue, line 364) before any output, so the index is -ie. Separately lagr_connect_itout = nint(idtcnn)*86400 and idtcnn defaults to 0 (def_para.f90:2095), and mod(it,itout) at :226 runs on every call after the release.
  failure: serial run with icnn > 0 (UI physics page offers icnn/ppscnn/idtcnn): with idtcnn = 0, integer division by zero (SIGFPE on x86) on the first call; with idtcnn > 0, the first step after a release reads memory before i_connect_elems (no -fcheck in the default build): garbage <= 0 stops the run with "no source" (misleading), garbage > 0 sends OMP ATOMIC writes to i_connect(ip_orig,..) out of bounds (silent corruption). Counting never sees the real origin station for a fresh particle. (insert_particle sets actual%time = t_act - dt_act*(1-rtime), lagrange_inout.f90:154-155, so tmax > 0 and the particle is advected in its release step unless rtime = 1.)
  evidence: lagrange_inout.f90:159 "lgr_ar(nbdy)%init%ie   = -ie"; lagrange_utils.f90:46 "ie = lgr_ar(ibdy)%init%ie"; lagrange_connect.f90:558-559 "call lagr_get_initial_vals(ibdy,ie_orig,l_orig,tinit) / ip_orig = i_connect_elems(ie_orig)"; lagrange_inout.f90:1015-1019 sign flip only in lgr_output; lagrange_main.f90 order 346 (release) -> 364 (drogue) -> 421-423 (output, only if next_output_d). No test sets icnn serially (only check_lgr_mpi.sh, as a start-up refusal).
  also (look-for 4 and 7, same subsystem): the matrix write is keyed on the integer clock, mod(it,itout) == 0 with it = nint(t_act) (time_admin.f90:773), so a step length that does not divide idtcnn days skips every periodic write (only it == itend writes), and a sub-second step can write twice; tarrive = it - tinit (:625) rounds the arrival age to 1 s. The time sums t_connect, tf_connect, agef_connect (real, :81-84) and t_connect_total (real) are single precision: once a sum passes about 2**24 times the increment (e.g. 5e9 s for 300 s steps) each addition is rounded to the spacing of the sum (512 s at 5e9), so long runs with many particles under-count time and age. Minor next to the crash above.
  fix: use abs(init%ie) (or init%ie_global mapped) in lagr_connect_count, as lgr_release_depth already does (-init%ie); refuse idtcnn <= 0 in lagr_connect_read_params (or skip the matrix write when itout == 0).
  confidence: high for the negative index (order of calls is fixed); high for the SIGFPE (integer idiv by 0). Settled by one serial mar_menor run with $connec icnn=1, ppscnn, statcnn (not run: no builds/runs allowed).
  check: cd /home/razinka/wt-review-1215/src/shyfem && grep -n "init%ie   = -ie" lagrange_inout.f90; sed -n 558,559p lagrange_connect.f90; sed -n 46p lagrange_utils.f90; grep -n "idtcnn" def_para.f90
  expected: 159: init%ie = -ie ; ip_orig = i_connect_elems(ie_orig) with no abs ; "ie = lgr_ar(ibdy)%init%ie" ; addpar('idtcnn',0.)

LGR-2  low  MPI refusal tests ilagr == 3 only, while the model runs every ilagr other than 0, 1, 2 as the 3D Lagrangian
  where: src/shyfem/lagrange_mpi.f90:425; lagrange_main.f90:192-193, 502-506; lagrange_data.f90:155
  age: new since baseline (the refusal list is from the #217 work, 2026-11); the mode mapping is old
  what: lagr_init_common sets blgrsurf = ilagr == 1, blgr2d = ilagr == 2 and leaves bvdiff = .true. (default) for anything else; lagrange runs for any ilagr /= 0 (also negative). lgr_mpi_check_supported refuses only nint(getpar('ilagr')) == 3. A hand-written STR with ilagr = 4 (or -1, 5, ...) therefore runs the 3D tracker with vertical diffusion on several processes - exactly what the ilagr = 3 refusal exists to stop ("the hand-over keeps z only in single precision", lagrange_mpi.f90:379-380).
  failure: STR $lagrg ilagr = 4, mpirun -np 4: no start-up stop; the run tracks in 3D with vertical diffusion on 4 processes (z rounded to single precision at each hand-over at a cut-off side, results differ from a serial run, a path declared unsupported/untested). Serially ilagr = 4 is an undocumented alias of 3.
  evidence: lagrange_mpi.f90:425 "if( nint(getpar('ilagr')) == 3 ) call lgr_mpi_unsupported('ilagr = 3')"; lagrange_main.f90:502-506 "blgrsurf = ilagr == 1 / blgr2d = ilagr == 2 / if ( blgrsurf .or. blgr2d ) bvdiff = .false."; grep finds no other test of ilagr. The UI select offers only 0-3 (shyfem-ui/shyfem_ui/pages/physics.py:2617-2624), so only a hand-written STR reaches it.
  fix: refuse nint(ilagr) >= 3 .or. < 0 on several processes, or better reject ilagr outside 0..3 at start-up in every run (lagrange, before lgr_mpi_check_supported).
  confidence: high that the refusal is bypassed (read); harm limited to the reasons the project gave for refusing 3D. Settle: mpirun -np 2 on mar_menor with ilagr = 4 reaches the first particle step instead of "Lagrangian option ilagr = 3 is not supported".
  check: cd /home/razinka/wt-review-1215/src/shyfem && grep -n "getpar('ilagr')" *.f90; sed -n 502,506p lagrange_main.f90
  expected: lagrange_main.f90:192 (ilagr = nint(...)), lagrange_mpi.f90:379 (comment), :425 (== 3) and :672 (/= 0, topology only); lines 502-506 as quoted

LGR-3  low  lintop is ignored for the regular (ipvert > 0) and random (ipvert < -1) vertical release; ipvert = -1 is an undocumented "one per layer" mode
  where: src/shyfem/lagrange_inout.f90:351-366, 381, 396-397 (insert_particle_3d), 493-494 (lgr_release_depth); def_para.f90:1561-1578
  age: older (initial import 2ef96410)
  what: lsrf = lintop is only clamped and then used only by the itype == -1 loop (do l=lsrf,linf). The regular and random releases sum hl(1..linf) from the surface (h = sum hl(l), l=1..linf; hact from dh/2 or r*h below the surface), so particles go into layers above lintop. def_para documents lintop as "the top layer for vertical releases" without restriction, and documents ipvert < 0 as "n particles randomly", while ipvert = -1 releases one particle in each layer lintop..linbot.
  failure: ilagr = 2 or 3, nlv > 1, ipvert = 10, lintop = 3: some of the 10 particles per point are released in layers 1-2, contrary to the parameter description.
  evidence: lagrange_inout.f90:396-397 "do l=1,linf / h = h + hl(l)" (same at :493-494); lsrf not read after :365 except in the itype == -1 loop (:381 "do l=lsrf,linf"); lgr_release_depth has no lintop at all.
  fix: start h (and hact) at the top of layer lsrf for itype > 0 and itype < -1, or document that lintop applies only to ipvert = -1; document ipvert = -1.
  confidence: high (read); settle by a 3D release with ipvert = 10, lintop = 3 and reading the layer column of the inserted block.
  check: cd /home/razinka/wt-review-1215/src/shyfem && grep -n "lsrf\|lintop" lagrange_inout.f90
  expected: lsrf used only in the ie <= 0 count (:340-341), the clamp (:352-365) and the itype == -1 loop (:381); none in the regular/random branches (:396) or lgr_release_depth (:493); none in the regular/random branches or lgr_release_depth

READ: src/shyfem/lagrange_connect.f90 (whole: 1-60 header/module, 60-620, 620-1043)
READ: src/shyfem/lagrange_mpi.f90 (part: 1-480 layout+refusal list, 1969-2075 mark_side, 2780-3048 pack/unpack/remove, 4222-4757 handover/handover_round, 5588-5660 output header, 6207-6460 assign_ids/keep_release)
READ: src/shyfem/lagrange_util_tr.f90 (part: 41-215 retta/dirz; old 2D tracker of back_trace only)
PROBE: argcount.py (external subroutine call vs definition argument counts over src/**/*.f90, lagrange involved): 0 real mismatches (52 hits = MPI library calls + one contained routine)

## Look-for 1: particle record, field by field (checked; no gap found)

lagr_entry fields: bitmap_in, bitmap_out (int*8), sinking (dp), custom(:) (real), id, type, and two lagr_body records init/actual: xi(3) dp, time dp, z real, ie, ie_global, l. Per-slot arrays: lgr_ncross, lgr_marked, lgr_park_xy(4,:), lgr_park_ie.

field            | MPI pack/unpack (2793-2906)          | file writer (lgr_output_fill)       | restart reader (lgr_input_shell)        | copy_particle / lgr_mpi_remove_particle | insert_particle
xi(3) act/init   | both, exact (dp)                     | as x,y real via xi2xy               | xi rebuilt from real x,y (re-snap, #315 class) | yes / yes                          | xi = 1/3 then xy2xi (init = actual)
time act/init    | both                                 | tt                                   | both = restart time (by design)          | yes / yes                               | t_act - dt_act*(1-rtime)
z, l act/init    | both (z is real anyway)              | z, lb                                | both from file (lb = -1 deposited kept)  | yes / yes                               | yes
ie act           | not sent: 0, receiver sets           | ieg = ip_int_elem(abs(ie))           | iea (active block only, > 0)             | yes / yes                               | ie
ie init          | not sent: lgr_mpi_find_elem (positive, sign of "unwritten" lost; MPI output uses rel_id/rel_body instead, so harmless) | sign flipped after the inserted block | -iea (current element, by design) | yes / yes | -ie (see LGR-1)
ie_global a/i    | both                                 | -                                    | from iea                                 | yes / yes                               | if ie > 0
id, type         | yes                                  | yes                                  | yes; idbdy raised to max file id         | yes / yes                               | yes
sinking          | yes (dp)                             | real(sinking): single precision      | sa single -> dp (rounded, serial only)   | yes / yes                               | lgr_set_properties
custom(:)        | yes (count checked)                  | active: all; inserted/exited: custom(1) in every slot (as before) | from active block | yes / yes | lgr_set_properties (nc=1)
bitmap_in/out    | yes, two 32-bit halves               | -                                    | reset (connectivity serial only)         | yes (lagr_connect_bitmap_copy) / yes    | lagr_connect_bitmap_init
lgr_ncross       | side: n_left; position: lgr_ncross   | -                                    | 0 (alloc zero fill)                      | yes / yes                               | zero fill; reset in track_single
lgr_marked       | receiver sets 0 or 3+phase           | -                                    | 0                                        | yes / yes                               | reset in track_single
lgr_park_xy/ie   | position arrivals: park_xy, park_ie  | -                                    | -                                        | yes / yes                               | set only when parked

## Candidates dropped after checking
- setup_vl_3d (lagrange_flux.f90:403-405) divides flx/ar with no eps guard (setup_vl_2d has one, :462) and uses hdenv(1,ie) for every layer: vel3d_ie is never read, only layer 1 goes to vel_ie, which only the old tracker of back_trace reads (itlin = 1, serial 2D only, semi_lagrange_check); ar = 0 needs dp*dst exactly 0. Dropped (cleanup).
- lgr_compute_depths hr = hl/ht (lagrange_inout.f90:1252): 0/0 only if every layer of the column has hdenv = 0; not shown reachable. Dropped.
- lagr_count gets ttime (time left) at lagrange_main.f90:1117 where lagr_connect_count gets torig-ttime: wrong t_count, but t_count is written only by lagr_count_out under bcount, which is never set true (lagrange_data.f90:150). Dead output: improvement, not a finding.
- lgr_event keyed on the slot (lagrange_dif.f90:288, 290; lagrange_mpi.f90:2568): documented by design (lagrange_data.f90:218-220).
- old tracker saves (lagrange_track.f90:131-132 nnm/idum, :741 idum; lagrange_dif.f90:1115/1135 lag_rand/shygasdev): reached only by back_trace (serial, outside any OpenMP loop) or not at all (track_body's lag_diff under .not. bback).
- itlin = 1 on several processes: refused by semi_lagrange_check (explicit.f90:1048ff, #227), not by the particle list; the old tracker reads the model's ieltv, consistent with that.
- lgr_nvdiff_neg (lagrange_dif.f90:432-433): under !$OMP ATOMIC. All diff_body counters are atomic; lag_vdiff_ele counters run outside the loop.

READ: src/shyfem/lagrange_track.f90 (part: 55-330, 585-668; outline grep of all routines for save/stop/write/ieltv; only reached by back_trace)

## Improvements
I1 lagrange_main.f90:353 calls lag_vdiff_ele every step for every element (layer thickness, nodal difv sums, curvature, gradient step) also when bvdiff is false (ilagr = 1, 2, every MPI run): guard it with if( bvdiff ).
I2 Per-element counts: lagr_count (lagrange_main.f90:1396) runs under bconnect, gets the time left (ttime, :1117) instead of the time spent (torig-ttime as :1116 and the old path), and its output lagr_count_out (hard-coded unit 237, bare stop) runs only under bcount, which nothing sets true. Remove it, or give bcount a parameter and fix :1117.
I3 Dead code to delete: track_advect's track_body branch (blgrxi is a parameter .true.), lagr_func/lagr_decay/lagr_conc/lagr_surv (integer it; call commented at :693-694), compress_particles/test_compress (bcompress never true), lagr_count_out_eos, track_new_vert_pos, lagr_continuous_release_pps and _ppv (calls commented, lagrange_cont.f90:60-61), vel3d_ie in setup_vl_3d.
I4 lgr_input_shell passes the shy file handle (id = shy_init) as the particle key to track_xi_check (lagrange_inout.f90:847): an event there names the wrong particle; pass ida(i).
I5 The particle file stores sinking as real (lgr_output_record real(sinking)) though the record is double precision: a restart from lgrini rounds the settling velocity; write the double.
I6 lagr_connect_* stops with bare stop / hard-coded units 127, 128, 129, 137 (old); if connectivity is kept, move to newunit and shympi_abort_internal (after LGR-1).


!--------------------------------------------------------------------------
!
!    Copyright (C) 2003,2005-2006,2008-2009  Andrea Cucco
!    Copyright (C) 2005-2012,2014-2019  Georg Umgiesser
!    Copyright (C) 2017-2018  Christian Ferrarin
!
!    This file is part of SHYFEM.
!
!    SHYFEM is free software: you can redistribute it and/or modify
!    it under the terms of the GNU General Public License as published by
!    the Free Software Foundation, either version 3 of the License, or
!    (at your option) any later version.
!
!    SHYFEM is distributed in the hope that it will be useful,
!    but WITHOUT ANY WARRANTY; without even the implied warranty of
!    MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
!    GNU General Public License for more details.
!
!    You should have received a copy of the GNU General Public License
!    along with SHYFEM. Please see the file COPYING in the main directory.
!    If not, see <http://www.gnu.org/licenses/>.
!
!    Contributions to this file can be found below in the revision log.
!
!--------------------------------------------------------------------------

! subroutines for computing lagrangian trajectories
!
! contents :
!
! subroutine lagrange
!
!       read str
!       subroutine set_input
!       subroutine nbody
!       subroutine setup_fluxes         initializes flux2d
!
!       subroutine drogue(it)           compute trajectories
!
!       subroutine set_output
!
! subroutine back_trace
!
!	subroutine setbar		initial t,x,y floats
!       subroutine setup_fluxes         initializes flux2d
!       subroutine drogue(it)           compute trajectories
!       subroutine lagr_vel
!
! subroutine drogue(it)			compute trajectories
!
!       do                           	loop on floats
!         subroutine dtime           	decay -> out of loop
!         subroutine track_body
!             subroutine track_orig
!             subroutine track_line
!       end do
!
! subroutine setup_fluxes        	initializes flux2d
!
!       subroutine getaz
!       do
!         function flxtype
!	  subroutine get_elem_linkp
!         subroutine mk_rflux           flux through volume k
!         subroutine mk_tflux           flux through vertexes
!         subroutine setup_fx           set up flux2d(3,nel)
!       end do
!       subroutine setup_vl
!
! revision log :
!
! 00.00.2003	aac	routines written from scratch
! 29.04.2005	ggu	routines cleaned
! 01.10.2005	aac	diffusion routines written
! 07.11.2005	ggu	diffusion integrated
! 20.12.2005	aac&ggu	bug in track_body corrected
! 19.06.2006	aac	bugs in lagrange.f corrected
! 20.06.2006	aac	2D lagrangian code stable 
! 22.06.2006	aac	lagrangian custom routine introduced
! 29.11.2006	ggu	lots of small changes, integrated into main model
! 06.06.2007	ggu	use of lcust commented (?)
! 10.11.2007	ggu	new routine ggrand, new call to lagr_release
! 23.04.2008	ggu	drogue() parallelized
! 29.04.2008	ggu	bug fix for parallel version
! 24.06.2008	ggu	new z var, new initialization
! 10.07.2008	aac	final stable version with new diffusion
! 29.01.2009	aac	changes in write to file
! 05.02.2009	ggu	re-arranged whole lagrangian module
! 15.02.2009	ggu	call to track_body has changed -> pass time to advect
! 11.09.2009	ggu	little bug fix for output and release of particles
! 23.03.2010	ggu	changed v6.1.1
! 19.10.2011	ggu	fx renamed to flux2d
! 16.12.2011	ggu	new file .lgi, compress_particles()
! 23.01.2012	ggu	various changes in call to track_body (id, etc..)
! 24.01.2012	ggu	adapted for parallel OMP
! 24.02.2012	ggu	changed VERS_6_1_46
! 28.08.2012	ggu	change logic for release, time frame for release
! 08.10.2012	ggu	changed VERS_6_1_58
! 22.10.2012	ggu	call connectivity also after diffusion
! 22.10.2012	ggu	limit release to itranf/end
! 28.03.2014	ggu	code cleaned - connectivity
! 10.04.2014	ggu	new code for lagr_count
! 05.05.2014	ggu	changed VERS_6_1_74
! 19.12.2014	ggu	changed VERS_7_0_10
! 23.12.2014	ggu	changed VERS_7_0_11
! 19.01.2015	ggu	changed VERS_7_1_3
! 01.04.2015	ggu	changed VERS_7_1_7
! 23.04.2015	ggu	internal coordinates implemented (blgrxi)
! 30.04.2015	ggu	changed VERS_7_1_9
! 21.05.2015	ggu	changed VERS_7_1_11
! 17.07.2015	ggu	changed VERS_7_1_80
! 20.07.2015	ggu	changed VERS_7_1_81
! 16.11.2015	ggu	changed VERS_7_3_14
! 20.11.2015	ggu	changed VERS_7_3_15
! 19.02.2016	ggu	changed VERS_7_5_2
! 09.05.2017	ggu	changed VERS_7_5_26
! 26.05.2017	ccf	integrate vertical diffusion
! 05.12.2017	ggu	changed VERS_7_5_39
! 10.07.2018	ccf	new data structures
! 23.08.2018	ccf	including particle beaching
! 25.10.2018	ggu	changed VERS_7_5_51
! 16.02.2019	ggu	changed VERS_7_5_60
! 25.07.2024	ggu	new implementation of OMP
!
!****************************************************************            

	subroutine lagrange

! lagranian main routine

	use mod_lagrange
	use mod_lagrange_mpi
	use basin, only : nkn,nel,ngr,mbw
	use levels
        use lgr_sedim_module
	use shyfile
	use shympi
	use femtime
	use mod_lagrange_random, only : lgr_random_set_step
	use mod_bstress, only : taubot
	use mod_sediment, only : isedi

	use para
	implicit none

        double precision, save		:: dtlanf,dtlend
	double precision, save		:: ddtl,dtranf,dtrend,dtrnext
        double precision		:: dtime
	double precision		:: atime
	real, save			:: ldecay

        integer				:: ifemop

	logical				:: brelease
        character*20 			:: aline
        double precision, save          :: da_lgr(4) = 0
	integer, save			:: iu
        integer, parameter		:: nvar = 1
        logical, parameter 		:: b3d = .false.

	integer				:: id
        logical	 			:: has_output_d
        logical                         :: next_output_d
        external 			:: get_timeline

	integer, save 			:: icall = 0
        
        if( icall == -1 ) return
        
!---------------------------------------------------------------
! set some parameters
!---------------------------------------------------------------

! pps and ppv have to be set in STR file as lgrpps (section BOUND)
! lgrpps > 0 => pps
! lgrpps < 0 => ppv
!
! the following parameters have to be set in section lagrg
!
! tdecay	ldecay
! boilsim	ioil
! blarvae	ilarv
! bconnect	iconnect

!---------------------------------------------------------------
! initialization
!---------------------------------------------------------------

        if( icall .eq. 0 ) then

          ilagr = nint(getpar('ilagr'))
          if( ilagr .eq. 0 ) icall = -1
          if( icall .eq. -1 ) return
	  icall = 1

	  call lgr_mpi_check_supported	!stops on several processes
          call lgr_mpi_topology_init

          call get_first_dtime(dtanf)
          call get_last_dtime(dtend)
	  call convert_date_d('itlanf',dtlanf)   !start of lagrangian sim
	  call convert_date_d('itlend',dtlend)   !end of lagrangian sim
	  call convert_time_d('idtl',ddtl)       !frequency of release
	  call convert_date_d('itranf',dtranf)   !time of initial cont. release
	  call convert_date_d('itrend',dtrend)   !time of final continuous release

          ldecay = getpar('ldecay')              !decay time for particles
          lbeach = getpar('lbeach')              !beaching factor for particles
          bbeach = lbeach > 0

          boilsim = nint(getpar('ioil')).gt.0    !activate oil module if true
          blarvae = nint(getpar('ilarv')).gt.0   !activate larvae module if true
	  bsedim  = nint(getpar('ised')).gt.0    !activate sediment module if true

          nbdymax = nint(getpar('nbdymax'))
	  if( nbdymax < 0 ) then
	    write(6,*) 'parameter nbdymax is not set'
	    call shympi_abort_internal('error stop lagrange: nbdymax')
	  end if
	  write(6,*) 
	  write(6,*)'---------------------------------------------' 
	  write(6,*)'Initialization of the LAGRANGIAN module'
	  write(6,*)'nbdymax = ',nbdymax

	  call mod_lagrange_init(nel,nlv)
	  call mod_lagrange_handle_alloc(0)

	  if ( bsedim ) call lgr_sedim_init

	  call lagr_init_common
	  call lgr_read_traj		!stops if lgrtrj cannot be read

!	  if( boilsim ) call init_diff_oil

!         ------------------------------------------------------
!	  lagrangian module
!         ------------------------------------------------------

	  if( dtlanf == -1.d0 ) dtlanf = dtanf
	  if( dtlend == -1.d0 ) dtlend = dtend
	  if( dtlanf < dtanf ) dtlanf = dtanf
	  if( dtlend > dtend ) dtlend = dtend

!         ------------------------------------------------------
!	  new release
!         ------------------------------------------------------

	  if( dtranf == -1.d0 ) dtranf = dtlanf
	  if( dtrend == -1.d0 ) dtrend = dtlend
	  if( dtranf < dtlanf ) dtranf = dtlanf
	  if( dtrend > dtlend ) dtrend = dtlend
	  dtrnext = dtranf
	  if( ddtl == 0.d0 ) ddtl = dtlend - dtlanf + 1	!release once at start
	  if( ddtl < 0.d0 ) dtrnext = dtend + 1		!never release

!         ------------------------------------------------------
!	  initialize particle distribtuion from lgr file 
!         ------------------------------------------------------

	  call lgr_input_shell

!         ------------------------------------------------------
!	  MPI buffers (needs nbdymax, ncust and the allocated array)
!         ------------------------------------------------------

	  call lgr_mpi_init

!         ------------------------------------------------------
!	  open output file and write ncust
!	  (on several processes only rank 0 opens the file and writes its
!	  header, shy_open_output_file; the unit iu is not connected on the
!	  other processes, which never write to it: ncust here and the
!	  particle records of lgr_mpi_output are written by rank 0 only)
!         ------------------------------------------------------

          call init_output_d('itmlgr','idtlgr',da_lgr)
          if( has_output_d(da_lgr) ) then
            call shyfem_init_lgr_file('lgr',nvar,b3d,id)
            da_lgr(4) = id
            call shy_get_iunit(id,iu)
            if( shympi_is_master() ) write(iu) ncust
	    blgr_file = .true.	!release records kept for lgr_mpi_output
          end if
	end if
         
!---------------------------------------------------------------
! run lagrangian 
!---------------------------------------------------------------

        call get_act_dtime(dtime)

	!totals of the hand-over, if no step ended exactly at dtlend (once)
	if( bmpi_lagr .and. dtime > dtlend ) call lgr_mpi_handover_stats
	if( dtime > dtlend ) call lgr_mpi_relocate_stats !once, levdbg >= 3
	if( dtime > dtlend ) call lgr_vdiff_stats	!once, ilagr = 3 only

        if( dtime < dtlanf .or. dtime > dtlend ) return

	! the time step of the random draws of the particles (#225): the
	! absolute time of the step, set here once per step, before the
	! release and outside any parallel region; read in the particle loop
	call get_absolute_act_time(atime)
	call lgr_random_set_step(atime)

	bback = .false.		!do not do backtracking

!---------------------------------------------------------------
! new release of particles (more release event, homogeneous or lines)
!---------------------------------------------------------------
	
	if( dtime >= dtrnext .and. dtime <= dtrend ) then
          call get_timeline(dtime,aline)
	  write(6,*) 'release of particles for lagrangian model'
	  call lgr_init_shell
	  call lgr_mpi_debug_dump(dtime,bpart_only=.true.) !levdbg >= 3
	  dtrnext = dtrnext + ddtl
	  if( dtrnext == dtend ) dtrnext = dtend + 1
	  write(6,*) 'new particles released: ',nbdy,'at time: ',aline
        end if           

!---------------------------------------------------------------
! new release of particles (on points along trajectory)
!---------------------------------------------------------------

        call lgr_init_traj(dtime,dtlanf)

!---------------------------------------------------------------
! one time step of particle tracking
!---------------------------------------------------------------

        call lagr_setup_timestep
	
!	if( boilsim ) call set_diff_oil

!---------------------------------------------------------------
! continuous release from boundary or points
! lgrpps or lgrppv defined in boundary section
!---------------------------------------------------------------

	brelease = dtime >= dtranf .and. dtime <= dtrend

	if( brelease ) then
	  call lagr_continuous_release_shell
	end if
	
        call lagr_connect_continuous_points(brelease)
	call lagr_count_init 

!---------------------------------------------------------------
! Compute vertical diffusivity in element and random walk time step
!---------------------------------------------------------------

 	call lag_vdiff_ele

!---------------------------------------------------------------
! transport of particles 
!---------------------------------------------------------------

	! the bottom stress of the deposition test (#311), once per step,
	! before the tracking (track_finish, lgr_sediment); not for ised = 0
	if( bsedim .and. isedi == 0 ) call bottom_stress(taubot)

	lgr_step = lgr_step + 1		!set here, only read inside drogue
 	call drogue(dtime)

!---------------------------------------------------------------
! hand-over of the particles that reached a cut-off side of the MPI
! domain (they finish the time step on the process across) and of those
! parked in the element search of the diffusion or Stokes step (resolved
! by position, they finish the step where a serial search puts them)
!---------------------------------------------------------------

	if( bmpi_lagr ) call lgr_mpi_handover(dtime)

	! the events of the tracker counted by the particles of this pass
	! (lgr_event, #288, #294: until then they wrote their lines from the
	! worker threads of the loop), written once per pass by the main
	! thread after the loop and the hand-over (whose rounds track
	! particles too); nothing if none was counted
	call lgr_events

	if( bmpi_lagr ) then
	  call lgr_mpi_check_consistency(dtime)	!levdbg >= 2, aborts if wrong
	  if( dtime >= dtlend ) call lgr_mpi_handover_stats !once, levdbg >= 3
	end if
	call lgr_mpi_relocate_step			!levdbg >= 3
	if( dtime >= dtlend ) call lgr_mpi_relocate_stats	!once, levdbg >= 3
	if( dtime >= dtlend ) call lgr_vdiff_stats	!once (also above), ilagr = 3

!---------------------------------------------------------------
! sediment module
!---------------------------------------------------------------

	if( bsedim ) call lgr_sediment

!---------------------------------------------------------------
! larval module
!---------------------------------------------------------------

	if( blarvae ) call lgr_larvae

!---------------------------------------------------------------
! decay
!---------------------------------------------------------------

	call lagrange_decay(ldecay)

!---------------------------------------------------------------
! reduce connectivity across MPI ranks before output
!---------------------------------------------------------------

	if( bmpi_lagr .and. bconnect ) call lgr_mpi_reduce_connect

!---------------------------------------------------------------
! output : connectivity matrix or trajectiories
!---------------------------------------------------------------

        if( next_output_d(da_lgr) ) then
	  call lgr_mpi_debug_dump(dtime)	!only at levdbg >= 3
	  if( bmpi_lagr ) then
	    call lgr_mpi_output(iu,dtime)	!every process, rank 0 writes
	  else
	    call lgr_output(iu,dtime)
	  end if
        end if

        if( bcount .and. dtime == dtlend )then
          !call lagr_count_out_eos(it)
          call lagr_count_out(dtime,dtlend)
        end if

	if( dtime >= dtlend ) call lgr_mpi_debug_dump(dtime,bclose=.true.)

!---------------------------------------------------------------
! compress to save space: only in contiunous release mode! 
! CCF STILL TO BE CHECKED
!---------------------------------------------------------------

	if( bcompress ) then 
	  call compress_particles	!only after output of particles
	endif 

!---------------------------------------------------------------
! end of routine
!---------------------------------------------------------------

	end

!**********************************************************************

	subroutine lagr_init_common

! initializes common block

	use mod_lagrange
	use levels
	use mod_lagrange_random, only : lgr_random_set_seed

	use para
	implicit none

	integer ifemop
	integer isphe
	double precision dseed

        artype=getpar('artype')	!store special type in common block
        rwhpar=getpar('rwhpar')	!lagrangian diffusion
        stkpar=getpar('stkpar')	!stokes drift parameter
        dripar=getpar('dripar')	!drifter parameter

	! type of coordinates, read once here (outside any parallel region)
	! for lag_stk and lag_diff_hor, which run inside the OpenMP particle
	! loop of drogue and only read blgr_sphe (#243)
	call get_coords_ev(isphe)
	blgr_sphe = isphe == 1

	! seed of every random draw of the particles (#225), an integer read
	! in double precision (getpar's single precision value is exact only
	! up to 2**24); every process reads the same STR file
	dseed = dgetpar('lgrseed')
	if( dseed /= aint(dseed) .or. abs(dseed) > 2147483647.d0 ) then
	  write(6,*) 'lgrseed = ',dseed
	  call shympi_abort_internal('error stop lagr_init_common: lgrseed'	&
     &		//' must be an integer from -2147483647 to 2147483647')
	end if
	call lgr_random_set_seed(nint(dseed))

	!lunit = ifemop('.lgi','form','new') !unit for lagrangian info
	!if( lunit .le. 0 ) then
	!  write(6,*) 'lunit = ',lunit
	!  stop 'error stop lagrange: cannot open info file'
	!end if

	nbdy = 0 		!number of particles to insert
	idbdy = 0		!id body unique 
	tdecay = 0		!not used anymore

! ilagr = 1	surface lagrangian
! ilagr = 2	2d lagrangian (without vertical adv and diff)
! ilagr = 3	3d lagrangian

	blgrsurf = ilagr == 1
	blgr2d = ilagr == 2

! no vertical diffusion for surface lagrangian
	if ( blgrsurf .or. blgr2d ) bvdiff = .false.

! vertical distribution of particles
! n = abs(ipvert)
! ipvert == 0    release one particle in surface layer
! ipvert > 0     release n particles regularly
! ipvert < 0     release n particles randomly

        ipvert = nint(getpar('ipvert'))

! lintop and linbot= top and bottom layer between perform the release

        lintop =  getpar('lintop') 
        linbot =  getpar('linbot')   
	if ( linbot == -1 ) linbot = nlv

	end

!**********************************************************************

!*******************************************************************
! set properties of particles
!   - settling velocity [m/s]
!   - particle type 
!   - curstom properties (nc)

        subroutine lgr_set_properties(id,bsedim,blarvae,boilsim,pt,ps,pc,  &
     &                                nc)

        use lgr_sedim_module, only : lgr_set_sedim

        implicit none

        integer, intent(in)           :: id      !id of the particle (its random draws)
        logical, intent(in)           :: bsedim  !true for sediment lagrangian module
        logical, intent(in)           :: blarvae !true for larvae module
        logical, intent(in)           :: boilsim !true for oil module
        integer, intent(inout)        :: pt      !particle type
        double precision, intent(out) :: ps      !settling velocity [m/s]
        real, intent(out)             :: pc      !custom property
        integer, intent(out)          :: nc      !number of custom properties

        ps = 0.
        pc = 0.
        nc = 1

        if ( bsedim ) call lgr_set_sedim(id,pt,ps,pc,nc)
        !if ( blarvae ) call lgr_set_larvae(pt,ps,pc)       !pc=length 
        !if ( boilsim ) call lgr_set_boilsim(pt,ps,pc)  !TODO ccf

        end subroutine lgr_set_properties

!*******************************************************************

	subroutine drogue(dtime)

	use mod_lagrange
	use mod_lagrange_mpi, only : lgr_mpi_global_count
	use mod_lagrange_mpi, only : lgr_mpi_list_check, lgr_omp_loop
	use shympi, only : my_id, shympi_is_parallel

	implicit none

	double precision dtime	
	integer nf,i,it,nuse
	integer chunk
	integer nbdyg
	real dt

	integer ndim
	parameter(ndim=100)
	integer ic(0:ndim)

        integer, save :: iuinfo = 0

        double precision tempo
        double precision openmp_get_wtime

! on several processes only rank 0 opens and writes the info file (every
! other process would open NAME.inf again with status new), and it writes
! the global number of particles

        if( iuinfo .eq. 0 ) then
          if( .not. shympi_is_parallel() ) then
            call getinfo(iuinfo)  !unit number of info file
          else if( my_id .eq. 0 ) then
            call getinfo(iuinfo)  !unit number of info file
          end if
        end if

        nf = 0
	ic = 0
	call get_timestep(dt)		!time to advect

	call openmp_get_num_threads(nuse)
	if( nuse .gt. ndim ) call shympi_abort_internal(		&
     &		'error stop drogue: too many processes')

        tempo = openmp_get_wtime()

	! inside the loop an internal-error guard of the tracker records its
	! failure instead of aborting when the loop runs on several threads
	! (lgr_internal_error, #256)
	lgr_omp_loop = .true.

!$OMP PARALLEL DO DEFAULT(SHARED) PRIVATE(i,it)

	do i=1,nbdy
	  call openmp_get_thread_num(it)
	  ic(it) = ic(it) + 1
	  call track_single(i,dt,dtime)
	end do

!$OMP END PARALLEL DO

	lgr_omp_loop = .false.

	! a failure of the hand-over lists or an internal-error guard of the
	! tracker found inside the loop (a worker thread must not call
	! MPI_ABORT) stops the run here, on the main thread, before the first
	! collective call (#242, #256), after writing the events of the
	! tracker counted in the loop (#288, #294); a no-op otherwise (the
	! events are then written at the end of the pass, lagrange)
	call lgr_mpi_list_check('drogue, after the particle loop')

        tempo = openmp_get_wtime() - tempo
!        write(88,*) 'tempo = ',tempo

!	write(lunit,*) 'lagrangian: (tot,out,in) ',nbdy,nf,nbdy-nf
!	write(lunit,'(a,i10,12i5)') 'parallel: ',nbdy,(ic(ii),ii=0,n-1)

	if( .not. shympi_is_parallel() ) then
	  write(iuinfo,*) 'lagrange_nbdy: ',nbdy
	else
	  call lgr_mpi_global_count(nbdy,nbdyg)	!every process takes part
	  if( my_id .eq. 0 ) then
	    write(iuinfo,*) 'lagrange_nbdy: ',nbdyg
	  end if
	end if
	!write(6,*) 'lagrange_nbdy: ',nbdy

	end

!**********************************************************************

	subroutine track_single(i,dt,dtime)

! advection of particles: advection, then everything after it
!
! after an internal-error guard of the tracker was recorded in the
! particle loop (lgr_internal_failed, #256) the remaining particles of
! the loop are skipped and the particle that hit it is not finished: the
! run stops after the loop (lgr_mpi_list_check)
!
! test hook LGR_TEST_NOADV=1 (lgr_test_noadv, read once by lgr_mpi_init;
! check_lgr_wellmixed.sh, #286, #287): the advection (horizontal and
! vertical) is skipped and the steps after it run as before
!
! test hook LGR_TEST_EVENT=K (lgr_test_event, read once by lgr_mpi_init;
! check_lgr_fixes.sh events, #305): lgr_mpi_test_event records an event
! of kind K for the particle in slot 1 in the first pass, before the
! early returns below (and before the hook LGR_TEST_INTERNAL_FAIL, so
! that on one thread the two give an event and an internal error in the
! same pass); after a kind that stops the run the particle is left

	use mod_lagrange
	use mod_lagrange_mpi, only : lgr_test_internal, lgr_mpi_test_internal
	use mod_lagrange_mpi, only : lgr_test_noadv
	use mod_lagrange_mpi, only : lgr_test_event, lgr_mpi_test_event
        use mod_geom_dynamic, only : iwegv
        use levels, only : nlv

	implicit none
	
	integer, intent(in) :: i
	real, intent(in) :: dt
	double precision, intent(in) :: dtime
	integer ie
	real ttime,tmax,t_left
	integer n_left
	double precision d_start		!distance from a vertex (#315)
	double precision track_xi_vertex_dist
        integer lmax                    !maximum layers in element (return)
        real hl(nlv)
        real htot,htotz
	logical lgr_internal_failed

!       call lagr_func(i) !lcust in str varying the variable typ(i) to check
!	call lagr_surv(i)

	lgr_ncross(i) = 0		!no crossing unless track_body_xi runs
	lgr_marked(i) = 0		!not handed over unless the tracker marks it

	if( lgr_internal_failed() ) return	!the run stops after the loop

	if( lgr_test_event > 0 ) then		!test hook (#305)
	  call lgr_mpi_test_event(i)
	  if( lgr_internal_failed() ) return	!the run stops after the loop
	end if

!---------------------------------------------------------------
! Get particle properties
!---------------------------------------------------------------

        ie = lgr_ar(i)%actual%ie
        if( ie <= 0 ) return            !return if particle out of domain

!---------------------------------------------------------------
! Return if element is dry or negative first layer (offline problem)
!---------------------------------------------------------------

        if( iwegv(ie) /= 0 ) return	!return if particle on dry element
	lmax = nlv
        call lagr_layer_thickness(ie,lmax,hl,htot,htotz)
	if ( hl(1) .lt. 0. ) return

!---------------------------------------------------------------
! Get travel time for particle
!---------------------------------------------------------------

	tmax = dtime - lgr_ar(i)%actual%time
	if( lgr_test_internal ) call lgr_mpi_test_internal(tmax) !test hook
	if( tmax .lt. 0. ) then
	  call lgr_internal_error('error stop drogue: internal error')
	  return			!recorded in the loop: left out
	end if
	ttime = min(tmax,dt) 		!residual time for particle

	t_left = ttime
	if( blgrxi ) t_left = ttime*dripar	!account for drifter inertia
	n_left = lgr_ncross_max		!element crossings, the extra ones too
	!distance from the nearest vertex at the start of the step, for the
	!node-sink test (#315: it travels with a particle handed over)
	d_start = track_xi_vertex_dist(lgr_ar(i)%actual%xi)

!---------------------------------------------------------------
! Compute advection, then diffusion, Stokes drift, beaching and store
! (a particle marked at a cut-off side is finished on the process where
! its advection ends, by lgr_mpi_handover)
!---------------------------------------------------------------

	if( .not. lgr_test_noadv ) then		!test hook (lgr_mpi_init)
	  call track_advect(i,t_left,n_left,d_start,dtime)
	end if
	if( lgr_internal_failed() ) return	!the run stops after the loop
	if( lgr_marked(i) == 0 ) call track_finish(i,0,dtime)

	end	

!**********************************************************************

	subroutine track_advect(i,t_left,n_left,d_start,dtime)

! advection of one particle for the time t_left
!
! the state of the particle is left in lgr_ar(i) (ie, xi, z, l);
! t_left and n_left return what is still to do; d_start is the distance
! from the nearest vertex at the start of the step (#315), which the
! node-sink test of track_body_xi compares with the end of the base
! budget: set by track_single, and on several processes the value that
! travelled with a particle handed over at a side, unchanged over every
! hand-over of the step
!
! a particle that reaches a cut-off side of the MPI domain is marked
! (lgr_marked(i) = 1, lgr_mpi_mark_side): ie is then the element it is
! leaving, xi its position on that side, t_left and n_left what the
! process across continues with; the caller must not finish it
!
! contracts for a caller that does not come through track_single:
! - lgr_ncross(i) and lgr_marked(i) are not reset here; the caller sets
!   them
! - the crossing count stored by track_body_xi is lgr_ncross_max -
!   n_left, so the caller counts down from lgr_ncross_max (#315: the base
!   budget and the extra crossings) over the whole step, also when a step
!   is continued with a smaller budget

	use mod_lagrange

	implicit none

	integer, intent(in) :: i			!particle number
	real, intent(inout) :: t_left		!time still to advect
	integer, intent(inout) :: n_left		!element crossings still allowed
	double precision, intent(in) :: d_start	!d at the start of the step
	double precision, intent(in) :: dtime

	integer id,ie,lb,ii
	real x,y,z
	double precision xx,yy
	double precision sv
	double precision xi(3)
	integer ty
	integer ierr

!---------------------------------------------------------------
! Get particle properties
!---------------------------------------------------------------

        ie = lgr_ar(i)%actual%ie
        if( ie <= 0 ) return            !return if particle out of domain
	do ii=1,3
	  xi(ii) = lgr_ar(i)%actual%xi(ii)
	end do
	call xi2xy_ierr(abs(ie),xx,yy,xi,ierr)
	if( ierr /= 0 ) then		!internal error (#294: was a stop)
	  call lgr_event(lgr_ev_xi2xy,lgr_ar(i)%id,(/lgr_ar(i)%id,ie/),xi)
	  call lgr_internal_error('error stop track_advect: error of xi2xy')
	  return			!recorded in the loop: left as it is
	end if
	x  = xx
	y  = yy
	z  = lgr_ar(i)%actual%z
	lb = lgr_ar(i)%actual%l
	sv = lgr_ar(i)%sinking
	id = lgr_ar(i)%id 
	ty = lgr_ar(i)%type

!---------------------------------------------------------------
! Compute advection
!---------------------------------------------------------------

	if( lb > 0 ) then
	  if( blgrxi ) then		!use internal coordinates
            call track_body_xi(i,id,ty,x,y,z,sv,xi,ie,lb,t_left,n_left	&
     &				,d_start)
	  else
            call track_body(i,id,x,y,z,lb,ie,t_left) 
	  end if
	end if

!---------------------------------------------------------------
! Assign new coordinatates to particle
!---------------------------------------------------------------

	lgr_ar(i)%actual%ie = ie
	do ii=1,3
	  lgr_ar(i)%actual%xi(ii) = xi(ii)
	end do
	lgr_ar(i)%actual%z  = z
	lgr_ar(i)%actual%l  = lb

	end	

!**********************************************************************

	subroutine track_finish(i,phase,dtime)

! the steps after advection: vertical and horizontal diffusion, Stokes
! drift, beaching, storing the state of the particle
!
! phase 0: all steps; 1: resumes a particle parked in the element search
! of the horizontal diffusion step, after that search; 2: resumes a
! particle parked in the element search of the Stokes drift step, after
! that search (several processes only, called by lgr_mpi_handover_round
! with the outcome of the resolution in lgr_park_ie(i))
!
! the state of the particle is taken from lgr_ar(i); a resumed particle
! takes x, y from the old point of its parked move (lgr_park_xy(1:2,i):
! the single precision values the step had, not rebuilt from xi)
!
! on several processes the element search of the diffusion or the Stokes
! step can park the particle (lgr_mpi_locate, lgr_mpi_park: lgr_marked(i)
! becomes 2 or 3): its element, xi, depth, layer and type are stored in
! lgr_ar(i) and the rest of the step is skipped; actual%time and
! actual%ie_global keep their values from the start of the step
!
! the time of the step is computed from lgr_ar(i)%actual%time, which must
! still hold its value from the start of the step when this is called
!
! after an internal-error guard of the tracker was recorded in the
! particle loop (lgr_internal_failed, #256), here or in diff_body or
! lag_stk (the error of xy2xi_ierr of diff_body or lag_stk_end), it
! returns at once: the particle is not finished, nothing is stored (no
! trial element or xi), and the run stops after the loop (#305: until
! then the steps after diff_body and lag_stk ran and stored the state)

	use mod_lagrange
	use lgr_sedim_module, only : nls,lgr_dep_test
	use levels, only : ilhv
	use shympi, only : ip_int_elem

	implicit none

	integer, intent(in) :: i			!particle number
	integer, intent(in) :: phase		!where to resume
	double precision, intent(in) :: dtime

	integer id,ie,lb,ii
	real x,y,z
	double precision xx,yy
	double precision xi(3)
	integer ty
	real dt,ttime,tmax
	real tau,rdep
	logical bpark,bdep
	integer ierr
	logical lgr_internal_failed

!---------------------------------------------------------------
! Get particle properties
!---------------------------------------------------------------

	ie = lgr_ar(i)%actual%ie
	do ii=1,3
	  xi(ii) = lgr_ar(i)%actual%xi(ii)
	end do
	z  = lgr_ar(i)%actual%z
	lb = lgr_ar(i)%actual%l
	id = lgr_ar(i)%id 
	ty = lgr_ar(i)%type

!---------------------------------------------------------------
! Get travel time for particle (the time is not changed before the end)
!---------------------------------------------------------------

	call get_timestep(dt)
	tmax = dtime - lgr_ar(i)%actual%time
	ttime = min(tmax,dt) 		!residual time for particle

!---------------------------------------------------------------
! Compute diffusion, Stokes drift and beaching
!---------------------------------------------------------------

	! lb is the layer after advection; the old test was on the layer before
	! it, the same because the tracker never lowers lb below 1
	if( lb > 0 .and. blgrxi ) then
	  if( phase == 0 ) then
	    call xi2xy_ierr(abs(ie),xx,yy,xi,ierr)
	    if( ierr /= 0 ) then	!internal error (#294: was a stop)
	      call lgr_event(lgr_ev_xi2xy,id,(/id,ie/),xi)
	      call lgr_internal_error(				&
     &		'error stop track_finish: error of xi2xy')
	      return			!recorded in the loop: left as it is
	    end if
	    x  = xx
	    y  = yy
	  else				!resumed: the old point of the parked move
	    x  = lgr_park_xy(1,i)
	    y  = lgr_park_xy(2,i)
	  end if
	  bpark = .false.
	  ! deposition (#311, rule A): a settling particle that the advection
	  ! has brought to the bed (the bottom layer, z = 1) deposits here,
	  ! with the test of lgr_sediment (lgr_dep_test): layer -1, z = 1, no
	  ! vertical walk in this step. The layer travels with the particle
	  ! (hand-over), so nothing else has to
	  if( bsedim .and. bvdiff .and. phase == 0 ) then
	    if( ty >= 1 .and. ty <= nls .and. ie > 0 .and. z >= 1.		&
     &			.and. lgr_ar(i)%sinking > 0.d0 ) then
	      if( lb == ilhv(ie) ) then
	        call lgr_dep_test(id,ty,ie,xi,tau,rdep,bdep)
	        if( bdep ) then
	          lb = -1
	          z  = 1.
	        end if
	      end if
	    end if
	  end if
	  if( lb > 0 .and. phase < 2 ) then
	    call diff_body(i,id,ty,x,y,z,xi,ie,lb,ttime,phase==1,bpark)
	    if( lgr_internal_failed() ) return	!recorded in the loop (#305)
	  end if
	  if( .not. bpark .and. lb > 0 ) then
	    call lag_stk(i,id,ty,x,y,xi,ie,lb,ttime,phase==2,bpark)
	    if( lgr_internal_failed() ) return	!recorded in the loop (#305)
	  end if
	  if( bpark ) then		!parked: lgr_mpi_handover finishes it
	    lgr_ar(i)%actual%ie = ie
	    do ii=1,3
	      lgr_ar(i)%actual%xi(ii) = xi(ii)
	    end do
	    lgr_ar(i)%actual%z  = z
	    lgr_ar(i)%actual%l  = lb
	    lgr_ar(i)%type      = ty
	    return
	  end if
	  if( lb > 0 ) call lag_beach(i,id,xi,ie,ty)
	end if

!---------------------------------------------------------------
! Assign new coordinatates to particle
!---------------------------------------------------------------

        lgr_ar(i)%actual%ie = ie
	if( ie > 0 ) lgr_ar(i)%actual%ie_global = ip_int_elem(ie)
	do ii=1,3
	  lgr_ar(i)%actual%xi(ii) = xi(ii)
	end do
	lgr_ar(i)%actual%z  = z
	lgr_ar(i)%actual%l  = lb
	lgr_ar(i)%type      = ty
	if ( ie > 0 ) lgr_ar(i)%actual%time = dtime

	end	

!**********************************************************************

        subroutine track_body_xi(i,id,ty,x,y,z,sv,xi,iel,lb,ttime,n	&
     &				,d_start)

! tracks one particle - uses internal coordinates
!
! a particle that stops on a cut-off side of the MPI domain (track_xi
! returns icut > 0) is marked for the hand-over (lgr_mpi_mark_side) and
! returns at once with iel the element it is leaving, ttime, n and d_start
! what the process across continues with: n is decremented for the crossing
! here, as the serial run decrements it before its next call of track_xi
! in the new element. The statements after the loop (crossing count, lost
! particle message, arrival flip) run on the process where the advection
! ends, as in a serial run.
!
! after an internal-error guard of the tracker was recorded in the
! particle loop (lgr_internal_failed, #256) it returns at once. An
! advection that ended with time left (the crossings used up, the
! particle out of the domain, or the cause unknown) is an event of
! lgr_event (lgr_ev_adv_cross, lgr_ev_adv_lost, lgr_ev_adv_unknown:
! counted, the first kept), written at the end of the pass by lgr_events
! (#294: until then each wrote a line "warning particle adv", "loosing
! particle adv" or "unknown error adv" from inside the loop). A particle
! that used up its crossings converging onto a node of the mesh (a node
! sink, track_xi_node_sink) is counted as its own kind, lgr_ev_adv_node
! (#310; until then as lgr_ev_adv_cross); its step ends as before, the
! particle unchanged. The debug
! lines for a particle with id 0, which no release gives (ids start at
! 1), are off at compile time (bdebug, #294)
!
! the budget (#315): a step starts with lgr_ncross_max crossings left,
! the base budget lgr_ncross_base and lgr_ncross_extra more. When the
! base is used up (lgr_ncross_extra left, tested at the top of the loop,
! so also on the process that continues a particle handed over at that
! crossing) with time left, a node sink ends the step there (kind 26, as
! before #315); any other step goes on with the extra crossings, so that
! a particle circling a node outward, which the re-snap of x, y puts back
! on the node each step, can leave it in the step. Kind 5 (lgr_ev_adv_cross)
! is a step that used up the whole budget, tested for a node sink like
! before. The test compares the end of the base budget with d_start, the
! distance from the nearest vertex at the start of the step; on several
! processes the crossings left and d_start travel with a particle handed
! over (the hand-over gained the field d_start with #315), so the process
! that continues a step decides as a serial run. The vertex pick of track_xi hashes the
! crossings left: in the base budget it is given n - lgr_ncross_extra
! (lgr_ncross_base ... 1), so a step that stays in the base picks as before
! #315 and only steps that use the extra crossings change. The events of
! a step that ends with time left (kinds 5, 6, 7) report the crossings
! left the same way, so their lines are those of before #315 for every
! step that stays in the base

	use mod_lagrange
	use mod_lagrange_mpi, only : lgr_mpi_mark_side
	use basin

	implicit none

	integer, intent(in) :: i		!particle number
	integer, intent(in) :: id		!particle id
        integer, intent(in) :: ty	!particle type
	real, intent(inout) :: x		!x-coordinate
	real, intent(inout) :: y		!y-coordinate
	real, intent(inout) :: z 		!relative vertical position
	double precision, intent(in) :: sv 	!settling velocity
	double precision, intent(inout) :: xi(3)	!internal coordinates
	integer, intent(inout) :: iel		!element number
	integer, intent(inout) :: lb 		!layer 
	real, intent(inout) :: ttime	!time to advect (inertia included), time left
	integer, intent(inout) :: n		!element crossings allowed, crossings left
	double precision, intent(in) :: d_start	!d at the start of the step
        
	integer ie_from,ie_to
	integer icut
	logical bmark
	real torig
	double precision xx,yy,zz
	integer ierr
	logical lgr_internal_failed
	logical track_xi_node_sink
	logical, parameter :: bdebug = .false.	!debug lines (#294)
	logical bsink			!base used up at a node sink (#315)
	integer nx			!crossings left for the vertex pick

        if(iel <= 0 .or. ty < 0) return	!particle out of domain or beached

!---------------------------------------------------------------
! initialize
!---------------------------------------------------------------

	zz = z
	bmark = .false.
	bsink = .false.
	
!---------------------------------------------------------------
! track particle
!---------------------------------------------------------------

	do while ( ttime > 0 .and. n > 0 )
	  if( n == lgr_ncross_extra ) then	!base used up (#315)
	    if( track_xi_node_sink(d_start,xi) ) then
	      bsink = .true.		!a node sink: the step ends here
	      exit
	    end if
	  end if
	  torig = ttime 		!time do advect
	  ie_from = iel 		!start element 
	  nx = n			!vertex pick as before #315 in the base
	  if( n > lgr_ncross_extra ) nx = n - lgr_ncross_extra
          call track_xi(id,iel,lb,sv,xi,zz,ttime,nx,icut) !advection 
	  ie_to = iel 			!new element if advection changed element

	  if ( bconnect ) then		!connectivity
	    !write(6,*) i,ie_to,ie_from,torig-ttime,'-',id
	    call lagr_connect_count(i,ie_to,ie_from,torig-ttime)
	    call lagr_count(i,ie_to,ie_from,ttime)
	  endif

	  if( lgr_internal_failed() ) return	!the run stops after the loop

	  if( icut > 0 ) then		!cut-off side: goes on elsewhere
	    iel = ie_from		!element it is leaving, xi on side icut
	    n = n - 1			!the crossing (lb >= 1 after track_xi)
	    call lgr_mpi_mark_side(i,iel,icut,ttime,n,d_start)
	    bmark = .true.
	    exit
	  end if
	  if( iel < 1 ) exit
	  if( lb < 1 ) exit
	  n = n - 1			!decrement loop counter
	end do

	if( bmark ) then		!finished by the process across
	  z = zz
	  return
	end if

	lgr_ncross(i) = lgr_ncross_max - n	!crossings used (own slot: OMP safe)

	z = zz
	call xi2xy_ierr(abs(iel),xx,yy,xi,ierr)
	if( ierr /= 0 ) then		!internal error (#294: was a stop)
	  call lgr_event(lgr_ev_xi2xy,id,(/id,iel/),xi)
	  call lgr_internal_error('error stop track_body_xi: error of xi2xy')
	  return			!recorded in the loop: x, y as they were
	end if
	x = xx
	y = yy

	if( bdebug ) then
	  write(6,*) 'lgrggu: ',iel,lb,ttime
	  write(6,*) 'lgrggu: ',x,y,z
	  write(6,*) 'lgrggu: ',xi
	end if

!---------------------------------------------------------------
! special treatment and finish up
!---------------------------------------------------------------

	if( ttime > 0. ) then 		!not finished advecting: counted (#294)
	  nx = n			!crossings left as before #315 (see nx)
	  if( n > lgr_ncross_extra ) nx = n - lgr_ncross_extra
	  if( n == 0 .or. bsink ) then	!crossings used up (bsink: the base)
	    !converging onto a node (#310): its own kind, the step the same
	    if( track_xi_node_sink(d_start,xi) ) then
	      call lgr_event(lgr_ev_adv_node,id,(/id,iel,lb/)		&
     &			,(/dble(ttime)/))
	    else
	      call lgr_event(lgr_ev_adv_cross,id,(/id,iel,nx/)		&
     &			,(/dble(ttime)/))
	    end if
	    !iel = -iel
	  else if( iel < 1 ) then	!out of the domain
	    call lgr_event(lgr_ev_adv_lost,id,(/id,iel,nx/),(/dble(ttime)/))
	  else				!cause unknown
	    call lgr_event(lgr_ev_adv_unknown,id,(/id,iel,nx/)		&
     &			,(/dble(ttime)/))
	  end if
	end if

        if( .not. bback ) then
          if( iel.gt.0 ) then
            if( iarv(iel).eq.artype ) iel = -iel
          end if
	end if

!---------------------------------------------------------------
! end of routine
!---------------------------------------------------------------

	end

!**********************************************************************
! Set beaching of particle when it is on a meterial boundary. 
! lbeach in the range 0-1. If equal 0, no beaching. 
! When the particle reaches the shore it remains inside the domain,
! with type=-type and could not move 
! CCF SHOULD WE ALLOW BEACHING ONLY ON SURFACE?

        subroutine lag_beach(i,id,xi,iel,ty)

! the draw is the particle's own (#225): lgr_random keyed on its id, the
! time step and the site lgr_rnd_beach

        use mod_lagrange
        use mod_lagrange_random, only : lgr_random, lgr_rnd_beach

        implicit none

        integer, intent(in)	     :: i       !particle number
        integer, intent(in)	     :: id      !particle id
        double precision, intent(in) :: xi(3)   !internal coordinates
        integer, intent(in)	     :: iel     !element number
        integer, intent(inout)	     :: ty	!particle type

	real 		:: r, perc
        logical 	:: track_xi_on_material_boundary

	if ( .not. bbeach .or. ty < 0 ) return
	if ( iel <= 0 ) return		!particle has left: no side to test

        if( track_xi_on_material_boundary(iel,xi) ) then
          r = lgr_random(id,lgr_rnd_beach,0)
	  if ( lbeach > r ) ty = -ty
	end if

	end

!**********************************************************************

        subroutine track_body(i,id,x,y,z,lb,iel,ttime)

! tracks one particle
!
! uses two routines:
!
! TRACK_ORIG if the particle is inside an element (first call)
!
! TRACK_LINE if the particle is on one side (normal situation)

	use mod_lagrange
	use basin

	implicit none

	integer i		!particle number
	integer id		!particle id
	integer iel		!element number
	integer ielem		!element number to check
	real x			!x-coordinate
	real y			!y-coordinate
	real ttime		!time to advect
	real z 			!relative vertical position
	integer lb 		!layer 
	
        
	integer nl
	integer ltbdy
	integer ieold,ieorig
	real torig
	real xn,yn,zn
	integer ly

        if(iel.le.0) return	!particle out of domain

!---------------------------------------------------------------
! initialize
!---------------------------------------------------------------

        nl = 100		!maximum loop count
	ltbdy = 0

	xn = x
	yn = y
	zn = z
	ly = lb

!---------------------------------------------------------------
! track particle
!---------------------------------------------------------------

        torig = ttime
        ieold = iel     !element the particle is in or leaving
        ieorig = iel    !original element the particle was in
        call track_orig(ttime,id,iel,xn,yn,zn,ly,ltbdy)

        do while ( ttime.gt.0. .and. iel.gt.0 .and. nl.gt.0 )
          torig = ttime
          ieold = iel
          call track_line(ttime,id,iel,xn,yn,zn,ly,ltbdy)
          nl = nl - 1
          ieorig = ieold
        end do

	if( .false. ) then

	torig = ttime
	ieold = iel	!element the particle is in or leaving
	ieorig = iel	!original element the particle was in
        call track_orig(ttime,id,iel,xn,yn,zn,ly,ltbdy)

	do while ( ttime.gt.0 .and. iel.eq.ieold )
          call track_orig(ttime,id,iel,xn,yn,zn,ly,ltbdy)
	end do
	
	if( bconnect ) then
	  call lagr_connect_count(i,ieold,ieorig,torig-ttime)
	  call lagr_count(i,ieold,ieorig,torig-ttime)
	end if 

	do while ( ttime.gt.0. .and. iel.gt.0 .and. nl.gt.0 )
	  torig = ttime
	  ieold = iel
          call track_line(ttime,id,iel,xn,yn,zn,ly,ltbdy)
	  do while ( ttime.gt.0 .and. iel.eq.ieold )
            call track_orig(ttime,id,iel,xn,yn,zn,ly,ltbdy)
          end do
          nl = nl - 1
	  if(  bconnect  )  then
	    call lagr_connect_count(i,ieold,ieorig,torig-ttime)
	    call lagr_count(i,ieold,ieorig,torig-ttime)
	    ieorig = ieold
	  endif 
        end do

	end if

!---------------------------------------------------------------
! error condition (infinite loop)
!---------------------------------------------------------------

        if( nl .eq. 0 ) then
          print*, 'inifinite loop in track_line'
          print*, i,iel,xn,yn,ttime
          iel = -iel
	  ttime = 0.
        end if

!---------------------------------------------------------------
! diffusion
!---------------------------------------------------------------

       if( .not. bback .and. iel .gt. 0 .and. rwhpar .gt. 0 ) then
	  ! the time spent in elemets due to diffusion is not considered
	  ttime = 0.
	  ieorig = iel
          call lag_diff(iel,id,xn,yn)	
	  if( bconnect ) then
	    call lagr_connect_count(i,iel,ieorig,ttime)
	  endif
        end if     

!---------------------------------------------------------------
! special treatment and finish up
!---------------------------------------------------------------

        if( .not. bback ) then
          if( iel.gt.0 ) then
            if( iarv(iel).eq.artype ) iel = -iel
          end if
	end if

	x = xn
	y = yn
	z = zn
	lb = ly

!---------------------------------------------------------------
! end of routine
!---------------------------------------------------------------

	end

!**********************************************************************
!**********************************************************************
!**********************************************************************

	subroutine lagr_count_init

	use mod_lagrange
	use basin, only : nkn,nel,ngr,mbw

	implicit none

	integer ie

	do ie=1,nel
	  i_count(ie) = 0
	  t_count(ie) = 0.
	end do

	end

!**********************************************************************

	subroutine lagr_count(i,ie_to,ie_from,time)

! counts of the connectivity per element (called inside the particle loop
! of drogue: the shared counts are OMP atomic; serial only, icnn stops on
! several processes); the guard goes through lgr_internal_error (#256)

	use mod_lagrange

	implicit none

	integer, intent(in) :: i
	integer, intent(in) :: ie_to,ie_from
	real, intent(in) :: time

	integer ic

	if( ie_to .le. 0 ) return
	if( ie_from .le. 0 ) then
	  call lgr_internal_error('error stop lagr_count: (1)')
	  return			!recorded in the loop: not counted
	end if

	ic = 1
	if( ie_to == ie_from ) ic = 0

!$OMP ATOMIC
	i_count(ie_to) = i_count(ie_to) + ic
!$OMP ATOMIC
	t_count(ie_from) = t_count(ie_from) + dble(time)

	end

!**********************************************************************

	subroutine lagr_count_out(dtime,dtlend)

! write a map of total number of particles passed in each element or total time spent
! aux index = time average spent in each element 
! TODO -> normalization

	use mod_lagrange
	use basin, only : nkn,nel,ngr,mbw

	implicit none

	double precision dtime,dtlend

	integer ie,iu,ios
	real aux

	character*256 file

	iu = 237
	file = 'lagr_count_out.txt'
	open(iu,file=file,status='unknown',form='formatted',iostat=ios)
	if( ios /= 0 ) then
	  write(6,*) 'error opening file: ',trim(file)
	  call shympi_abort_internal('error stop lagr_count_out: error opening file')
	end if
	write(iu,*) dtime,nel
	do ie=1,nel
	  if(i_count(ie).gt.0)then
	    aux = (t_count(ie)/86400.) / i_count(ie) 
	    write(iu,*) ie,i_count(ie),(t_count(ie)/86400.),aux
	  else 
	    write(iu,*) ie,0.,0.
	  end if 
	end do

        if(dtime >= dtlend) close(iu)

	end

!**********************************************************************

	subroutine lagr_count_out_eos(it)

! write an eos of total number of particle passed in each element or total time spent
! aux index = time average spent in each element 
! TODO -> normalization

	use mod_lagrange
	use basin, only : nkn,nel,ngr,mbw
	use levels
	use mod_depth

        implicit none

        integer ie,iu
        character*256 file,title
        save file,title

        real aux(nel)
        real aux_t(nel)
        real aux_r(nel)

        integer nvers,nlvdimi
        integer nvar,ivar,iunit,it,ierr

        integer ifileo
        integer, save :: icall = 0

        nvers = 3
        nlv = 1
        nvar = 1

        do ie=1,nel
          aux(ie) = i_count(ie)
          aux_t(ie) = t_count(ie)/86400
          if (aux(ie).ne.0)then
          aux_r(ie) = aux_t(ie)/aux(ie)
          else
          aux_r(ie) = 0
          end if
        end do

        if (icall.eq.0) then
        file = 'particle_traj.eos'
        iunit = ifileo(0,file,'unform','new')

        title ='particle in element '
!        call wheos(iunit,nvers &
!     &             ,nkn,nel,nlv,nvar &
!     &             ,ilhv,hlv,hev &
!     &             ,title &
!     &             )
        endif

        icall = 1
        ivar = 901
        nlvdimi=1
!        call wreos(iunit,it,ivar,nlvdimi,ilhv,aux,ierr)
!        if( ierr .ne. 0 ) stop 'error stop: wreos'
!        call wreos(iunit,it,ivar,nlvdimi,ilhv,aux_t,ierr)
!        if( ierr .ne. 0 ) stop 'error stop: wreos'
!        call wreos(iunit,it,ivar,nlvdimi,ilhv,aux_r,ierr)
!        if( ierr .ne. 0 ) stop 'error stop: wreos'

        do ie=1,nel
         write(99,*) ie,i_count(ie),t_count(ie)
        enddo
        end

!**********************************************************************


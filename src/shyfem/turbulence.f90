
!--------------------------------------------------------------------------
!
!    Copyright (C) 2003-2004,2006,2008,2010-2017,2019  Georg Umgiesser
!    Copyright (C) 2007-2008,2015  Christian Ferrarin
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

! gotm module
!
! contents :
!
! revision log :
!
! 10.08.2003	ggu	call gotm_init
! 05.10.2004	ggu	new administration routine turb_closure, Munk-And.
! 23.03.2006	ggu	changed time step to real
! 20.11.2006	ggu	new version of keps, for gotm changed common blocks
! 20.10.2007	ccf	new version of gotm (4.0.0)
! 10.04.2008	ggu	integrated in main branch
! 18.09.2008	ccf	bug fix for m2 in setm2n2
! 02.12.2008	ggu	bug in gotm_init: no limiting values for initialization
! 18.12.2008	ggu	bug in GOTM module and setm2n2() corrected
! 23.03.2010	ggu	changed v6.1.1
! 16.02.2011	ggu	write n2max to info file, profiles in special node
! 30.03.2012	ggu	changed VERS_6_1_51
! 29.03.2013	ggu	avoid call to areaele -> ev(10,ie)
! 13.06.2013	ggu	changed VERS_6_1_65
! 25.03.2014	ggu	new offline
! 18.06.2014	ggu	changed VERS_6_1_77
! 27.06.2014	ggu	changed VERS_6_1_78
! 05.11.2014	ggu	changed VERS_7_0_5
! 05.12.2014	ggu	changed VERS_7_0_8
! 19.12.2014	ggu	changed VERS_7_0_10
! 23.12.2014	ggu	changed VERS_7_0_11
! 19.01.2015	ggu	changed VERS_7_1_2
! 19.01.2015	ggu	changed VERS_7_1_3
! 10.07.2015	ggu	changed VERS_7_1_50
! 13.07.2015	ggu	changed VERS_7_1_51
! 17.07.2015	ggu	changed VERS_7_1_80
! 20.07.2015	ggu	changed VERS_7_1_81
! 24.07.2015	ggu	changed VERS_7_1_82
! 30.07.2015	ggu	changed VERS_7_1_83
! 03.12.2015	ccf	levdbg introduced for checka
! 16.12.2015	ggu	changed VERS_7_3_16
! 18.12.2015	ggu	changed VERS_7_3_17
! 25.05.2016	ggu	changed VERS_7_5_10
! 05.12.2017	ggu	changed VERS_7_5_39
! 03.02.2019	ggu	in gotm_shell check for 0layer and z0s/bmin (GGUZ0)
! 14.02.2019	ggu	changed VERS_7_5_56
! 16.02.2019	ggu	changed VERS_7_5_60
! 13.03.2019	ggu	changed VERS_7_5_61
! 01.04.2021	ggu	new routine handle_gotm_init()
! 01.04.2021	ggu	debug code - look for iudbg
! 29.03.2022	ggu	do not need gotm support if running 2d simulation
! 07.04.2022	ggu	ie_mpi for bnstress, exchange visv,difv, debug code
! 09.04.2022	ggu	lots of debug code added
! 02.05.2023    ggu     fix mpi bug for nlv==1
! 09.05.2023    lrp     introduce top layer index variable
! 06.06.2023    ggu     minor change writing n2max
! 22.11.2026	arb	model_bottom_z0: owner's sums on a node partition (#230)
! 22.11.2026	arb	bnstress: the same (#230)
! 24.11.2026	arb	handle_gotm_init: visv/difv only with iturb > 0 (#248)
! 25.11.2026	arb	handle_gotm_init: k-eps and Munk-Anderson own state (#283)
! 26.11.2026	arb	handle_gotm_init, keps_shell: a k-epsilon state read from
!			the restart file is kept; GOTM starts cold unless the
!			file holds GOTM's arrays (#304)
!
!**************************************************************

	subroutine turb_closure

! administers turbulence closure

	use para
	use shympi
	implicit none

	logical boff

	integer, save :: iturb = 0

	if( iturb .lt. 0 ) return

	call is_offline(4,boff)
	if( boff ) return

	if( iturb .eq. 0 ) then
	  iturb = nint(getpar('iturb'))
	  if( iturb .le. 0 ) iturb = -1
	  if( iturb .lt. 0 ) return
	  write(*,*) 'starting turbulence model: iturb = ',iturb
	end if

	if( iturb .eq. 1 ) then		!Gotm
	  call gotm_shell
	else if( iturb .eq. 2 ) then	!keps
	  call keps_shell
	else if( iturb .eq. 3 ) then	!Munk Anderson
	  call munk_anderson_shell
	else
	  write(6,*) 'Value iturb not possible: ',iturb
	  flush(6)
	  call shympi_abort_internal('error stop turb_closure: iturb')
	end if

	end

!**************************************************************

	subroutine munk_anderson_shell

! computes turbulent quantities with Munk - Anderson model

	use mod_diff_visc_fric
	use levels, only : nlvdi,nlv
	use basin, only : nkn,nel,ngr,mbw
	use pkonst
	use femtime

	use para
	implicit none

!---------------------------------------------------------------
! aux arrays superposed onto other aux arrays
!---------------------------------------------------------------

	real, allocatable, save :: shearf2(:,:)
	real, allocatable, save :: buoyf2(:,:)
	integer ierr_alloc
	real h(nlvdi)


	integer k,l
	integer nlev,flev
	integer mode
	real ri,vis,dif
	real a,b,alpha,beta


	integer, save :: icall = 0
	real, save :: vistur_c = 0.
	real, save :: diftur_c = 0.

!------------------------------------------------------
! initialization
!------------------------------------------------------

	if( icall .lt. 0 ) return

	if( .not. allocated(shearf2) ) then
	  allocate(shearf2(nlvdi,nkn),buoyf2(nlvdi,nkn),stat=ierr_alloc)
	  if( ierr_alloc /= 0 ) call shympi_abort_internal( &
     &        'munk_anderson_shell: allocation failed')
	end if

	if( icall .eq. 0 ) then
	  write(*,*) 'starting Munk Anderson turbulence model'
	  vistur_c = getpar('vistur')
	  diftur_c = getpar('diftur')
	end if

	icall = icall + 1

!------------------------------------------------------
! set up buoyancy frequency and shear frequency
!------------------------------------------------------

	call setm2n2(nlvdi,buoyf2,shearf2)

!------------------------------------------------------
! set up parameters
!------------------------------------------------------

	mode = +1
	a = 10.
	b = 3.33
	alpha = -1./2.
	beta = -3./2.

!------------------------------------------------------
! compute richardson number for each water column
!------------------------------------------------------

!$OMP PARALLEL DO PRIVATE(k,l,nlev,flev,h,ri,vis,dif) SCHEDULE(DYNAMIC)
	do k=1,nkn

	    nlev = nlvdi
	    call dep3dnod(k,mode,flev,nlev,h)

	    do l=flev,nlev-1
	      if( shearf2(l,k) > 0. ) then
	        ri = buoyf2(l,k) / shearf2(l,k)
	      else
	        ri = 0.
	      end if
!	      The Munk-Anderson stable functions are defined only for Ri >= 0.
!	      Under unstable stratification N^2 = buoyf2 < 0, so Ri < 0 and the
!	      bases (1.+a*ri)/(1.+b*ri) go negative; a negative base to a
!	      fractional power is NaN (and SIGFPEs under -ffpe-trap=invalid).
!	      Clamp to neutral mixing for Ri < 0.
	      ri = max(ri,0.)
	      vis = vistur_c*(1.+a*ri)**alpha
	      dif = diftur_c*(1.+b*ri)**beta

	      visv(l,k) = vis
	      difv(l,k) = dif
	    end do

            if( nlev .eq. flev ) then
	      visv(flev-1,k) = vistur_c
	      difv(flev-1,k) = diftur_c
	      visv(flev,k) = vistur_c
	      difv(flev,k) = diftur_c
            else
	      visv(flev-1,k) = visv(flev,k)
	      difv(flev-1,k) = difv(flev,k)
	      visv(nlev,k) = visv(nlev-1,k)
	      difv(nlev,k) = difv(nlev-1,k)
            end if

	end do
!$OMP END PARALLEL DO

!------------------------------------------------------
! end of routine
!------------------------------------------------------

	end

!**************************************************************

	subroutine gotm_shell

! computes turbulent quantities with GOTM model

	use mod_meteo
	use mod_gotm_aux
	use mod_ts
	use mod_roughness
	use mod_diff_visc_fric
	use mod_layer_thickness
	use mod_hydro_print
	use levels, only : nlvdi,nlv
	use basin
	use shympi
	use pkonst
	use femtime

	use para
	implicit none

	double precision dt
	double precision u_taus,u_taub

	double precision hh(0:nlvdi)
	double precision nn(0:nlvdi), ss(0:nlvdi)

	double precision num(0:nlvdi), nuh(0:nlvdi)
	double precision ken(0:nlvdi), dis(0:nlvdi)
	double precision len(0:nlvdi)

	double precision num_old(0:nlvdi), nuh_old(0:nlvdi)
	double precision ken_old(0:nlvdi), dis_old(0:nlvdi)
	double precision len_old(0:nlvdi)
 
!---------------------------------------------------------------
! aux arrays superposed onto other aux arrays
!---------------------------------------------------------------

	real taub(nkn)

	integer iunit,iudbg,kdebug,iuout,iwhat
	integer ioutfreq,ks
	integer k,l
	integer laux
	integer nlev,flev,numOfLev
	real g
	real, save :: czdef
	integer, save :: ireib = -1
	real z0n(nkn)		!nodal roughness length of the momentum friction

	real h(nlvdi)
	double precision depth		!total depth [m]
	double precision z0s,z0b	!surface/bottom roughness length [m]
	double precision rlmax,dz0
	integer nltot,iudeb
	logical bwrite

	double precision, parameter :: dz0min = 1.1	!min value for dz0=d/z0

	real ubot,vbot,rr

	real dtreal
	integer ipext

	logical bgotm,bdeb

	character*256 fn
	integer, save :: icall = 0

	integer, save	:: levdbg

!------------------------------------------------------
! documentation
!------------------------------------------------------

! total stress :  tau_x = a |u| u   tau_y = a |u| v
! tau_tot^2 = a^2 |u|^2 ( u^2 + v^2 ) a^2 |u|^4
! tau_tot = sqrt(tau_x^2+tau_y^2) = a |u|^2
!
! u_taus=sqrt(sqrt(tx*tx+ty*ty))	(friction velocity)

!------------------------------------------------------
! initialization
!------------------------------------------------------

	if( icall .lt. 0 ) return

	kdebug = 8
	kdebug = 2100
	kdebug = -1
	iudeb = 0
	iwhat = 0
	if( kdebug > 0 ) iudeb = 760 + my_id

	if( icall .eq. 0 ) then

	  if( nlv_global <= 1 ) icall = -1	!avoid nlv==1 mpi bug
	  if( icall < 0 ) return

	  call has_gotm(bgotm)
	  if( .not. bgotm ) then
	    write(6,*) 'the model has been compiled without GOTM support'
	    write(6,*) 'please eneable GOTM=true in the Rules.make file'
	    write(6,*) 'or set iturb to another value'
	    flush(6)
	    call shympi_abort_internal('error stop gotm_shell: no GOTM support')
	  end if

	  czdef = getpar('czdef')
	  ireib = nint(getpar('ireib'))
          levdbg = nint(getpar('levdbg'))

!         --------------------------------------------------------
!         Initializes gotm arrays 
!         --------------------------------------------------------

	  write(*,*) 'starting initializing GOTM turbulence model'

	  call handle_gotm_init

!         --------------------------------------------------------
!         Internal GOTM turbulence model initialization
!         --------------------------------------------------------

          call getfnm('gotmpa',fn)
	  iunit = 10
	  call init_gotm_turb(iunit,fn,nlvdi)

	  write(*,*) 'finished initializing GOTM turbulence model'

	  icall = 1
	  call shympi_barrier
	end if

	call get_timestep(dtreal)
	dt = dtreal
	g = grav

!------------------------------------------------------
! set up bottom stress on nodes
!
! only the levdbg >= 2 check (checka) reads taub: the bottom friction
! velocity u_taub given to GOTM comes from the bottom current and z0b
! (below), so taub is not computed otherwise. levdbg is the same on
! every rank, so all ranks take the same branch (bnstress exchanges).
!------------------------------------------------------

	if( levdbg >= 2 ) then
	  call bnstress(czdef,taub)
	  if( bextra_exchange ) then
	    call shympi_exchange_2d_node(taub)
	  end if
	end if
	if( ireib == 6 ) call model_bottom_z0(z0n)

	!call shympi_check_2d_node(taub,'taub')
	!call shympi_check_3d_node(uprv,'uprv')
	!call shympi_check_3d_node(vprv,'vprv')
	!call shympi_check_2d_node(tauxnv,'tauxnv')
	!call shympi_check_2d_node(tauynv,'tauynv')
	!call shympi_check_3d_node(rhov,'rhov')
	!call shympi_check_3d_node(hdkov,'hdkov')
	!call shympi_check_3d_node(hdknv,'hdknv')

!------------------------------------------------------
! set up buoyancy frequency and shear frequency
!------------------------------------------------------

	shearf2 = 0.
 	buoyf2 = 0.
	call setm2n2(nlvdi,buoyf2,shearf2)
	if( bextra_exchange ) then
	  call shympi_exchange_3d_node(buoyf2)
	  call shympi_exchange_3d_node(shearf2)
	end if
	!call shympi_check_3d_node(buoyf2,'buoyf2')
	!call shympi_check_3d_node(shearf2,'shearf2')

	!write(6,*) 'm2n2: ',maxval(buoyf2),maxval(shearf2)

!------------------------------------------------------
! call gotm for each water column
!------------------------------------------------------

	rlmax = 0.
	nltot = 0
	bdeb = .false.

	do k=1,nkn

	    bdeb = ( kdebug > 0 .and. ipext(k) == kdebug )
	    call save_gotm_set_debug(bdeb)

	    nlev = nlvdi
	    call dep3dnod(k,+1,flev,nlev,h)	!here nlev,flev is passed back
            numOfLev = nlev-flev+1

	    if( count( h(flev:nlev) <= 0. ) > 0 ) then
	      write(6,*) 'layers without depth...'
	      write(6,*) k,nlev
	      write(6,*) h(flev:nlev)
	      flush(6)
	      call shympi_abort_internal('error stop gotm_shell: no layer')
	    end if
            if( nlev .eq. flev ) cycle

	    if( numOfLev < 1 .or. numOfLev > 10000 ) then
	      write(6,*) 'wrong number of layers: ',numOfLev
	      flush(6)
	      call shympi_abort_internal('error stop gotm_shell: wrong nlev')
	    end if

!           ------------------------------------------------------
!           update boyancy and shear-frequency vectors
!           ------------------------------------------------------

	    !$OMP SIMD
	    do l=flev,nlev-1
	      laux = nlev - l
	      nn(laux) = buoyf2(l,k)
	      ss(laux) = shearf2(l,k)
	    end do
	    nn(0) = 0.
	    nn(numOfLev) = 0.
	    ss(0) = ss(1)
	    ss(numOfLev) = ss(numOfLev-1)

!           ------------------------------------------------------
!           compute layer thickness and total depth
!           ------------------------------------------------------

	    depth = 0.
	    do l=flev,nlev
	      hh(nlev-l+1) = h(l)
	      depth = depth + h(l)
	    end do
	    hh(0) = 0.

!           ------------------------------------------------------
!           compute surface friction velocity (m/s)
!           ------------------------------------------------------

	    u_taus = sqrt( sqrt( tauxnv(k)**2 + tauynv(k)**2 ) )

	    call turb_wall_roughness(k,u_taus,z0n(k),z0s,z0b)

	    ubot = uprv(nlev,k)
  	    vbot = vprv(nlev,k)
	    dz0 = hh(1)/z0b
	    if( dz0 < dz0min ) dz0 = dz0min		!GGUZ0
	    rr = 0.4/( log( 0.5*(1.+dz0) ) )
	    !rr = 0.4/(log((z0b+hh(1)/2)/z0b))
            u_taub = rr*sqrt( ubot*ubot + vbot*vbot )

!           ------------------------------------------------------
!           update 1-dimensional vectors
!           ------------------------------------------------------

	    num(:) = numv_gotm(:,k)
	    nuh(:) = nuhv_gotm(:,k)
	    ken(:) = tken_gotm(:,k)
	    dis(:) = eps_gotm(:,k)
	    len(:) = rls_gotm(:,k)
	    num_old(:) = numv_gotm(:,k)
	    nuh_old(:) = nuhv_gotm(:,k)
	    ken_old(:) = tken_gotm(:,k)
	    dis_old(:) = eps_gotm(:,k)
	    len_old(:) = rls_gotm(:,k)

	    !call save_gotm_init

!           ------------------------------------------------------
!           call GOTM turbulence routine
!           ------------------------------------------------------

	    !write(6,*) 'before do_gotm_turb: nlev = ',k,nlev,nlvdi
	    if( bdeb .and. iudeb > 0 ) then
	      iwhat = iwhat + 1
	      iuout = iudeb
              call gotm_debug_write_f(iuout,iwhat,k,nlev &
     &			,dt,depth &
     &			,u_taus,u_taub,z0s,z0b &
     &			,hh,nn,ss,num,nuh,ken,dis,len)
	      iuout = iudeb + 100
              call gotm_debug_write_u(iuout,iwhat,k,nlev &
     &			,dt,depth &
     &			,u_taus,u_taub,z0s,z0b &
     &			,hh,nn,ss,num,nuh,ken,dis,len)
	    end if

 	    call do_gotm_turb   (              &
     &				  numOfLev,dt,depth     &
     &				 ,u_taus,u_taub         &
     &				 ,z0s,z0b,hh            &
     &	                         ,nn,ss  &
     &				 ,num,nuh,ken,dis,len   &
     &				 )

	    if( bdeb .and. iudeb > 0 ) then
	      iwhat = iwhat + 1
	      iuout = iudeb
              call gotm_debug_write_f(iuout,iwhat,k,nlev &
     &			,dt,depth &
     &			,u_taus,u_taub,z0s,z0b &
     &			,hh,nn,ss,num,nuh,ken,dis,len)
	      iuout = iudeb + 100
              call gotm_debug_write_u(iuout,iwhat,k,nlev &
     &			,dt,depth &
     &			,u_taus,u_taub,z0s,z0b &
     &			,hh,nn,ss,num,nuh,ken,dis,len)
	    end if

!           ------------------------------------------------------
!           copy back to node vectors
!           ------------------------------------------------------

	    numv_gotm(:,k) = num(:)
	    nuhv_gotm(:,k) = nuh(:)
	    tken_gotm(:,k) = ken(:)
	    eps_gotm(:,k)  = dis(:)
	    rls_gotm(:,k)  = len(:)

	    bwrite = .false.
	    do l=0,numOfLev
	      rlmax = max(rlmax,len(l))	!ggu
	      if( len(l) .gt. 100. ) then
		nltot = nltot + 1
		bwrite = .true.
	      end if
	    end do

	    iudbg = 489
	    iudbg = 0
	    bwrite = ( iudbg > 0 .and. k == 1659 .and. it > 14400 )
	    bwrite = .false.

	    if( bwrite ) then

	      !write(45,*) it,k
	      !call save_gotm_write

	      write(iudbg,*) '==========================='
	      write(iudbg,*) 'time___: ',it
	      write(iudbg,*) 'node___: ',k
	      write(iudbg,*) 'nlev___: ',nlev
	      write(iudbg,*) 'dt_____: ',dt
	      write(iudbg,*) 'depth__: ',depth
	      write(iudbg,*) 'utaus_b: ',u_taus,u_taub
	      write(iudbg,*) 'z0s_z0b: ',z0s,z0b
	      write(iudbg,*) 'hh_____: ',(hh     (l),l=0,nlev)
	      write(iudbg,*) 'nn_____: ',(nn     (l),l=0,nlev)
	      write(iudbg,*) 'ss_____: ',(ss     (l),l=0,nlev)
	      write(iudbg,*) 'num_old: ',(num_old(l),l=0,nlev)
	      write(iudbg,*) 'nuh_old: ',(nuh_old(l),l=0,nlev)
	      write(iudbg,*) 'ken_old: ',(ken_old(l),l=0,nlev)
	      write(iudbg,*) 'dis_old: ',(dis_old(l),l=0,nlev)
	      write(iudbg,*) 'len_old: ',(len_old(l),l=0,nlev)
	      write(iudbg,*) 'num____: ',(num    (l),l=0,nlev)
	      write(iudbg,*) 'nuh____: ',(nuh    (l),l=0,nlev)
	      write(iudbg,*) 'ken____: ',(ken    (l),l=0,nlev)
	      write(iudbg,*) 'dis____: ',(dis    (l),l=0,nlev)
	      write(iudbg,*) 'len____: ',(len    (l),l=0,nlev)
	      write(iudbg,*) '==========================='
	    end if

!           ------------------------------------------------------
!           update viscosity and diffusivity
!           ------------------------------------------------------

	    !$OMP SIMD
	    do l=flev-1,nlev
	      laux = nlev - l
	      visv(l,k) = num(laux)
	      difv(l,k) = nuh(laux)
	    end do

	end do

	if( bextra_exchange ) then
	  call shympi_exchange_3d0_node(visv)
	  call shympi_exchange_3d0_node(difv)
	end if

	if( levdbg >= 2 ) call checka(nlvdi,shearf2,buoyf2,taub)
 
	ks = 0			!internal node number
	ioutfreq = 3600		!output frequency
	if( ks .gt. 0 .and. mod(it,ioutfreq) .eq. 0 ) then
	  write(188,*) it,nlev,(visv(l,ks),l=flev,nlev)
	  write(189,*) it,nlev,(difv(l,ks),l=flev,nlev)
	end if

!------------------------------------------------------
! end of routine
!------------------------------------------------------

	end

!**************************************************************

	subroutine gotm_debug(iu,iwhat,k,nlev,dt,depth &
     &			,u_taus,u_taub,z0s,z0b &
     &			,hh,nn,ss,num,nuh,ken,dis,len)

	implicit none

	integer iu,iwhat,k,nlev
	double precision dt,depth
	double precision u_taus,u_taub
	double precision z0s,z0b
	double precision :: hh(0:nlev)
	double precision :: nn(0:nlev), ss(0:nlev)

	double precision :: num(0:nlev), nuh(0:nlev)
	double precision :: ken(0:nlev), dis(0:nlev)
	double precision :: len(0:nlev)

	integer iuu

	iuu = iu + 100

	      write(iu,*) k,iwhat,nlev
	      write(iu,*) dt,depth
	      write(iu,*) u_taus,u_taub
	      write(iu,*) z0s,z0b
	      write(iu,*) hh(0:nlev)
	      write(iu,*) nn(0:nlev)
	      write(iu,*) ss(0:nlev)
	      write(iu,*) num(0:nlev)
	      write(iu,*) nuh(0:nlev)
	      write(iu,*) ken(0:nlev)
	      write(iu,*) dis(0:nlev)
	      write(iu,*) len(0:nlev)
	      flush(iu)

	      write(iuu) k,iwhat,nlev
	      write(iuu) dt,depth
	      write(iuu) u_taus,u_taub
	      write(iuu) z0s,z0b
	      write(iuu) hh(0:nlev)
	      write(iuu) nn(0:nlev)
	      write(iuu) ss(0:nlev)
	      write(iuu) num(0:nlev)
	      write(iuu) nuh(0:nlev)
	      write(iuu) ken(0:nlev)
	      write(iuu) dis(0:nlev)
	      write(iuu) len(0:nlev)
	      flush(iuu)

	end

!**************************************************************

	subroutine gotm_internal_init

! initializes gotm arrays

	use mod_gotm_aux

	implicit none

        double precision, parameter    :: num_min  = 1.e-6
        double precision, parameter    :: nuh_min  = 1.e-6
        double precision, parameter    :: tken_min = 1.e-10
        double precision, parameter    :: eps_min  = 1.e-12
        double precision, parameter    :: rls_min  = 1.e-10

        numv_gotm = num_min
        nuhv_gotm = nuh_min
        tken_gotm = tken_min
        eps_gotm  = eps_min
        rls_gotm  = rls_min

	end

!**************************************************************

	subroutine handle_gotm_init

! handles initialization of the turbulence closure (the GOTM arrays and
! the visv/difv of step 1)
!
! The GOTM arrays are initialized (or read from the restart file) whatever
! iturb is. With iturb <= 0 (no closure, as in turb_closure) visv/difv
! keep the constant vistur/diftur that set_eddy put in (#248). Before,
! they were replaced by GOTM's initial 1e-6 (or, on a restart from a GOTM
! run, by its last profile, never updated after), so vistur and diftur
! had no effect with iturb = 0.
!
! With a closure (iturb > 0) visv/difv are set here to the closure's own
! mixing. The closure first steps in turb_closure, after hydro and
! run_scalar of the first time step, so step 1 uses what is set here
! (#283):
!   iturb = 1 (GOTM): GOTM's arrays (its initial 1e-6, or its profile
!     read from the restart file)
!   iturb = 2 (k-epsilon): keps_init, k-epsilon's initial state
!     (visv 1.3e-6, difv 1.1e-9)
!   iturb = 3 (Munk-Anderson): the closure itself, evaluated on the
!     initial (or restart) state; at rest it gives vistur/diftur
! Before #283 step 1 of k-epsilon and Munk-Anderson used GOTM's arrays
! too, so Munk-Anderson ignored vistur/diftur in step 1.
!
! A restart (#304): the turbulence block of the restart file (flag 8)
! holds GOTM's arrays if the writer ran GOTM (iturb_rst = 1), and, from
! version 20 on, k-epsilon's tken, eps, visv and difv if it ran
! k-epsilon (iturb_rst = 2). So flag 8 alone does not say that GOTM's
! arrays were read: they come from the file only if it is used and the
! writer ran GOTM; in every other case (no restart, a k-epsilon file
! read by a GOTM run, ...) GOTM starts from its own initial state
! (gotm_internal_init), as on a cold start. The k-epsilon state is
! kept (brst_keps, set by rst_read_keps only if this run also uses
! k-epsilon): keps_init is not called, and visv/difv, which set_eddy
! (init_others) replaced by vistur/diftur after the read, are put back.

	use basin
	use levels
	use mod_gotm_aux
	use mod_diff_visc_fric
	use mod_keps, only : brst_keps,visv_keps_rst,difv_keps_rst
	use mod_restart, only : iturb_rst
	use para

	implicit none

	logical bdebug
	logical bgotm_rst	!GOTM's arrays were read from the restart file
	integer k,l,lmax,lmin,laux
	integer iturb
	integer, save :: iudbg = 0
	integer, save :: icall = 0

	real h(10)
	logical brst
	logical rst_use_restart

	if( icall > 0 ) return
	icall = 1

	bdebug = ( iudbg > 0 )

	brst = rst_use_restart(8)	!not in the write: it can stop
	write(6,*) 'handle_gotm_init: ',brst

	if( bdebug ) then
	  write(iudbg,*) 'handle_gotm_init: ',brst
	  write(iudbg,*) 'init: ',numv_gotm(:,1)
	end if

	call mod_gotm_aux_init(nkn,nlvdi)	!probably useless

	bgotm_rst = .false.
	if( rst_use_restart(8) ) then
	  if( iturb_rst == 1 ) bgotm_rst = .true.	!the file is GOTM's
	end if
	if( bgotm_rst ) then
	  write(6,*) 'handle_gotm_init: GOTM arrays from the restart file'
	else
	  call gotm_internal_init
	  write(6,*) 'handle_gotm_init: GOTM arrays initialised' &
     &			//' (gotm_internal_init)'
	end if

	iturb = nint(getpar('iturb'))
	if( iturb <= 0 ) return		!no closure: keep vistur/diftur (#248)

	! k-epsilon and Munk-Anderson: step 1 starts from the closure's own
	! mixing, not from GOTM's arrays (#283). This only initialises and
	! adds no closure step: keps_init sets constants, which keps_shell
	! sets again on its first call, and munk_anderson_shell is a
	! diagnostic of the present shear and stratification, with no state
	! of its own to advance.
	! This runs after rst_perform_restart and init_others: a k-epsilon
	! state read from the restart file (brst_keps, #304) is kept, and
	! its visv/difv replace set_eddy's vistur/diftur
	if( iturb == 2 ) then
	  if( brst_keps ) then
	    visv = visv_keps_rst
	    difv = difv_keps_rst
	    write(6,*) 'handle_gotm_init: k-epsilon state from the' &
     &			//' restart file (keps_init not called)'
	  else
	    call keps_init	!k-epsilon initial state (tken, eps, rls, visv, difv)
	  end if
	  return
	else if( iturb == 3 ) then
	  call munk_anderson_shell	!evaluated on the initial (or restart) state
	  return
	end if

	visv = 0.
	difv = 0.

	do k=1,nkn
	  lmax = ilhkv(k)
	  lmin = jlhkv(k)
	  do l=lmin-1,lmax
	    laux = lmax - l
	    visv(l,k) = numv_gotm(laux,k)
	    difv(l,k) = nuhv_gotm(laux,k)
	  end do
	end do

	if( bdebug ) then
	!do k=1,nkn,200
	!write(iudbg,*) 'init: ',k,ilhkv(k),numv_gotm(:,k)
	!end do
	write(iudbg,*) '----------------'
	k=2201
	lmax = 10
	call dep3dnod(k,+1,lmin,lmax,h)
	write(iudbg,*) 'init: ',k,ilhkv(k),numv_gotm(:,k)
	write(iudbg,*) '----------------'
	end if

	end

!**************************************************************

	subroutine gotm_get(k,nlev,num,nuh,tk,ep,rl)

! returns internal parameters from turbulence closure

	use mod_gotm_aux

	implicit none

	integer, intent(in) :: k	!node
	integer, intent(in) :: nlev	!number of levels to return
	real, intent(out) :: num(0:nlev)	!viscosity
	real, intent(out) :: nuh(0:nlev)	!diffusivity
	real, intent(out) :: tk (0:nlev)	!kinetic energy
	real, intent(out) :: ep (0:nlev)	!dissipation
	real, intent(out) :: rl (0:nlev)	!length scale

	integer l,laux

        !$OMP SIMD
        do l=0,nlev
	  laux = nlev - l
          num(l) = numv_gotm(laux,k)
          nuh(l) = nuhv_gotm(laux,k)
          tk(l)  = tken_gotm(laux,k)
          ep(l)  = eps_gotm (laux,k)
          rl(l)  = rls_gotm (laux,k)
        end do

	end

!**************************************************************

      subroutine Yevol(Nmx,dt,h,nuh,difmol,Qsour,Yvar,Yd,      &
     &                 Bcup,Yup,Bcdw,Ydw,Taur)

      implicit none

	integer, intent(in) :: Nmx	!number of levels
	real, intent(in) :: dt		!time step [s]
	real, intent(in) :: h(Nmx)	!level thickness [m]
	real, intent(in) :: nuh(0:Nmx)	!turbulent diffusivity [m**2/s]
	real, intent(in) :: difmol	!molecular diffusivity [m**2/s]
	real, intent(in) :: Qsour(Nmx)	!internal source term
	real, intent(inout) :: Yvar(Nmx)  !variable to diffuse
	real, intent(in) :: Yd(Nmx)	!relaxation value for variable
	integer, intent(in) :: Bcup	!type of boundary condition (upper)
	real, intent(in) :: Yup		!value for boundary condition (upper)
	integer, intent(in) :: Bcdw	!type of boundary condition (lower)
	real, intent(in) :: Ydw		!value for boundary condition (lower)
	real, intent(in) :: Taur	!time scale to use with Yd [s]

! if Taur <= 0	-> do not use Yd
! Bcup/Bcdw :   1 = Neuman condition   2 = Dirichlet condition
! Yup,Ydw   :   value to use for boundary condition
!
! example: Bcup = 1  and Yup = 0  --> no flux condition across surface

!     This subroutine computes the evolution of any 
!     state variable "Y" after Mixing/Advection/Source
!     - with Neuman    Boundary Condition: Bc=1
!     - with Dirichlet Boundary Condition: Bc=2
!     Convention: fluxex are taken positive upward

	integer i
	double precision au(0:Nmx),bu(0:Nmx)
	double precision cu(0:Nmx),du(0:Nmx)
	double precision avh(0:Nmx),Y(0:Nmx)
	double precision cnpar,a,c

      cnpar = 1.      		!Crank Nicholson parameter (implicit)

!
! copy to auxiliary values
!

	 Y(0) = 0.
	 avh(0) = 0.
	 do i=1,Nmx
	   Y(i) = Yvar(i)
	   avh(i) = nuh(i) + difmol
	 end do

! Water column 
! => [a b c].X=[d] where X=[2, ...,i,i+1,...Nmx-1]

         do i=2,Nmx-1
          c    =2*dt*avh(i)  /(h(i)+h(i+1))/h(i) 
          a    =2*dt*avh(i-1)/(h(i)+h(i-1))/h(i)
          cu(i)=-cnpar*c                                 !i+1,n+1
          au(i)=-cnpar*a                                 !i-1,n+1
          bu(i)=1-au(i)-cu(i)                            !i  ,n+1
          du(i)=Y(i)+dt*Qsour(i)      &                  !i  ,n
     &          +(1-cnpar)*(a*Y(i-1)-(a+c)*Y(i)+c*Y(i+1))
         end do

! Surface 
! => [a b /].X=[d] where X=[Nmx-1,Nmx,/]

         if (Bcup.eq.1) then                       !BC Neuman
          a      =2*dt*avh(Nmx-1)/(h(Nmx)+h(Nmx-1))/h(Nmx)
          au(Nmx)=-cnpar*a
          bu(Nmx)=1-au(Nmx)
          du(Nmx)=Y(Nmx)                           &
     &            +dt*(Qsour(Nmx)-Yup/h(Nmx))      &
     &            +(1-cnpar)*a*(Y(Nmx-1)-Y(Nmx))
         else if (Bcup.eq.2) then                    !BC Dirichlet
          au(Nmx)=0.
          bu(Nmx)=1.
          du(Nmx)=Yup
         end if

! Bottom  
! => [/ b c].X=[d] where X=[/,1,2]

         if (Bcdw.eq.1) then                        !BC Neuman              
          c    =2*dt*avh(1)/(h(1)+h(2))/h(1)
          cu(1)=-cnpar*c 
          bu(1)=1-cu(1)
          du(1)=Y(1)                            & 
     &          +dt*(Qsour(1)+Ydw/h(1))         &
     &          +(1-cnpar)*c*(Y(2)-Y(1))
         else if (Bcdw.eq.2) then                    !BC Dirichlet
          cu(1)=0.
          bu(1)=1.
          du(1)=Ydw
         end if
!
! Implicit internal restoring
!
         if ( Taur .gt. 0. .and. Taur .lt. 1.E10 ) then
          do i=1,Nmx
           bu(i)=bu(i)+dt/Taur
           du(i)=du(i)+dt/Taur*Yd(i)
          end do
         end if
!
! Implicit vertical mixing
!

         call Tridiagonal(Nmx,1,Nmx,au,bu,cu,du,Y)

	 do i=1,Nmx
	   Yvar(i) = Y(i)
	 end do

      return
      end

!**************************************************************

      subroutine Tridiagonal(Nmx,fi,lt,au,bu,cu,du,value)
      implicit none

! arguments
      integer, intent(in) :: Nmx
      integer, intent(in) :: fi,lt
      double precision, intent(in) :: au(0:Nmx),bu(0:Nmx)
      double precision, intent(in) :: cu(0:Nmx),du(0:Nmx)
      double precision, intent(out) :: value(0:Nmx)
!
! !DESCRIPTION:
!     Used trough out the program.
!
! !REVISION HISTORY:
!
!  25Nov98   The GOTM developers  Initial code.
!
! !LOCAL VARIABLES:
      double precision ru(0:Nmx),qu(0:Nmx)
      integer i
!

      ru(lt)=au(lt)/bu(lt)
      qu(lt)=du(lt)/bu(lt)

      do i=lt-1,fi+1,-1
         ru(i)=au(i)/(bu(i)-cu(i)*ru(i+1))
         qu(i)=(du(i)-cu(i)*qu(i+1))/(bu(i)-cu(i)*ru(i+1))
      end do

      qu(fi)=(du(fi)-cu(fi)*qu(fi+1))/(bu(fi)-cu(fi)*ru(fi+1))

      value(fi)=qu(fi)
      do i=fi+1,lt
         value(i)=qu(i)-ru(i)*value(i-1)
      end do

      return
      end
!EOC

!**************************************************************

	subroutine setm2n2(nldim,buoyf2,shearf2)

! sets buoyancy and shear frequency
!
! this is done directly for each node
! in rhov is already rho^prime = rho - rho0 (deviation)
!  Discretisation of vertical shear squared according to Burchard (2002)
!  in order to guarantee conservation of kinetic energy when transformed
!  from mean kinetic energy to turbulent kinetic energy.
!
! bug fix in computation of shearf2 -> abs() statements to avoid negative vals

	use mod_ts
	use mod_hydro_print
	use basin, only : nkn,nel,ngr,mbw
	use shympi
	use pkonst
	use mod_info_output

	implicit none

	integer, intent(in) :: nldim
	real, intent(out) :: buoyf2(nldim,nkn)
	real, intent(out) :: shearf2(nldim,nkn)

	logical bdebug
	integer k,l,nlev,flev
	real aux,dh,du,dv,m2,dbuoy
	real h(nldim)
	real cnpar			!numerical "implicitness" parameter
	real n2max,n2
	real nfreq,nperiod
	real array(3)

	integer, save :: iuinfo = 0

	integer kint,kext,iudbg
	integer ipint
 
        aux = -grav / rowass
	cnpar = 1
	n2max = 0.
 
	iudbg = 854 + my_id
	kint = 0
	kext = 2100
	kext = 0
	!kint = ipint(kext)

        do k=1,nkn
	  bdebug = ( k == kint .and. iudbg > 0 )
	  nlev = nldim
          call dep3dnod(k,+1,flev,nlev,h)
	  if( bdebug ) write(iudbg,*) kext,nlev,flev
	  if( bdebug ) write(iudbg,*) h(1:nlev)
          do l=flev,nlev-1
            dh = 0.5 * ( h(l) + h(l+1) )
            dbuoy = aux * ( rhov(l,k) - rhov(l+1,k) )
            n2 = dbuoy / dh
	    n2max = max(n2max,n2)
            buoyf2(l,k) = n2
	    if( bdebug ) write(iudbg,*) l,n2

            du = 0.5*(                                   &
     &       (cnpar*abs((uprv(l+1,k)-uprv(l,k))          &
     &		*(uprv(l+1,k)-upro(l,k)))+                   &
     &       (1.-cnpar)*abs((upro(l+1,k)-upro(l,k))      &
     &		*(upro(l+1,k)-uprv(l,k))))                   &
     &       /dh/h(l)                                    &
     &      +(cnpar*abs((uprv(l+1,k)-uprv(l,k))          &
     &		*(upro(l+1,k)-uprv(l,k)))+                   &
     &       (1.-cnpar)*abs((upro(l+1,k)-upro(l,k))      &
     &		*(uprv(l+1,k)-upro(l,k))))                   &
     &       /dh/h(l+1)                                  &
     &                )

            dv = 0.5*(                                   &
     &       (cnpar*abs((vprv(l+1,k)-vprv(l,k))          &
     &		*(vprv(l+1,k)-vpro(l,k)))+                   &
     &       (1.-cnpar)*abs((vpro(l+1,k)-vpro(l,k))      &
     &		*(vpro(l+1,k)-vprv(l,k))))                   &
     &       /dh/h(l)                                    &
     &      +(cnpar*abs((vprv(l+1,k)-vprv(l,k))          &
     &		*(vpro(l+1,k)-vprv(l,k)))+                   &
     &       (1.-cnpar)*abs((vpro(l+1,k)-vpro(l,k))      &
     &		*(vprv(l+1,k)-vpro(l,k))))                   &
     &       /dh/h(l+1)                                  &
     &                )

            !m2 = du**2 + dv**2
            m2 = du + dv
            shearf2(l,k) = m2
          end do
        end do

	if( .not. binfo ) return

	n2max = shympi_max(n2max)

	nfreq = sqrt(n2max)
	nperiod = 0.
	if( nfreq .gt. 0. ) nperiod = 1. / nfreq
	!if( iuinfo .le. 0 ) call getinfo(iuinfo)
	!if(shympi_is_master()) then
	!  write(iuinfo,*) 'n2max: ',n2max,nfreq,nperiod
	!end if
	array = (/n2max,nfreq,nperiod/)
	call info_output('n2max',' ',3,array,.false.)

	end

!**************************************************************

	subroutine turb_wall_roughness(k,u_taus,z0nk,z0s,z0b)

! surface and bottom roughness lengths at node k, shared by the wall
! boundary conditions of the turbulence closures
!
! surface: wave-derived z0sk if waves are on, else Charnock
! bottom : z0bk, or the nodal momentum-friction roughness z0nk if ireib=6

	use mod_roughness
	use pkonst
	use para

	implicit none

	integer, intent(in) :: k
	double precision, intent(in) :: u_taus	!surface friction velocity [m/s]
	real, intent(in) :: z0nk			!nodal bed roughness (ireib=6)
	double precision, intent(out) :: z0s,z0b	!roughness lengths [m]

	real, parameter :: charnock_val=1400.	!emp. Charnock constant
	real g
	integer, save :: ireib = -1
	logical, save :: bwave = .false.
	logical has_waves
	integer, save :: icall = 0

	if( icall == 0 ) then
	  ireib = nint(getpar('ireib'))
	  bwave = has_waves()
	  icall = 1
	end if

	g = grav

	if ( bwave ) then
	  z0s = z0sk(k)
	else
	  z0s = charnock_val*u_taus**2/g
	end if
	z0s = max(z0s,z0smin)			!GGUZ0

	z0b = z0bk(k)
	! ireib=6: the momentum friction uses czv (the roughness length
	! of each element, from $area, czdef by default); z0bk stays at
	! its initial z0bini unless the fluid-mud option (ireib=9) sets it
	if( ireib == 6 ) z0b = z0nk
	z0b = max(z0bmin,z0b)			!GGUZ0

	end

!**************************************************************

	subroutine model_bottom_z0(z0n)

! roughness length of the momentum friction (czv, ireib=6) on nodes:
! area-weighted mean over the elements around each node, as bnstress does

	use mod_diff_visc_fric, only : czv
	use evgeom
	use basin
	use shympi

	implicit none

	real, intent(out) :: z0n(nkn)

	integer k,ie,ii,ie_mpi
	real aj
	real wsum(nkn)

	z0n = 0.
	wsum = 0.
	do ie_mpi=1,nel
	  ie = ip_sort_elem(ie_mpi)
	  aj = 4. * ev(10,ie)
	  do ii=1,3
	    k = nen3v(ii,ie)
	    z0n(k) = z0n(k) + czv(ie) * aj
	    wsum(k) = wsum(k) + aj
	  end do
	end do
	! partition on nodes: the ghost copies take the owner's sums,
	! as in uvtopr (#230)
	if( shympi_partition_on_elements() ) then
	  call shympi_exchange_and_sum_2d_nodes(z0n)
	  call shympi_exchange_and_sum_2d_nodes(wsum)
	else
	  call shympi_exchange_2d_node(z0n)
	  call shympi_exchange_2d_node(wsum)
	end if
	where( wsum > 0. ) z0n = z0n / wsum

	end

!**************************************************************

	subroutine bnstress(czdef,taub)

! computes bottom stress at nodes
!
! this is evaluated for every element and then averaged for each node
! taub (stress at bottom) is accumulated and weighted by area

	use mod_hydro_vel
	use evgeom
	use levels
	use basin
	use shympi
	use mod_area

	implicit none

	real, intent(in) :: czdef
	real, intent(out) :: taub(nkn)

	integer k,ie,ii,n,nlev,lmin,ie_mpi
	real aj,taubot

!	---------------------------------------------------
!	initialize arrays
!	---------------------------------------------------

        taub = 0.
 
!	---------------------------------------------------
!	accumulate
!	---------------------------------------------------

        do ie_mpi=1,nel

	  ie = ip_sort_elem(ie_mpi)
 
          !call elebase(ie,n,ibase)
	  n = 3
          aj = 4. * ev(10,ie)
	  nlev = ilhv(ie)

          taubot = czdef * ( ulnv(nlev,ie)**2 + vlnv(nlev,ie)**2 )
          do ii=1,n
            k = nen3v(ii,ie)
            taub(k) = taub(k) + taubot * aj
          end do

	end do

!       shympi_elem: exchange taub
!       for area as weight use surface value areakv(lmin,k)
	! partition on nodes: the ghost copies take the owner's sums,
	! as in uvtopr (#230)
	if( shympi_partition_on_elements() ) then
          call shympi_exchange_and_sum_2d_nodes(taub)
	else
	  call shympi_exchange_2d_node(taub)
	end if

!	---------------------------------------------------
!	compute bottom stress
!	---------------------------------------------------

	do k=1,nkn
	  lmin = jlhkv(k)
	  if( areakv(lmin,k) <= 0. ) then
	    write(6,*) 'bnstress: areakv <= 0: ',k,lmin,areakv(lmin,k)
	    flush(6)
	    call shympi_abort_internal('error stop bnstress: (2)')
	  end if
	  taub(k) = taub(k) / areakv(lmin,k)
	end do

	end

!**************************************************************

	subroutine checka(nldim,shearf2,buoyf2,taub)

! checks arrays for nan or other strange values

	use mod_meteo
	use mod_diff_visc_fric
	use mod_hydro_print
	use mod_hydro_vel
	use basin, only : nkn,nel,ngr,mbw

	implicit none

	integer, intent(in) :: nldim
	real, intent(in) :: buoyf2(nldim,nkn)
	real, intent(in) :: shearf2(nldim,nkn)
	real, intent(in) :: taub(nkn)

	call nantest(nkn*nldim,shearf2,'shearf2')
	call nantest(nkn*nldim,buoyf2,'buoyf2')
	call nantest(nkn,taub,'taub')

	call nantest(nkn*(nldim+1),visv,'visv')
	call nantest(nkn*(nldim+1),difv,'difv')

	call nantest(nkn*nldim,uprv,'uprv')
	call nantest(nkn*nldim,vprv,'vprv')
	call nantest(nel*nldim,ulnv,'ulnv')
	call nantest(nel*nldim,vlnv,'vlnv')

	call nantest(nkn,tauxnv,'tauxnv')
	call nantest(nkn,tauynv,'tauynv')
 
	end

!**************************************************************

	subroutine checkb(text)

! checks arrays for strange values

	use mod_meteo
	use mod_ts
	use mod_diff_visc_fric
	use mod_hydro_print
	use mod_hydro_vel
	use mod_hydro
	use levels, only : nlvdi,nlv
	use basin, only : nkn,nel,ngr,mbw

	implicit none

	character*(*), intent(in) :: text

	integer one,three
	real zero,valmax
	real amin,amax

	one = 1
	three = 3
	zero = 0.

	valmax = 5.
	call valtest(one,nkn,-valmax,valmax,znv,text,'znv')
	call valtest(three,nel,-valmax,valmax,zenv,text,'zenv')

	valmax = 10000.
	call valtest(nlvdi+1,nkn,zero,valmax,visv,text,'visv')
	call valtest(nlvdi+1,nkn,zero,valmax,difv,text,'difv')

	valmax = 100.
	call valtest(nlvdi,nkn,-valmax,valmax,rhov,text,'rhov')

	valmax = 3.
	call valtest(nlvdi,nel,-valmax,valmax,ulnv,text,'ulnv')
	call valtest(nlvdi,nel,-valmax,valmax,vlnv,text,'vlnv')

	valmax = 100.
	call valtest(nlvdi,nel,-valmax,valmax,utlnv,text,'utlnv')
	call valtest(nlvdi,nel,-valmax,valmax,vtlnv,text,'vtlnv')

	end

!**************************************************************

	subroutine keps_shell

	use mod_keps
	use mod_layer_thickness
	use mod_ts
	use mod_diff_visc_fric
	use mod_hydro_print
	use levels
	use basin, only : nkn,nel,ngr,mbw
	use pkonst, only : rowass
	use mod_meteo, only : tauxnv,tauynv
	use para

	implicit none

	integer k,lmax,lmin,numOfLev,l
	real rho0,rhoair
	real rhoabs(nlvdi)	!absolute density - keps divides stress by it
	real cd,cb
	real wx,wy
	real ubot,vbot
	real dtreal,dt
	real taus,taub
	double precision u_taus		!surface friction velocity [m/s]
	double precision z0s,z0b	!surface/bottom roughness length [m]
	real z0n(nkn)		!nodal roughness length of the momentum friction

	integer, save :: ireib = -1
	integer, save :: icall = 0

	if( icall .eq. 0 ) then
	  !a k-epsilon state read from the restart file is kept (#304)
	  if( .not. brst_keps ) call keps_init
	  ireib = nint(getpar('ireib'))
	  icall = 1
	end if

	call get_timestep(dtreal)
	dt = dtreal
	rho0 = rowass		!rhov is relative to rowass (see baroclinic)
	rhoair = 1.225
	cd = 2.5e-3		!taus/taub: Dirichlet walls of lmax <= 2 only
	cb = 2.5e-3
	if( ireib == 6 ) call model_bottom_z0(z0n)

	do k=1,nkn

	  lmax = ilhkv(k)
	  lmin = jlhkv(k)
	  numOfLev = lmax-lmin+1
	  ubot = uprv(lmax,k)
	  vbot = vprv(lmax,k)
	  call get_wind(k,wx,wy)
	  taus = rhoair * cd * (wx*wx+wy*wy)
	  taub = rho0 * cb * (ubot*ubot+vbot*vbot)

	  ! rhov is the anomaly rho-rowass (zero without baroclinic, negative
	  ! in fresh water); keps needs absolute density for u*^2 = tau/rho
	  rhoabs(1:numOfLev) = rho0 + rhov(lmin:lmax,k)

	  ! wall roughness lengths for the flux wall conditions, as in
	  ! gotm_shell: u_taus from the model's wind stress (not from cd)
	  u_taus = sqrt( sqrt( tauxnv(k)**2 + tauynv(k)**2 ) )
	  call turb_wall_roughness(k,u_taus,z0n(k),z0s,z0b)

          call keps(numOfLev,dt,rho0 &
     &		,taus,taub &
     &		,hdknv(lmin,k),uprv(lmin,k),vprv(lmin,k) &
     &		,rhoabs,visv(lmin-1,k),difv(lmin-1,k) &
     &		,tken(lmin-1,k),eps(lmin-1,k) &
     &		,real(z0s),real(z0b))

	end do

	end

!**************************************************************

        subroutine keps_init

! initializes arrays for keps routine
!
! on a restart whose k-epsilon state is read (#304) it is called only by
! rst_read_keps, before the read (for rls, which the file does not hold
! and keps does not read); handle_gotm_init and keps_shell then do not
! call it (brst_keps)

	use mod_keps
	use mod_diff_visc_fric
	use levels, only : nlvdi,nlv
	use basin, only : nkn,nel,ngr,mbw

        implicit none

	real kmin,epsmin,lenmin,avumol,avtmol,avsmol
!       parameter(kmin=1.e-10,epsmin=1.e-12,lenmin=0.01)
        parameter(kmin=3.e-6,epsmin=5.e-10,lenmin=0.01)
        parameter(avumol=1.3e-6,avtmol=1.4e-7,avsmol=1.1e-9)

        integer k,l

	do k=1,nkn
          do l=0,nlvdi
            tken(l,k) = kmin
            eps(l,k) = epsmin
            rls(l,k) = lenmin
            visv(l,k) = avumol
            difv(l,k) = avsmol
	  end do
        end do

        end

!**************************************************************
!**************************************************************
! debug routines
!**************************************************************
!**************************************************************

	subroutine write_node_vel_info(iunit,it,k,ndim,depth &
     &			,u_taus,u_taub,z0s,z0b &
     &			,num,nuh,ken,dis,len,nn,ss,hh)

	implicit none

	integer iunit,it,k,ndim
	double precision depth,u_taus,u_taub,z0s,z0b

	double precision hh(0:ndim)
	double precision nn(0:ndim), ss(0:ndim)

	double precision num(0:ndim), nuh(0:ndim)
	double precision ken(0:ndim), dis(0:ndim)
	double precision len(0:ndim)

	integer l

	write(iunit,*) '----------------------------------'
	write(iunit,*) 'time,node,nlev: ',it,k,ndim
	write(iunit,*) 'depth: ',depth
	write(iunit,*) 'u_taus,u_taub: ',u_taus,u_taub
	write(iunit,*) 'z0s,z0b: ',z0s,z0b
	write(iunit,*) 'num:',(num(l),l=0,ndim)
	write(iunit,*) 'nuh:',(nuh(l),l=0,ndim)
	write(iunit,*) 'ken:',(ken(l),l=0,ndim)
	write(iunit,*) 'dis:',(dis(l),l=0,ndim)
	write(iunit,*) 'len:',(len(l),l=0,ndim)
	write(iunit,*) 'nn :',(nn(l),l=0,ndim)
	write(iunit,*) 'ss :',(ss(l),l=0,ndim)
	write(iunit,*) 'hh :',(hh(l),l=0,ndim)

	end

!**************************************************************

	subroutine write_node_bin_info(iunit,it,k,ndim,depth &
     &			,u_taus,u_taub,z0s,z0b &
     &			,num,nuh,ken,dis,len,nn,ss,hh)

	implicit none

	integer iunit,it,k,ndim
	double precision depth,u_taus,u_taub,z0s,z0b

	double precision hh(0:ndim)
	double precision nn(0:ndim), ss(0:ndim)

	double precision num(0:ndim), nuh(0:ndim)
	double precision ken(0:ndim), dis(0:ndim)
	double precision len(0:ndim)

	integer l

	write(iunit) it,k,ndim
	write(iunit) depth
	write(iunit) u_taus,u_taub
	write(iunit) z0s,z0b
	write(iunit) (num(l),l=0,ndim)
	write(iunit) (nuh(l),l=0,ndim)
	write(iunit) (ken(l),l=0,ndim)
	write(iunit) (dis(l),l=0,ndim)
	write(iunit) (len(l),l=0,ndim)
	write(iunit) (nn(l),l=0,ndim)
	write(iunit) (ss(l),l=0,ndim)
	write(iunit) (hh(l),l=0,ndim)

	end

!**************************************************************

        subroutine gotm_debug_write_f(iu,iwhat,k,nlev &
     &			,dt,depth &
     &                  ,u_taus,u_taub,z0s,z0b &
     &                  ,hh,nn,ss,num,nuh,ken,dis,len)

        implicit none

        integer iu,iwhat,k,nlev
        double precision dt,depth
        double precision u_taus,u_taub
        double precision z0s,z0b
        double precision :: hh(0:nlev)
        double precision :: nn(0:nlev), ss(0:nlev)

        double precision :: num(0:nlev), nuh(0:nlev)
        double precision :: ken(0:nlev), dis(0:nlev)
        double precision :: len(0:nlev)

	integer ndim,l,kext
	integer ipext

	ndim = nlev
	kext = ipext(k)

	write(iu,*) iwhat,k,kext,nlev
	write(iu,*) dt,depth
	write(iu,*) u_taus,u_taub
	write(iu,*) z0s,z0b
	write(iu,*) (hh(l),l=0,ndim)
	write(iu,*) (nn(l),l=0,ndim)
	write(iu,*) (ss(l),l=0,ndim)
	write(iu,*) (num(l),l=0,ndim)
	write(iu,*) (nuh(l),l=0,ndim)
	write(iu,*) (ken(l),l=0,ndim)
	write(iu,*) (dis(l),l=0,ndim)
	write(iu,*) (len(l),l=0,ndim)
	flush(iu)

	end

!**************************************************************

        subroutine gotm_debug_write_u(iu,iwhat,k,nlev &
     &			,dt,depth &
     &                  ,u_taus,u_taub,z0s,z0b &
     &                  ,hh,nn,ss,num,nuh,ken,dis,len)

        implicit none

        integer iu,iwhat,k,nlev
        double precision dt,depth
        double precision u_taus,u_taub
        double precision z0s,z0b
        double precision :: hh(0:nlev)
        double precision :: nn(0:nlev), ss(0:nlev)

        double precision :: num(0:nlev), nuh(0:nlev)
        double precision :: ken(0:nlev), dis(0:nlev)
        double precision :: len(0:nlev)

	integer ndim,l,kext
	integer ipext

	ndim = nlev
	kext = ipext(k)

	write(iu) iwhat,k,kext,nlev
	write(iu) dt,depth
	write(iu) u_taus,u_taub
	write(iu) z0s,z0b
	write(iu) (hh(l),l=0,ndim)
	write(iu) (nn(l),l=0,ndim)
	write(iu) (ss(l),l=0,ndim)
	write(iu) (num(l),l=0,ndim)
	write(iu) (nuh(l),l=0,ndim)
	write(iu) (ken(l),l=0,ndim)
	write(iu) (dis(l),l=0,ndim)
	write(iu) (len(l),l=0,ndim)
	flush(iu)

	end

!**************************************************************

        subroutine gotm_debug_read_u(iu,iwhat,k,nlev &
     &			,dt,depth &
     &                  ,u_taus,u_taub,z0s,z0b &
     &                  ,hh,nn,ss,num,nuh,ken,dis,len,ierr)

        use shympi

        implicit none

        integer iu,iwhat,k,nlev,ierr
        double precision dt,depth
        double precision u_taus,u_taub
        double precision z0s,z0b
        double precision :: hh(0:nlev)
        double precision :: nn(0:nlev), ss(0:nlev)

        double precision :: num(0:nlev), nuh(0:nlev)
        double precision :: ken(0:nlev), dis(0:nlev)
        double precision :: len(0:nlev)

	integer ndim

	integer ios

	ndim = nlev
	ierr = 0

	read(iu,iostat=ios) iwhat,k,nlev
	if( ios /= 0 ) then
	  ierr = -1
	  return
	end if
	if( nlev > ndim ) then
	  write(6,*) ndim,nlev
	  flush(6)
	  call shympi_abort_internal('error stop gotm_run_debug: dimensions')
	end if
	read(iu) dt,depth
	read(iu) u_taus,u_taub
	read(iu) z0s,z0b
	read(iu) hh(0:nlev)
	read(iu) nn(0:nlev)
	read(iu) ss(0:nlev)
	read(iu) num(0:nlev)
	read(iu) nuh(0:nlev)
	read(iu) ken(0:nlev)
	read(iu) dis(0:nlev)
	read(iu) len(0:nlev)

	ierr = -1
	end

!**************************************************************


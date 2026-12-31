
!--------------------------------------------------------------------------
!
!    Copyright (C) 2017-2020  Georg Umgiesser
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

! simplified sedimentation module
!
! contents :
!
! subroutine simple_sedi	custom routines
!
! revision log :
!
! 03.02.2017	ggu	old routine copied from subcus.f
! 13.02.2017	ggu	changed VERS_7_5_23
! 31.03.2017	ggu	changed VERS_7_5_24
! 13.04.2017	ggu	changed VERS_7_5_25
! 09.05.2017	ggu	some bugs fixed
! 03.04.2018	ggu	changed VERS_7_5_43
! 31.08.2018	ggu	changed VERS_7_5_49
! 14.02.2019	ggu	changed VERS_7_5_56
! 16.02.2019	ggu	changed VERS_7_5_60
! 20.02.2020	ggu	new routine compute_bottom_flux()
! 24.11.2026	arb	compute_bottom_flux, in_area: owner's values on ghosts (#262)
! 24.11.2026	arb	no more debug file fort.778 (#264)
! 18.12.2026	arb	after a restart conzs and conzh are rebuilt from conza
!
! notes :
!
! in order to run the module set issedi=1 in the STR file, $para section
! output frequency is according to itmcon, idtcon
! files written are with extension .ssed.shy
!
!******************************************************************

!==================================================================
	module simple_sediments
!==================================================================

	implicit none

	integer, private, save :: nkn_ssedi = 0

	real, save, allocatable :: conzs(:)	!bottom sediment [kg]
	real, save, allocatable :: conza(:)	!bottom sediment [kg/m**2]
	real, save, allocatable :: conzh(:)	!bottom sediment [m]
	real, save, allocatable :: sedflux(:)	!sediment flux [kg/m**2/s]
	integer, save, allocatable :: inarea(:)	!0 if area out of basin

!------------------------------------------------------------------
! sediment flux is positive from sediment into water column
!------------------------------------------------------------------

	logical, save :: bssedi = .false.	!is running?
	integer, save :: issedi = 0	!1 -> use module (set in STR file)
	logical, save :: bconza_rst = .false.	!conza read from a restart:
						!conzs, conzh to be rebuilt

	double precision, save :: da_out(5)	!index for output file

!------------------------------------------------------------------
! user defined parameters - please customize
!------------------------------------------------------------------

	logical, save :: bonlys = .true. !only resuspend settled sediments
	integer, save :: iout_area = -1	!area considered outside, -1 for none

	real, save :: wsink = 5.e-4	!sinking velocity [m/s]
	real, save :: rhos = 2500.	!density of sediments [kg/m**3]
	real, save :: tce = 0.1		!critical threshold erosion [N/m**2]
	real, save :: tcd = 0.03	!critical threshold deposition [N/m**2]
	real, save :: eurpar = 1.e-3	!erosion parameter [kg/m**2/s]

!==================================================================
	contains
!==================================================================

	subroutine simple_sediments_init(nkn)

        integer ncs
        integer nkn
        integer nlv
        integer ierr

        if( nkn == nkn_ssedi ) return

        if( nkn_ssedi > 0 ) then
	  deallocate(conzs)
	  deallocate(conza)
	  deallocate(conzh)
	  deallocate(sedflux)
	  deallocate(inarea)
        end if

        nkn_ssedi = nkn

        if( nkn == 0 ) return

	allocate(conzs(nkn),stat=ierr)
	if( ierr /= 0 ) call shympi_abort_internal('error stop simple_sediments_init: allocation failed')
	allocate(conza(nkn),stat=ierr)
	if( ierr /= 0 ) call shympi_abort_internal('error stop simple_sediments_init: allocation failed')
	allocate(conzh(nkn),stat=ierr)
	if( ierr /= 0 ) call shympi_abort_internal('error stop simple_sediments_init: allocation failed')
	allocate(sedflux(nkn),stat=ierr)
	if( ierr /= 0 ) call shympi_abort_internal('error stop simple_sediments_init: allocation failed')
	allocate(inarea(nkn),stat=ierr)
	if( ierr /= 0 ) call shympi_abort_internal('error stop simple_sediments_init: allocation failed')

	conzs = 0.
	conza = 0.
	conzh = 0.
	sedflux = 0.
	inarea = 0

	end subroutine simple_sediments_init

!==================================================================
	end module simple_sediments
!==================================================================

        subroutine simple_sedi

! simplified sedimentation module

	use mod_conz
	use levels
	use basin
	use simple_sediments
	use shympi, only : nkn_global,nkn_unique,ip_int_node		&
     &			,shympi_is_master,shympi_array_reduce

        use para
        implicit none

        integer ie,ii,k,lmax,l,ia
	integer iunit,ierr
	double precision, allocatable :: masspn(:),masssn(:)
        logical bnoret
        real vol,conz,perc,dt,sed,h,r,cnew
        double precision mass,masss
        double precision dtime,dtime0
        real volnode,depnode
	real caux(nlvdi)
	real taubot(nkn)
	real fflux(nkn)
	real dc,f,tau,alpha
	real cmin,cmax
	character*20 aline

	integer iu,id,itmcon,idtcon,itstart
	save iu,id,itmcon,idtcon,itstart

        integer, save :: icall = 0

	if( icall < 0 ) return

!------------------------------------------------------------
! parameters
!------------------------------------------------------------

        bnoret = iout_area >= 0		!set concentrations out of domain to 0

	call get_timestep(dt)
	call get_act_dtime(dtime)
	call get_timeline(dtime,aline)

	if( tce < tcd ) call shympi_abort_internal('error stop simple_sedi: tce < tcd')

!------------------------------------------------------------
! initialization
!------------------------------------------------------------

        if( icall .eq. 0 ) then

          issedi = nint(getpar('issedi'))
          if( issedi .le. 0 ) icall = -1
          if( icall .le. -1 ) return
          icall = 1

          write(6,*) 'initialization of routine sedimt: ',issedi

	  if( iconz /= 1 ) then
	    write(6,*) 'cannot run simple sediment module'
	    write(6,*) 'iconz must be == 1'
	    call shympi_abort_internal('error stop simple_sedi: iconz /= 1')
	  end if

	  call simple_sediments_init(nkn)

	  ! a restart restored the bed mass per area conza (its record holds
	  ! conza only): the bed mass conzs and height conzh follow from it,
	  ! as in the time step below. Not done when the record is read: the
	  ! restart is read before set_area makes the node areas
	  if( bconza_rst ) then
	    call convert_bottom_sediments
	    bconza_rst = .false.
	  end if

	  call get_first_dtime(dtime0)
	  call simple_sedi_init_output
	  call simple_sedi_write_output(dtime0)

	  call in_area(iout_area,inarea)	!sets up array inarea

          icall = 1
	  bssedi = .true.

          write(6,*) 'finished initialization of routine sedimt'
        end if

!------------------------------------------------------------
! is it time ?
!------------------------------------------------------------

        !if( it .lt. itstart ) return

!------------------------------------------------------------
! sinking
!------------------------------------------------------------

	  !call bottom_stress(taubot)
	  call compute_bottom_flux(dt,fflux)

 	  cmax = maxval(cnv)

          do k=1,nkn
	    lmax = ilhkv(k)
	    caux = 0
	    do l=1,lmax-1
              h = depnode(l,k,+1)
              vol = volnode(l,k,+1)
	      r = 0.
	      if( h .gt. 0. ) r = wsink/h
              conz = max(0.,cnv(l,k))
	      cnew = conz * exp(-r*dt)
	      dc = conz - cnew
	      caux(l) = caux(l) - dc
	      caux(l+1) = caux(l+1) + dc
	    end do
            h = depnode(lmax,k,+1)
            vol = volnode(lmax,k,+1)
	    tau = taubot(k)
	    r = dt/h
	    !call bottom_flux(k,tau,cnv(lmax,k),r,alpha,f) !f is sediment flux

	    f = fflux(k)
	    if( bonlys .and. f*dt > conza(k) ) then	!limit erosion
	      f = conza(k) / dt
	    end if

	    sedflux(k) = f
	    dc = f * dt / h
	    caux(lmax) = caux(lmax) + dc
	    cnv(:,k) = cnv(:,k) + caux(:)

	    conzs(k) = conzs(k) - vol*dc	! [kg]
	    conza(k) = conza(k) - h*dc		! [kg/m**2]
	    conzh(k) = conzh(k) - (h*dc)/rhos	! [m]

            !write(6,*) conzs(k),conza(k),conzh(k),f,'simple_sed_b_s'
	    !if( k == 100 ) write(6,*) k,tau,cnv(lmax,k),f,dc
          end do

	cmin = minval(cnv)
	cmax = maxval(cnv)
	!write(6,*) cmin,cmax

	where( cnv < 0. ) cnv = 0.

!------------------------------------------------------------
! total mass
!------------------------------------------------------------

	! (#220) the totals of the whole basin, written once. Every process
	! sums the nodes it owns (k <= nkn_unique; the ghost nodes belong to
	! another process) into a value per node, the values are put at the
	! global internal node number in an array that is zero elsewhere and
	! summed over the processes (each element has one non-zero term, so
	! the sum is exact), and the master adds them in the order of the
	! nodes of a serial run. The info file is opened and written by the
	! master only (getinfo opens it on whichever process calls it).

	allocate(masspn(nkn_global),masssn(nkn_global),stat=ierr)
	if( ierr /= 0 ) call shympi_abort_internal(			&
     &		'error stop simple_sedi: allocation failed')
	masspn = 0.
	masssn = 0.

        do k=1,nkn_unique
            lmax = ilhkv(k)
	    mass = 0.
            do l=1,lmax
              vol = volnode(l,k,+1)
              conz = cnv(l,k)
              mass = mass + vol*conz
            end do
	    masspn(ip_int_node(k)) = mass
	    masssn(ip_int_node(k)) = conzs(k)
        end do

	call shympi_array_reduce('sum',masspn)
	call shympi_array_reduce('sum',masssn)

	if( shympi_is_master() ) then
	  mass = 0.
	  masss = 0.
	  do k=1,nkn_global
	    mass = mass + masspn(k)
	    masss = masss + masssn(k)
	  end do
	  call getinfo(iunit)
          write(iunit,1200) ' sedimt: ',aline,mass,masss,mass+masss
	end if

	deallocate(masspn,masssn)
 1200	format(a,a,4e14.6)

!------------------------------------------------------------
! write accumulated bottom sediments
!------------------------------------------------------------

	call simple_sedi_write_output(dtime)

!------------------------------------------------------------
! no return flow
!------------------------------------------------------------

        if( bnoret ) then
          do k=1,nkn
            if( inarea(k) .eq. 0 ) cnv(:,k) = 0.
          end do
        end if

!------------------------------------------------------------
! end of initialization
!------------------------------------------------------------

        end

!*****************************************************************

	subroutine in_area(iout_area,inarea)

! computes areas that are considered inside basin

	use basin
	use shympi

	implicit none

	integer, intent(in) :: iout_area
	integer, intent(out) :: inarea(nkn)

	integer ie,k,ii,ia

        inarea = 0

        do ie=1,nel
          ia = iarv(ie)
          if( ia .ne. iout_area ) then
              do ii=1,3
                k = nen3v(ii,ie)
                inarea(k) = 1
              end do
          end if
        end do

	! a ghost node sees only the elements its process holds: take the
	! owner's flag, as set_ilhkv does with ilhkv (#262)
	if( shympi_partition_on_elements() ) then
	  call shympi_exchange_2d_nodes_max(inarea)
	else
	  call shympi_exchange_2d_node(inarea)
	end if

	end

!*****************************************************************

	subroutine compute_bottom_flux(dt,fflux)

	use basin
	use levels
	use simple_sediments
	use mod_conz
	use mod_layer_thickness	
	use evgeom
	use shympi

	implicit none

	real, intent(in) :: dt
	real, intent(out) :: fflux(nkn)

	integer k,ia,lmax,ie,ii,ie_mpi
	integer ierr
	real alpha,f,conz
	real area
	real tau,r,h
	real taubot(nkn)
	real aux(nkn)
	integer, save, allocatable :: ie_serial(:)	!elements, serial order

	! the elements in the order of their global internal number
	! (ip_int_elem): a serial run adds them at a node in that order
	! (1 to nel), so the owner of a node adds its ring in the serial
	! order; serially ip_int_elem(ie) = ie and nothing changes (#262);
	! made again if the number of elements changes
	if( allocated(ie_serial) ) then
	  if( size(ie_serial) /= nel ) deallocate(ie_serial)
	end if
	if( .not. allocated(ie_serial) ) then
	  allocate(ie_serial(nel),stat=ierr)
	  if( ierr /= 0 ) then
	    call shympi_abort_internal('compute_bottom_flux: allocation failed')
	  end if
	  call isort(nel,ip_int_elem,ie_serial)
	end if

	call bottom_stress(taubot)
	aux = 0.
	fflux = 0.

	do ie_mpi=1,nel
	  ie = ie_serial(ie_mpi)
	  area = 4.*ev(10,ie)
	  ia = iarv(ie)
	  lmax = ilhv(ie)
	  h = hdenv(lmax,ie)
	  r = dt/h
	  tce = 0.1
	  do ii=1,3
	    k = nen3v(ii,ie)
	    conz = cnv(lmax,k)
	    tau = taubot(k)
	    call bottom_flux(k,tau,conz,r,alpha,f)
	    fflux(k) = fflux(k) + area*f
	    aux(k) = aux(k) + area
	  end do
	end do

	! partition on nodes: the owner of a node holds all its elements and
	! has added them in the serial order, so the ghost copies take its
	! values (as in uvtopr, #230); without the exchange a ghost node kept
	! the mean of the elements its process holds, and its bed sediment and
	! bottom concentration, computed from that flux, were written to the
	! output and restart files (the gather takes the ghost copies too) and
	! fed the next transport step (#262)
	if( shympi_partition_on_elements() ) then
	  call shympi_exchange_and_sum_2d_nodes(fflux)
	  call shympi_exchange_and_sum_2d_nodes(aux)
	else
	  call shympi_exchange_2d_node(fflux)
	  call shympi_exchange_2d_node(aux)
	end if

	where( aux > 0. ) fflux = fflux / aux

	end

!*****************************************************************

	subroutine bottom_flux(k,tau,conz,r,alpha,f)

! computes fluxes between bottom and water column

	use simple_sediments
	use mod_conz

	implicit none

	integer k	!node
	real tau	!bottom stress
	real conz	!concentration in last layer
	real alpha	!flux factor [dimensionless]
	real r		!factor for exponential deposition (dt/h)
	real f		!sediment flux, positive into water column [kg/m**2/s]

	real dc

	if( tau < tcd ) then			!deposition (f negative)
	  alpha = - ( 1. - tau/tcd )
	  dc = conz*(exp(alpha*r*wsink)-1.)
	  f = dc / r
	  !f = alpha * wsink * conz
	else if( tau > tce ) then		!erosion (f positive)
	  alpha = ( tau/tce - 1. )
	  f = alpha * eurpar
	else					!nothing
	  f = 0.
	end if

	end

!*****************************************************************
!*****************************************************************
!*****************************************************************

	subroutine simple_sedi_init_output

! this opens two files, one for bottom sediments (2D), and one for
! concentrations in water column (3D)

	use simple_sediments

	implicit none

	integer, save :: nvar2d = 3
	integer, save :: nvar3d = 1
	integer id
	logical has_output_d

	da_out = 0

        call init_output_d('itmcon','idtcon',da_out)
        if( has_output_d(da_out) ) then
          call shyfem_init_scalar_file('ssed',nvar2d,.true.,id)
          da_out(4) = id
          call shyfem_init_scalar_file('csed',nvar3d,.false.,id)
          da_out(5) = id
        end if

	end

!*****************************************************************

	subroutine simple_sedi_write_output(dtime)

	use levels
	use mod_conz, only: cnv
	use simple_sediments

	implicit none

	double precision dtime

	integer id,idcbase
	logical next_output_d

        if( .not. next_output_d(da_out) ) return

	idcbase = 850

        id = nint(da_out(4))

        call shy_write_scalar_record2d(id,dtime,idcbase+1,conzs) ! [kg]
        call shy_write_scalar_record2d(id,dtime,idcbase+2,conza) ! [kg/m**2]
        call shy_write_scalar_record2d(id,dtime,idcbase+3,conzh) ! [m]
	call shy_sync(id)

        id = nint(da_out(5))

        call shy_write_scalar_record(id,dtime,idcbase,nlvdi,cnv)

	end

!*****************************************************************
!*****************************************************************
!*****************************************************************

	subroutine get_sediment_values(k,flux,conz)

	use levels
	use mod_conz
	use simple_sediments

	implicit none

	integer k	 !node
	real flux	 !sediment flux at node k [kg/m**2/s]
	real conz(nlvdi) !sediment concentration in water column [kg/m**3]

	if( .not. bssedi ) then
	  write(6,*) 'bssedi: ',bssedi
	  call shympi_abort_internal('error stop get_sediment_values: sediments not running')
	end if

	flux = sedflux(k)
	conz(:) = cnv(:,k)

	end

!*****************************************************************

	subroutine convert_bottom_sediments

! converts conza to conzs and conzh: rebuilds the bed mass conzs [kg] and
! the bed height conzh [m] from the bed mass per area conza [kg/m**2]
!
! simple_sedi calls it at its first step after a restart, which restores
! conza only. A time step changes the three by vol*dc, h*dc and h*dc/rhos,
! with h and vol = h*area the depth and volume of the node's bottom layer
! (volnode = depnode*areanode), so from the bed of 0 of a cold start
!	conzs = area*conza	conzh = conza/rhos
! hold at every step, up to the rounding of the sums; area (= vol/h) is
! the area of the bottom layer, areanode(lmax,k), constant in time (made
! by set_area) unless the sediment transport module (isedi) changes the
! depth. The areas are those of this process, ghost nodes included, as in
! the time step.

	use basin
	use levels
	use simple_sediments

	implicit none

	integer k,lmax

	real areanode

        do k=1,nkn
	  lmax = ilhkv(k)
	  conzs(k) = conza(k)*areanode(lmax,k)
	  conzh(k) = conza(k)/rhos
        end do

	end

!*****************************************************************
!*****************************************************************
!*****************************************************************

        subroutine write_restart_ssedi(iunit)

! writes bottom-sediment bed mass to restart file (N25)
!
! uses restart_write_value (not a raw write) so in mpi runs the array
! is gathered to global and written once by the master rank, exactly
! like write_restart_conz/gotm/eco/mercury/bfm in restart.f90

	use mod_restart
	use simple_sediments
        implicit none
        integer iunit
	logical, parameter :: bn = .false.
	call restart_write_value(iunit,bn,conza)
        end

        subroutine skip_restart_ssedi(iunit)
        implicit none
        integer, intent(in) :: iunit
	integer ios
	read(iunit,iostat=ios)
	call rst_check_read(ios,'ssedi')
        end

        subroutine read_restart_ssedi(iunit)

! reads bottom-sediment bed mass from restart file (N25)
!
! simple_sediments_init() is called explicitly because rst_perform_restart
! runs before simple_sedi's own first-call initialization, so conza
! would otherwise still be unallocated at this point (mirrors how
! read_restart_conz calls mod_conz_init before reading)
!
! the record holds conza only; simple_sedi's first step rebuilds the bed
! mass conzs and height conzh from it (convert_bottom_sediments: the node
! areas it needs are made after the restart is read)

	use basin
	use mod_restart
	use simple_sediments
        implicit none
        integer iunit
	logical, parameter :: bn = .false.
	call simple_sediments_init(nkn)
	call restart_read_value(iunit,bn,conza)
	bconza_rst = .true.
        end

!*****************************************************************


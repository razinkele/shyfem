
!--------------------------------------------------------------------------
!
!    Copyright (C) 2007,2009-2012,2014-2019  Georg Umgiesser
!    Copyright (C) 2015  Christian Ferrarin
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

! initialization routines
!
! revision log :
!
! 12.12.2007	ggu	written from scratch
! 11.09.2009	ggu	more checks for initial seeding (linepoint_in_element)
! 11.03.2010	ggu	small bug fix in lagbound_seed_particles() -> init np
! 11.03.2010	ggu	in lgr_init_line() check if at least one line is read
! 23.03.2010	ggu	changed v6.1.1
! 06.10.2011	ggu	in check_elements() initialize iout, icheck (bug)
! 18.10.2011	ggu	changed VERS_6_1_33
! 24.01.2012	ggu	changed VERS_6_1_41
! 16.02.2012	ggu	bug fix reading lines
! 23.12.2014	ggu	changed VERS_7_0_11
! 19.01.2015	ggu	changed VERS_7_1_3
! 23.04.2015	ggu	changed VERS_7_1_8
! 20.05.2015	ccf	give type to released particles
! 17.07.2015	ggu	changed VERS_7_1_80
! 20.07.2015	ggu	changed VERS_7_1_81
! 23.09.2015	ggu	changed VERS_7_2_4
! 16.11.2015	ggu	changed VERS_7_3_14
! 15.02.2016	ggu	handle negative areas (line given clockwise)
! 01.04.2016	ggu	changed VERS_7_5_7
! 31.03.2017	ggu	changed VERS_7_5_24
! 25.10.2018	ggu	changed VERS_7_5_51
! 16.02.2019	ggu	changed VERS_7_5_60
!
!*******************************************************************

	subroutine lgr_init_shell

! manages release of particles

	use para
	implicit none

	character*256 line,traj
	integer npoints

	npoints = nint(getpar('nbdy'))
	if( npoints <= 0 ) return

        call getfnm('lgrlin',line)
        call getfnm('lgrtrj',traj)

        if( traj .ne. ' ' .and. line .ne. ' ') then
          write(*,*)'lgrlin and lgrtrj not allowed'
          call shympi_abort_internal('error stop lgr_init_shell')
        end if

        if( traj .ne. ' ' ) return

        if( line .eq. ' ' ) then      !total lagoon
            call lgr_init_total(npoints)
        else                          !use boundary
            call lgr_init_line(npoints)
        end if

	end

!*******************************************************************

	subroutine lgr_init_total(npoints)

! manages release of particles over whole domain
!
! the area is that of the whole basin also on more than one process
! (lgr_mpi_global_area), so that the grid spacing is the serial one; after
! the release the particles get the ids of a serial run
! (lgr_mpi_assign_ids, on every process)

	use mod_lagrange, only : nbdy
	use mod_lagrange_mpi, only : lgr_mpi_global_area,lgr_mpi_assign_ids

	implicit none

	integer, intent(in) :: npoints

	integer n,nbdy_before
	real tot_area,dxy
	real x(1),y(1)

	call lgr_mpi_global_area(tot_area)
	dxy = sqrt( tot_area / npoints )

	n = -1
	nbdy_before = nbdy
	!call lagbound_seed_particles(dxy,n,x,y)	!should be the same
	call lgr_init_all(dxy)
	call lgr_mpi_assign_ids(nbdy_before)	!ids as in a serial run

	end

!*******************************************************************

	subroutine lgr_init_line(npoints)

! manages release of particles inside polygon(s)
! particles in different polygons have different types
!
! after each polygon the particles get the ids of a serial run
! (lgr_mpi_assign_ids, on every process: every process reads all polygons)

	use mod_lagrange, only : nbdy
	use mod_lagrange_mpi, only : lgr_mpi_assign_ids

	implicit none

	integer, intent(in) :: npoints

	integer ndim
	parameter (ndim=100)

	real x(ndim),y(ndim)

	integer iunit,n,nline,nbdy_before
	real tot_area,dxy
	logical lagbound_read_next

	call lagbound_get_area(tot_area)
	if( tot_area < 0. ) then
	  write(6,*) 'area inside line: ',tot_area
	  call shympi_abort_internal('error stop lgr_init_line: negative area')
	end if
        dxy = sqrt( tot_area / npoints )

	write(6,*) 'lgr_init_line: ',npoints,tot_area,dxy

	call lagbound_open_file(iunit)
	nline = 0
	do while( lagbound_read_next(iunit,ndim,n,x,y) )
	  nline = nline + 1
	  write(6,*) 'new line read: ',nline,n
	  nbdy_before = nbdy
	  call lagbound_seed_particles(dxy,nline,n,x,y)
	  call lgr_mpi_assign_ids(nbdy_before)	!ids as in a serial run
	end do
	call lagbound_close_file(iunit)
	write(6,*) 'total number of lines read: ',nline

	if( nline .eq. 0 ) then
	  write(6,*) 'no line found in file'
	  write(6,*) 'cannot initialize particles'
	  call shympi_abort_internal('error stop lgr_init_line: no line')
	end if

	end

!*******************************************************************

	subroutine lgr_init_traj(dtime)

! manages release of particles at specific time and positions
! particles in different points have different types

        use mod_lagrange

        use para
	implicit none

	double precision, intent(in)	:: dtime

        character*20 			:: line
        integer				:: date,time
	real				:: x,y
	integer				:: iunit,ierr,ierrp
	integer				:: ie,n,i
	integer				:: nbdy0,nout0	!before the release
        double precision, save		:: atime,atime0

        integer, save                   :: icall = 0

	integer, save        		:: npoi,nt
	double precision, allocatable, save	:: dtimet(:)
        real, allocatable, save		:: xt(:),yt(:)
	double precision, save		:: dtlast
        character*256 traj
        integer ifileo

        if( icall == -1 ) return

!---------------------------------------------------------------
! initialization: read file and store time and position
!---------------------------------------------------------------

        if( icall == 0 ) then
          call getfnm('lgrtrj',traj)
          if( traj .eq. ' ' ) icall = -1
          if( icall .eq. -1 ) return

          npoi = nint(getpar('nbdy'))

          nt = 0
          ierr = 0
          iunit=ifileo(0,traj,'form','old')
          do while( ierr .eq. 0 )
            read(iunit,*,iostat=ierr)
            if( ierr /= 0 ) exit
            nt = nt + 1
          end do
          close(iunit)
          allocate(dtimet(nt),stat=ierr)
          if( ierr /= 0 ) call shympi_abort_internal('error stop lgr_init_traj: allocation failed')
          allocate(xt(nt),stat=ierr)
          if( ierr /= 0 ) call shympi_abort_internal('error stop lgr_init_traj: allocation failed')
          allocate(yt(nt),stat=ierr)
          if( ierr /= 0 ) call shympi_abort_internal('error stop lgr_init_traj: allocation failed')

          call get_absolute_ref_time(atime0)
          nt = 0
          ierr = 0
          iunit=ifileo(0,traj,'form','old')
          do while( ierr .eq. 0 )
            read(iunit,*,iostat=ierr) line,x,y
            if( ierr /= 0 ) exit
            nt = nt + 1
            call dts_string2time(line,atime,ierrp)
            dtimet(nt) = atime - atime0
            xt(nt) = x
            yt(nt) = y
          end do
          close(iunit)

          dtlast = dtimet(nt)

          icall = 1
        end if

!---------------------------------------------------------------
! normal call
!---------------------------------------------------------------

        if ( dtime > dtlast ) return

        do i = 1,nt
          if ( dtimet(i) == dtime ) then
            write(6,*) 'release of particles for lagrangian model'
            x = xt(i)
            y = yt(i)
            call find_element(x,y,ie)
            nbdy0 = nbdy
            nout0 = nlgr_outside
            do n = 1,npoi
              call insert_particle_3d(ie,i,0.,x,y)
            end do
            call get_timeline(dtime,line)
            ! a point in no element releases nothing (#247): the count
            if( nlgr_outside > nout0 ) then
              write(6,*) 'particles not released, point outside the'	&
     &			//' mesh: ',nlgr_outside-nout0,'at time: ',line	&
     &			,' x,y: ',x,y
            end if
            write(6,*) 'new particles released: ',nbdy-nbdy0		&
     &			,'at time: ',line
          end if
        end do

        end subroutine lgr_init_traj	

!*******************************************************************
!*******************************************************************
!*******************************************************************

	subroutine lagbound_get_area(arealine)

! computes area of polygon(s)

	implicit none

	real, intent(out) :: arealine

	integer ndim
	parameter (ndim=100)

	real x(ndim),y(ndim)

	logical lagbound_read_next
	logical debug
	integer iunit,n,i
	real area,areatot
	real areapoly

	debug = .false.
	areatot = 0.

	call lagbound_open_file(iunit)

	do while( lagbound_read_next(iunit,ndim,n,x,y) )
	  area = areapoly(n,x,y)
	  if( area < 0. ) area = -area	!in case line is given clockwise
	  areatot = areatot + area
	  if( debug ) then
	    write(6,*) 'new line ',n,area
	    do i=1,n
	      write(6,*) i,x(i),y(i)
	    end do
	  end if
	end do

	call lagbound_close_file(iunit)

	write(6,*) 'total area: ',areatot

	arealine = areatot

	end

!*******************************************************************
!*******************************************************************
!*******************************************************************

	subroutine lagbound_open_file(iunit)

	implicit none

	integer, intent(out) :: iunit
	character*256 line
	integer ifileo

	call getfnm('lgrlin',line)
        iunit=ifileo(0,line,'form','old')

	if( iunit .le. 0 ) call shympi_abort_internal(			&
     &		'error stop open_lagbound_file')

	end

!*******************************************************************

	subroutine lagbound_close_file(iunit)

	implicit none

	integer, intent(in) :: iunit

	close(iunit)

	end

!*******************************************************************

	function lagbound_read_next(iunit,ndim,n,x,y)

! reads polygons from file
!
! the end of the file ends the list; a read error stops the run (every
! process reads the file: an error taken for the end could let processes
! release different polygons and reach different collective calls)

	implicit none

	logical lagbound_read_next
	integer, intent(in) :: iunit
	integer, intent(in) :: ndim
	integer, intent(out) :: n
	real, intent(out) :: x(ndim),y(ndim)

	integer iflag,ios
	real xa,ya
	character(len=256) :: fname
	character(len=256) :: msg

	integer isave,iline
	real xsave,ysave
	save isave,iline,xsave,ysave
	data isave,iline /0,0/

	n = 0
	iflag = 0
	lagbound_read_next = .true.

	if( isave .eq. -1 ) then	!EOF already encountered
	  lagbound_read_next = .false.
	  isave = 0			!next read would succeed
	  iline = 0
	  return
	else if( isave .eq. 1 ) then	!first point already read
	  n = 1
	  x(n) = xsave
	  y(n) = ysave
	end if

	do
	  msg = ' '
	  read(iunit,*,iostat=ios,iomsg=msg) xa,ya,iflag
	  if( ios > 0 ) then		!read error: stop every process
	    fname = ' '
	    inquire(unit=iunit,name=fname)
	    write(6,*) 'lagbound_read_next: read error in file ',trim(fname)
	    write(6,*) 'polygon ',iline+1,', after vertex ',n		&
     &		,', iostat ',ios,': ',trim(msg)
	    call shympi_abort_internal('error stop lagbound_read_next:'	&
     &		//' read error in the release polygon file')
	  else if( ios < 0 ) then	!end of file
	    iflag = 0	!not start of new line
	    exit
	  end if
	  if( iflag .ne. 0 .and. n .gt. 0 ) exit	!not 1.point on 1.line
	  n = n + 1
	  if( n .gt. ndim ) call shympi_abort_internal(			&
     &		'error stop lagbound_read_next: ndim')
	  x(n) = xa
	  y(n) = ya
	end do

	if( iflag .ne. 0 ) then	!start of new line -> save for next call
	  xsave = xa
	  ysave = ya
	  isave = 1
	else			!EOF
	  isave = -1
	end if

	if( n .gt. 1 ) then
	  if( x(1) .eq. x(n) .and. y(1) .eq. y(n) ) n = n - 1	!closed line
	end if

	iline = iline + 1

	if( n .gt. 0 .and. n .lt. 3 ) then
	  write(6,*) 'line has less then 3 vertices: ',iline,n
	  call shympi_abort_internal(					&
     &		'error stop lagbound_read_next: degenerated line')
	else if( n .eq. 0 ) then
	  lagbound_read_next = .false.
	end if

	end

!*******************************************************************
!*******************************************************************
!*******************************************************************

	subroutine lagbound_seed_particles(dxy,iln,n,x,y)

! release in partial area
!
! on more than one process only the main owner of an element releases in
! it, and the centre of the whole domain (n < 0) is that of the whole
! basin (lgr_mpi_global_center)

	use mod_lagrange
	use mod_lagrange_mpi, only : lgr_mpi_global_center
	use basin, only : nkn,nel,ngr,mbw
	use shympi, only : id_elem, my_id

	implicit none

	real, intent(in) :: dxy
	integer, intent(in) :: iln	!line number for particle type
	integer, intent(in) :: n
	real, intent(in) :: x(n),y(n)

	integer ieflag(nel)
	integer ikflag(nkn)

	integer ie,i,j
	integer nin,iin,ifl,np
	integer imin,imax,jmin,jmax
	real xmin,xmax,ymin,ymax
	real x0,y0
	real xp,yp
	real xe(3),ye(3)
	integer nc(-1:1)

	integer intri
	logical inpoly

!-----------------------------------------------------------------
! get central node (x0,y0)
!-----------------------------------------------------------------

	if( n .lt. 0 ) then	!total domain
	  call lgr_mpi_global_center(x0,y0)
	else
	  call xy_center(n,x,y,x0,y0)
	end if

!-----------------------------------------------------------------
! flag elements as internal (1), external (-1) and on border (0)
!-----------------------------------------------------------------

	call check_elements(n,x,y,ieflag,ikflag)

!-----------------------------------------------------------------
! some statistics
!-----------------------------------------------------------------

	do i=-1,1
	  nc(i) = 0
	end do

	do ie=1,nel
	  nin = ieflag(ie)
	  if( nin .lt. -1 .or. nin .gt. 1 ) then
	    call shympi_abort_internal('error stop lagbound_seed_particles')
	  end if
	  nc(nin) = nc(nin) + 1
	end do

	write(6,*) 'lagbound_seed_particles: ',nel,n,nc

!-----------------------------------------------------------------
! loop on elements
!-----------------------------------------------------------------

	np = 0
        do ie=1,nel

	  if( id_elem(1,ie) /= my_id ) cycle  !only release on owned elements

	  ifl = ieflag(ie)
	  if( ifl .ne. -1 ) then

            call xy_and_minmax(ie,xe,ye,xmin,xmax,ymin,ymax)

            imin=(xmin-x0)/dxy + 0
            imax=(xmax-x0)/dxy + 2
            jmin=(ymin-y0)/dxy + 0
            jmax=(ymax-y0)/dxy + 2

            do i=imin,imax
              do j=jmin,jmax
                xp=i*dxy+x0
                yp=j*dxy+y0

                iin=intri(xe,ye,xp,yp)

                if( iin .ne. 0 ) then
		  if( ifl .eq. 1 .or. inpoly(n,x,y,xp,yp) ) then
                    np = np + 1
                    call insert_particle_3d(ie,iln,0.,xp,yp)
		  end if
                end if
              end do
            end do

	  end if
        end do

!-----------------------------------------------------------------
! end of routine
!-----------------------------------------------------------------

        write(6,*) 'lagr_init_all: ',np,' particles inserted'

	end

!*******************************************************************

	subroutine lgr_init_all(dxy)

! release in total area
!
! on more than one process only the main owner of an element releases in
! it, and the grid origin is the centre of the whole basin
! (lgr_mpi_global_center), so that the grid points are the serial ones

	use mod_lagrange_mpi, only : lgr_mpi_global_center
	use basin, only : nkn,nel,ngr,mbw
	use shympi, only : id_elem, my_id

	implicit none

	real, intent(in) :: dxy

	integer ie,i,j
	integer nin,iin
	integer imin,imax,jmin,jmax
	real xmin,xmax,ymin,ymax
	real x0,y0
	real xp,yp
	real xe(3),ye(3)

	integer intri
	integer, parameter :: ity=0	!particle type = 0 everywere

!------------------------------------------------------------------
! compute regular mesh and insert particles
!------------------------------------------------------------------

	nin = 0
	call lgr_mpi_global_center(x0,y0)

	do ie=1,nel
	  if( id_elem(1,ie) /= my_id ) cycle  !only release on owned elements

	  call xy_and_minmax(ie,xe,ye,xmin,xmax,ymin,ymax)

          imin=(xmin-x0)/dxy + 0
          imax=(xmax-x0)/dxy + 2
          jmin=(ymin-y0)/dxy + 0
          jmax=(ymax-y0)/dxy + 2

	  do i=imin,imax
            do j=jmin,jmax
              xp=i*dxy+x0
              yp=j*dxy+y0

              iin=intri(xe,ye,xp,yp)

	      if( iin .ne. 0 ) then
		nin = nin + 1
	  	call insert_particle_3d(ie,ity,0.,xp,yp)
	      end if
	    end do
	  end do

	end do

	write(6,*) 'lagr_init_all: ',nin,' particles inserted'

!------------------------------------------------------------------
! end of routine
!------------------------------------------------------------------

	end

!*******************************************************************


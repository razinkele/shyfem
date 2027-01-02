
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
! 02.01.2027	arb	lgr_read_traj: a trajectory file (lgrtrj) that cannot be
!			read stops the run at start-up (#605)
!
!*******************************************************************

!==================================================================
	module mod_lagrange_traj
!==================================================================

! release points of the trajectory file (lgrtrj), set by lgr_read_traj

	implicit none

	integer, save				:: ntraj = 0	!0: no file
	double precision, allocatable, save	:: dtimet(:)	!time of release
	real, allocatable, save			:: xt(:),yt(:)	!position

!==================================================================
	end module mod_lagrange_traj
!==================================================================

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

	subroutine lgr_read_traj

! reads the trajectory file lgrtrj (called once, at start-up)
!
! one point per line: yyyy-mm-dd[::HH[:MM[:SS]]] x y, or in a run without
! date (date = 0) the time in seconds, an integer; blank lines and text
! after the three values are ignored. Any other line, a file without a point
! and a file that cannot be opened stop the run (#605).

	use mod_lagrange_traj
	use para

	implicit none

	character(len=256) :: traj,msg
	character(len=:), allocatable :: text
	character(len=20) :: line
	character(len=80) :: error
	integer :: iunit,ios,ierr,nlines,n
	real :: x,y
	double precision :: atime,atime0

	call getfnm('lgrtrj',traj)
	if( traj == ' ' ) return

	call get_absolute_ref_time(atime0)

!	-------------------------------------------------------
!	open file and count lines
!	-------------------------------------------------------

	msg = ' '
	open(newunit=iunit,file=traj,form='formatted',status='old'	&
     &		,action='read',iostat=ios,iomsg=msg)
	if( ios /= 0 ) call traj_error(0,'cannot open the file: '//msg)

	nlines = 0
	do
	  call read_text
	  if( ios < 0 ) exit
	  if( ios > 0 ) call traj_error(nlines+1,'read error: '//msg)
	  nlines = nlines + 1
	end do

	allocate(dtimet(nlines),xt(nlines),yt(nlines),stat=ierr)
	if( ierr /= 0 ) call shympi_abort_internal(			&
     &		'error stop lgr_read_traj: allocation failed')

!	-------------------------------------------------------
!	read points
!	-------------------------------------------------------

	rewind(iunit)

	ntraj = 0
	do n=1,nlines
	  call read_text
	  if( ios /= 0 ) call traj_error(n,'read error: '//msg)
	  if( verify(text,' '//char(9)//char(13)) == 0 ) cycle	!blank
	  call parse_point(error)
	  if( error /= ' ' ) call traj_error(n,error)
	  ntraj = ntraj + 1
	  dtimet(ntraj) = atime - atime0
	  xt(ntraj) = x
	  yt(ntraj) = y
	end do

	close(iunit)

	if( ntraj == 0 ) call traj_error(0,'the file has no point')

	contains

!	-------------------------------------------------------

	subroutine read_text

! reads the next line of the file, of any length, into text; sets ios, msg
! (allocates explicitly: SHYFEM is compiled with -fno-realloc-lhs)

	use, intrinsic :: iso_fortran_env, only : iostat_eor

	implicit none

	character(len=256) :: part
	character(len=:), allocatable :: aux
	integer :: nread,nold

	if( allocated(text) ) deallocate(text)
	allocate(character(len=0) :: text,stat=ierr)
	if( ierr /= 0 ) call shympi_abort_internal(			&
     &		'error stop lgr_read_traj: allocation failed')
	do
	  read(iunit,'(a)',advance='no',iostat=ios,iomsg=msg,size=nread) part
	  if( ios /= 0 .and. ios /= iostat_eor ) return
	  nold = len(text)
	  allocate(character(len=nold+nread) :: aux,stat=ierr)
	  if( ierr /= 0 ) call shympi_abort_internal(			&
     &		'error stop lgr_read_traj: allocation failed')
	  aux(1:nold) = text
	  aux(nold+1:) = part(1:nread)
	  call move_alloc(aux,text)
	  if( ios == iostat_eor ) exit
	end do
	ios = 0

	end subroutine read_text

!	-------------------------------------------------------

	subroutine parse_point(error)

! gets atime,x,y from text - error is blank if this is a point

	use, intrinsic :: ieee_arithmetic, only : ieee_is_finite

	implicit none

	character(len=*), intent(out) :: error

	integer :: i,ierr,date,isec
	integer :: year,month,day,hour,min,sec
	double precision :: dx,dy
	double precision, parameter :: dmax = 1.d+30

	do i=1,len(text)
	  if( text(i:i) == char(13) ) text(i:i) = ' '	!end of line of DOS
	end do

	error = 'not a date and two numbers'
	line = ' '
	dx = 2.*dmax		!a value left out (,, or /) is not changed
	dy = 2.*dmax
	read(text,*,iostat=ios) line,dx,dy
	if( ios /= 0 ) return
	if( .not. ieee_is_finite(dx) .or. .not. ieee_is_finite(dy) ) return
	if( abs(dx) > dmax .or. abs(dy) > dmax ) return
	read(text,*,iostat=ios) line,x,y	!in range of single precision
	if( ios /= 0 ) return

	if( atime0 == 0. ) then		!no date in this run: seconds
	  error = ' '
	  if( scan(line,'0123456789') > 0				&
     &			.and. verify(trim(line),'+-0123456789') == 0	&
     &			.and. len_trim(line) <= 10 ) then
	    read(line,'(i10)',iostat=ios) isec
	    atime = isec
	    if( ios == 0 ) return
	  end if
	end if

	error = 'the date is not yyyy-mm-dd::HH:MM:SS'
	call dtsunform(year,month,day,hour,min,sec,line,ierr)
	if( ierr /= 0 ) return

	error = 'this date or time does not exist'
	call packdate(date,year,month,day)
	call check_date_ymd(date,ierr)	!date2j would stop without the line
	if( ierr /= 0 .or. year <= 0 ) return
	if( hour < 0 .or. hour > 24 ) return
	if( min < 0 .or. min > 59 .or. sec < 0 .or. sec > 59 ) return

	call dts_string2time(line,atime,ierr)
	if( ierr /= 0 ) return

	error = ' '

	end subroutine parse_point

!	-------------------------------------------------------

	subroutine traj_error(nline,error)

! writes what is wrong with the file and stops - nline 0: no line to show

	implicit none

	integer, intent(in) :: nline
	character(len=*), intent(in) :: error

	write(6,*) 'trajectory file (lgrtrj): ',trim(traj)
	if( nline > 0 ) then
	  write(6,'(a,i0,a,a)') ' line ',nline,': ',trim(text(1:min(80,len(text))))
	end if
	write(6,*) trim(error)
	write(6,*) 'every line must be: yyyy-mm-dd::HH:MM:SS x y'
	if( atime0 == 0. ) write(6,*) 'or, in this run without date: seconds x y'
	call shympi_abort_internal('error stop lgr_read_traj:'		&
     &		//' cannot use the trajectory file (lgrtrj)')

	end subroutine traj_error

	end subroutine lgr_read_traj

!*******************************************************************

	subroutine lgr_init_traj(dtime,dtstart)

! manages release of particles at specific time and positions
! particles in different points have different types
! the points have been read by lgr_read_traj
!
! a point is released in the first time step at or after its time; the file
! need not be sorted (#636). Points before dtstart are not released.

        use mod_lagrange
        use mod_lagrange_traj

        use para
	implicit none

	double precision, intent(in)	:: dtime	!time of this step
	double precision, intent(in)	:: dtstart	!start of the particles

	double precision, save		:: dtold	!time of the last call
	integer, save			:: icall = 0
	logical				:: bnow
        character*20 			:: line
	real				:: x,y
	integer				:: ie,n,i
	integer				:: nbdy0,nout0	!before the release
	integer				:: npoi

	if( ntraj == 0 ) return

	npoi = nint(getpar('nbdy'))

!---------------------------------------------------------------
! normal call
!---------------------------------------------------------------

        do i = 1,ntraj
          if( icall == 0 ) then
            bnow = dtimet(i) >= dtstart .and. dtimet(i) <= dtime
          else
            bnow = dtimet(i) > dtold .and. dtimet(i) <= dtime
          end if
          if( bnow ) then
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

        icall = 1
        dtold = dtime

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


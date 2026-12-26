
!--------------------------------------------------------------------------
!
!    Copyright (C) 2013-2015,2019  Georg Umgiesser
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

! compares two debug files or writes info on one

! revision log :
!
! 03.06.2020	ggu	newly written based on check_debug.f
! 10.11.2021    ggu     avoid warning for stack size
! 30.03.2022    ggu     ntime was not initialized
! 02.04.2022    ggu     new routine i_info()
! 06.04.2022    ggu     new code for handling double variables
! 07.04.2022    ggu     command line options introduced
! 09.04.2022    ggu     minor changes
! 02.05.2022    ggu     new option -nodiff
! 18.05.2022    ggu     new option -maxdiff
! 05.10.2022    ggu     handle different initial time and header
! 28.03.2023    ggu     code refactorying, new options -summary
! 13.04.2023    ggu     avoid compiler errors for d/i/r_info
! 05.06.2023    ggu     handle exceptions, show records with highest errrors
! 09.06.2023    ggu     handle non existing files
! 21.12.2024    ggu     more functionallity, possible dump of data record
! 26.12.2026    arb     ipv and ipev allocated with zero size before use

! note :
!
! debug_file:
!	debug_time_record
!	debug_time_record
!	...
! debug_time_record
!	dtime
!	debug_data_record
!	debug_data_record
!	...
!	0,0,0
! debug_data_record
!	nh,nv,nt
!	text
!	val(nh*nv)
!
! first debug_time_record is header and has dtime == -1.
!
!**************************************************************************

!==========================================================================
	module mod_shympi_debug
!==========================================================================

	implicit none

	logical, save :: bstop = .true.		!stop on error
	logical, save :: bcheck = .true.	!check for differences

	logical, save :: bsilent = .false.	!be verbose
	logical, save :: bquiet = .false.	!be verbose
	logical, save :: bnodiff = .false.	!do not show differences
	logical, save :: bsummary = .false.	!do only show summary
	logical, save :: bverbose = .false.	!be verbose
	logical, save :: bbalance = .false.	!balance time records
	logical, save :: bskipped = .false.	!-balance skipped time records

	double precision, save :: maxdiff = 0.	!maximum difference for error
	character*256, save :: dump_var = ' '	!name of var to dump

	integer, parameter :: imax = 20		!number of errors shown

	integer :: ifill
	integer :: index(imax)
	double precision :: diffmin
	double precision :: diffs(imax)

	integer, allocatable :: ival1(:),ival2(:)
	real, allocatable :: rval1(:),rval2(:)
	double precision, allocatable :: dval1(:),dval2(:)

	integer, save :: nipv = 0
	integer, save :: nipev = 0

	integer, save :: iu1 = -1	!file unit for file 1
	integer, save :: iu2 = -1	!file unit for file 2

!==========================================================================
	contains
!==========================================================================

	subroutine value_diffs(n,val1,val2,d,nnan)

! d(i) is the difference of val1(i) and val2(i) for the comparison:
! |val1(i)-val2(i)| for two numbers, 0 for two NaN or the same infinity,
! +Infinity for any other pair with a NaN or an infinity (and for two
! numbers whose difference overflows), so a NaN against a number differs
! whatever -maxdiff is (|a-b| > maxdiff is false for a NaN).  d is never
! a NaN: the counts, maxima and the list of the largest differences use
! it as it is.  One call for a whole variable, because gfortran saves
! and restores the floating point state at each call of a procedure that
! uses ieee_arithmetic.

	use ieee_arithmetic, only: ieee_is_finite, ieee_is_nan &
     &				,ieee_value, ieee_positive_inf

	integer, intent(in) :: n
	double precision, intent(in) :: val1(n),val2(n)
	double precision, intent(out) :: d(n)
	integer, intent(out) :: nnan	!pairs with a NaN in both files

	integer i
	double precision dinf

	dinf = ieee_value(dinf,ieee_positive_inf)
	nnan = 0

	do i=1,n
	  if( ieee_is_finite(val1(i)) .and. ieee_is_finite(val2(i)) ) then
	    d(i) = abs(val1(i)-val2(i))
	  else if( ieee_is_nan(val1(i)) .and. ieee_is_nan(val2(i)) ) then
	    d(i) = 0.
	    nnan = nnan + 1
	  else if( val1(i) == val2(i) ) then	!the same infinity
	    d(i) = 0.
	  else
	    d(i) = dinf
	  end if
	end do

	end subroutine value_diffs

!==========================================================================
	end module mod_shympi_debug
!==========================================================================

	program check_shympi_debug

        use clo
	use mod_shympi_debug
	use ieee_exceptions, only: ieee_set_halting_mode &
     &				,ieee_support_halting, ieee_invalid, ieee_overflow

	implicit none

	integer nc,ierr

	! the files can hold any value: a NaN (also a signalling one, which
	! traps when it is converted, compared or written), an infinity, or
	! numbers whose difference overflows; the default build stops on
	! invalid and overflow (-ffpe-trap), so the comparer turns that off
	if( ieee_support_halting(ieee_invalid) ) then
	  call ieee_set_halting_mode(ieee_invalid,.false.)
	end if
	if( ieee_support_halting(ieee_overflow) ) then
	  call ieee_set_halting_mode(ieee_overflow,.false.)
	end if

	ierr = 0

	call check_shympi_debug_init

	nc = clo_number_of_files()

	if( .not. bquiet ) write(6,*) 'running check_shympi_debug...'

	if( nc == 0 ) then
	  call clo_usage
	else if( nc == 1 ) then
	  call read_dbg_file
	else if( nc == 2 ) then
	  call compare_files(ierr)
	else
	  write(6,*) 'nc = ',nc
	  call shympi_abort_internal('error stop check_shympi_debug: wrong number of files')
	end if

	! exit status: 0 no differences, 1 differences found (ierr time
	! records differ), 7 an error found (shympi_abort_internal); a file
	! cut inside a record ends with a runtime error of the read (exit 2)
	! keep the call exit: the end of the program would restore the
	! halting mode of the start, and an invalid or overflow flag raised
	! while comparing (a signalling NaN, a difference that overflows)
	! would then stop it (SIGFPE, exit 136)
	if( ierr > 0 ) then
	  call exit(1)
	else
	  call exit(0)
	end if

	end

!**************************************************************************

	subroutine read_dbg_file

! reads one file and outputs info

        use clo
	use mod_shympi_debug

	implicit none

	integer nc
	integer ntime,nrec
	integer nh,nv,nt,ntot
	integer ios
	double precision dtime
	character*60 name_one,text

	call clo_get_file(1,name_one)

	! on iu1: read_data_record1 (-dump) reads from it
	open(newunit=iu1,file=name_one,status='old',form='unformatted' &
     &		,iostat=ios)

	if( ios /= 0 ) then
	  write(6,*) 'no such file: ',trim(name_one)
	  call shympi_abort_internal('error opening file')
	end if

	if( .not. bquiet ) write(6,*) 'file 1: ',trim(name_one)

	ntime = 0

	do while(.true.)

	  read(iu1,end=9) dtime
	  call write_time_info(dtime)
	  ntime = ntime + 1

	  if( bverbose ) then
	    write(6,*) '       irec          nh          nv' // &
     &			'        type name'
	  end if

	  nrec = 0
	  do while(.true.)
	    read(iu1,end=9) nh,nv,nt
	    if( nt == 0 ) exit
	    nrec = nrec + 1
	    ntot = nh*nv
	    read(iu1,end=9) text
	    if( dump_var == text ) then
              call dump_data_record1(dtime,text,nt,ntot)
	    else
	      read(iu1)
	    end if
	    if( bverbose ) write(6,*) nrec,nh,nv,nt,trim(text)
	  end do
	end do

    9	continue
	if( .not. bsilent ) write(6,*) 'time records read: ',ntime

	end

!**************************************************************************

	subroutine dump_data_record1(dtime,text,nt,ntot)

	use mod_shympi_debug

	implicit none

        INTERFACE
          subroutine allocate_arrays(nsize,ndim &
     &                  ,ival1,ival2,rval1,rval2,dval1,dval2)
          integer nsize,ndim
          integer, allocatable :: ival1(:),ival2(:)
          real, allocatable :: rval1(:),rval2(:)
          double precision, allocatable :: dval1(:),dval2(:)
          END subroutine
        END INTERFACE

	double precision dtime
	character*(*) text
	integer nt,ntot

	integer i,ios
	integer, save :: ndim = 0
	integer, save :: iu = 0		!unit of the dump file
	character*40, save :: dump = 'dump.txt'

	if( ndim == 0 ) then
	  open(newunit=iu,file=dump,status='unknown',form='formatted' &
     &		,iostat=ios)
	  if( ios /= 0 ) then
	    write(6,*) 'error opening file: ',trim(dump)
	    call shympi_abort_internal('error opening file')
	  end if
	end if

	call allocate_arrays(ntot,ndim &
     &			,ival1,ival2,rval1,rval2,dval1,dval2)

	call read_data_record1(nt,ntot)

	write(6,*) 'dumping data record for ',trim(text),' to ',trim(dump)

	write(iu,*) 'time = ',dtime
	write(iu,*) 'var  = ',trim(text)

	if( nt == 1 ) then			!integer
	  do i=1,ntot
	    write(iu,*) i,ival1(i)
	  end do
	else if( nt == 2 ) then			!real
	  do i=1,ntot
	    write(iu,*) i,rval1(i)
	  end do
	else if( nt == 3 ) then			!double
	  do i=1,ntot
	    write(iu,*) i,dval1(i)
	  end do
	else
	  write(6,*) 'cannot handle nt = ',nt
	  call shympi_abort_internal('error stop: nt')
	end if

	end

!**************************************************************************

	subroutine compare_files(idiff_end)

! checks two files written with check_debug from shyfem

	use clo
	use mod_shympi_debug

	implicit none

	INTERFACE 
	  subroutine allocate_arrays(nsize,ndim &
     &			,ival1,ival2,rval1,rval2,dval1,dval2)
	  integer nsize,ndim
	  integer, allocatable :: ival1(:),ival2(:)
	  real, allocatable :: rval1(:),rval2(:)
	  double precision, allocatable :: dval1(:),dval2(:)
	  END subroutine
	END INTERFACE

	INTERFACE 
	  subroutine save_int(n,ival,niv,iv)
	  integer n,niv
	  integer ival(n)
	  integer, allocatable :: iv(:)
	  END subroutine
	END INTERFACE

	INTERFACE 
	  subroutine read_header(iunit,nipv,nipev,ipv,ipev,bipv,bipev)
	  integer iunit
	  integer nipv,nipev
	  integer, allocatable :: ipv(:),ipev(:)
	  logical, intent(out) :: bipv,bipev
	  END subroutine
	END INTERFACE

	INTERFACE 
	  subroutine d_info(nh,nv,val1,val2,ipv,ipev,text)
	  use mod_shympi_debug
	  integer nh,nv
	  double precision val1(nh*nv)
	  double precision val2(nh*nv)
	  integer ipv(nipv),ipev(nipev)
	  !integer ipv(:),ipev(:)
	  character*(*) text
	  END subroutine
	END INTERFACE

	INTERFACE 
	  subroutine r_info(nh,nv,val1,val2,ipv,ipev,text)
	  use mod_shympi_debug
	  integer nh,nv
	  real val1(nh*nv)
	  real val2(nh*nv)
	  integer ipv(nipv),ipev(nipev)
	  !integer ipv(:),ipev(:)
	  character*(*) text
	  END subroutine
	END INTERFACE

	INTERFACE 
	  subroutine i_info(nh,nv,val1,val2,ipv,ipev,text)
	  use mod_shympi_debug
	  integer nh,nv
	  integer val1(nh*nv)
	  integer val2(nh*nv)
	  integer ipv(nipv),ipev(nipev)
	  !integer ipv(:),ipev(:)
	  character*(*) text
	  END subroutine
	END INTERFACE

	integer idiff_end

	integer, save :: ndim = 0

	character*60 name_one,name_two
	character*256 text1,text2,text
	logical bshowdiff,bheader,blcheck
	logical bipv1,bipev1,bipv2,bipev2
	integer nt1,nt2,nt
	integer nh1,nh2,nh
	integer nv1,nv2,nv
	integer nrec,ntot,ntime
	integer i,idiff,idiff_tot,idiff_rec,ntrerr
	integer nnan
	integer nc
	!integer nipv,nipev
	integer ios,ierr
	integer, allocatable :: ipv(:),ipev(:)
	real rdiff
	double precision dtime,dtime1,dtime2
	double precision diff,rdiff_max

	call clo_get_file(1,name_one)
	call clo_get_file(2,name_two)

	open(newunit=iu1,file=name_one,status='old',form='unformatted' &
     &		,iostat=ios)
	if( ios /= 0 ) then
	  write(6,*) 'no such file: ',trim(name_one)
	  call shympi_abort_internal('error opening file 1')
	end if
	open(newunit=iu2,file=name_two,status='old',form='unformatted' &
     &		,iostat=ios)
	if( ios /= 0 ) then
	  write(6,*) 'no such file: ',trim(name_two)
	  call shympi_abort_internal('error opening file 2')
	end if

	if( .not. bquiet ) then
	  write(6,*) 'file 1: ',trim(name_one)
	  write(6,*) 'file 2: ',trim(name_two)
	end if

	idiff_tot = 0
	idiff_rec = 0
	rdiff_max = 0
	ntrerr = 0		!number of time records with error
	ntime = 0
	nipv = 0
	nipev = 0

	! -balance reads the headers (ipv and ipev, which number the nodes
	! and elements in the lists of differences, must be equal), goes back
	! to the start and compares the whole headers as time record 1, as
	! without -balance; then it skips the time records of one file to the
	! first time of the other (at the top of the loop below)
	if( bbalance ) then
	  call read_header(iu1,nipv,nipev,ipv,ipev,bipv1,bipev1)
	  call read_header(iu2,nipv,nipev,ipv,ipev,bipv2,bipev2)
	  if( (bipv1 .neqv. bipv2) .or. (bipev1 .neqv. bipev2) ) then
	    write(6,*) 'ipv, ipev in the header of file 1: ',bipv1,bipev1
	    write(6,*) 'ipv, ipev in the header of file 2: ',bipv2,bipev2
	    call shympi_abort_internal('error stop read_header: ' &
     &		// 'headers are different')
	  end if
	  rewind(iu1)
	  rewind(iu2)
	end if

	! info gets ipv and ipev also when the files hold none: zero size
	! (after read_header, which reads an allocated ipv as already read)
	if( .not. allocated(ipv) ) then
	  allocate(ipv(0),stat=ierr)
	  if( ierr /= 0 ) call shympi_abort_internal('error stop: allocation failed')
	end if
	if( .not. allocated(ipev) ) then
	  allocate(ipev(0),stat=ierr)
	  if( ierr /= 0 ) call shympi_abort_internal('error stop: allocation failed')
	end if

	do while(.true.)

	  if( bbalance .and. ntime == 1 ) call time_balance	!after the headers

	  call read_time_header(dtime,ntime,ierr)
	  if( ierr == -1 ) exit		!both files end here

	  idiff_rec = 0
	  rdiff_max = 0
	  bheader = .true.		!write header for differences

	  nrec = 0
	  do while(.true.)

	    call read_data_header(nh,nv,nt,ntot,nrec,text,ierr)
	    if( ierr == -1 ) then
	      call shympi_abort_internal('error stop check_debug: ' &
     &			// 'a file ends inside a time record')
	    end if
	    if( nt == 0 ) exit		!end of this time record, go to the next

	    call allocate_arrays(ntot,ndim &
     &			,ival1,ival2,rval1,rval2,dval1,dval2)
	    if( ntot .gt. ndim ) goto 97

	    idiff = 0

	    blcheck = bcheck		!local check
	    call handle_exception(text,ntime,blcheck)

	    if( .not. blcheck ) then
	      read(iu1)
	      read(iu2)
	      if( bverbose ) write(6,*) nrec,nh,nv,nt,idiff,trim(text)
	      cycle
	    end if
	
	    bshowdiff = .not. bnodiff

	    call read_data_record2(nt,ntot)

	    if( bcheck ) then
	      call check_val(dtime,nrec,nt,nh,nv,idiff,diff,nnan)
	      bshowdiff = bshowdiff .and. idiff > 0
	      if( nnan > 0 .and. .not. bsilent ) then	!equal, but say so
	        write(6,'(a,a,a,i0,a,i0)') ' NaN in both files: ' &
     &			,trim(text),' in time record ',ntime,', values: ',nnan
	      end if
	    end if

	    if( text == 'ipv' ) call save_int(nh,ival1,nipv,ipv)
	    if( text == 'ipev' ) call save_int(nh,ival1,nipev,ipev)

	    ! the listing only of a variable that differs: -verbose writes the
	    ! line of every variable below, and lists also with -nodiff
	    if( bshowdiff .or. (bverbose .and. idiff > 0) ) then
	      call info(nt,nh,nv,ipv,ipev,text)
	    end if

	    if( bsummary ) then
	      rdiff_max = max(rdiff_max,diff)
	    else if( idiff > 0 .or. bverbose ) then
	      if( bheader ) then
		bheader = .false.
	        write(6,'(a)') '    nrec      nh      nv      nt' // &
     &				'     idiff          max-diff var'
	      end if
	      write(6,2000) nrec,nh,nv,nt,idiff,diff,' ',trim(text)
	    end if
	    idiff_tot = idiff_tot + idiff
	    idiff_rec = idiff_rec + idiff

	  end do

	  if( idiff_rec > 0 ) ntrerr = ntrerr + 1
	  if( bsummary .and. idiff_rec > 0 ) then	!before the stop below
	    write(6,*) '  nerr,maxerr: ',idiff_rec,rdiff_max
	  end if
	  if( bstop .and. idiff_tot > 0 ) exit
	  if( bverbose ) write(6,*) 'nrecs checked: ',nrec
	end do

	close(iu1)
	close(iu2)

	if( .not. bsilent ) then
	  write(6,*) 'time records read: ',ntime &
     &			,'  differences found: ',idiff_tot
	end if

	idiff_end = idiff_tot
	idiff_end = ntrerr

 2000	format(4i8,i10,f18.6,2a)
	return
   99	continue
	write(6,*) 'times: ',dtime1,dtime2
	call shympi_abort_internal('error stop check_debug: time mismatch')
   98	continue
	if( nh1 == 0 .and. nv1 == 0 .and. nt1 == 0 ) then
	  write(6,*) 'file 1 has finished data records for time step'
	  call shympi_abort_internal('error stop check_debug: not enough records')
	end if
	if( nh2 == 0 .and. nv2 == 0 .and. nt2 == 0 ) then
	  write(6,*) 'file 2 has finished data records for time step'
	  call shympi_abort_internal('error stop check_debug: not enough records')
	end if
	write(6,*) 'params nh1/nh2: ',nh1,nh2
	write(6,*) 'params nv1/nv2: ',nv1,nv2
	write(6,*) 'params nt1/nt2: ',nt1,nt2
	call shympi_abort_internal('error stop check_debug: size or type mismatch')
   97	continue
	write(6,*) 'params: ',dtime,nrec,ntot,ndim
	call shympi_abort_internal('error stop check_debug: dimension')
   96	continue
	write(6,*) 'text: ',trim(text1),' - ',trim(text2)
	call shympi_abort_internal('error stop check_debug: text mismatch')
	end

!*******************************************************************
!*******************************************************************
!*******************************************************************

	subroutine read_time_header(dtime,ntime,ierr)

	use mod_shympi_debug
	use iso_fortran_env, only: iostat_end

	implicit none

	double precision, intent(out) :: dtime
	integer, intent(inout) :: ntime
	integer, intent(out) :: ierr

	double precision dtime1,dtime2
	integer ios1,ios2

	  read(iu1,iostat=ios1) dtime1
	  read(iu2,iostat=ios2) dtime2
	  if( ios1 == iostat_end .and. ios2 == iostat_end ) then
	    ierr = -1		!both files end here
	    return
	  end if
	  if( ios1 /= 0 .or. ios2 /= 0 ) then
	    write(6,*) 'time records read: ',ntime &
     &			,'  iostat file 1, 2: ',ios1,ios2
	    if( ios1 == iostat_end ) then
	      call shympi_abort_internal('error stop check_debug: ' &
     &			// 'file 1 has fewer time records than file 2')
	    else if( ios2 == iostat_end ) then
	      call shympi_abort_internal('error stop check_debug: ' &
     &			// 'file 2 has fewer time records than file 1')
	    else
	      call shympi_abort_internal('error stop check_debug: ' &
     &			// 'cannot read the time of a time record')
	    end if
	  end if
	  if( dtime1 .ne. dtime2 ) goto 99
	  dtime = dtime1
	  call write_time_info(dtime)
	  ntime = ntime + 1

	  if( bverbose ) then
	    write(6,*) '       irec          nh          nv' // &
     &			'        type        diff name'
	  end if

	ierr = 0
	return

   99	continue
	write(6,*) 'times: ',dtime1,dtime2
	call shympi_abort_internal('error stop check_debug: time mismatch')
	end

!*******************************************************************

	subroutine write_time_info(dtime)

	use mod_shympi_debug

	implicit none

	double precision, intent(in) :: dtime

	integer, save :: irec = 0

	irec = irec + 1

	if( .not. bquiet ) then
	  write(6,*) 'irec = ',irec,'  time = ',dtime
	end if

	end

!*******************************************************************

	subroutine read_data_header(nh,nv,nt,ntot,nrec,text,ierr)

	use mod_shympi_debug

	implicit none

	integer nh,nv,nt
	integer ntot,nrec
	character*(*) text
	integer ierr

	integer nh1,nv1,nt1
	integer nh2,nv2,nt2
	character*256 text1,text2

	ierr = 0

	    read(iu1,end=9) nh1,nv1,nt1
	    read(iu2,end=9) nh2,nv2,nt2
	    if( nh1 .ne. nh2 ) goto 98
	    if( nv1 .ne. nv2 ) goto 98
	    if( nt1 .ne. nt2 ) goto 98
	    nh = nh1
	    nv = nv1
	    nt = nt1
	    ntot = nh*nv

	    if( nt .eq. 0 ) return	!end of the time record (ierr = 0)
	    nrec = nrec + 1

	    !read(iu1,end=9) text1
	    !read(iu2,end=9) text2
	    read(iu1,end=9) text1
	    read(iu2,end=9) text2
	    if( text1 .ne. text2 ) goto 96
	    text = text1

	return
   9	continue
	ierr = -1
	return
   98	continue
	if( nh1 == 0 .and. nv1 == 0 .and. nt1 == 0 ) then
	  write(6,*) 'file 1 has finished data records for time step'
	  call shympi_abort_internal('error stop check_debug: not enough records')
	end if
	if( nh2 == 0 .and. nv2 == 0 .and. nt2 == 0 ) then
	  write(6,*) 'file 2 has finished data records for time step'
	  call shympi_abort_internal('error stop check_debug: not enough records')
	end if
	write(6,*) 'params nh1/nh2: ',nh1,nh2
	write(6,*) 'params nv1/nv2: ',nv1,nv2
	write(6,*) 'params nt1/nt2: ',nt1,nt2
	call shympi_abort_internal('error stop check_debug: size or type mismatch')
   96	continue
	write(6,*) 'text: ',trim(text1),' - ',trim(text2)
	call shympi_abort_internal('error stop check_debug: text mismatch')
	end

!*******************************************************************

	subroutine read_data_record1(nt,ntot)

	use mod_shympi_debug

	implicit none

	integer nt,ntot

	integer i

	if( nt == 1 ) then			!integer
	  read(iu1) (ival1(i),i=1,ntot)
	else if( nt == 2 ) then			!real
	  read(iu1) (rval1(i),i=1,ntot)
	else if( nt == 3 ) then			!double
	  read(iu1) (dval1(i),i=1,ntot)
	else
	  write(6,*) 'cannot handle nt = ',nt
	  call shympi_abort_internal('error stop: nt')
	end if

	end

!*******************************************************************

	subroutine read_data_record2(nt,ntot)

	use mod_shympi_debug

	implicit none

	integer nt,ntot

	integer i

	if( nt == 1 ) then			!integer
	  read(iu1) (ival1(i),i=1,ntot)
	  read(iu2) (ival2(i),i=1,ntot)
	else if( nt == 2 ) then			!real
	  read(iu1) (rval1(i),i=1,ntot)
	  read(iu2) (rval2(i),i=1,ntot)
	else if( nt == 3 ) then			!double
	  read(iu1) (dval1(i),i=1,ntot)
	  read(iu2) (dval2(i),i=1,ntot)
	else
	  write(6,*) 'cannot handle nt = ',nt
	  call shympi_abort_internal('error stop: nt')
	end if

	end

!*******************************************************************

	subroutine check_val(dtime,nrec,nt,nh,nv,idiff,diff,nnan)

	use mod_shympi_debug

	implicit none

	double precision, intent(in) :: dtime
	integer, intent(in) :: nrec,nt
	integer, intent(in) :: nh,nv
	integer, intent(out) :: idiff		!values that differ (reals: by > maxdiff)
	double precision, intent(out) :: diff	!largest difference
	integer, intent(out) :: nnan		!values with a NaN in both files

	nnan = 0

	if( nt == 1 ) then			!integer
	  call check_ival(dtime,nrec,nh,nv,ival1,ival2,idiff,diff)
	else if( nt == 2 ) then			!real
	  call check_rval(dtime,nrec,nh,nv,rval1,rval2,idiff,diff,nnan)
	else if( nt == 3 ) then			!double
	  call check_dval(dtime,nrec,nh,nv,dval1,dval2,idiff,diff,nnan)
	else
	  write(6,*) 'cannot handle nt = ',nt
	  call shympi_abort_internal('error stop: nt')
	end if

	end

!*******************************************************************

	subroutine info(nt,nh,nv,ipv,ipev,text)

	use mod_shympi_debug

	implicit none

	integer nt
	integer nh,nv
	integer ipv(nipv),ipev(nipev)
	character*(*) text

	if( nt == 1 ) then			!integer
	  call i_info(nh,nv,ival1,ival2,ipv,ipev,text)
	else if( nt == 2 ) then			!real
	  call r_info(nh,nv,rval1,rval2,ipv,ipev,text)
	else if( nt == 3 ) then			!double
	  call d_info(nh,nv,dval1,dval2,ipv,ipev,text)
	else
	  write(6,*) 'cannot handle nt = ',nt
	  call shympi_abort_internal('error stop: nt')
	end if

	end

!*******************************************************************
!*******************************************************************
!*******************************************************************

	subroutine check_dval(dtime,nrec,nh,nv,val1,val2,idiff,diff,nnan)

	use mod_shympi_debug

	implicit none

	double precision, intent(in) :: dtime
	integer, intent(in) :: nrec
	integer, intent(in) :: nh,nv
	double precision, intent(in) :: val1(nh*nv)
	double precision, intent(in) :: val2(nh*nv)
	integer, intent(out) :: idiff		!values that differ by > maxdiff
	double precision, intent(out) :: diff	!largest difference
	integer, intent(out) :: nnan		!values with a NaN in both files

	integer i,k,l,ntot,ierr
	double precision, allocatable :: d(:)

	idiff = 0
	diff = 0.
	ntot = nh*nv

	allocate(d(ntot),stat=ierr)
	if( ierr /= 0 ) call shympi_abort_internal('error stop: allocation failed')
	call value_diffs(ntot,val1,val2,d,nnan)

	do i=1,ntot
	  if( d(i) > maxdiff ) then
	    k = 1 + (i-1)/nv
	    l = 1 + mod(i-1,nv)
	    !if( idiff == 0 ) write(77,*) 'check_dval...'
	    !write(77,*) dtime,nrec,k,l,val1(i),val2(i)
	    idiff = idiff + 1
	    diff = max(diff,d(i))
	  end if
	end do

	end

!*******************************************************************

	subroutine check_rval(dtime,nrec,nh,nv,val1,val2,idiff,diff,nnan)

	use mod_shympi_debug

	implicit none

	double precision, intent(in) :: dtime
	integer, intent(in) :: nrec
	integer, intent(in) :: nh,nv
	real, intent(in) :: val1(nh*nv)
	real, intent(in) :: val2(nh*nv)
	integer, intent(out) :: idiff		!values that differ by > maxdiff
	double precision, intent(out) :: diff	!largest difference
	integer, intent(out) :: nnan		!values with a NaN in both files

	integer i,k,l,ntot,ierr
	double precision, allocatable :: d(:),dv1(:),dv2(:)

	idiff = 0
	diff = 0.
	ntot = nh*nv

	allocate(d(ntot),dv1(ntot),dv2(ntot),stat=ierr)
	if( ierr /= 0 ) call shympi_abort_internal('error stop: allocation failed')
	dv1 = val1			!in double a real difference cannot overflow
	dv2 = val2
	call value_diffs(ntot,dv1,dv2,d,nnan)

	do i=1,ntot
	  if( d(i) > maxdiff ) then
	    k = 1 + (i-1)/nv
	    l = 1 + mod(i-1,nv)
	    !if( idiff == 0 ) write(77,*) 'check_rval...'
	    !write(77,*) dtime,nrec,k,l,val1(i),val2(i)
	    idiff = idiff + 1
	    diff = max(diff,d(i))
	  end if
	end do

	end

!*******************************************************************

	subroutine check_ival(dtime,nrec,nh,nv,val1,val2,idiff,diff)

	implicit none

	double precision dtime
	integer nrec
	integer nh,nv,idiff
	integer val1(nh*nv)
	integer val2(nh*nv)
	double precision diff

	integer i,k,l,ntot

	idiff = 0
	ntot = nh*nv

	do i=1,ntot
	  if( val1(i) .ne. val2(i) ) then
	    k = 1 + (i-1)/nv
	    l = 1 + mod(i-1,nv)
	    !if( idiff == 0 ) write(77,*) 'check_ival...'
	    !write(77,*) dtime,nrec,k,l,val1(i),val2(i)
	    idiff = idiff + 1
	  end if
	end do

	diff = 0.
	if( idiff > 0 ) then
	  diff = maxval(abs(val1-val2))
	end if

	end

!*******************************************************************
!*******************************************************************
!*******************************************************************

	subroutine d_info(nh,nv,val1,val2,ipv,ipev,text)

	use mod_shympi_debug

	implicit none

	integer nh,nv
	double precision val1(nh*nv)
	double precision val2(nh*nv)
	!integer ipv(:),ipev(:)
	integer ipv(nipv),ipev(nipev)
	character*(*) text

	logical belem
	integer i,ih,iv,ierr,j,nnan,istat
	integer ipvv(nh)
	double precision maxdif
	double precision, allocatable :: d(:)
	character*256 textk,texte,text1,text2

	if( nh == size(ipv) ) then
	  belem = .false.
	  ipvv = ipv
	else if( nh == size(ipev) ) then
	  belem = .true.
	  ipvv = ipev
	else
	  write(6,*) nh,size(ipv),size(ipev)
	  call shympi_abort_internal('error stop d_info: unknown nh')
	end if

	textk = '         irec       k       l    kext'
	texte = '         irec      ie       l   ieext'
	text2 = '              val1              val2'
	text1 = textk
	if( belem ) text1 = texte

	write(6,*) 'differences found reading ',trim(text)
	write(6,*) trim(text1) // trim(text2)

	allocate(d(nh*nv),stat=istat)
	if( istat /= 0 ) call shympi_abort_internal('error stop: allocation failed')
	call value_diffs(nh*nv,val1,val2,d,nnan)

	ierr = 0
	maxdif = 0.
	ifill = 0
	do i=1,nh*nv
	  if( d(i) > 0. ) then
	    call insert_diffs(i,d(i))
	    maxdif = max(maxdif,d(i))
	    ierr = ierr + 1
	  end if
	end do

	do j=1,ifill
	  i = index(j)
	  iv = 1 + mod((i-1),nv)
	  ih = 1 + (i-1)/nv
	  write(6,1000) 'diff: ',i,ih,iv,ipvv(ih),val1(i),val2(i)
	end do
	write(6,*) 'maximum difference: ',maxdif

 1000	format(a,4i8,2f18.6)
	end

!*******************************************************************

	subroutine r_info(nh,nv,val1,val2,ipv,ipev,text)

	use mod_shympi_debug

	implicit none

	integer nh,nv
	real val1(nh*nv)
	real val2(nh*nv)
	!integer ipv(:),ipev(:)
	integer ipv(nipv),ipev(nipev)
	character*(*) text

	logical belem
	integer i,ih,iv,ierr,j,nnan,istat
	integer ipvv(nh)
	double precision maxdif
	double precision, allocatable :: d(:),dv1(:),dv2(:)
	character*256 textk,texte,text1,text2

	if( nh == size(ipv) ) then
	  belem = .false.
	  ipvv = ipv
	else if( nh == size(ipev) ) then
	  belem = .true.
	  ipvv = ipev
	else
	  write(6,*) nh,size(ipv),size(ipev)
	  call shympi_abort_internal('error stop r_info: unknown nh')
	end if

	textk = '         irec       k       l    kext'
	texte = '         irec      ie       l   ieext'
	text2 = '              val1              val2'
	text1 = textk
	if( belem ) text1 = texte

	write(6,*) 'differences found reading ',trim(text)
	write(6,*) trim(text1) // trim(text2)

	allocate(d(nh*nv),dv1(nh*nv),dv2(nh*nv),stat=istat)
	if( istat /= 0 ) call shympi_abort_internal('error stop: allocation failed')
	dv1 = val1			!as check_rval
	dv2 = val2
	call value_diffs(nh*nv,dv1,dv2,d,nnan)

	ierr = 0
	maxdif = 0.
	ifill = 0
	do i=1,nh*nv
	  if( d(i) > 0. ) then
	    call insert_diffs(i,d(i))
	    maxdif = max(maxdif,d(i))
	    ierr = ierr + 1
	  end if
	end do

	do j=1,ifill
	  i = index(j)
	  iv = 1 + mod((i-1),nv)
	  ih = 1 + (i-1)/nv
	  write(6,1000) 'diff: ',i,ih,iv,ipvv(ih),val1(i),val2(i)
	end do
	write(6,*) 'maximum difference: ',maxdif

 1000	format(a,4i8,2f18.6)
	end

!*******************************************************************

	subroutine i_info(nh,nv,val1,val2,ipv,ipev,text)

	use mod_shympi_debug

	implicit none

	integer nh,nv
	integer val1(nh*nv)
	integer val2(nh*nv)
	!integer ipv(:),ipev(:)
	integer ipv(nipv),ipev(nipev)
	character*(*) text
	!integer, optional :: iunit

	logical belem
	integer i,ih,iv,iu,ierr
	integer ipvv(nh)
	character*256 textk,texte,text1,text2

	iu = 0
	!if( present(iunit) ) iu = iunit

	if( nh == size(ipv) ) then
	  belem = .false.
	  ipvv = ipv
	else if( nh == size(ipev) ) then
	  belem = .true.
	  ipvv = ipev
	else
	  write(6,*) nh,size(ipv),size(ipev)
	  call shympi_abort_internal('error stop i_info: unknown nh')
	end if

	textk = '         irec       k       l    kext'
	texte = '         irec      ie       l   ieext'
	text2 = '              val1              val2'
	text1 = textk
	if( belem ) text1 = texte

	write(6,*) 'differences found reading ',trim(text)
	write(6,*) trim(text1) // trim(text2)
	if( iu > 0 ) write(iu,*) trim(text1) // trim(text2)

	ierr = 0			!values that differ, listed up to imax
	do i=1,nh*nv
	  iv = 1 + mod((i-1),nv)
	  ih = 1 + (i-1)/nv
	  if( iu > 0 ) then
	    write(iu,1000) 'diff: ',i,ih,iv,ipvv(ih),val1(i),val2(i)
	  else if( val1(i) /= val2(i) ) then
	    ierr = ierr + 1
	    if( imax > 0 .and. ierr > imax ) cycle
	    write(6,1000) 'diff: ',i,ih,iv,ipvv(ih),val1(i),val2(i)
	  end if
	end do

 1000	format(a,4i8,2i18)
 2000	format(4i8,2i18)
	end

!*******************************************************************
!*******************************************************************
!*******************************************************************

	subroutine time_balance

! finds first time record equal in both files

	use mod_shympi_debug, only: iu1,iu2,bskipped

	implicit none

	integer iu,ifile,nrec
	integer ierr,ierr1,ierr2
	double precision dtime,dtime1,dtime2,dtime_high

	call peek_time_record(iu1,dtime1,ierr1)
	call peek_time_record(iu2,dtime2,ierr2)
	if( ierr1 /= 0 .or. ierr2 /= 0 ) goto 99

	if( dtime1 == dtime2 ) then	!same time in initial record
	  write(6,*) 'time_balance: starting time found ',dtime1
	  return
	else if( dtime1 < dtime2 ) then
	  ifile = 1			!skip time records of file 1
	  iu = iu1
	  dtime_high = dtime2
	else
	  ifile = 2
	  iu = iu2
	  dtime_high = dtime1
	end if

	nrec = 0

	do while(.true.)
	  call skip_time_record(iu)
	  call peek_time_record(iu,dtime,ierr)
	  nrec = nrec + 1
	  if( ierr /= 0 ) goto 98
	  if( dtime > dtime_high ) goto 98
	  if( dtime == dtime_high ) exit
	end do

	bskipped = .true.
	write(6,*) 'time_balance: starting time found ',nrec,dtime

	return
   99	continue
	write(6,*) 'cannot read first time record...'
	call shympi_abort_internal('error stop time_balance: first record')
   98	continue
	write(6,*) 'cannot find corresponding time records...'
	write(6,*) ifile,nrec
	write(6,*) dtime1,dtime2
	write(6,*) dtime,dtime_high
	call shympi_abort_internal('error stop time_balance: no corresponding time record')
	end

!*******************************************************************

	subroutine peek_time_record(iunit,dtime,ierr)

	implicit none

	integer iunit
	double precision dtime
	integer ierr

	read(iunit,end=9) dtime
	backspace(iunit)

	ierr = 0
	!write(6,*) ierr,dtime
	return
    9	continue
	ierr = -1
	return
	end

!*******************************************************************

	subroutine skip_time_record(iunit)

	implicit none

	integer iunit

	double precision dtime
	integer nh,nv,nt
	integer nrec

	nrec = 0
	read(iunit) dtime

	do while(.true.)
	    read(iunit) nh,nv,nt
	    if( nt == 0 ) exit
	    nrec = nrec + 1
	    read(iunit)
	    read(iunit)
	end do

	!write(6,*) 'skipping records: ',nrec,dtime

	end

!*******************************************************************

	subroutine read_header(iunit,nipv,nipev,ipv,ipev,bipv,bipev)

! reads the header (time -1) of a file; ipv and ipev are kept from the
! first header read and must be equal in a later one; bipv and bipev say
! whether this header holds them

	implicit none

	integer iunit
	integer nipv,nipev
	integer, allocatable :: ipv(:),ipev(:)
	logical, intent(out) :: bipv,bipev

	integer nrec
	integer nh,nv,nt
	integer ierr
	character*256 text
	double precision dtime
	integer, allocatable :: ival(:)

        INTERFACE
          subroutine save_int(n,ival,niv,iv)
          integer n,niv
          integer ival(n)
          integer, allocatable :: iv(:)
          END subroutine
        END INTERFACE

	nrec = 0
	bipv = .false.
	bipev = .false.
	read(iunit,end=98) dtime
	if( dtime /= -1. ) goto 97

	do while(.true.)
	  read(iunit) nh,nv,nt
	  if( nt == 0 ) exit
	  nrec = nrec + 1
	  read(iunit) text
	  if( nt == 1 ) then
	    if( allocated(ival) ) deallocate(ival)
	    allocate(ival(nh*nv),stat=ierr)
	    if( ierr /= 0 ) call shympi_abort_internal('error stop: allocation failed')
	    read(iunit) ival
	    if( text == 'ipv' ) then
	      bipv = .true.
	      if( allocated(ipv) ) then
		if( size(ival) /= size(ipv) ) goto 99
		if( any(ival/=ipv) ) goto 99
	      else
		call save_int(nh,ival,nipv,ipv)
	      end if
	    end if
	    if( text == 'ipev' ) then
	      bipev = .true.
	      if( allocated(ipev) ) then
		if( size(ival) /= size(ipev) ) goto 99
		if( any(ival/=ipev) ) goto 99
	      else
		call save_int(nh,ival,nipev,ipev)
	      end if
	    end if
	  else
	    read(iunit)
	  end if
	end do

	return
   97	continue
	write(6,*) 'time of the first time record: ',dtime
	call shympi_abort_internal('error stop read_header: ' &
     &		// 'a file does not start with a header (time -1)')
   98	continue
	call shympi_abort_internal('error stop read_header: no header found')
	return
   99	continue
	call shympi_abort_internal('error stop read_header: headers are different')
	end

!*******************************************************************

	subroutine show_extra(what,k,text,nh,nv,ntot,rval1,rval2)

! debug section - normally commented out

	implicit none

	character*(*) what,text
	integer k,nh,nv,ntot
	real rval1(ntot),rval2(ntot)

	integer iu
	integer is,ie,n,i

	iu = 666

	if( what /= text ) return

	write(iu,*) what,k,nh,nv
	is=1+(k-1)*nv
	ie=is+nv-1

	n=0
	do i=is,ie
	  n = n + 1
	  write(iu,*) n,i,rval1(i),rval2(i)
	end do

	end

!*******************************************************************

	subroutine handle_exception(text,ntime,blcheck)

	use mod_shympi_debug, only: bskipped

	implicit none

	character*(*) text
	integer ntime
	logical blcheck

	logical bignore

	if( ntime > 2 ) return		!only do for first data record

	bignore = .false.

	if( trim(text) == 'zov' ) bignore = .true.
	if( trim(text) == 'fxv' ) bignore = .true.
	if( trim(text) == 'fyv' ) bignore = .true.

	! -balance skipped the earlier time records of one file, so the other
	! may be a run read from a restart file: its first time record is
	! written before its first time step, with the old time level equal
	! to the restored new one and the forcing arrays built from it, while
	! the continuous run has there the old level of the step before
	if( bskipped ) then
	  select case( trim(text) )
	  case( 'zeov','hdkov','hdeov','utlov','vtlov','uov','vov','wlov' &
     &		,'rqdsv','rqv','mfluxv' )
	    bignore = .true.
	  end select
	end if

	if( bignore ) then
	  blcheck = .false.
	  write(6,*) 'ignoring ',trim(text),' in time record ',ntime
	end if

	end

!*******************************************************************

	subroutine insert_diffs(i,diff)

	use mod_shympi_debug

	implicit none

	integer i
	double precision diff

	integer jmin,j
	!integer :: ifill
	!integer :: index(imax)
	!double precision :: diffs(imax)

	if( diff == 0 ) return

	if( ifill < imax ) then
	  ifill = ifill + 1
	  diffs(ifill) = diff
	  index(ifill) = i
	  diffmin = minval(diffs(1:ifill))
	else if( diff > diffmin ) then
	  jmin = 0
	  do j=1,imax
	    if( diffs(j) == diffmin ) jmin = j
	  end do
	  if( jmin == 0 ) call shympi_abort_internal('error stop: jmin == 0')
	  diffs(jmin) = diff
	  index(jmin) = i
	  diffmin = minval(diffs)
	end if
	
	end

!*******************************************************************
!*******************************************************************
!*******************************************************************

	subroutine save_int(n,ival,niv,iv)

	implicit none

	integer n,niv
	integer ival(n)
	integer, allocatable :: iv(:)

	integer ierr

	if( allocated(iv) ) deallocate(iv)	!again in each time record
	allocate(iv(n),stat=ierr)
	if( ierr /= 0 ) call shympi_abort_internal('error stop: allocation failed')
	iv = ival
	niv = n

	end

!*******************************************************************

	subroutine allocate_arrays(nsize,ndim &
     &			,ival1,ival2,rval1,rval2,dval1,dval2)

	implicit none

	integer nsize,ndim
	integer, allocatable :: ival1(:),ival2(:)
	real, allocatable :: rval1(:),rval2(:)
	double precision, allocatable :: dval1(:),dval2(:)

	integer ierr

	if( nsize <= ndim ) return

	!write(6,*) 'allocating arrays: ',nsize,ndim

	if( allocated(ival1) ) deallocate(ival1)
	if( allocated(ival2) ) deallocate(ival2)
	if( allocated(rval1) ) deallocate(rval1)
	if( allocated(rval2) ) deallocate(rval2)
	if( allocated(dval1) ) deallocate(dval1)
	if( allocated(dval2) ) deallocate(dval2)

	ndim = nsize

	allocate(ival1(ndim),stat=ierr)
	if( ierr /= 0 ) call shympi_abort_internal('error stop: allocation failed')
	allocate(ival2(ndim),stat=ierr)
	if( ierr /= 0 ) call shympi_abort_internal('error stop: allocation failed')
	allocate(rval1(ndim),stat=ierr)
	if( ierr /= 0 ) call shympi_abort_internal('error stop: allocation failed')
	allocate(rval2(ndim),stat=ierr)
	if( ierr /= 0 ) call shympi_abort_internal('error stop: allocation failed')
	allocate(dval1(ndim),stat=ierr)
	if( ierr /= 0 ) call shympi_abort_internal('error stop: allocation failed')
	allocate(dval2(ndim),stat=ierr)
	if( ierr /= 0 ) call shympi_abort_internal('error stop: allocation failed')

	end

!*******************************************************************

        subroutine check_shympi_debug_init

        use clo
	use mod_shympi_debug
	use ieee_arithmetic, only: ieee_is_finite

        implicit none

	logical baux
        character*256 version

	version = '2.0'

	call clo_init('check_shympi_debug','dbg-file(s)',trim(version))

        call clo_add_info('checks shyfem debug files')

        call clo_add_sep('general options:')
        call clo_add_option('silent',.false.,'be silent')
        call clo_add_option('quiet',.false.,'be quiet')
        call clo_add_option('nodiff',.false.,'do not show differences')
        call clo_add_option('verbose',.false.,'be verbose')
        call clo_add_option('nostop',.false.,'do not stop at error')
        call clo_add_option('summary',.false.,'do only summary')
        call clo_add_option('balance',.false.,'start both files at the' &
     &		// ' same time (skip the earlier records of one; the' &
     &		// ' ends must match)')
        call clo_add_option('maxdiff',0.,'maximum tolerated difference')
        call clo_add_option('dump var',' ','dump var to file')

	call clo_parse_options

        call clo_get_option('silent',bsilent)
        call clo_get_option('quiet',bquiet)
        call clo_get_option('nodiff',bnodiff)
        call clo_get_option('verbose',bverbose)
        call clo_get_option('nostop',baux)
        call clo_get_option('summary',bsummary)
        call clo_get_option('balance',bbalance)
        call clo_get_option('maxdiff',maxdiff)
        call clo_get_option('dump',dump_var)

        if( baux ) bstop = .false.
        if( bsilent ) bquiet = .true.
        if( bquiet ) bverbose = .false.

	! d > maxdiff is false for any d if maxdiff is NaN, and for a NaN
	! against a number (d = Infinity) if maxdiff is Infinity
	if( .not. ieee_is_finite(maxdiff) ) then
	  write(6,*) 'maxdiff = ',maxdiff
	  call shympi_abort_internal('error stop: -maxdiff must be a number')
	end if

        end

!*******************************************************************

	subroutine shympi_abort_internal(message)

! local stub for standalone debug tool - stops with exit status 7

	use mod_error_stop, only: error_stop

	implicit none

	character*(*), intent(in) :: message

	write(6,*) 'ERROR: ',trim(message)
	flush(6)
	call error_stop		!exit 7 (a stop gave exit 0)

	end subroutine shympi_abort_internal
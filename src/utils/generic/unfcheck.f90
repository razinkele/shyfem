!--------------------------------------------------------------------------
!
!    Copyright (C) 2026  SHYFEM Contributors
!
!    This file is part of SHYFEM.
!
!    SHYFEM is free software: you can redistribute it and/or modify
!    it under the terms of the GNU General Public License as published by
!    the Free Software Foundation, either version 3 of the License, or
!    (at your option) any later version.
!
!--------------------------------------------------------------------------

! a look at the first record of a file before an unformatted read
!
! revision log :
!
! 18.12.2026	arb	written: the file type probes never ended on some files
!
! notes :
!
! An unformatted sequential file holds each record as a 4-byte length L,
! the L bytes of the record and L again. A negative length marks a record
! continued in a next subrecord (a record of more than 2 GB). When a file
! of another type starts with 4 bytes that read as a negative integer and
! the continuation is not there, the read of libgfortran (13.3) does not
! return: iostat=, err= and end= never fire, the program runs at 100 %
! CPU. A text file whose 4th byte is not ASCII is such a file: a GRD file
! whose first line is "0 " and a title that starts with a letter outside
! ASCII (in UTF-8 the A with ogonek gives the bytes 30 20 c4 84).
!
! The probes that ask whether a file is of their type call
! unf_first_record_ok before their first unformatted read: basin_test
! (basin.f90), shy_is_shy_file_by_unit and shy_is_lgr_file_by_unit
! (io_shy.f90), ext_check_header (io_ext.f90), flx_check_header
! (io_flx.f90), fem_file_test_formatted and fem_file_write_info
! (femfile.f90).
!
! unf_first_record_ok(file) or unf_first_record_ok(iunit) reads the two
! length fields of the first record with stream access on a unit of its
! own and is false when the first is not positive, the record does not
! fit in the file, or the second differs: the file does not start with an
! unformatted record, it is not of the probe's type. It is true when the
! record is whole, and also when it cannot look (no name for the unit,
! the file cannot be opened, its size is not known): then the probe reads
! as before. The position of the unit iunit does not change (gfortran
! opens a file on a second unit while the first has it open).
! That second open relies on gfortran's default standard (gnu, F2018
! rules): with -std=f2008 it fails (iostat 5004), the check cannot look
! and a probe of a unit could hang as before.
!
!**************************************************************

!==================================================================
	module mod_unf_check
!==================================================================

	use, intrinsic :: iso_fortran_env, only : int32, int64

	implicit none

	private

	public :: unf_first_record_ok

	INTERFACE unf_first_record_ok
	  MODULE PROCEDURE unf_first_record_ok_by_name &
     &			  ,unf_first_record_ok_by_unit
	END INTERFACE

!==================================================================
	contains
!==================================================================

	function unf_first_record_ok_by_name(file)

! false if file surely does not start with a whole unformatted record

	logical unf_first_record_ok_by_name
	character*(*), intent(in) :: file

	integer iu,ios
	integer(int32) lhead,ltail
	integer(int64) fsize

	unf_first_record_ok_by_name = .true.	!cannot look: read as before

	open(newunit=iu,file=file,access='stream',form='unformatted' &
     &		,status='old',action='read',iostat=ios)
	if( ios /= 0 ) return

	inquire(unit=iu,size=fsize)
	if( fsize >= 0 ) then
	  unf_first_record_ok_by_name = .false.
	  read(iu,pos=1,iostat=ios) lhead
	  if( ios == 0 .and. lhead > 0 ) then
	    if( 8_int64 + lhead <= fsize ) then
	      read(iu,pos=5_int64+lhead,iostat=ios) ltail
	      unf_first_record_ok_by_name = ( ios == 0 .and. ltail == lhead )
	    end if
	  end if
	end if

	close(iu)

	end function unf_first_record_ok_by_name

!******************************************************************

	function unf_first_record_ok_by_unit(iunit)

! as unf_first_record_ok_by_name for the file open on unit iunit

	logical unf_first_record_ok_by_unit
	integer, intent(in) :: iunit

	logical bopen,bnamed
	character(len=4096) name

	unf_first_record_ok_by_unit = .true.	!cannot look: read as before

	inquire(unit=iunit,opened=bopen,named=bnamed)
	if( .not. bopen .or. .not. bnamed ) return
	inquire(unit=iunit,name=name)
	if( name == ' ' ) return

	unf_first_record_ok_by_unit = unf_first_record_ok_by_name(trim(name))

	end function unf_first_record_ok_by_unit

!==================================================================
	end module mod_unf_check
!==================================================================


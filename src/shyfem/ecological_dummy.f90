
!--------------------------------------------------------------------------
!
!    Copyright (C) 2008,2011-2012,2014,2016,2018-2019  Georg Umgiesser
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

! ecological dummy module
!
! revision log :
!
! 29.04.2008	ggu	bfm model integrated in main branch
! 18.02.2011	ggu	general framework for ecological model
! 17.02.2012	ggu	changed VERS_6_1_45
! 24.02.2012	ggu	changed VERS_6_1_46
! 19.12.2014	ggu	changed VERS_7_0_10
! 09.09.2016	ggu	changed VERS_7_5_17
! 03.04.2018	ggu	changed VERS_7_5_43
! 16.02.2019	ggu	changed VERS_7_5_60
!
!**************************************************************

        subroutine ecological_module

! general interface to ecological module

        use para
        implicit none

	integer ibfm,ibio

	integer, save :: icall = 0

	if( icall .eq. -1 ) return

        ibfm = nint(getpar('ibfm'))
	ibio = nint(getpar('ibio'))

	ibfm = 0
	if( ibfm .gt. 0 ) then
	  write(6,*) 'BFM module has not been linked'
	  write(6,*) 'ibfm = ',ibfm
	  write(6,*) 'You must enable this feature in Rules.make'
	  call shympi_abort_internal('error stop ecological_module: ibfm')
	end if

	if( ibio .gt. 0 ) then
	  write(6,*) 'No ecological module has been linked'
	  write(6,*) 'ibio = ',ibio
	  write(6,*) 'You must enable this feature in Rules.make'
	  call shympi_abort_internal('error stop ecological_module: ibio')
	end if

	icall = -1

        end

!**************************************************************

        subroutine write_restart_eco(iunit)
        implicit none
	integer iunit
	end
        subroutine skip_restart_eco(iunit)
! ieco > 0 means a real ecological model wrote its records (this dummy
! stops in ecological_module when ibio > 0, so it never writes one). The
! count depends on that model, so they cannot be skipped here -- skipping
! none desyncs every later read (the next "record header" is eco data)
        implicit none
	integer, intent(in) :: iunit
	write(6,*) 'restart file contains ecological model data,'
	write(6,*) 'but this program was built with ECOLOGICAL=NONE'
	write(6,*) 'rebuild with the model that wrote the file'
	call shympi_abort_internal('skip_restart_eco: cannot skip records')
	end
        subroutine read_restart_eco(iunit)
        implicit none
	integer iunit
	call skip_restart_eco(iunit)
	end

	function eco_writes_restart()
! true if write_restart_eco writes the ecological state into the restart
! file. This dummy writes nothing, so the writer stores ieco = 0, and a
! reader does not mark ecological data available (its read and skip
! above still stop when a file says ieco > 0). Each ECOLOGICAL choice
! provides this function: this file (NONE, BFM), weutro.f90 (EUTRO),
! aquabc_II_fem_interface.f90 (AQUABC)
	implicit none
	logical eco_writes_restart
	eco_writes_restart = .false.
	end

!**************************************************************


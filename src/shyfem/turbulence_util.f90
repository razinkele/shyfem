
!--------------------------------------------------------------------------
!
!    Copyright (C) 2015-2016,2019  Georg Umgiesser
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

! revision log :
!
! 10.07.2015	ggu	changed VERS_7_1_50
! 28.04.2016	ggu	changed VERS_7_5_9
! 16.02.2019	ggu	changed VERS_7_5_60
! 21.05.2019	ggu	changed VERS_7_5_62
! 01.04.2021	ggu	name changed to keps
! 26.11.2026	arb	brst_keps, visv_keps_rst, difv_keps_rst: the k-epsilon
!			state of a restart file (#304)

!**************************************************************************

!==================================================================
        module mod_keps
!==================================================================

        implicit none

        integer, private, save  :: nkn_turb = 0
        integer, private, save  :: nlv_turb = 0

        real, allocatable, save :: tken(:,:)       ! turbulent kinetic energy 
        real, allocatable, save :: eps(:,:)        ! dissipation rate
        real, allocatable, save :: rls(:,:)        ! length scale

        ! k-epsilon state read from a restart file (version 20, #304):
        ! brst_keps is true when tken, eps, visv and difv were applied
        ! (rst_read_keps); then keps_init must not overwrite them. visv
        ! and difv are kept here because set_eddy (init_others) sets
        ! visv = vistur and difv = diftur after the read; handle_gotm_init
        ! puts them back.
        logical, save :: brst_keps = .false.
        real, allocatable, save :: visv_keps_rst(:,:)  ! visv of the file
        real, allocatable, save :: difv_keps_rst(:,:)  ! difv of the file

!==================================================================
        contains
!==================================================================

        subroutine mod_keps_init(nkn,nlv)

        integer  :: nkn
        integer  :: nlv
        integer  :: ierr

        if( nkn == nkn_turb .and. nlv == nlv_turb ) return

        if( nkn > 0 .or. nlv > 0 ) then
          if( nkn == 0 .or. nlv == 0 ) then
            write(6,*) 'nkn,nlv: ',nkn,nlv
            call shympi_abort_internal('error stop mod_keps_init: incompatible parms')
          end if
        end if

        if( nkn_turb > 0 ) then
          deallocate(tken)
          deallocate(eps)
          deallocate(rls)
        end if

        nkn_turb = nkn
        nlv_turb = nlv

        if( nkn == 0 ) return

        allocate(tken(0:nlv,nkn),stat=ierr)
        if( ierr /= 0 ) call shympi_abort_internal('error stop mod_keps_init: allocation failed')
        allocate(rls(0:nlv,nkn),stat=ierr)
        if( ierr /= 0 ) call shympi_abort_internal('error stop mod_keps_init: allocation failed')
        allocate(eps(0:nlv,nkn),stat=ierr)
        if( ierr /= 0 ) call shympi_abort_internal('error stop mod_keps_init: allocation failed')

        end subroutine mod_keps_init

!==================================================================
        end module mod_keps
!==================================================================


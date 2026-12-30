
!--------------------------------------------------------------------------
!
!    Copyright (C) 2015-2019  Georg Umgiesser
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
! 17.07.2015	ggu	changed VERS_7_1_52
! 25.05.2016	ggu	changed VERS_7_5_10
! 30.05.2016	ggu	changed VERS_7_5_11
! 12.01.2017	ggu	changed VERS_7_5_21
! 11.07.2017	ggu	changed VERS_7_5_30
! 14.11.2017	ggu	changed VERS_7_5_36
! 17.11.2017	ggu	changed VERS_7_5_37
! 19.04.2018	ggu	changed VERS_7_5_45
! 18.12.2018	ggu	changed VERS_7_5_52
! 21.05.2019	ggu	changed VERS_7_5_62

!==================================================================
	module mod_hydro_plot
!==================================================================

	implicit none

	integer, private, save  :: nkn_hydro_plot = 0
	integer, private, save  :: nel_hydro_plot = 0
	integer, private, save  :: nlv_hydro_plot = 0
	integer, private, save  :: np_hydro_plot = 0
	integer, private, save  :: nx_hydro_plot = 0
	integer, private, save  :: ny_hydro_plot = 0
	integer, private, save  :: nxy_limit = 1000	!0 for no limit

	logical, save :: bminmax = .false.
	logical, save :: berrintp = .false.
	logical, save :: bonelem
	logical, save :: bisreg
	logical, save :: bistrans

	real, save :: hydro_regpar(7) = 0.

	real, allocatable, save :: uvnode(:)	!variable in x on node
	real, allocatable, save :: vvnode(:)	!variable in y on node
	real, allocatable, save :: uvelem(:)	!variable in x on element
	real, allocatable, save :: vvelem(:)	!variable in y on elemen
	real, allocatable, save :: utrans(:)	!transport in x on element
	real, allocatable, save :: vtrans(:)	!transport in y on element
	real, allocatable, save :: uvspeed(:)	!speed on node (aux)
	real, allocatable, save :: uvdir(:)	!direction on node (aux)
	real, allocatable, save :: uvover(:)	!scalar for overlay
	real, allocatable, save :: wsnv(:)

	real, allocatable, save :: ureg(:,:)
	real, allocatable, save :: vreg(:,:)

        real, allocatable, save :: arfvlv(:)
        real, allocatable, save :: hetv(:)
        real, allocatable, save :: parray(:)

        logical, allocatable, save :: bwater(:)
        logical, allocatable, save :: bkwater(:)
        logical, allocatable, save :: bplot(:)	!.false. if iarv(ie) == ianopl
        logical, allocatable, save :: bkplot(:)	!.false. if iarv(ie) == ianopl

        real, allocatable, save :: fvlv(:,:)
        real, allocatable, save :: wauxv(:,:)
        real, allocatable, save :: het3v(:,:)
        real, allocatable, save :: p3(:,:)

!==================================================================
	contains
!==================================================================

	subroutine mod_hydro_plot_init(nkn,nel,nlv,np)
	use mod_error_stop, only: tool_error_stop => error_stop

	integer nkn,nel,nlv,np
	integer ierr

        if( nkn == nkn_hydro_plot .and. nel == nel_hydro_plot .and. &
     &          nlv == nlv_hydro_plot .and. np == np_hydro_plot ) return

        if( nel > 0 .or. nkn > 0 .or. nlv > 0 .or. np > 0 ) then
          if( nel == 0 .or. nkn == 0 .or. nlv == 0 .or. np == 0 ) then
            write(6,*) 'nel,nkn,nlv,np: ',nel,nkn,nlv,np
            call tool_error_stop('mod_hydro_plot_init','incompatible params')
          end if
        end if

        if( nkn_hydro_plot > 0 ) then
          deallocate(uvnode)
          deallocate(vvnode)
          deallocate(uvelem)
          deallocate(vvelem)
          deallocate(utrans)
          deallocate(vtrans)
          deallocate(uvspeed)
          deallocate(uvdir)
          deallocate(uvover)
          deallocate(wsnv)

          deallocate(arfvlv)
          deallocate(hetv)
          deallocate(parray)
          deallocate(bwater)
          deallocate(bkwater)
          deallocate(bplot)
          deallocate(bkplot)

          deallocate(fvlv)
          deallocate(wauxv)
          deallocate(het3v)
          deallocate(p3)
        end if

        nel_hydro_plot = nel
        nkn_hydro_plot = nkn
        nlv_hydro_plot = nlv
        np_hydro_plot = np

	if( nkn == 0 ) return

        allocate(uvnode(nkn),stat=ierr)
        if( ierr /= 0 ) call tool_error_stop('mod_hydro_plot_init','allocation failed')
        allocate(vvnode(nkn),stat=ierr)
        if( ierr /= 0 ) call tool_error_stop('mod_hydro_plot_init','allocation failed')
        allocate(uvelem(nel),stat=ierr)
        if( ierr /= 0 ) call tool_error_stop('mod_hydro_plot_init','allocation failed')
        allocate(vvelem(nel),stat=ierr)
        if( ierr /= 0 ) call tool_error_stop('mod_hydro_plot_init','allocation failed')
        allocate(utrans(nel),stat=ierr)
        if( ierr /= 0 ) call tool_error_stop('mod_hydro_plot_init','allocation failed')
        allocate(vtrans(nel),stat=ierr)
        if( ierr /= 0 ) call tool_error_stop('mod_hydro_plot_init','allocation failed')
        allocate(uvspeed(nkn),stat=ierr)
        if( ierr /= 0 ) call tool_error_stop('mod_hydro_plot_init','allocation failed')
        allocate(uvdir(nkn),stat=ierr)
        if( ierr /= 0 ) call tool_error_stop('mod_hydro_plot_init','allocation failed')
        allocate(uvover(nkn),stat=ierr)
        if( ierr /= 0 ) call tool_error_stop('mod_hydro_plot_init','allocation failed')
        allocate(wsnv(nkn),stat=ierr)
        if( ierr /= 0 ) call tool_error_stop('mod_hydro_plot_init','allocation failed')

        allocate(arfvlv(nkn),stat=ierr)
        if( ierr /= 0 ) call tool_error_stop('mod_hydro_plot_init','allocation failed')
        allocate(hetv(nel),stat=ierr)
        if( ierr /= 0 ) call tool_error_stop('mod_hydro_plot_init','allocation failed')
        allocate(parray(np),stat=ierr)
        if( ierr /= 0 ) call tool_error_stop('mod_hydro_plot_init','allocation failed')
        allocate(bwater(nel),stat=ierr)
        if( ierr /= 0 ) call tool_error_stop('mod_hydro_plot_init','allocation failed')
        allocate(bkwater(nkn),stat=ierr)
        if( ierr /= 0 ) call tool_error_stop('mod_hydro_plot_init','allocation failed')
        allocate(bplot(nel),stat=ierr)
        if( ierr /= 0 ) call tool_error_stop('mod_hydro_plot_init','allocation failed')
        allocate(bkplot(nkn),stat=ierr)
        if( ierr /= 0 ) call tool_error_stop('mod_hydro_plot_init','allocation failed')

        allocate(fvlv(nlv,nkn),stat=ierr)
        if( ierr /= 0 ) call tool_error_stop('mod_hydro_plot_init','allocation failed')
        allocate(wauxv(0:nlv,nkn),stat=ierr)
        if( ierr /= 0 ) call tool_error_stop('mod_hydro_plot_init','allocation failed')
        allocate(het3v(nlv,nel),stat=ierr)
        if( ierr /= 0 ) call tool_error_stop('mod_hydro_plot_init','allocation failed')
        allocate(p3(nlv,np),stat=ierr)
        if( ierr /= 0 ) call tool_error_stop('mod_hydro_plot_init','allocation failed')

	end subroutine mod_hydro_plot_init

!******************************************************************

	subroutine mod_hydro_plot_regular_init(nx,ny)
	use mod_error_stop, only: tool_error_stop => error_stop

	integer nx,ny
	integer ierr

        if( nx == nx_hydro_plot .and. ny == ny_hydro_plot ) return

        if( nx > 0 .or. ny > 0 ) then
          if( nx == 0 .or. ny == 0 ) then
            write(6,*) 'nx,ny: ',nx,ny
	    call tool_error_stop('mod_hydro_plot_regular_init','incompatible params')
          end if
        end if

	if( nxy_limit > 0 .and. max(nx,ny) > nxy_limit ) then
	  write(6,*) 'nx,ny,nxy_limit: ',nx,ny,nxy_limit
	  write(6,*) 'limiting size of regular grid'
	  nx = min(nx,nxy_limit)
	  ny = min(ny,nxy_limit)
	end if

        if( nx_hydro_plot > 0 ) then
          deallocate(ureg)
          deallocate(vreg)
	end if

        nx_hydro_plot = nx
        ny_hydro_plot = ny

	if( nx == 0 ) return

        allocate(ureg(nx,ny),stat=ierr)
        if( ierr /= 0 ) call tool_error_stop('mod_hydro_plot_regular_init','allocation failed')
        allocate(vreg(nx,ny),stat=ierr)
        if( ierr /= 0 ) call tool_error_stop('mod_hydro_plot_regular_init','allocation failed')
	
	end subroutine mod_hydro_plot_regular_init

!******************************************************************

	subroutine mod_hydro_set_regpar(regpar)

	real regpar(7)

	hydro_regpar = regpar

	end subroutine mod_hydro_set_regpar

!******************************************************************

	subroutine mod_hydro_get_regpar(regpar)

	real regpar(7)

	regpar = hydro_regpar

	end subroutine mod_hydro_get_regpar

!==================================================================
	end module mod_hydro_plot
!==================================================================


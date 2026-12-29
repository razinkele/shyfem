
!--------------------------------------------------------------------------
!
!    Copyright (C) 1998-1999,2001,2003,2007-2008,2010  Georg Umgiesser
!    Copyright (C) 2015-2020  Georg Umgiesser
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
! 18.11.1998	ggu	check dimensions with dimnos
! 06.04.1999	ggu	some cosmetic changes
! 03.12.2001	ggu	some extra output -> place of min/max
! 09.12.2003	ggu	check for NaN introduced
! 07.03.2007	ggu	easier call
! 08.11.2008	ggu	do not compute min/max in non-existing layers
! 07.12.2010	ggu	write statistics on depth distribution (depth_stats)
! 06.05.2015	ggu	noselab started
! 05.06.2015	ggu	many more features added
! 10.09.2015	ggu	std and rms for averaging implemented
! 11.09.2015	ggu	write in gis format
! 23.09.2015	ggu	handle more than one file (look for itstart)
! 16.10.2015	ggu	started shyelab
! 19.02.2016	ggu	changed VERS_7_5_2
! 28.04.2016	ggu	changed VERS_7_5_9
! 25.05.2016	ggu	changed VERS_7_5_10
! 30.05.2016	ggu	changed VERS_7_5_11
! 07.06.2016	ggu	changed VERS_7_5_12
! 10.06.2016	ggu	shydiff included
! 14.06.2016	ggu	changed VERS_7_5_14
! 17.06.2016	ggu	changed VERS_7_5_15
! 27.06.2016	ggu	changed VERS_7_5_16
! 08.09.2016	ggu	custom dates, map_influence
! 05.10.2016	ggu	changed VERS_7_5_19
! 13.02.2017	ggu	changed VERS_7_5_23
! 31.03.2017	ggu	changed VERS_7_5_24
! 11.05.2017	ggu	use catmode to concatenate files
! 11.07.2017	ggu	changed VERS_7_5_30
! 05.10.2017	ggu	implement silent option
! 07.10.2017	ggu	new names for -split option of hydro file
! 04.11.2017	ggu	changed VERS_7_5_34
! 14.11.2017	ggu	changed VERS_7_5_36
! 24.01.2018	ggu	changed VERS_7_5_41
! 22.02.2018	ggu	changed VERS_7_5_42
! 03.04.2018	ggu	changed VERS_7_5_43
! 11.05.2018	ggu	call shympi_init later (after basin)
! 06.07.2018	ggu	changed VERS_7_5_48
! 31.08.2018	ggu	changed VERS_7_5_49
! 25.10.2018	ggu	changed VERS_7_5_51
! 14.02.2019	ggu	changed VERS_7_5_56
! 16.02.2019	ggu	changed VERS_7_5_60
! 13.03.2019	ggu	changed VERS_7_5_61
! 21.05.2019	ggu	changed VERS_7_5_62
! 22.07.2019    ggu     new routines for handling time step check
! 28.01.2020    ggu     new code for vorticity
! 13.06.2020    ggu     use standard routines to set depth
! 21.12.2022    ggu     new options -rmin,-rmax,-rfreq implemented
! 10.03.2023    ggu     map renamed to influencemap
! 28.04.2023    ggu     update function calls for belem
! 07.06.2023    ggu     array simpar introduced
! 20.07.2023    lrp     new paramter nzadapt
! 29.09.2023    ggu     new atime0out for correct concatenating of files
! 17.10.2024    ggu     for shy_make_basin_aver() allow for percentile
! 01.04.2025    ggu     better error message
! 07.12.2026    arb     -smooth is refused for values on elements (#372)
! 18.12.2026    arb     -diff: a record more in one file and a pair of
!                       records with different times are differences;
!                       with a window the records each file gives to
!                       the elaboration are compared; a record that
!                       cannot be read (also a header without its
!                       values) stops it (exit 7)
!
!**************************************************************

	subroutine shyelab1

	use clo
	use elabutil
	use elabtime
	use shyfile
	use shyutil
	use custom_dates
	use shy_extract

        use basin
        use mod_depth
        use evgeom
        use levels
        use shympi
        use mod_error_stop, only: tool_error_stop => error_stop

	implicit none

	real, allocatable :: cv2(:)
	real, allocatable :: cv3(:,:)
	real, allocatable :: cv3all(:,:,:)
	real, allocatable :: cv3diff(:,:,:)

	integer, allocatable :: idims(:,:)
	integer, allocatable :: ivars(:)
	character*80, allocatable :: strings(:)
	integer, allocatable :: il(:)

	real, allocatable :: znv(:)
	real, allocatable :: uprv(:,:)
	real, allocatable :: vprv(:,:)
	real, allocatable :: sv(:,:)
	real, allocatable :: dv(:,:)

	logical bhydro,bscalar,belem
	logical blastrecord,bforce,btskip
	logical bdiffend,bwindow,bfound,bheada
	integer nwrite,nwtime,nread,nelab,nrec,nin,nold,ndiff
	integer datetime_diff(2)
	integer nbrec,nbraw
	double precision dbold,dblast,adlast,dbcat
	integer nvers
	integer nvar,npr
	integer ierr
	integer date,time
	integer it
	integer ivar,iaux
	integer iv,j,l,k,lmax,node
	integer ip
	integer ifile,ftype,ftype_out
	integer id,idout,iddiff
	integer n,m,nndim,nn
	integer naccum
	integer nzadapt
	character*256 title,name,file
	character*256 basnam,simnam
	character*20 aline,dline
	real rnull
	real cmin,cmax,cmed,cstd,atot,vtot
	real simpar(3),rzmov
	double precision dtime,dtstart,dtnew,ddtime
	double precision datime
	double precision atfirst,atlast
	double precision atime,atstart,atnew,atold,atime0out

 	real, parameter :: pthresh = 30.
 	real, parameter :: cthresh = 0.1
 	!real, parameter :: cthresh = 20.
 	!real, parameter :: cthresh = 0.

	integer iapini,i
	integer ifem_open_file
	logical concat_cycle_a

!--------------------------------------------------------------
! initialize everything
!--------------------------------------------------------------

	nread=0
	nelab=0
	nrec=0
	ndiff = 0
	bdiffend = .false.
	nbrec = 0
	nbraw = 0
	dbold = 0.
	dbcat = 0.
	dblast = 0.
	adlast = 0.
	rnull=0.
	rnull=-1.
	bopen = .false.
	bzeta = .false.		!file has zeta information
	ifile = 0
	id = 0
	bforce = .false.

	!--------------------------------------------------------------
	! set command line parameters
	!--------------------------------------------------------------

	call elabutil_init('SHY','shyelab')

	!call shympi_init(.false.)

        call populate_strings

	!--------------------------------------------------------------
	! open input files
	!--------------------------------------------------------------

	call open_new_file(ifile,id,atstart)	!atstart=-1 if no new file
	if( bverb ) call shy_write_filename(id)
	if( atstart /= -1 ) then
	  call dts_format_abs_time(atstart,aline)
	  if( .not. bsilent ) then
	    write(6,*) 'initial date for next file: ',aline
	  end if
	end if

	if( bdiff ) then
	  if( .not. clo_exist_file(ifile+1) ) goto 66
	  if( clo_exist_file(ifile+2) ) goto 66
	  call open_next_file(ifile+1,id,iddiff)
	  call shy_get_date(iddiff,datetime_diff(1),datetime_diff(2))
	  atstart = -1
	end if

	!--------------------------------------------------------------
	! set up params and modules
	!--------------------------------------------------------------

	call shy_get_params(id,nkn,nel,npr,nlv,nvar)
        call shy_get_simpar(id,simpar)
	call shy_get_ftype(id,ftype)

	if( .not. bquiet ) call shy_info(id)

        call basin_init(nkn,nel)
        call levels_init(nkn,nel,nlv)
        call mod_depth_init(nkn,nel)
	call basin_set_read_basin(.true.)
	call shy_copy_basin_from_shy(id)
	call shy_copy_levels_from_shy(id)

	call shy_proj

	!call test_internal_numbering(id)

	call shympi_init(.false.)		!call after basin has been read
	call shympi_set_hlv(nlv,hlv)

	call ev_set_verbose(.not.bquiet)
        !call ev_init(nel)
	call set_ev

	if( .not. bquiet ) call bas_info
	!if( bverb ) write(6,*) 'hlv: ',nlv,hlv

	!--------------------------------------------------------------
	! set dimensions and allocate arrays
	!--------------------------------------------------------------

	bhydro = ftype == 1
	bscalar = ftype == 2

	if( bhydro ) then		!OUS
	  if( nvar /= 4 ) goto 71
	  nndim = 3*nel
	  allocate(il(nel),stat=ierr)
	  if( ierr /= 0 ) call tool_error_stop('shyelab1','allocation failed')
	  il = ilhv
	else if( bscalar ) then		!NOS
	  nndim = nkn
	  allocate(il(nkn),stat=ierr)
	  if( ierr /= 0 ) call tool_error_stop('shyelab1','allocation failed')
	  il = ilhkv
	else
	  goto 76	!relax later
	end if

        call shy_check_nvar(id,nvar)

	allocate(ieflag(nel),stat=ierr)
	if( ierr /= 0 ) call tool_error_stop('shyelab1','allocation failed')
	allocate(ikflag(nkn),stat=ierr)
	if( ierr /= 0 ) call tool_error_stop('shyelab1','allocation failed')
	allocate(cv2(nndim),stat=ierr)
	if( ierr /= 0 ) call tool_error_stop('shyelab1','allocation failed')
	allocate(cv3(nlv,nndim),stat=ierr)
	if( ierr /= 0 ) call tool_error_stop('shyelab1','allocation failed')
	allocate(cv3all(nlv,nndim,0:nvar),stat=ierr)
	if( ierr /= 0 ) call tool_error_stop('shyelab1','allocation failed')
	allocate(idims(4,nvar),stat=ierr)
	if( ierr /= 0 ) call tool_error_stop('shyelab1','allocation failed')
        allocate(ivars(nvar),strings(nvar),stat=ierr)
        if( ierr /= 0 ) call tool_error_stop('shyelab1','allocation failed')
	allocate(znv(nkn),uprv(nlv,nkn),vprv(nlv,nkn),stat=ierr)
	if( ierr /= 0 ) call tool_error_stop('shyelab1','allocation failed')
	allocate(sv(nlv,nkn),dv(nlv,nkn),stat=ierr)
	if( ierr /= 0 ) call tool_error_stop('shyelab1','allocation failed')
	if( bdiff ) then
	  allocate(cv3diff(nlv,nndim,0:nvar),stat=ierr)
	  if( ierr /= 0 ) call tool_error_stop('shyelab1','allocation failed')
	else
	  allocate(cv3diff(1,1,0:1),stat=ierr)
	  if( ierr /= 0 ) call tool_error_stop('shyelab1','allocation failed')
	end if

	!--------------------------------------------------------------
	! set up aux arrays, sigma/z info and depth values
	!--------------------------------------------------------------

	call shyutil_init(nkn,nel,nlv)

	call init_sigma_info(nlv,hlv)
	nzadapt = nint(simpar(3))
	call init_rzmov_info(nlv,nzadapt,hlv,rzmov)

	call shy_make_area
	!call shy_check_area
	!call outfile_make_depth(nkn,nel,nen3v,hm3v,hev,hkv)
	call make_hev
	call make_hkv

	!--------------------------------------------------------------
	! write info to terminal
	!--------------------------------------------------------------

	call shy_peek_record(id,dtime,iaux,iaux,iaux,iaux,ierr)
	if( ierr > 0 ) goto 99
	if( ierr < 0 ) goto 98
        call shy_get_string_descriptions(id,nvar,ivars,strings)

	if( bverb ) call depth_stats(nkn,nlvdi,ilhkv)

	if( .not. bquiet ) then
	  call shy_print_descriptions(nvar,ivars,strings)
	end if

	if( binfo ) return

	if( bsmooth .and. nndim /= nkn ) then
	  write(6,*) 'the file has values on elements (a hydro file)'
	  write(6,*) 'smoothing is for values on nodes'
	  write(6,*) 'use -split first and smooth the files it writes'
	  call tool_error_stop('shyelab1','smooth needs values on nodes')
	end if

	!--------------------------------------------------------------
	! setup node handling
	!--------------------------------------------------------------

	call initialize_nodes	!single node output
	call initialize_extract(sextract)	!initialize extracting records

	!--------------------------------------------------------------
	! time averaging
	!--------------------------------------------------------------

	call elabutil_set_averaging(nvar)	!sets btrans and avermode
	call elabutil_check_options		!see if b2d and btrans

	if( btrans ) then
	  call shyutil_init_accum(avermode,nlvdi,nndim,nvar,istep)
	  ! -averdir counts the records of each direction class in dir
	  if( avermode == 8 ) then
	    call shyutil_init_dir(nlvdi,nndim,nvar,istep)
	  end if
	else
	  call shyutil_init_accum(avermode,1,1,1,1)
	end if

	!--------------------------------------------------------------
	! initialize volume
	!--------------------------------------------------------------

	shy_zeta = 0.
	call shy_make_volume

	!--------------------------------------------------------------
	! time handling
	!--------------------------------------------------------------

	call shy_get_date(id,date,time)
	call elabtime_date_and_time(date,time)
	atime0out = atime00
	call elabtime_set_minmax(stmin,stmax)
	call elabtime_set_inclusive(binclusive)
	
	!--------------------------------------------------------------
	! read single areas if defined
	!--------------------------------------------------------------

        call handle_area

	!--------------------------------------------------------------
	! open output file
	!--------------------------------------------------------------

	boutput = boutput .or. btrans

	! -2d of a hydro file of more than one layer is averaged only into
	! a shy file: the other formats are written from the 3D hydro
	! record (fem and gis wrote all layers, nc crashed)
	if( b2d .and. ftype == 1 .and. nlv > 1 ) then
	  if( outformat /= 'shy' .and. outformat /= 'native' ) then
	    write(6,*) '-2d of a hydro file of more than one layer' &
     &			,' is written only as shy, not as: ',trim(outformat)
	    write(6,*) 'use -2d -out, then -outformat ',trim(outformat) &
     &			,' out.shy'
	    call tool_error_stop('shyelab1','2d hydro output format')
	  end if
	end if

	! -sumvar and -influencemap work on the variables of a file of
	! concentrations: of a hydro file they wrote its hydro record (fem,
	! gis, nc) or a shy file of one variable that shyelab cannot read
	if( ftype == 1 .and. ( bsumvar .or. binfluencemap ) ) then
	  if( bsumvar ) then
	    write(6,*) '-sumvar sums the variables of a file of' &
     &			,' concentrations, not of a hydro file'
	    call tool_error_stop('shyelab1','sumvar of a hydro file')
	  else
	    write(6,*) '-influencemap maps the variables of a file of' &
     &			,' concentrations, not of a hydro file'
	    call tool_error_stop('shyelab1','influencemap of a hydro file')
	  end if
	end if

	! the sum of -sumvar is written only as shy: the other formats
	! called the writers of a hydro record (nc failed, fem and gis
	! ended with a floating point exception)
	if( bsumvar ) then
	  if( outformat /= 'shy' .and. outformat /= 'native' ) then
	    write(6,*) '-sumvar is written only as shy, not as: ' &
     &			,trim(outformat)
	    write(6,*) 'use -sumvar -out, then -outformat ' &
     &			,trim(outformat),' out.shy'
	    call tool_error_stop('shyelab1','sumvar output format')
	  end if
	end if

	! -averdir of a hydro file is written only as shy: the other
	! formats write the hydro record, not the classes (an empty file,
	! or with -freq the record at the end of each period)
	if( avermode == 8 .and. ftype == 1 ) then
	  if( outformat /= 'shy' .and. outformat /= 'native' ) then
	    write(6,*) '-averdir of a hydro file is written only as shy,' &
     &			,' not as: ',trim(outformat)
	    write(6,*) 'use -averdir -out, then -outformat ' &
     &			,trim(outformat),' out.shy'
	    call tool_error_stop('shyelab1','averdir hydro output format')
	  end if
	end if

	! the other time averages of a hydro file (-aver, -sum, -min, -max,
	! -std, -rms, -threshold) are written only as shy too: the hydro
	! writers of the other formats take the record as read, and the
	! averages after the last record are never written (nc had only
	! fill values, fem was empty, gis had no record; #531)
	if( btrans .and. avermode /= 8 .and. ftype == 1 ) then
	  if( outformat /= 'shy' .and. outformat /= 'native' ) then
	    write(6,*) 'a time average of a hydro file is written only' &
     &			,' as shy, not as: ',trim(outformat)
	    write(6,*) 'use the same options with -out, then' &
     &			,' -outformat ',trim(outformat),' out.shy'
	    if( regstring /= ' ' ) write(6,*) 'with -reg: give -reg' &
     &			,' to the second' &
     &			,' step, not to -out (a shy file is not regular)'
	    call tool_error_stop('shyelab1','hydro average output format')
	  end if
	end if

	ftype_out = ftype
	if( bsumvar ) then
	  call shyelab_init_output(id,idout,ftype,1,(/10/))
	else if( binfluencemap ) then
	  call shyelab_init_output(id,idout,ftype,1,(/75/))
	else if( bvorticity ) then
	  if( ftype /= 1 ) goto 70
	  if( outformat /= 'shy' .and. outformat /= 'native' ) then
	    write(6,*) 'vorticity output not supported for format: ' &
     &				,trim(outformat)
	    write(6,*) 'use -outformat shy (or native) for vorticity'
	    call tool_error_stop('shyelab1','vorticity output format')
	  end if
	  ftype_out = 2
	  call shyelab_init_output(id,idout,ftype_out,1,(/19/))
	else
	  call shyelab_init_output(id,idout,ftype,nvar,ivars)
	end if

!--------------------------------------------------------------
! loop on data
!--------------------------------------------------------------

	dtime = 0.
	call shy_peek_record(id,dtime,iaux,iaux,iaux,iaux,ierr)
	if( bdiff .and. ierr > 0 ) then
	  write(6,*) 'cannot read record in first file'
	  call tool_error_stop('shyelab','no record in diffing')
	end if
	bheada = ierr == 0		!the next record has a header
	call dts_convert_to_atime(datetime_elab,dtime,atime)
	it = dtime
	atfirst = atime
	atlast = atime - 1	!do as if atlast has been read
	call custom_dates_init(atime,datefile)

	cv3 = 0.
	cv3all = 0.

	do

	 atold = atime

	 !--------------------------------------------------------------
	 ! read new data set
	 !--------------------------------------------------------------

	 call read_records(id,dtime,bhydro,nvar,nndim,nlvdi,idims &
     &				,cv3,cv3all,ierr)

         if(ierr.ne.0) then	!EOF - see if we have to read another file
	   if( bdiff .and. bheada ) then	!a header without its values
	     write(6,*) 'cannot read record in first file'
	     call tool_error_stop('shyelab','no record in diffing')
	   end if
	   if( ierr > 0 .or. atstart == -1. ) exit
	   call open_new_file(ifile,id,atstart)
	   call shy_get_date(id,date,time)
	   call elabtime_date_and_time(date,time)
	   if( .not. bsilent ) call shy_write_filename(id)
	   cycle
	 end if

	 call dts_convert_to_atime(datetime_elab,dtime,atime)
	 call dts_format_abs_time(atime,aline)
	 if( concat_cycle_a(atime,atlast,atstart) ) cycle
	 atlast = atime

	 !--------------------------------------------------------------
	 ! handle diffs
	 !--------------------------------------------------------------

	 if( bdiff ) then
	   ! the records each file gives to the elaboration are compared in
	   ! their order: a record of the first file later than every
	   ! record before it (else the loop below skips it), in the time
	   ! window (-tmin, -tmax, -inclusive: the test of the loop below)
	   ! and in the record range (-rmin, -rmax) is compared with the
	   ! next record of the second file that passes the same test
	   ! (diff_next_record); one file with more such records, a pair
	   ! with different times or values is a difference. -rfreq and
	   ! -extract do not narrow it. A record that cannot be read stops
	   ! (the read that follows a failed peek is at the end of the file)
	   call shy_peek_record(id,dtnew,iaux,iaux,iaux,iaux,ierr)
	   if( ierr > 0 ) then
	     write(6,*) 'cannot read record in first file'
	     call tool_error_stop('shyelab','no record in diffing')
	   end if
	   if( ierr < 0 ) dtnew = dtime
	   bheada = ierr == 0		!the next record has a header
	   call dts_convert_to_atime(datetime_elab,dtnew,atnew)
	   bwindow = nread == 0 .or. atime > adlast
	   if( bwindow ) adlast = atime
	   bwindow = bwindow .and. elabtime_in_time(atime,atnew,atold)
	   bwindow = bwindow .and. nread+1 >= rmin
	   bwindow = bwindow .and. ( rmax <= 0 .or. nread+1 <= rmax )
	   if( bwindow ) then
	     call diff_next_record(bfound)
	     if( .not. bfound ) then
	       write(6,*) '*** the first file has more records' &
     &				,' than the second, from ',aline
	       ndiff = ndiff + 1
	       exit
	     end if
	     if( datime /= atime ) then
	       call dts_format_abs_time(datime,dline)
	       write(6,*) '*** record times differ: ',aline,'  ',dline
	       ndiff = ndiff + 1
	     end if
	     cv3all = cv3all - cv3diff
	     ierr = 0			!check_diff adds to it
	     call check_diff(nlv,nndim,nvar,cv3all,deps,ierr)
	     ndiff = ndiff + ierr
	   end if
	   if( ndiff > 0 .and. .not. boutput ) goto 60
	 end if

	 nread = nread + 1
	 nrec = nrec + nvar

	 !--------------------------------------------------------------
	 ! see if we have to extract records
	 !--------------------------------------------------------------

	 if( .not. must_extract(nread) ) cycle

	 !--------------------------------------------------------------
	 ! look for new record and see if we are in time window
	 !--------------------------------------------------------------

	 call shy_peek_record(id,dtnew,iaux,iaux,iaux,iaux,ierr)
	 if( ierr .ne. 0 ) dtnew = dtime
	 blastrecord = ierr < 0 .and. atstart == -1
	 call dts_convert_to_atime(datetime_elab,dtnew,atnew)

         call handle_timestep(atime,bcheckdt,btskip)
         if( btskip ) cycle

	 if( elabtime_over_time(atime,atnew,atold) ) exit
	 if( .not. elabtime_in_time(atime,atnew,atold) ) cycle

         if( nread > rmax .and. rmax > 0 ) exit
         if( nread < rmin ) cycle
         if( mod(nread-rmin,rfreq) /= 0 ) cycle

	 nelab = nelab + 1

	 call shy_make_zeta(ftype)
	 call shy_make_volume		!comment for constant volume

	 !--------------------------------------------------------------
	 ! initialize record header for output
	 !--------------------------------------------------------------

	 dtime = atime - atime0out
	 call shyelab_header_output(idout,ftype,dtime,nvar)

	 it = dtime
	 call custom_dates_over(atime,bforce)

	 !--------------------------------------------------------------
	 ! loop over single variables
	 !--------------------------------------------------------------

	 do iv=1,nvar

	  n = idims(1,iv)
	  m = idims(2,iv)
	  lmax = idims(3,iv)
	  ivar = idims(4,iv)
	  nn = n * m

	  belem = ( bhydro .and. iv > 1 )

	  cv3(:,:) = cv3all(:,:,iv)

	  if( bsmooth ) then
	    call shy_smooth(nlvdi,nn,cv3,salpha,sloop)
	  end if

	  if( bverb .and. iv == 1 ) then
	    call shy_write_time(.true.,dtime,atime,0)
	  end if

	  if( bwrite ) then
	    call shy_write_min_max(nlvdi,nn,il,lmax,ivar,cv3)
	  end if

	  if( btrans ) then
	    call shy_time_aver(bforce,avermode,iv,nread,ifreq,istep,nndim &
     &			,idims(:,iv),threshold,cv3,boutput,bverb)
	  end if

	  if( b2d ) then
	    call shy_make_vert_aver(idims(:,iv),belem,nndim,cv3,cv2)
	    call shyelab_record_output(id,idout,dtime,ivar,iv &
     &						,belem,n,m &
     &						,1,1,cv2)
	  else if( bsumvar .or. binfluencemap .or. bvorticity ) then
	    ! only write at end of loop over variables
	  else		! this handles normal (3D) output
	    call shyelab_record_output(id,idout,dtime,ivar,iv &
     &						,belem,n,m &
     &						,lmax,nlvdi,cv3)
	  end if

	  if( baverbas .and. bscalar ) then
	    call shy_assert(nndim==nkn,'shyelab internal error (123)')
	    call shy_make_basin_aver(idims(:,iv),nlv,nndim,cv3,ikflag,perc &
     &                          ,cmin,cmax,cmed,cstd,atot,vtot)
	    call shy_write_aver(aline,nvar,idims(4,1:nvar),iv &
     &				,cmin,cmax,cmed,cstd,atot,vtot)
	  end if

	 end do		!loop on ivar

	 !--------------------------------------------------------------
	 ! finished loop over single variables - handle hydro file
	 !--------------------------------------------------------------

	 if( baverbas .and. bhydro ) then
           call shy_make_hydro_aver(aline,nndim,cv3all,ikflag,perc &
     &                  ,znv,uprv,vprv,sv,dv)
	 end if

	 if( binfluencemap ) then
           ivar = 75
	   iv = 1
           call comp_influence_map(nlvdi,nkn,nvar,pthresh,cthresh &
     &					,cv3all,cv3)
	   ! the map has the layers of the deepest input variable, not
	   ! lmax of the last one (a 2D last record would cut it to 1)
	   call shyelab_record_output(id,idout,dtime,ivar,iv &
     &						,belem,n,m &
     &						,maxval(idims(3,1:nvar)),nlvdi,cv3)
	 end if

	 if( bvorticity ) then
           ivar = 19
	   iv = 1
	   belem = .false.		!vorticity is a nodal quantity
           call compute_vorticity(nndim,cv3all,cv3)
	   call shyelab_record_output(id,idout,dtime,ivar,iv &
     &						,belem,nkn,1 &
     &						,lmax,nlvdi,cv3)
	 end if

	 if( bnodes ) then	!nodal output
           call write_nodes(atime,ftype,nndim,nvar,ivars,idims(3,1:nvar) &
     &				,cv3all)
	 end if
 
	 ! this handles hydro files - bsumvar is also handled in here

	 call shyelab_post_output(id,idout,dtime,nvar,n,m,nndim &
     &                                  ,lmax,nlvdi,cv3all)

	end do		!time do loop

!--------------------------------------------------------------
! end of loop on data
!--------------------------------------------------------------

	!a record of the second file left for the elaboration is a
	!difference, however the loop ended (end of the first file, -tmax
	!or -rmax): the loop followed the first file (it said identical)
	if( bdiff ) then
	  call diff_next_record(bfound)
	  if( bfound ) then
	    call dts_format_abs_time(datime,dline)
	    write(6,*) '*** the second file has more records' &
     &				,' than the first, from ',dline
	    ndiff = ndiff + 1
	  end if
	end if

!--------------------------------------------------------------
! final write of variables
!--------------------------------------------------------------

	if( btrans ) then
	  do ip=1,istep
	   do iv=1,nvar
	    naccum = naccu(iv,ip)
	    if( naccum > 0 ) then
	      !call shyelab_increase_nwrite	!done in *_output
	      if( bverb ) write(6,*) 'final aver: ',ip,iv,naccum
	      call shy_time_aver(bforce,-avermode,iv,ip,0,istep,nndim &
     &			,idims(:,iv),threshold,cv3,boutput,bverb)
	      n = idims(1,iv)
	      m = idims(2,iv)
	      belem = ( bhydro .and. iv > 1 )
	      lmax = idims(3,iv)
	      ivar = idims(4,iv)
	      call shyelab_record_output(id,idout,dtime,ivar,iv &
     &						,belem,n,m &
     &						,lmax,nlvdi,cv3)
	    end if
	   end do
	  end do
	end if

!--------------------------------------------------------------
! write final message
!--------------------------------------------------------------

	if( .not. bsilent ) then

	write(6,*)
	call dts_format_abs_time(atfirst,aline)
	write(6,*) 'first time record: ',aline
	call dts_format_abs_time(atlast,aline)
	write(6,*) 'last time record:  ',aline

	call shyelab_get_nwrite(nwrite,nwtime)
	call handle_timestep_last(bcheckdt)

	write(6,*)
	write(6,*) ifile, ' file(s) read'
	!write(6,*) nrec,  ' data records read'
	write(6,*) nread, ' time records read'
	write(6,*) nelab, ' time records elaborated'
	!write(6,*) nwrite,' data records written'
	if( nwtime > 0 ) write(6,*) nwtime,' time records written'
	write(6,*)

	end if

	call shyelab_final_output(id,idout,nvar,ivars,nelab > 0)

	!every record elaborated goes to the node files: none, no list (#423)
	if( bnodes .and. .not. bquiet .and. nelab > 0 ) then
	  call write_nodes_final(ftype,nvar,ivars)
	end if

	if( bdiff ) then
	  if( ndiff > 0 ) goto 60
	  write(6,*) 'no difference found > ',deps
	  write(6,*) 'files are identical'
	  call exit(99)	!99 means no difference
	end if

!--------------------------------------------------------------
! end of routine
!--------------------------------------------------------------

	stop 'shyelab1: done'
   60	continue
	write(6,*) 'difference found > ',deps
	write(6,*) '*** files are different'
	call exit(1)
	stop 'stop shyelab: difference'
   66	continue
	write(6,*) 'for computing difference need exactly 2 files'
	call tool_error_stop('shyelab','need 2 files')
   70	continue
	write(6,*) 'for vorticity hydro file is needed'
	write(6,*) 'this file is not a hydro file'
	call tool_error_stop('shyelab','file not hydro file')
   71	continue
	write(6,*) 'ftype = ',ftype,'  nvar = ',nvar
	write(6,*) 'nvar should be 4'
	call tool_error_stop('shyelab','ftype,nvar')
   74	continue
	call tool_error_stop('shyelab','general error...')
   75	continue
	write(6,*) 'error writing header, ierr = ',ierr
	call shy_get_filename(id,file)
	write(6,*) 'file = ',trim(file)
	call tool_error_stop('shyelab','writing header')
   76	continue
	write(6,*) 'ftype = ',ftype,'  expecting 1 or 2'
	call shy_get_filename(id,file)
	write(6,*) 'file = ',trim(file)
	call tool_error_stop('shyelab','ftype')
   77	continue
	write(6,*) 'error reading header, ierr = ',ierr
	call shy_get_filename(id,file)
	write(6,*) 'file = ',trim(file)
	call tool_error_stop('shyelab','reading header')
   98	continue
	write(6,*) 'error reading file, ierr = ',ierr
	call shy_get_filename(id,file)
	write(6,*) 'file = ',trim(file)
	call tool_error_stop('shyelab','file contains no data')
   99	continue
	write(6,*) 'error reading file, ierr = ',ierr
	call shy_get_filename(id,file)
	write(6,*) 'file = ',trim(file)
	call tool_error_stop('shyelab','reading first record')

!--------------------------------------------------------------
	contains
!--------------------------------------------------------------

	subroutine diff_next_record(bnext)

! reads the second file of -diff (iddiff) up to its next record that the
! elaboration would take: later than every record before it in that file
! (else the loop skips it), in the time window as the loop tests it, with
! the times of the records before and after it in that file (so also
! -inclusive), and in the record range -rmin, -rmax (its index nbrec in
! that file). Its time is in datime, its values in cv3diff. bnext is
! false when no such record is left; the file is then not read again.
! A record that cannot be read stops (exit 7), also a record header
! without its values (read_records gives the end of the file for it).
! With -catmode -1 a record not later than the one before it is left
! out before it is counted, as concat_cycle_a leaves it out of the loop

	logical, intent(out) :: bnext

	integer ierrd
	logical bhead
	double precision ddnext,danext,dbprev

	bnext = .false.
	do while( .not. bdiffend )
	  call shy_peek_record(iddiff,ddnext,iaux,iaux,iaux,iaux,ierrd)
	  if( ierrd > 0 ) then
	    write(6,*) 'cannot read record in diff file'
	    call tool_error_stop('shyelab','no record in diffing')
	  end if
	  bhead = ierrd == 0			!a record header is there
	  call read_records(iddiff,ddtime,bhydro,nvar,nndim,nlvdi,idims &
     &				,cv3,cv3diff,ierrd)
	  if( ierrd /= 0 ) then			!end of the second file
	    if( bhead ) then			!a header without its values
	      write(6,*) 'cannot read record in diff file'
	      call tool_error_stop('shyelab','no record in diffing')
	    end if
	    bdiffend = .true.
	    exit
	  end if
	  nbraw = nbraw + 1
	  call dts_convert_to_atime(datetime_diff,ddtime,datime)
	  if( nbraw == 1 ) then
	    dbold = datime
	    dbcat = datime - 1
	  end if
	  call shy_peek_record(iddiff,ddnext,iaux,iaux,iaux,iaux,ierrd)
	  if( ierrd > 0 ) then
	    write(6,*) 'cannot read record in diff file'
	    call tool_error_stop('shyelab','no record in diffing')
	  end if
	  if( ierrd < 0 ) ddnext = ddtime
	  call dts_convert_to_atime(datetime_diff,ddnext,danext)
	  dbprev = dbold
	  dbold = datime
	  if( catmode < 0 .and. datime <= dbcat ) cycle	!left out
	  dbcat = datime
	  nbrec = nbrec + 1
	  if( nbrec > 1 .and. datime <= dblast ) cycle	!skipped
	  dblast = datime
	  if( elabtime_over_time(datime,danext,dbprev) ) then
	    bdiffend = .true.			!past the time window
	  else if( elabtime_in_time(datime,danext,dbprev) ) then
	    if( rmax > 0 .and. nbrec > rmax ) then
	      bdiffend = .true.			!past the record range
	    else if( nbrec >= rmin ) then
	      bnext = .true.
	      exit
	    end if
	  end if
	end do

	end subroutine diff_next_record

	end

!***************************************************************
!***************************************************************
!***************************************************************

        subroutine shy_make_hydro_aver(aline,nndim,cv3all,ikflag,perc &
     &                  ,znv,uprv,vprv,sv,dv)

        use basin
        use levels
        use mod_depth
	use shyutil
	use elabutil, only: ivars_aver => ivars_hydro_aver

        implicit none

        integer, parameter :: nvar = 4			!variables of a hydro file
        integer, parameter :: naver = size(ivars_aver)	!series written
	character*20 aline
	integer iv
        integer nndim
        integer idims(4,nvar)
        real cv3all(nlvdi,nndim,0:nvar)
	integer ikflag(nkn)
	real perc
        real znv(nkn)
        real uprv(nlvdi,nkn)
        real vprv(nlvdi,nkn)
        real sv(nlvdi,nkn)
        real dv(nlvdi,nkn)

        integer ivar,idim(4)
        real cmin,cmax,cmed,cstd,atot,vtot

        call prepare_hydro(.true.,nndim,cv3all,znv,uprv,vprv)
        call convert_to_speed(uprv,vprv,sv,dv)

	iv = 1
        ivar = ivars_aver(iv)
        idim = (/nkn,1,1,ivar/)
        call shy_make_basin_aver(idim,1,nkn,znv,ikflag,perc &
     &                          ,cmin,cmax,cmed,cstd,atot,vtot)
        call shy_write_aver(aline,naver,ivars_aver,iv &
     &				,cmin,cmax,cmed,cstd,atot,vtot)

	iv = 2
        ivar = ivars_aver(iv)
        idim = (/nkn,1,nlv,ivar/)
        call shy_make_basin_aver(idim,nlv,nkn,uprv,ikflag,perc &
     &                          ,cmin,cmax,cmed,cstd,atot,vtot)
        call shy_write_aver(aline,naver,ivars_aver,iv &
     &				,cmin,cmax,cmed,cstd,atot,vtot)

	iv = 3
        call shy_make_basin_aver(idim,nlv,nkn,vprv,ikflag,perc &
     &                          ,cmin,cmax,cmed,cstd,atot,vtot)
        call shy_write_aver(aline,naver,ivars_aver,iv &
     &				,cmin,cmax,cmed,cstd,atot,vtot)

	iv = 4
        ivar = ivars_aver(iv)
        idim = (/nkn,1,nlv,ivar/)
        call shy_make_basin_aver(idim,nlv,nkn,sv,ikflag,perc &
     &                          ,cmin,cmax,cmed,cstd,atot,vtot)
	!vtot = 0.
        call shy_write_aver(aline,naver,ivars_aver,iv &
     &				,cmin,cmax,cmed,cstd,atot,vtot)

        end

!***************************************************************
!***************************************************************
!***************************************************************

	subroutine shy_split_hydro(id,dtime,znv,uprv,vprv,sv,dv)

	use basin
	use levels

	implicit none

	integer id
	double precision dtime
	real znv(nkn)
	real uprv(nlvdi,nkn)
	real vprv(nlvdi,nkn)
	real sv(nlvdi,nkn)
	real dv(nlvdi,nkn)

	logical, parameter :: belem = .false.
	integer, save :: icall = 0
	integer, save :: idz,idu,idv,ids,idd

	if( icall == 0 ) then
	  call shy_split_internal(id,'zeta.shy',.true.,idz)
	  call shy_split_internal(id,'velx.shy',.false.,idu)
	  call shy_split_internal(id,'vely.shy',.false.,idv)
	  call shy_split_internal(id,'speed.shy',.false.,ids)
	  call shy_split_internal(id,'dir.shy',.false.,idd)
	  icall = 1
	end if

	call shy_write_output_record(idz,dtime,1,belem,nkn,1,1,1,znv)
	call shy_write_output_record(idu,dtime,2,belem,nkn,1,nlv,nlv,uprv)
	call shy_write_output_record(idv,dtime,2,belem,nkn,1,nlv,nlv,vprv)
	call shy_write_output_record(ids,dtime,6,belem,nkn,1,nlv,nlv,sv)
	call shy_write_output_record(idd,dtime,7,belem,nkn,1,nlv,nlv,dv)

	end

!***************************************************************

	subroutine shy_split_internal(id,file,b2d,id_out)

	use shyfile
	use mod_error_stop, only: error_stop

	implicit none

	integer id
	character*(*) file
	logical b2d
	integer id_out		!id of output file (return)

	integer ierr
	integer nk,ne,np,nl,nv

	id_out = shy_init(file)
	if( id_out <= 0 ) goto 99

        call shy_clone(id,id_out)
	call shy_get_params(id_out,nk,ne,np,nl,nv)
	call shy_set_params(id_out,nk,ne,1,nl,1)
	if( b2d ) call shy_convert_2d(id_out)
	call shy_set_ftype(id_out,2)

        call shy_write_header(id_out,ierr)
	if( ierr /= 0 ) goto 98


	return
   98	continue
	call error_stop('shy_split_internal','cannot write header')
   99	continue
	call error_stop('shy_split_internal','cannot open file')
	end

!***************************************************************

	subroutine shy_split_id(ivar,id_in,id_out)

	use shyfile
	use mod_error_stop, only: error_stop

	implicit none

	integer ivar
	integer id_in
	integer id_out

	integer, save :: nsplit = 0
	integer, save, allocatable :: iusplit(:)
	integer, allocatable :: iuaux(:)
	integer ierr,ip
	character*256 name

        if( nsplit == 0 ) then
	  nsplit = max(ivar,100)
	  allocate(iusplit(nsplit),stat=ierr)
	  if( ierr /= 0 ) call error_stop('shy_split_id','allocation failed')
	  iusplit = 0
	end if

        if( ivar > nsplit ) then
          allocate(iuaux(2*ivar),stat=ierr)
          if( ierr /= 0 ) call error_stop('shy_split_id','allocation failed')
	  iuaux = 0
          iuaux(1:nsplit) = iusplit(1:nsplit)
          call move_alloc(iuaux,iusplit)
	  nsplit = 2*ivar
        end if

	if( ivar < 0 ) then	!just check - do not open
	  if( -ivar > nsplit ) then
	    id_out = -1
	  else
	    id_out = iusplit(-ivar)
	  end if
	  return
	end if

	id_out = iusplit(ivar)

	!write(6,*) 'shy_split_id: ',ivar,id_out

	if( id_out == 0 ) then
	  call ivar2filename(ivar,name)
	  name = trim(name) // '.shy'
	  id_out = shy_init(name)
	  if( id_out <= 0 ) goto 99
          call shy_clone(id_in,id_out)
       	  call shy_convert_1var(id_out)
          call shy_write_header(id_out,ierr)
	  if( ierr /= 0 ) goto 98
	  iusplit(ivar) = id_out
	end if

	return
   98	continue
	call error_stop('shy_split_id','cannot write header')
   99	continue
	call error_stop('shy_split_id','cannot open file')
	end

!***************************************************************
!***************************************************************
!***************************************************************

	subroutine check_diff(nlv,nn,nvar,cv3all,deps,ndiff)

        implicit none

        integer nlv,nn,nvar
        real cv3all(nlv,nn,0:nvar)
	real deps
        integer ndiff

        real diff
        integer iloc(3)

        diff = maxval( abs(cv3all) )

        if( diff > deps ) then
          ndiff = ndiff + 1
          iloc = maxloc( abs(cv3all) )
          write(6,*) '*** record differing: ',diff,iloc
        end if

	end

!***************************************************************

        subroutine comp_influence_map(nlvddi,nkn,nvar,pt,ct,cvv,valri)

! compute dominant discharge and put index in valri (custom routine)

	use levels

        implicit none

        integer nlvddi,nkn,nvar
        real pt,ct
        real cvv(nlvddi,nkn,0:nvar)
        real valri(nlvddi,nkn)

        integer iv,k,ismax,l,lmax
        real conz, pconz
        real sum,rmax
        real cthresh,pthresh

        pthresh = pt     !threshold on percentage
        cthresh = ct     !threshold on concentration - 0 for everywhere

        !pthresh = 30.
        !cthresh = 20.

	valri = 0.

        do k=1,nkn
	  lmax = ilhkv(k)
          do l=1,lmax
                sum = 0.
                rmax = 0.
                ismax = 0
                do iv=1,nvar
                   conz = cvv(l,k,iv)
                   sum = sum + conz
                   if( conz .gt. rmax ) then
                        rmax = conz
                        ismax = iv
                   end if
                end do

                conz = 0.
                if( ismax .gt. 0 ) conz = cvv(l,k,ismax)
                pconz = 0.
                if( sum .gt. 0. ) pconz = (conz/sum)*100

                valri(l,k) = 0.
                if( conz .gt. cthresh ) then
                  if( pconz .gt. pthresh ) then
                    valri(l,k) = ismax
                  end if
                end if
          end do
        end do

        end

!***************************************************************

        subroutine shy_assert(bval,text)
        use mod_error_stop, only: error_stop

        implicit none
        logical bval
        character*(*) text

        if( .not. bval ) then
          write(6,*) 'assertion violated'
          write(6,*) text
          call error_stop('shy_assert','assertion violated')
        end if

        end subroutine shy_assert

!***************************************************************

	subroutine shy_write_filename(id)

	use shyfile
	implicit none

	integer id

        character*256 file

	call shy_get_filename(id,file)

        write(6,*) '================================'
        write(6,*) 'new file: ',trim(file)
        write(6,*) '================================'

	end subroutine shy_write_filename

!***************************************************************

	subroutine test_internal_numbering(id)

	use basin

	implicit none

	integer id
	integer i

	write(6,*) 'test_internal_numbering: '

	do i=1,nel,nel/10
	  write(6,*) i,ipev(i)
	end do

	do i=1,nkn,nkn/10
	  write(6,*) i,ipv(i)
	end do

	stop 'test_internal_numbering: done'

	end

!***************************************************************

	subroutine shy_check_area

	use shyutil

	implicit none

	real area_k,area_e

	area_k = sum(areak)
	area_e = sum(areae)
	write(6,*) 'areas: ',area_k,area_e

	end

!***************************************************************


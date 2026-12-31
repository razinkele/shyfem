
!--------------------------------------------------------------------------
!
!    Copyright (C) 2004,2006,2008-2012,2014-2015,2014-2015  Georg Umgiesser
!    Copyright (C) 2017-2020  Georg Umgiesser
!    Copyright (C) 2012  Andrea Cucco
!    Copyright (C) 2014  Christian Ferrarin
!    Copyright (C) 2018  Marco Bajo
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

! restart routines
!
! contents :
!
! subroutine wrrst(it,iunit)	writes one record of restart data
! subroutine rdrst(itrst,iunit)	reads one record of restart data
!
! subroutine skip_rst(iunit,atime,it,nvers,nrec,nkn,nel,nlv,iflag,ierr)
!				returns info on record in restart file
!
! revision log :
!
! 02.09.2004	ggu	started with routine rdrst()
! 18.10.2006	ggu	included hm3v in restart file -> nvers = 4
! 13.06.2008	ggu	new version 5 -> S/T/rho
! 09.01.2009	ggu	bugfix in inirst - file opened with status=new
! 23.03.2009	ggu	bugfix in admrst - itmrst=itanf if itmrst<itanf
! 07.05.2009	ggu	new parameter ityrst
! 29.05.2009	ggu	use closest record for restart (if ityrst=2)
! 13.11.2009	ggu	keep track of restart: /rstrst/ and has_restart()
! 27.11.2009	ggu	deal with empty file, rdrst() restructured
! 19.01.2010	ggu	initialize also conz, has_restart() is function
! 11.03.2010	ggu	write also vertical velocity
! 23.03.2010	ggu	changed v6.1.1
! 14.07.2011	ggu	changed VERS_6_1_27
! 10.02.2012	ggu	write only last record, restart from last record
! 16.02.2012	aac	write also ecological varibles
! 01.06.2012	ggu	changed VERS_6_1_53
! 28.08.2012	aac	bug fix for restart time = -1 (rdrst_record)
! 07.03.2014	ggu	changed VERS_6_1_72
! 26.11.2014	ggu	changed VERS_7_0_7
! 11.12.2014	ccf	bug fix for atime
! 23.12.2014	ggu	changed VERS_7_0_11
! 19.01.2015	ggu	changed VERS_7_1_3
! 05.06.2015	ggu	changed VERS_7_1_12
! 10.07.2015	ggu	changed VERS_7_1_50
! 17.07.2015	ggu	changed VERS_7_1_80
! 20.07.2015	ggu	changed VERS_7_1_81
! 20.10.2015	ggu	bug fix to get correct restart time (itanf)
! 30.10.2015	ggu	new names, restructured
! 05.11.2015	ggu	changed VERS_7_3_12
! 09.11.2015	ggu	changed VERS_7_3_13
! 30.11.2015	ggu	allocate cnv/conzv before read
! 16.12.2015	ggu	changed VERS_7_3_16
! 09.05.2017	ggu	changed VERS_7_5_26
! 06.07.2017	ggu	saved hlv
! 04.11.2017	ggu	changed VERS_7_5_34
! 30.05.2018	ggu	some time values now in double
! 31.05.2018	ggu	new version (11), all time values in double
! 28.06.2018	mbj	bug fix for version 11
! 06.07.2018	ggu	changed VERS_7_5_48
! 31.08.2018	ggu	changed VERS_7_5_49
! 25.10.2018	ggu	bug fix with finding desired record
! 16.02.2019	ggu	changed VERS_7_5_60
! 03.05.2019	ggu	return iconz in rst_skip_record()
! 03.05.2019	ggu	new routine to check if rst file (rst_is_rst_file)
! 21.05.2019	ggu	changed VERS_7_5_62
! 09.03.2020	ggu	restart for mercury
! 20.03.2020	ggu	completely restructured
! 17.11.2020	ggu	new routine rst_get_hlv() and array hlvrst
! 18.11.2020	ggu	new version 13 (write ilhv,ilhkv)
! 18.11.2020	ggu	new version 14 (only write vertical for nlv>1)
! 30.03.2021	ggu	new routine init_old_vars()
! 01.04.2021	ggu	save turbulence in restart
! 15.07.2021	ggu	store flags for what has been read
! 11.10.2022	ggu	mpi-version - helper functions defined
! 13.10.2022	ggu	mpi-version finished (no gotm, conz, etc.. yet)
! 14.10.2022	ggu	mpi-version final (gotm, conz)
! 28.04.2023    ggu     update function calls for belem
! 02.05.2023    ggu     fix mpi bug for nlv==1
! 26.01.2025    ggu     fix mpi bug for ibfm /= 0 (only master writes)
! 08.03.2025    ggu     extracted mod_restart in its own file
! 09.03.2025    ggu     call shympi_barrier after finishing restart file
! 24.11.2026    arb     restart_write_start: labels of the ghost check (#268)
! 24.11.2026    arb     3D restart read on a process with fewer levels (#278)
! 26.11.2026    arb     version 20: iwetv, evapv, windcd, tws, dtw; the
!			setweg clock is reset at a restart (#303 #304)
! 26.11.2026    arb     version 20: the k-epsilon state (tken, eps, visv,
!			difv) in the turbulence block (#304, N25)
! 26.11.2026    arb     version 20 and the tools: rst2shy reads the hydro
!			records past (btool_rst); rst_skip_record exports
!			the heat flag and iturb for rstinf (#303 #304)
! 26.11.2026    arb     version 20: T/S from an offline file means no heat
!			flux for the reader (offline_reads_ts, #303 #304)
! 26.11.2026    arb     version 20: the writer's itdrag before windcd, and
!			windcd applied only if it equals the reader's (#303
!			#304, R4)
! 26.11.2026    arb     the setweg clock is set to the start time of the
!			run, not to the record's time (#303, R5)
! 26.11.2026    arb     windcd with itdrag = 4 applied only if the file's
!			heat flag is set (#323)
! 26.11.2026    arb     the skip line names the seven records (#323)
! 26.11.2026    arb     windcd log lines: equal itdrag (not 3 or 4) no
!			longer reads like a mismatch; i0 format (#330)
! 18.12.2026    arb     rst_warn_cold_start: a restart says that the ice
!			model, sediment transport and an ecological model
!			whose data the file lacks start from their initial
!			values; ieco = 0 for a model that writes no records
!			(AQUABC), and such a file's ecology is not
!			available
! 28.12.2026    arb     flgrst read in double precision (ids 9 and 10);
!			a version above nvmax refused in both header
!			reads; with ityrst = 2 the time of the record used
!			is returned and logged, not the time asked for
!
! notes :
!
!  |--------|---------|------------|--------------|--------------|
!  | ityrst | no file | file empty ! itrec/=itrst ! itrec==itrst !
!  |--------|---------|------------|--------------|--------------|
!  |   0    |  error  |   error    |     error    |    warm      |
!  |--------|---------|------------|--------------|--------------|
!  |   1    |  cold   |   error    |     error    |    warm      |
!  |--------|---------|------------|--------------|--------------|
!  |   2    |  cold   |   cold     |     warm     |    warm      |
!  |--------|---------|------------|--------------|--------------|
!
! versions :
!
! <3	not supported
! 3	write hydro
! 4	write hm3v
! 5	write saltv,tempv,rhov
! 6	write conv (tracer)
! 7	write wlnv (vertical velocity)
! 8	write ecological variables
! 9	write date,time
! 10	write hlv
! 11	write atime, write idfile (regular header)
! 12	mercury restart
! 13	write ilhv and ilhkv
! 14	write vertical only for nlv > 1
! 15	write gotm arrays
! 16	adapted for mpi
! 17	write bfm restart
! 18	read only: upstream shyfemcm layout (iwetv, zov, zeov after vtlnv)
! 19	write simple-sediment bed mass (conza) (N25)
! 20	write iwetv, evapv, the writer's itdrag, windcd, heat flag, tws,
!	dtw after vtlnv (rst_read_hydro_v20 says which of them a read
!	applies); with iturb = 2, write tken, eps, visv, difv after iturb
!	(rst_read_keps says when a read applies them)
!
!	integer, save :: id_hydro_rst = 1	!1		hydro
!	integer, save :: id_depth_rst = 2	!10		depth
!	integer, save :: id_barcl_rst = 3	!100		t/s/rho
!	integer, save :: id_conz_rst  = 4	!1000		tracer
!	integer, save :: id_wvert_rst = 5	!10000		vertical vel.
!	integer, save :: id_eco_rst   = 6	!100000		ecology
!	integer, save :: id_merc_rst  = 7	!1000000	mercury
!	integer, save :: id_gotm_rst  = 8	!10000000	gotm
!	integer, save :: id_bfm_rst   = 9	!100000000	bfm
!	integer, save :: id_ssedi_rst = 10	!1000000000	sediment bed mass
!
! the k-eps turbulence closure (iturb==2), a known restart gap (N25) up
! to version 19 (its state was not written, so a restart re-developed
! the mixing from cold-start values), is in the turbulence block from
! version 20 on: tken, eps, visv, difv (#304). rls is not written (keps
! never reads it), and z0bk is recomputed. A version 15-19 file written
! with iturb==2 holds no arrays after iturb, and none is read.
!
!*********************************************************************

! mod_restart is defined in own file

!*********************************************************************

        subroutine rst_perform_restart

! reads and initializes values from restart

	use mod_restart
	use mod_geom_dynamic, only : dtime_setweg_old
	use shympi

        use para
        implicit none

	logical blast
	logical bavail,bwant,buse
        integer iunit,ierr,ityrst,id
	integer date,time
	double precision atime0,atime,atrst,ditrst
	double precision dtanf,dtend
        character*256 name
        character*20 aline

        integer ifileo
	logical rst_is_set

!-----------------------------------------------------------------
! get parameters
!-----------------------------------------------------------------

	call convert_date_d('itrst',ditrst)
        ityrst = nint(dgetpar('ityrst'))
	!in double precision: ids 9 and 10 are the 9th and 10th digits, past
	!the 7 a real holds, and they knocked out lower ids (RST-4)
	iflag_want_rst = nint(dgetpar('flgrst'))
        call getfnm('restrt',name)
        if(name.eq.' ') return

        date = nint(dgetpar('date'))
        time = nint(dgetpar('time'))
	blast = ( ditrst == -1. )

	call dts_to_abs_time(date,time,atime0)
	atrst = atime0 + ditrst
	if( blast ) atrst = -1.

!-----------------------------------------------------------------
! name of restart file given -> open and read
!-----------------------------------------------------------------

        write(6,*) '---------------------------------------------'
        write(6,*) '... performing restart from file:'
        write(6,*) trim(name)
        write(6,*) '---------------------------------------------'

        iunit = ifileo(1,name,'unformatted','old')
        if( iunit .le. 0 ) then
          if( ityrst .le. 0 ) then
            write(6,*) 'no such file : ',name
            call shympi_abort_internal( &
     &		'rst_perform_restart: Cannot read restart file')
          end if
          write(6,*) '*** Cannot find restart file ...'
          write(6,*) '*** Continuing with cold start...'
          return
        end if

	atime = atrst
        call rst_read_restart_file(iunit,atime,iflag_avail_rst,ierr)

        if( ierr .gt. 0 ) then
          if( ityrst .le. 1 ) then
            call dts_format_abs_time(atrst,aline)
            write(6,*) 'no record found for time = ',aline
            call shympi_abort_internal( &
     &		'rst_perform_restart: Cannot find time record')
          end if
          if( ierr .eq. 95 ) then	!file is empty
            write(6,*) '*** No data in restart file ...'
            write(6,*) '*** Continuing with cold start...'
            close(iunit)
            return
	  else if( ierr == 94 ) then
	    !N26: this used to be mislabeled "hlv not compatible" -- but
	    !hlv/ilhv/ilhkv incompatibility (and any other record read
	    !failure) is now caught and aborted directly inside
	    !rst_read_record/rst_get_vertical (see shympi_abort_internal
	    !calls there). the only path that still returns here with
	    !ierr=94 is an unrecognized restart file id (bad idfile magic)
            write(6,*) '*** restart file not recognized (bad file id)'
            call shympi_abort_internal( &
     &		'rst_perform_restart: bad restart file format')
          end if
          write(6,*) '*** Another time record is used for restart'
	  call dts_format_abs_time(atrst,aline)
          write(6,*) '*** Looking for time = ',atrst,aline
	  call dts_format_abs_time(atime,aline)
          write(6,*) '*** Finding time = ',atime,aline
          write(6,*) '*** Continuing with hot start...'
	else
	  call dts_format_abs_time(atime,aline)
	  write(6,*) 'restart time found: ',aline
        end if

	close(iunit)

	if( blast ) then	!reset initial time
	  call dts_format_abs_time(atime,aline)
	  write(6,*) 'setting new initial time: ',aline
	  dtanf = atime-atime0
	  call dputpar('itanf',dtanf)
	  call putfnm('itanf',aline)
	end if

	dtanf = dgetpar('itanf')
	dtend = dgetpar('itend')

	! setweg counts a new time step when the time differs from that of
	! its last call (dtime_setweg_old, set by setweg(0) at the cold
	! start time above). When a version 20 record with hydro restored
	! iwetv, the clock must be the time the run starts from, as the
	! writer's clock was the time of its record, or the first set_dry
	! counts one step too many (#303). That is dtanf, the start time
	! setup_time gives t_act (and setweg its dtime) after the restart, in
	! seconds from the reference date: the record's time when the last
	! record is read (blast, set above), the STR's itanf otherwise (not
	! the requested or found record time, which may differ from the
	! start). Any other record (an older version - also v18, which
	! restores iwetv in its own branch - or hydro not wanted) keeps the
	! cold start's clock, as before.
	if( bsetweg_rst ) then
	  dtime_setweg_old = dtanf
	end if

        write(6,*) '---------------------------------------------'
        write(6,*) 'A restart has been performed'
	if( blast ) then
          write(6,*) ' requested restart time: last record'
	else
	  call dts_format_abs_time(atrst,aline)
          write(6,*) ' requested restart time = ',aline
	end if
	call dts_format_abs_time(atime,aline)
        write(6,*) ' used restart time =      ',aline
        write(6,*) ' nvers = ',nvers_rst
	if( bsetweg_rst ) then
	  write(6,*) ' setweg clock reset to the start of the run: ' &
     &			,dtime_setweg_old,' (time of the record read: ' &
     &			,atime-atime0,')'
	else
	  write(6,*) ' setweg clock not reset (not a version 20 record' &
     &			//' with hydro): ' &
     &			,dtime_setweg_old
	end if
	write(6,*) '         id bwant bavail buse   description'
	do id=1,nidmax
	  bwant = rst_is_set(id,iflag_want_rst)
	  bavail = rst_is_set(id,iflag_avail_rst)
	  buse = bwant .and. bavail
	  write(6,*) id,'   ',bwant,'   ',bavail,'   ', buse, '  ',descript_rst(id)
	end do
	call rst_warn_cold_start	!models whose state the file lacks
	call dts_format_abs_time(atime0+dtanf,aline)
        write(6,*) ' itanf = ',aline
	call dts_format_abs_time(atime0+dtend,aline)
        write(6,*) ' itend = ',aline
        write(6,*) '---------------------------------------------'

	call init_old_vars	!initializes also old values

	bok_rst = .true.

!-----------------------------------------------------------------
! end of routine
!-----------------------------------------------------------------

        return
        end

!*******************************************************************

	subroutine rst_warn_cold_start

! Called by rst_perform_restart after its table (on every process, as the
! table): says which models of this run start from their initial values
! because the restart file holds no state of theirs. The run goes on; the
! restart format has no record for them (yet).
!   - ice model (icemod > 0, when qflux3d runs): its values per node (ice
!     and snow thickness, temperatures, ...) are in no record; qflux3d's
!     first call (shyice_init) sets them to the initial values
!   - sediment transport (isedi > 0, section $sedtr): the suspended
!     sediment and the sediment bed are in no record; sedi's first call
!     sets them from the STR and sedcon data, while the depth (id 2) is
!     restored if wanted (flgrst) and in the file (the warning says
!     which). Not the simple sediment module (issedi), whose bed mass
!     is record 10
!   - ecological model (ibio > 0, id 6 wanted): the file holds no
!     ecological data this program reads (id 6 not available), e.g. any
!     file read by an AQUABC build, as AQUABC writes no records
! Not warned about, as no state of theirs is reset: waves (iwave = 1 is
! computed from the wind at every step, iwave 2-5 keep their state in
! WWM), fluid mud (a dummy in this code) and the non-hydrostatic pressure
! (solved at every step; only the first step after a restart lacks the
! pressure of the step before, which is a step that is not exact).

	use mod_restart

	use para
	implicit none

	integer icemod,isedi,ibio

	integer itspar
	logical heat_flux_active,offline_reads_ts,rst_is_set

	! ice model: shyice_init runs in qflux3d, which runs only if the heat
	! flux is computed (the same test as rst_read_hydro_v20's)
	icemod = nint(dgetpar('icemod'))
	if( icemod > 0 ) then
	  if( heat_flux_active() .and. .not. offline_reads_ts() ) then
	    write(6,'(a,i0,a)') ' *** warning: the restart file holds no' &
     &			//' ice model state (icemod = ',icemod,'):'
	    write(6,'(a)') ' ***   the ice model starts from its initial' &
     &			//' values'
	  end if
	end if

	! sediment transport: isedi is a parameter of $sedtr, made known
	! (initsed) only by that section or after the restart; without it
	! the module is off
	isedi = 0
	if( itspar('isedi') > 0 ) isedi = nint(dgetpar('isedi'))
	if( isedi > 0 ) then
	  write(6,'(a,i0,a)') ' *** warning: the restart file holds no' &
     &			//' sediment-transport state (isedi = ',isedi,'):'
	  ! the depth (id 2) is restored only if wanted (flgrst) and in
	  ! the file, as the table's buse
	  if( rst_is_set(id_depth_rst,iflag_want_rst) .and. &
     &	      rst_is_set(id_depth_rst,iflag_avail_rst) ) then
	    write(6,'(a)') ' ***   suspended sediment and the sediment' &
     &			//' bed start from their initial values (the depth' &
     &			//' is restored)'
	  else
	    write(6,'(a)') ' ***   suspended sediment and the sediment' &
     &			//' bed start from their initial values (the depth' &
     &			//' is not restored)'
	  end if
	end if

	! ecological model
	ibio = nint(dgetpar('ibio'))
	if( ibio > 0 .and. rst_is_set(id_eco_rst,iflag_want_rst) ) then
	  if( .not. rst_is_set(id_eco_rst,iflag_avail_rst) ) then
	    write(6,'(a,i0,a)') ' *** warning: the restart file holds no' &
     &			//' ecological model data this program reads' &
     &			//' (ibio = ',ibio,'):'
	    if( ieco_rst > 0 ) then
	      write(6,'(a,i0,a)') ' ***   the file says ieco = ',ieco_rst &
     &			,', but the ecological model of this program' &
     &			//' (AQUABC) writes no restart records and reads none'
	    end if
	    write(6,'(a)') ' ***   the ecological model starts from its' &
     &			//' initial conditions'
	  end if
	end if

	end subroutine rst_warn_cold_start

!*******************************************************************

        subroutine rst_read_restart_file(iunit,atrst,iflag,ierr)

! reads restart file until it finds atrst

        implicit none

        integer iunit		!unit to read from
        double precision atrst	!absolute time
	integer iflag		!flag of records that are available
        integer ierr            !error code - different from 0 if error

        integer ii,l,ie,k
        integer irec
        logical bloop,blast,bnext
        double precision atime,alast
	character*20 aline

        irec = 0
	ierr = 0
	alast = 0.
	blast = atrst .eq. -1		! take last record

        do
          call rst_read_record(iunit,atime,iflag,ierr)
          if( ierr .gt. 0 ) then
            write(6,*) 'error reading restart file: ',ierr
            ierr = 94
            return
          end if
          if( ierr .lt. 0 ) exit
          irec = irec + 1
	  if( .not. blast .and. atime .ge. atrst ) exit
	  alast = atime
        end do

	if( irec .gt. 0 ) then
	  if( blast ) then
	    ierr = 0
	    atrst = alast
	    return
          else if( atime .eq. atrst ) then
	    return
	  end if
	end if

        if( ierr .ne. 0 ) then          !EOF
          if( irec .eq. 0 ) then        !no data found
            write(6,*) 'reading restart file... '
            write(6,*) 'no records in file (file is empty)'
            ierr = 95
            return
          end if
        end if

        !either EOF with irec>0, or read past desired time. The record in
        !memory is used (ityrst = 2): the last one at EOF (rst_read_record
        !leaves atime as it was), else the first after the time asked for.
        !Its time is returned in atrst, which held the time asked for and
        !was logged as the time used (RST-9)
        write(6,*) 'reading restart file... '
        call dts_format_abs_time(atrst,aline)
        write(6,*) 'no record found for time = ',atrst,aline
        call dts_format_abs_time(atime,aline)
        write(6,*) 'record read last, at time = ',atime,aline
        atrst = atime
        ierr = 97
        return
        end

!*******************************************************************
!*******************************************************************
!*******************************************************************

	function rst_has_restart(id)

! gives indication if data from restart is available
!
! id indicates what information is requested

	use mod_restart

	implicit none

	logical rst_has_restart
	integer id

	logical rst_is_set

	if( .not. bok_rst ) then		!no restart file read
	  rst_has_restart = .false.
	else if( id .eq. 0 ) then		!general restart data available
	  rst_has_restart = .true.
	else if( id .ge. 1 .and. id .le. nidmax ) then
	  rst_has_restart = rst_is_set(id,iflag_avail_rst)
	else
	  rst_has_restart = .false.
	end if

	end

!*******************************************************************

	function rst_want_restart(id)

! see if restart for a specific variable is wanted
!
! if id < 0		restart is always wanted
!
! example: iflag = 1011 means that for id 1,2,4 function is true, else false

	use mod_restart

	implicit none

	logical rst_want_restart
	integer id		!number of feature desired

	logical rst_is_set

	rst_want_restart = .true.
	if( iflag_want_rst < 0 ) return

	rst_want_restart = rst_is_set(id,iflag_want_rst)

	end

!*******************************************************************

	function rst_use_restart(id)

! see if restart for a specific variable has been used (available and wanted)
!
! if id < 0		restart is always wanted
!
! example: iflag = 1011 means that for id 1,2,4 function is true, else false

	use mod_restart

	implicit none

	logical rst_use_restart
	integer id		!number of feature desired

	logical rst_has_restart,rst_want_restart

	rst_use_restart = rst_has_restart(id) .and. rst_want_restart(id)

	end

!*******************************************************************
!*******************************************************************
!*******************************************************************

        subroutine rst_write_restart

! administers writing of restart file

	use shympi

        implicit none

	logical, parameter :: bdebug = .true.
	integer ierr
        integer iunit
	double precision dtmrst,ddtrst
	double precision atime
	double precision dtanf,dtend

        integer ifemop
	!integer fsync
	logical has_output_d,next_output_d

	logical, save :: bonce
	double precision, save :: da_out(4) = 0
        integer, save :: icall = 0

        if( icall .le. -1 ) return

!-----------------------------------------------------
! initializing
!-----------------------------------------------------

        if( icall .eq. 0 ) then

          call convert_date_d('itmrst',dtmrst)
          call convert_time_d('idtrst',ddtrst)

	  if( ddtrst .lt. 0. ) then	!only last record saved
	    if( ddtrst .eq. -1. ) then	!only at the end of the simulation
	      dtmrst = -1.
	      call get_first_dtime(dtanf)
	      call get_last_dtime(dtend)
	      ddtrst = -(dtend-dtanf)
	    end if
	    bonce = .true.
	    ddtrst = -ddtrst
	  else
	    bonce = .false.
	  end if

          icall = -1
          call set_output_frequency_d(dtmrst,ddtrst,da_out)
	  !call info_output_d('restart',da_out)
	  !stop
	  !call increase_output_d(da_out)
          if( .not. has_output_d(da_out) ) return
          icall = 1

	  if( .not. bonce ) then
            iunit = ifemop('.rst','unformatted','new')
            if( iunit .le. 0 ) then
              write(6,*) 'rst_write_restart: cannot open rst file'
              flush(6)
              call shympi_abort_internal( &
     &		'rst_write_restart: cannot open rst file')
            end if
	    da_out(4) = iunit
	  end if

        end if

!-----------------------------------------------------
! normal call and writing
!-----------------------------------------------------

        if( .not. next_output_d(da_out) ) return

	call get_absolute_act_time(atime)

	!call check_values	!be sure values of restart are ok

	if( bonce ) then
	  if( bdebug .and. bmpi_master ) then
	    write(6,*) 'writing single restart record'
	  end if
	  !N27: single-record mode overwrites the only recovery point in
	  !place -> write to a temp file and rename into place only after
	  !a fully successful write (also shields the unguarded writes in
	  !restart_write_value_* from destroying the live .rst on failure)
	  call rst_write_restart_atomic(atime)
	else
	  if( bdebug .and. bmpi_master ) then
	    write(6,*) 'writing restart record'
	  end if
	  iunit = nint(da_out(4))
          call rst_write_record(atime,iunit)
	  call file_sync(iunit)
	end if

!-----------------------------------------------------
! end of routine
!-----------------------------------------------------

        return
        end

!*******************************************************************

	subroutine rst_write_restart_atomic(atime)

! writes a single restart record to a temp file and renames it into
! place only after a fully successful write (N27)
!
! this is used for single-record ("bonce") restart mode, where the
! previous implementation re-opened the live .rst file with status
! 'new' (silently mapped to 'unknown' by ifileo) and so truncated the
! only recovery point in place before the new record was durably
! written. Writing to <name>.rst.tmp and renaming it into place means
! a failed/interrupted write (disk full, node killed, ...) leaves the
! previous .rst untouched.
!
! only the mpi master actually opens/writes/closes/renames the file;
! all writes inside rst_write_record are already gated on bmaster (or
! use a collective gather that master alone flushes to disk), so a
! dummy unit number on the other ranks is never touched for i/o.

	use shympi

	implicit none

	double precision atime

	integer iunit,ios
	integer ifileo
	character*256 realname,tmpname

	iunit = -1

	if( bmpi_master ) then
	  call def_make('.rst',realname)
	  call def_make('.rst.tmp',tmpname)

	  iunit = ifileo(0,tmpname,'unformatted','new')
	  if( iunit .le. 0 ) then
	    write(6,*) 'rst_write_restart: cannot open temp restart file'
	    flush(6)
	    call shympi_abort_internal( &
     &		'rst_write_restart: cannot open temp restart file')
	  end if
	end if

	call rst_write_record(atime,iunit)	!collective - all ranks join

	if( bmpi_master ) then
	  close(iunit,iostat=ios)
	  if( ios /= 0 ) then
	    write(6,*) 'rst_write_restart: error closing temp restart file'
	    flush(6)
	    call shympi_abort_internal( &
     &		'rst_write_restart: error closing temp restart file')
	  end if

	  call rename(trim(tmpname),trim(realname),ios)
	  if( ios /= 0 ) then
	    write(6,*) 'rename failed: ',ios
	    write(6,*) 'from: ',trim(tmpname)
	    write(6,*) 'to:   ',trim(realname)
	    flush(6)
	    call shympi_abort_internal( &
     &		'rst_write_restart: cannot rename temp restart file'// &
     &		' into place')
	  end if
	end if

	call shympi_barrier

	end subroutine rst_write_restart_atomic

!*******************************************************************
!*******************************************************************
!*******************************************************************

        subroutine rst_write_record(atime,iunit)

! writes one record of restart data

	use mod_geom_dynamic
	use mod_ts
	use mod_hydro_vel
	use mod_hydro
	use mod_restart
	use mod_meteo, only : evapv,windcd,tws_heat,dtw_heat,brun_heat
	use levels, only : nlvdi,nlv,hlv,ilhv,ilhkv
	use basin
	use shympi

        use para
        implicit none

        double precision atime
        integer iunit

	logical b3d
        integer it
        integer ii,l,ie,k,i
	integer ibarcl,iconz,ibio,ibfm,ieco,imerc,iturb,issedi
        integer nvers
	integer date,time
	integer ios
	integer iheat_rst
	integer itdrag

	logical, parameter :: be = .true.
	logical, parameter :: bn = .false.

	logical eco_writes_restart

        nvers = nvmax
	b3d = nlv_global > 1
	bmaster = shympi_is_master()
	call restart_write_start	!labels of the ghost check (#268)

	ibarcl = nint(getpar('ibarcl'))
	iconz = nint(getpar('iconz'))
	ibio = nint(getpar('ibio'))
	ibfm = nint(getpar('ibfm'))
	imerc = nint(getpar('imerc'))
	iturb = nint(getpar('iturb'))
	issedi = nint(getpar('issedi'))
        date = nint(dgetpar('date'))
        time = nint(dgetpar('time'))

	! ieco > 0 tells a reader that ecological records follow. A model
	! that writes none (AQUABC; the NONE dummy) stores ieco = 0, so that
	! no reader takes its file for one with ecological data
	ieco = 0
	if( eco_writes_restart() ) ieco = ibio

	if( bmaster ) then
          write(iunit,iostat=ios) idfrst,nvers,1
	  call rst_check_write(ios,'header')
          write(iunit,iostat=ios) date,time
	  call rst_check_write(ios,'date/time')
          write(iunit,iostat=ios) atime
	  call rst_check_write(ios,'atime')
          write(iunit,iostat=ios) nkn_global,nel_global,nlv_global
	  call rst_check_write(ios,'nkn/nel/nlv')
	end if

	if( b3d ) then
          if( bmaster ) then
	    write(iunit,iostat=ios) hlv_global
	    call rst_check_write(ios,'hlv')
	  end if
	  call restart_write_value(iunit,be,ilhv)
	  call restart_write_value(iunit,bn,ilhkv)
	end if

	call restart_write_value(iunit,be,iwegv)
	call restart_write_value(iunit,bn,znv)
	call restart_write_value(iunit,be,3,zenv)
	call restart_write_value(iunit,be,utlnv)
	call restart_write_value(iunit,be,vtlnv)

	! version 20: what the next step needs besides the fields above
	! (#303 #304); the reader decides what it applies (rst_read_hydro_v20)
	iheat_rst = 0
	if( brun_heat ) iheat_rst = 1	!qflux3d ran: tws/dtw hold its state
	itdrag = nint(getpar('itdrag'))	!what set windcd (rst_read_hydro_v20)
	call restart_write_value(iunit,be,iwetv)	!wet/dry counter
	call restart_write_value(iunit,bn,evapv)	!evaporation
	call restart_write_value(iunit,itdrag)		!the writer's itdrag
	call restart_write_value(iunit,bn,windcd)	!drag coefficient
	call restart_write_value(iunit,iheat_rst)	!heat flag
	call restart_write_value(iunit,bn,tws_heat)	!skin temperature
	call restart_write_value(iunit,bn,dtw_heat)	!warm layer difference

	call restart_write_value(iunit,be,3,hm3v)

	call restart_write_value(iunit,ibarcl)
	if( ibarcl .gt. 0 ) then
	  call restart_write_value(iunit,bn,saltv)
	  call restart_write_value(iunit,bn,tempv)
	  call restart_write_value(iunit,bn,rhov)
	end if

	call restart_write_value(iunit,iturb)	!the writer's closure
	if( iturb .eq. 1 ) then
	  call write_restart_gotm(iunit)
	else if( iturb .eq. 2 ) then
	  call rst_write_keps(iunit)	!version 20: k-epsilon state (#304)
	end if

	call restart_write_value(iunit,iconz)
	if( iconz .gt. 0 ) then
	  call write_restart_conz(iunit,iconz)
	end if
	
	call restart_write_value(iunit,nlv_global-1)
	if( nlv_global .gt. 1 ) then
	  call restart_write_value(iunit,bn,wlnv)
	end if

	call restart_write_value(iunit,ieco)
	if( ieco .gt. 0 ) then
	  call write_restart_eco(iunit)
        end if

	call restart_write_value(iunit,imerc)
	if( imerc .gt. 0 ) then
	  call write_restart_mercury(iunit)
        end if

	call restart_write_value(iunit,ibfm)
	if( ibfm .gt. 0 ) then
	  call write_restart_bfm(iunit)
        end if

	call restart_write_value(iunit,issedi)
	if( issedi .gt. 0 ) then
	  call write_restart_ssedi(iunit)	!N25: bed mass (conza)
	end if

	if( bmaster ) flush(iunit)
	call shympi_barrier

        end

!*******************************************************************

	subroutine rst_check_write(ios,name)

! aborts cleanly (collective-safe) if writing a restart file record
! failed, instead of leaving an unguarded write error unhandled (N27)

	use shympi

	implicit none

	integer ios
	character*(*) name

	if( ios == 0 ) return

	write(6,*) 'error writing restart file record: ',trim(name)
	write(6,*) 'iostat = ',ios

	flush(6)
	call shympi_abort_internal( &
     &		'restart: failed write of '//trim(name))

	end subroutine rst_check_write

!*******************************************************************

	subroutine rst_skip_record(iunit,atime,nvers,nrec,nkn,nel,nlv,iflag,ierr)

! returns info on record in restart file and skips data records
!
! in iflag returns availability of specific data

	use mod_restart
	use shympi

	implicit none

	integer, intent(in) :: iunit
	double precision, intent(out) :: atime
	integer, intent(out) :: nvers,nrec,nkn,nel,nlv,iflag,ierr

	logical brewrite
	integer iuout
	integer ibarcl,iconz,iwvert,ieco,imerc,iturb,ibfm,issedi
	integer iheat_rst
	integer idfile
	integer date,time,it,id,ios
	integer nmax,ialloc

	integer, allocatable :: ival(:)
	real, allocatable :: rval2d(:)
	real, allocatable :: rval2d3(:)
	real, allocatable :: rval3d1(:)
	real, allocatable :: rval3d2(:)
	real, allocatable :: rval3d3(:)

	logical eco_writes_restart

	iuout = 0		!set > 0 to dump the records read to this unit
	brewrite = iuout > 0

	read(iunit,iostat=ios) idfile,nvers,nrec
	if( ios < 0 ) then
	  ierr = -1
	  return
	else if( ios > 0 ) then
	  write(6,*) 'rst_skip_record: error in reading restart file'
	  ierr = 1
	  return
	end if
        ierr = 0

	nvers_rst = nvers
	iheatflag_rst = 0	!the writer's heat flag, read from version 20
	itdrag_rst = 0		!the writer's itdrag, read from version 20

	date = 0
	time = 0
	iflag = 0

        if( nvers >= 9 ) then
          read(iunit,iostat=ios) date,time
          call rst_check_read(ios,'date/time')
        end if
        if( nvers >= 11 ) then
          read(iunit,iostat=ios) atime
          call rst_check_read(ios,'atime')
        end if

	if( nvers <= 10 ) then
	  it = idfile
	  atime = 0.
	  if( date > 0 ) call dts_to_abs_time(date,time,atime)
	  atime = atime + it
	else if( idfile /= idfrst ) then
	  write(6,*) 'idfile,idfrst: ',idfile,idfrst
	  write(6,*) 'rst_skip_record: error in idfrst... no restart format'
	  ierr = 7
	  return
	end if
	if( nvers < 3 .or. nvers > nvmax ) then	!as rst_read_record (RST-7)
	  write(6,*) 'rst_skip_record: unsupported restart file version ' &
     &		,nvers,' (this build reads versions 3 to ',nvmax,')'
	  ierr = 1
	  return
	end if

        read(iunit,iostat=ios) nkn,nel,nlv
        call rst_check_read(ios,'nkn/nel/nlv')

	! the 3d buffers hold element records (nlv*nel: utlnv, vtlnv) and
	! node records (nlv*nkn: saltv, tempv, rhov; (nlv+1)*nkn: wlnv),
	! so size them for the larger of the two -- nkn > nel is legal
	nmax = max(nkn,nel)
	allocate(ival(nel),rval2d(nkn),rval2d3(3*nel) &
     &		,rval3d1((nlv+1)*nmax),rval3d2((nlv+1)*nmax) &
     &		,rval3d3((nlv+1)*nmax),stat=ialloc)
	if( ialloc /= 0 ) then
	  write(6,*) 'nkn,nel,nlv: ',nkn,nel,nlv
	  call shympi_abort_internal( &
     &		'rst_skip_record: buffer allocation failed')
	end if

	if( brewrite ) then
	  write(iuout,*) 'rst: new time record'
          write(iuout,*) idfile,nvers,nrec
          write(iuout,*) date,time
          write(iuout,*) atime
          write(iuout,*) nkn,nel,nlv
	end if

	id = id_hydro_rst
	call rst_add_flag(id,iflag)

	call rst_read_vertical(iunit,nvers,nkn,nel,nlv)

	if( brewrite ) then
	  write(iuout,*) 'rst: vertical'
	  write(iuout,*) hlvrst
	  write(iuout,*) ilhrst
	  write(iuout,*) ilhkrst
	end if

	read(iunit,iostat=ios) ival(1:nel)
	call rst_check_read(ios,'iwegv')
	read(iunit,iostat=ios) rval2d(1:nkn)
	call rst_check_read(ios,'znv')
	read(iunit,iostat=ios) rval2d3(1:3*nel)
	call rst_check_read(ios,'zenv')
	read(iunit,iostat=ios) rval3d1(1:nlv*nel)
	call rst_check_read(ios,'utlnv')
	read(iunit,iostat=ios) rval3d2(1:nlv*nel)
	call rst_check_read(ios,'vtlnv')

	if( brewrite ) then
	  write(iuout,*) 'rst: iwegv'
	  write(iuout,*) ival(1:nel)
	  write(iuout,*) 'rst: znv'
	  write(iuout,*) rval2d(1:nkn)
	  write(iuout,*) 'rst: zenv'
	  write(iuout,*) rval2d3(1:3*nel)
	  write(iuout,*) 'rst: utlnv'
	  write(iuout,*) rval3d1(1:nlv*nel)
	  write(iuout,*) 'rst: vtlnv'
	  write(iuout,*) rval3d2(1:nlv*nel)
	end if

	if( nvers .eq. 18 ) then	!upstream shyfemcm old-time levels
	  read(iunit,iostat=ios) ival(1:nel)
	  call rst_check_read(ios,'iwetv')
	  read(iunit,iostat=ios) rval2d(1:nkn)
	  call rst_check_read(ios,'zov')
	  read(iunit,iostat=ios) rval2d3(1:3*nel)
	  call rst_check_read(ios,'zeov')
	  if( brewrite ) then
	    write(iuout,*) 'rst: iwetv'
	    write(iuout,*) ival(1:nel)
	    write(iuout,*) 'rst: zov'
	    write(iuout,*) rval2d(1:nkn)
	    write(iuout,*) 'rst: zeov'
	    write(iuout,*) rval2d3(1:3*nel)
	  end if
	end if

	if( nvers .ge. 20 ) then	!iwetv evapv itdrag windcd heatflag tws dtw
	  read(iunit,iostat=ios) ival(1:nel)
	  call rst_check_read(ios,'iwetv')
	  if( brewrite ) then
	    write(iuout,*) 'rst: iwetv'
	    write(iuout,*) ival(1:nel)
	  end if
	  read(iunit,iostat=ios) rval2d(1:nkn)
	  call rst_check_read(ios,'evapv')
	  if( brewrite ) then
	    write(iuout,*) 'rst: evapv'
	    write(iuout,*) rval2d(1:nkn)
	  end if
	  read(iunit,iostat=ios) itdrag_rst
	  call rst_check_read(ios,'itdrag')	!exported (rstinf lists it)
	  if( brewrite ) then
	    write(iuout,*) 'rst: itdrag'
	    write(iuout,*) itdrag_rst
	  end if
	  read(iunit,iostat=ios) rval2d(1:nkn)
	  call rst_check_read(ios,'windcd')
	  if( brewrite ) then
	    write(iuout,*) 'rst: windcd'
	    write(iuout,*) rval2d(1:nkn)
	  end if
	  read(iunit,iostat=ios) iheat_rst
	  call rst_check_read(ios,'heat flag')
	  iheatflag_rst = iheat_rst	!export the heat flag (rstinf lists it)
	  if( brewrite ) then
	    write(iuout,*) 'rst: heat flag'
	    write(iuout,*) iheat_rst
	  end if
	  read(iunit,iostat=ios) rval2d(1:nkn)
	  call rst_check_read(ios,'tws')
	  if( brewrite ) then
	    write(iuout,*) 'rst: tws'
	    write(iuout,*) rval2d(1:nkn)
	  end if
	  read(iunit,iostat=ios) rval2d(1:nkn)
	  call rst_check_read(ios,'dtw')
	  if( brewrite ) then
	    write(iuout,*) 'rst: dtw'
	    write(iuout,*) rval2d(1:nkn)
	  end if
	end if

	if( nvers .ge. 4 ) then
	  id = id_depth_rst
	  call rst_add_flag(id,iflag)
	  read(iunit,iostat=ios) rval2d3(1:3*nel)
	  call rst_check_read(ios,'hm3v')
	  if( brewrite ) then
	    write(iuout,*) 'rst: hm3v'
	    write(iuout,*) rval2d3(1:3*nel)
	  end if
	end if

	if( nvers .ge. 5 ) then
	  id = id_barcl_rst
	  read(iunit,iostat=ios) ibarcl
	  call rst_check_read(ios,'ibarcl')
	  if( ibarcl .gt. 0 ) then
	    call rst_add_flag(id,iflag)
	    read(iunit,iostat=ios) rval3d1(1:nlv*nkn)
	    call rst_check_read(ios,'saltv')
	    read(iunit,iostat=ios) rval3d2(1:nlv*nkn)
	    call rst_check_read(ios,'tempv')
	    read(iunit,iostat=ios) rval3d3(1:nlv*nkn)
	    call rst_check_read(ios,'rhov')
	    if( brewrite ) then
	      write(iuout,*) 'rst: saltv'
	      write(iuout,*) rval3d1(1:nlv*nkn)
	      write(iuout,*) 'rst: tempv'
	      write(iuout,*) rval3d2(1:nlv*nkn)
	      write(iuout,*) 'rst: rhov'
	      write(iuout,*) rval3d3(1:nlv*nkn)
	    end if
	  end if
	end if

	if( nvers .ge. 15 ) then
	  id = id_gotm_rst
	  read(iunit,iostat=ios) iturb
	  call rst_check_read(ios,'iturb')
	  iturb_rst = iturb	!export the writer's closure (rstinf lists it)
	  if( iturb .eq. 1 ) then
	    call rst_add_flag(id,iflag)
	    call skip_restart_gotm(iunit)
	  else if( iturb .eq. 2 ) then
	    if( nvers .ge. 20 ) then	!k-epsilon state (#304)
	      call rst_add_flag(id,iflag)
	      read(iunit,iostat=ios) rval3d1(1:(nlv+1)*nkn)
	      call rst_check_read(ios,'tken')
	      if( brewrite ) then
	        write(iuout,*) 'rst: tken'
	        write(iuout,*) rval3d1(1:(nlv+1)*nkn)
	      end if
	      read(iunit,iostat=ios) rval3d1(1:(nlv+1)*nkn)
	      call rst_check_read(ios,'eps')
	      if( brewrite ) then
	        write(iuout,*) 'rst: eps'
	        write(iuout,*) rval3d1(1:(nlv+1)*nkn)
	      end if
	      read(iunit,iostat=ios) rval3d1(1:(nlv+1)*nkn)
	      call rst_check_read(ios,'visv')
	      if( brewrite ) then
	        write(iuout,*) 'rst: visv'
	        write(iuout,*) rval3d1(1:(nlv+1)*nkn)
	      end if
	      read(iunit,iostat=ios) rval3d1(1:(nlv+1)*nkn)
	      call rst_check_read(ios,'difv')
	      if( brewrite ) then
	        write(iuout,*) 'rst: difv'
	        write(iuout,*) rval3d1(1:(nlv+1)*nkn)
	      end if
	    end if
	  end if
	end if

	if( nvers .ge. 6 ) then
	  id = id_conz_rst
	  read(iunit,iostat=ios) iconz
	  call rst_check_read(ios,'iconz')
	  iconz_rst = iconz	!export tracer count (rst2shy needs it)
	  if( iconz .gt. 0 ) then
	    call rst_add_flag(id,iflag)
	    call skip_restart_conz(iunit,iconz)
	  end if
	end if

	if( nvers .ge. 7 ) then
	  id = id_wvert_rst
	  read(iunit,iostat=ios) iwvert
	  call rst_check_read(ios,'iwvert')
	  if( iwvert .gt. 0 ) then
	    call rst_add_flag(id,iflag)
	    read(iunit,iostat=ios) rval3d1(1:(nlv+1)*nkn)
	    call rst_check_read(ios,'wlnv')
	    if( brewrite ) then
	      write(iuout,*) 'rst: wlnv'
	      write(iuout,*) rval3d1(1:(nlv+1)*nkn)
	    end if
	  end if
	end if

	if( nvers .ge. 8 ) then
	  id = id_eco_rst
          read(iunit,iostat=ios) ieco
          call rst_check_read(ios,'ieco')
          if( ieco .gt. 0 ) then
	    ! as rst_read_record: available only if this build's model
	    ! writes ecological records (an AQUABC file holds none)
	    if( eco_writes_restart() ) call rst_add_flag(id,iflag)
	    call skip_restart_eco(iunit)
          end if
        end if

	if( nvers .ge. 12 ) then
	  id = id_merc_rst
          read(iunit,iostat=ios) imerc
          call rst_check_read(ios,'imerc')
          if( imerc .gt. 0 ) then
	    call rst_add_flag(id,iflag)
	    call skip_restart_mercury(iunit)
          end if
        end if

	if( nvers .ge. 17 ) then
	  id = id_bfm_rst
          read(iunit,iostat=ios) ibfm
          call rst_check_read(ios,'ibfm')
          if( ibfm .gt. 0 ) then
	    call rst_add_flag(id,iflag)
	    call skip_restart_bfm(iunit)
          end if
        end if

	if( nvers .ge. 19 ) then
	  id = id_ssedi_rst
          read(iunit,iostat=ios) issedi
          call rst_check_read(ios,'issedi')
          if( issedi .gt. 0 ) then
	    call rst_add_flag(id,iflag)
	    call skip_restart_ssedi(iunit)
          end if
        end if

	ierr = 0
	return
	end

!*******************************************************************

        subroutine rst_read_record(iunit,atime,iflag,ierr)

! reads one record of restart data
!
! iflag is returned, which indicates the available data in the file
! this can be different from the actually read data (if not wanted)

	use mod_geom_dynamic
	use mod_ts
	use mod_hydro_vel
	use mod_hydro
	use levels, only : nlvdi,nlv,ilhv,ilhkv
	use basin
	use mod_restart
	use mod_keps, only : brst_keps
	use shympi

        implicit none

        integer iunit		!unti from which to read
        double precision atime	!absolute time
        integer iflag		!available data, not necessarily read data
        integer ierr            !error code - different from 0 if error

	integer it,idfile,id,ios
        integer ii,l,ie,k,i
        integer nvers,nversaux,nrec
        integer nknaux,nelaux,nlvaux
	integer ibarcl,iconz,iwvert,ieco,imerc,iturb,ibfm,issedi
	integer date,time
	real, allocatable :: hlvaux(:)

	logical, parameter :: be = .true.
	logical, parameter :: bn = .false.

	logical rst_want_restart
	logical eco_writes_restart

        read(iunit,iostat=ios) idfile,nvers,nrec
        if( ios < 0 ) then
          ierr = -1
          return
        else if( ios > 0 ) then
          write(6,*) 'error reading header of restart file...'
          write(6,*) 'iostat = ',ios
          flush(6)
          call shympi_abort_internal( &
     &		'restart: truncated/failed read of header')
        end if
        if( nvers .lt. 3 ) then
          write(6,*) 'error reading restart file...'
          write(6,*) 'nvers: ',nvers
          flush(6)
          call shympi_abort_internal( &
     &		'restart: unsupported restart file version')
        end if
        ! version 18 is read as UPSTREAM shyfemcm layout (old-time-level
        ! hydro state: iwetv, zov, zeov). The short-lived fork v18 (ssedi
        ! layout, written only 2026-07-21/22) is NOT readable and fails
        ! with a record-read error - regenerate such files (version 19).

        ierr = 0

	nvers_rst = nvers
	bsetweg_rst = .false.	!set if this record restores iwetv (v20)
	brst_keps = .false.	!set if this record restores k-epsilon (v20)

	date = 0
	time = 0
	iflag = 0
	iconz_rst = 0	!a record before version 6 has no tracers (rst2shy)

        if( nvers >= 9 ) then
          read(iunit,iostat=ios) date,time
          call rst_check_read(ios,'date/time')
        end if
        if( nvers >= 11 ) then
          read(iunit,iostat=ios) atime
          call rst_check_read(ios,'atime')
        end if

	if( nvers <= 10 ) then
	  it = idfile
	  atime = 0.
	  if( date > 0 ) call dts_to_abs_time(date,time,atime)
	  atime = atime + it
	else if( idfile /= idfrst ) then
	  write(6,*) 'rst_read_record: error in idfrst... ' &
     &                // 'no restart format'
	  ierr = 7
	  return
	end if
	if( nvers > nvmax ) then	!a newer layout is unknown (RST-7)
	  write(6,*) 'error reading restart file...'
	  write(6,*) 'nvers: ',nvers,' (this build reads versions up to ' &
     &		,nvmax,')'
	  flush(6)
	  call shympi_abort_internal( &
     &		'restart: unsupported restart file version')
	end if

          read(iunit,iostat=ios) nknaux,nelaux,nlvaux
          call rst_check_read(ios,'nkn/nel/nlv')
          if( nknaux .ne. nkn_global .or. &
     &        nelaux .ne. nel_global .or. &
     &        nlvaux .ne. nlv_global ) then
            write(6,*) 'error reading restart file...'
            write(6,*) 'nkn,nel,nlv:'
            write(6,*) 'shyfem:  ',nkn,nel,nlv
            write(6,*) 'rstfile: ',nknaux,nelaux,nlvaux
            flush(6)
            call shympi_abort_internal( &
     &		'restart: nkn/nel/nlv incompatible with running basin')
          end if

	  call rst_read_vertical(iunit,nvers,nkn,nel,nlv)

	  !N26: validate vertical layer structure (hlv/ilhv/ilhkv) just
	  !read from the restart file against the running basin's own
	  !vertical structure -- aborts on mismatch instead of silently
	  !loading 3d fields onto an incompatible layer geometry
	  !the file holds the layer depths of the whole basin (nlv_global
	  !of them, hlv_global), also when a process has fewer levels
	  !(nlv < nlv_global) - compare them with the whole basin's (#278)
	  call rst_get_vertical(nkn,nel,nlv_global,nvers,hlv_global &
     &				,ilhv,ilhkv)

	  id = id_hydro_rst
	  call rst_add_flag(id,iflag)
	  if( rst_want_restart(id) ) then
	    call restart_read_value(iunit,be,iwegv)
	    call restart_read_value(iunit,bn,znv)
	    call restart_read_value(iunit,be,3,zenv)
	    call restart_read_value(iunit,be,utlnv)
	    call restart_read_value(iunit,be,vtlnv)
	  else
            read(iunit,iostat=ios)
            call rst_check_read(ios,'iwegv (skip)')
            read(iunit,iostat=ios)
            call rst_check_read(ios,'znv (skip)')
            read(iunit,iostat=ios)
            call rst_check_read(ios,'zenv (skip)')
            read(iunit,iostat=ios)
            call rst_check_read(ios,'utlnv (skip)')
            read(iunit,iostat=ios)
            call rst_check_read(ios,'vtlnv (skip)')
	  end if

	  if( nvers .eq. 18 ) then
	    ! upstream shyfemcm v18: old-time-level hydro state (iwetv,
	    ! zov, zeov; utlov/vtlov are commented out upstream and NOT
	    ! in the file). Records must be consumed to keep the stream
	    ! in sync; of the values only iwetv survives - zov/zeov are
	    ! re-derived from znv/zenv by init_old_vars right after the
	    ! restart (exact old-time-level fidelity not implemented).
	    ! NOTE: nvers=18 files written by this fork on 2026-07-21/22
	    ! carry the ssedi layout instead and cannot be read -
	    ! regenerate them (they now write as version 19).
	    if( rst_want_restart(id) ) then
	      call restart_read_value(iunit,be,iwetv)
	      call restart_read_value(iunit,bn,zov)
	      call restart_read_value(iunit,be,3,zeov)
	    else
	      read(iunit,iostat=ios)
	      call rst_check_read(ios,'iwetv (skip)')
	      read(iunit,iostat=ios)
	      call rst_check_read(ios,'zov (skip)')
	      read(iunit,iostat=ios)
	      call rst_check_read(ios,'zeov (skip)')
	    end if
	  end if

	  if( nvers .ge. 20 ) then
	    ! iwetv, evapv, itdrag, windcd, heat flag, tws, dtw (#303 #304)
	    id = id_hydro_rst
	    call rst_read_hydro_v20(iunit,rst_want_restart(id))
	  end if

          if( nvers .ge. 4 ) then
	    id = id_depth_rst
	    call rst_add_flag(id,iflag)
	    if( rst_want_restart(id) ) then
	      call restart_read_value(iunit,be,3,hm3v)
	    else
              read(iunit,iostat=ios)
              call rst_check_read(ios,'hm3v (skip)')
	    end if
          end if

          if( nvers .ge. 5 ) then
	    id = id_barcl_rst
            read(iunit,iostat=ios) ibarcl
	    call rst_check_read(ios,'ibarcl')
	    ibarcl_rst = ibarcl
            if( ibarcl .gt. 0 ) then
	      call rst_add_flag(id,iflag)
	      if( rst_want_restart(id) ) then
	        call restart_read_value(iunit,bn,saltv)
	        call restart_read_value(iunit,bn,tempv)
	        call restart_read_value(iunit,bn,rhov)
	      else
                read(iunit,iostat=ios)
                call rst_check_read(ios,'saltv (skip)')
                read(iunit,iostat=ios)
                call rst_check_read(ios,'tempv (skip)')
                read(iunit,iostat=ios)
                call rst_check_read(ios,'rhov (skip)')
	      end if
            end if
          end if

	  if( nvers .ge. 15 ) then
	    id = id_gotm_rst
	    read(iunit,iostat=ios) iturb
	    call rst_check_read(ios,'iturb')
	    iturb_rst = iturb	!the writer's closure (handle_gotm_init)
	    if( iturb .eq. 1 ) then
	      call rst_add_flag(id,iflag)
	      if( rst_want_restart(id) ) then
	        call read_restart_gotm(iunit)
	      else
	        call skip_restart_gotm(iunit)
	      end if
	    else if( iturb .eq. 2 ) then
	      if( nvers .ge. 20 ) then	!k-epsilon state (#304)
	        call rst_add_flag(id,iflag)
	        call rst_read_keps(iunit,rst_want_restart(id))
	      end if
	    end if
	  end if

          if( nvers .ge. 6 ) then
	    id = id_conz_rst
            read(iunit,iostat=ios) iconz
	    call rst_check_read(ios,'iconz')
	    iconz_rst = iconz
	    if( iconz > 0 ) then
	      call rst_add_flag(id,iflag)
	      if( rst_want_restart(id) ) then
	        call read_restart_conz(iunit,iconz)
	      else
	        call skip_restart_conz(iunit,iconz)
	      end if
	    end if
	  end if

	  if( nvers .ge. 7 ) then
	    id = id_wvert_rst
	    read(iunit,iostat=ios) iwvert
	    call rst_check_read(ios,'iwvert')
	    iwvert_rst = iwvert
	    if( iwvert .gt. 0 ) then
	      call rst_add_flag(id,iflag)
	      if( rst_want_restart(id) ) then
	        call restart_read_value(iunit,bn,wlnv)
	      else
                read(iunit,iostat=ios)
                call rst_check_read(ios,'wlnv (skip)')
	      end if
	    end if
	  end if

	  if( nvers .ge. 8 ) then
	    id = id_eco_rst
	    read(iunit,iostat=ios) ieco
	    call rst_check_read(ios,'ieco')
	    ieco_rst = ieco
            if( ieco .gt. 0 ) then
	      ! id 6 is available only if this build's ecological model
	      ! writes records (eco_writes_restart). AQUABC writes none: its
	      ! newer files say ieco = 0, its older ones ieco > 0 with no
	      ! record, so its read and skip read nothing, the table shows id
	      ! 6 not available and not used, and rst_warn_cold_start says
	      ! that the ecology starts from its initial conditions. The NONE
	      ! dummy's read and skip still stop (the records of a real model
	      ! cannot be skipped there).
	      if( eco_writes_restart() ) call rst_add_flag(id,iflag)
	      if( rst_want_restart(id) ) then
	        call read_restart_eco(iunit)
	      else
	        call skip_restart_eco(iunit)
	      end if
	    end if
          end if

	  if( nvers .ge. 12 ) then
	    id = id_merc_rst
	    read(iunit,iostat=ios) imerc
	    call rst_check_read(ios,'imerc')
	    imerc_rst = imerc
            if( imerc .gt. 0 ) then
	      call rst_add_flag(id,iflag)
	      if( rst_want_restart(id) ) then
	        call read_restart_mercury(iunit)
	      else
	        call skip_restart_mercury(iunit)
	      end if
	    end if
          end if


	  if( nvers .ge. 17 ) then
	    id = id_bfm_rst
	    read(iunit,iostat=ios) ibfm
	    call rst_check_read(ios,'ibfm')
            if( ibfm .gt. 0 ) then
	      call rst_add_flag(id,iflag)
	      if( rst_want_restart(id) ) then
                call bfm_init_for_restart()
	        call read_restart_bfm(iunit)
	      else
	        call skip_restart_bfm(iunit)
	      end if
	    end if
          end if

	  if( nvers .ge. 19 ) then
	    id = id_ssedi_rst
	    read(iunit,iostat=ios) issedi
	    call rst_check_read(ios,'issedi')
            if( issedi .gt. 0 ) then
	      call rst_add_flag(id,iflag)
	      if( rst_want_restart(id) ) then
	        call read_restart_ssedi(iunit)	!N25: bed mass (conza)
	      else
	        call skip_restart_ssedi(iunit)
	      end if
	    end if
          end if

        return
        end

!*******************************************************************

	subroutine rst_read_hydro_v20(iunit,bwant)

! reads the records that version 20 adds to the hydro block, after
! vtlnv (#303 #304), and applies them by these rules:
!
!   iwetv		always
!   evapv		only if qflux3d runs here (heat_flux_active, and T/S
!			not from an offline file, see below): only qflux3d
!			writes evapv, so else a restored value would be taken
!			from the water column (ievap = 1) for the whole run,
!			where a cold start keeps 0 (evap_init)
!   windcd		only if the writer's itdrag (the record before
!			windcd) and the reader's are the same and 3 (the
!			waves set it each step) or 4 with qflux3d running
!			here and the writer's heat flag set (COARE set it
!			there and sets it here each step); in every other
!			case windcd is the reader's dragco (windcd_init) or
!			is not used, and the file's values must not replace
!			it: a writer with itdrag = 0, or with itdrag = 4 but
!			no qflux3d (ibarcl = 0, no heat flux, T/S from an
!			offline file: heat flag 0), wrote its dragco, which
!			a reader with itdrag = 4 would use at the first step
!			(meteo_force runs before qflux3d) and on the nodes
!			that stay dry (qflux3d skips them). The heat flag
!			comes after windcd, so with itdrag = 4 windcd is
!			read into windcd_file and applied after the flag
!			(#323)
!   tws, dtw		only if the writer's heat flag is set (qflux3d ran
!			there) and qflux3d runs here; then brst_heat tells
!			qflux3d to keep them instead of its start-up values
!
! A run that reads T/S from an offline file (offline_reads_ts: idtoff =
! -2, -3 or -4 and below) never runs qflux3d: barocl returns before it
! at every step. heat_flux_active cannot see this (the offline module is
! set up after the restart read), so the reader asks offline_reads_ts,
! which decodes the STR's idtoff as handle_offline does (a number or a
! time span string, idtoff = '-2s', #323), and then treats the heat flux
! as not running: evapv, windcd (itdrag = 4), tws and dtw are not applied.
!
! with bwant false (flgrst without hydro) the seven records are skipped
! and nothing is applied; so too when a tool reads the file (btool_rst:
! rst2shy has no parameter table and no meteo arrays). bsetweg_rst =
! .true. tells rst_perform_restart that iwetv was restored, so that it
! resets the setweg clock.

	use mod_geom_dynamic, only : iwetv
	use mod_meteo, only : evapv,windcd,tws_heat,dtw_heat,brst_heat
	use mod_restart

	use para
	implicit none

	integer, intent(in) :: iunit	!unit of the restart file
	logical, intent(in) :: bwant	!hydro is wanted (flgrst)

	integer itoff		!idtoff
	logical bheat		!qflux3d runs in this run
	logical bskip		!read the seven records past
	logical bwind		!apply the file's windcd (itdrag = 3)
	logical bdrag4		!itdrag = 4 here and in the file
	integer ios,ierr
	integer itdrag		!this run's itdrag
	integer itdrag_file	!the writer's itdrag
	integer iheat_rst
	real, allocatable :: windcd_file(:)	!the file's windcd (itdrag = 4)

	logical, parameter :: be = .true.
	logical, parameter :: bn = .false.

	logical heat_flux_active
	logical offline_reads_ts

	bskip = .not. bwant
	if( btool_rst ) bskip = .true.

	if( bskip ) then
	  read(iunit,iostat=ios)
	  call rst_check_read(ios,'iwetv (skip)')
	  read(iunit,iostat=ios)
	  call rst_check_read(ios,'evapv (skip)')
	  read(iunit,iostat=ios)
	  call rst_check_read(ios,'itdrag (skip)')
	  read(iunit,iostat=ios)
	  call rst_check_read(ios,'windcd (skip)')
	  read(iunit,iostat=ios)
	  call rst_check_read(ios,'heat flag (skip)')
	  read(iunit,iostat=ios)
	  call rst_check_read(ios,'tws (skip)')
	  read(iunit,iostat=ios)
	  call rst_check_read(ios,'dtw (skip)')
	  if( btool_rst ) then
	    write(6,*) 'restart: iwetv, evapv, itdrag, windcd, heat flag,' &
     &			//' tws, dtw skipped (read by a tool)'
	  else
	    write(6,*) 'restart: iwetv, evapv, itdrag, windcd, heat flag,' &
     &			//' tws, dtw skipped (hydro not wanted)'
	  end if
	  return
	end if

	bheat = heat_flux_active()
	if( bheat ) then
	  if( offline_reads_ts() ) then	!barocl returns before qflux3d
	    bheat = .false.
	    itoff = nint(dgetpar('idtoff'))	!not in the write: it can stop
	    write(6,*) 'restart: T/S from the offline file (idtoff = ' &
     &			,itoff,'): qflux3d does not run'
	  end if
	end if

	call restart_read_value(iunit,be,iwetv)
	bsetweg_rst = .true.

	if( bheat ) then
	  call restart_read_value(iunit,bn,evapv)
	  write(6,*) 'restart: evapv applied'
	else
	  read(iunit,iostat=ios)
	  call rst_check_read(ios,'evapv (skip)')
	  write(6,*) 'restart: evapv not applied (no heat flux, evapv = 0)'
	end if

	read(iunit,iostat=ios) itdrag_file
	call rst_check_read(ios,'itdrag')
	itdrag = nint(getpar('itdrag'))
	bwind = .false.
	if( itdrag == itdrag_file ) then
	  if( itdrag == 3 ) bwind = .true.
	end if
	bdrag4 = ( itdrag == 4 .and. itdrag_file == 4 )

	! itdrag = 4: the heat flag, the record after windcd, decides too
	! (a writer whose qflux3d did not run wrote its dragco), so with
	! qflux3d running here the file's windcd waits in windcd_file and is
	! applied, or not, after the flag (#323); the log line comes then
	if( bwind ) then
	  call restart_read_value(iunit,bn,windcd)
	  write(6,*) 'restart: windcd applied (itdrag = ',itdrag,')'
	else if( bdrag4 .and. bheat ) then
	  allocate(windcd_file(size(windcd)),stat=ierr)
	  if( ierr /= 0 ) then
	    call shympi_abort_internal('rst_read_hydro_v20: allocation' &
     &			//' of windcd_file failed')
	  end if
	  call restart_read_value(iunit,bn,windcd_file)
	else
	  read(iunit,iostat=ios)
	  call rst_check_read(ios,'windcd (skip)')
	  if( .not. bdrag4 ) then
	    if( itdrag == itdrag_file ) then	!the same, neither 3 nor 4
	      write(6,'(a,i0,a)') ' restart: windcd not applied (itdrag = ' &
     &			,itdrag,' here and in the file; windcd is restored' &
     &			//' only with itdrag = 3 or 4)'
	    else
	      write(6,'(a,i0,a,i0,a)') ' restart: windcd not applied' &
     &			//' (file itdrag = ',itdrag_file &
     &			,', run itdrag = ',itdrag,')'
	    end if
	  end if
	end if

	read(iunit,iostat=ios) iheat_rst
	call rst_check_read(ios,'heat flag')

	if( bdrag4 ) then
	  if( bheat ) then
	    if( iheat_rst > 0 ) then
	      windcd = windcd_file
	      write(6,*) 'restart: windcd applied (itdrag = ',itdrag,')'
	    else
	      write(6,'(a,i0,a)') ' restart: windcd not applied (itdrag = ' &
     &			,itdrag,', file heat flag not set)'
	    end if
	  else
	    if( iheat_rst > 0 ) then
	      write(6,'(a,i0,a)') ' restart: windcd not applied (itdrag = ' &
     &			,itdrag,', no heat flux)'
	    else
	      write(6,'(a,i0,a)') ' restart: windcd not applied (itdrag = ' &
     &			,itdrag,', no heat flux, file heat flag not set)'
	    end if
	  end if
	end if

	brst_heat = .false.
	if( iheat_rst > 0 ) then
	  if( bheat ) then
	    call restart_read_value(iunit,bn,tws_heat)
	    call restart_read_value(iunit,bn,dtw_heat)
	    brst_heat = .true.
	    write(6,*) 'restart: tws, dtw applied (heat flag set)'
	  else
	    write(6,*) 'restart: tws, dtw not applied (no heat flux)'
	  end if
	else
	  write(6,*) 'restart: tws, dtw not applied (heat flag not set)'
	end if
	if( .not. brst_heat ) then
	  read(iunit,iostat=ios)
	  call rst_check_read(ios,'tws (skip)')
	  read(iunit,iostat=ios)
	  call rst_check_read(ios,'dtw (skip)')
	end if

	end subroutine rst_read_hydro_v20

!*******************************************************************

	subroutine rst_write_keps(iunit)

! writes the k-epsilon state into the turbulence block of a version 20
! record, after the writer's iturb (2) (#304): tken, eps, visv, difv
! (nodes x levels 0:nlv), gathered like the GOTM arrays, so it is called
! on every process

	use mod_keps, only : tken,eps
	use mod_diff_visc_fric, only : visv,difv
	use mod_restart, only : restart_write_value

	implicit none

	integer, intent(in) :: iunit	!unit of the restart file

	logical, parameter :: bn = .false.

	call restart_write_value(iunit,bn,tken)
	call restart_write_value(iunit,bn,eps)
	call restart_write_value(iunit,bn,visv)
	call restart_write_value(iunit,bn,difv)

	end subroutine rst_write_keps

!*******************************************************************

	subroutine rst_read_keps(iunit,bwant)

! reads the k-epsilon state of the turbulence block of a version 20
! record written with iturb = 2 (#304): tken, eps, visv, difv
!
! They are applied only if the turbulence block is wanted (bwant, flgrst
! flag 8) and this run uses k-epsilon too (iturb = 2). Then keps_init
! first gives rls its value (rls is not in the file, and keps never
! reads it), the four arrays are read over the others, visv and difv
! are also kept in visv_keps_rst and difv_keps_rst (set_eddy, called by
! init_others after the restart, sets visv = vistur and difv = diftur;
! handle_gotm_init puts them back), and brst_keps tells handle_gotm_init
! and keps_shell not to call keps_init.
!
! In any other case the four records are skipped, and nothing is
! applied: a run with another closure starts it as on a cold start (for
! GOTM, handle_gotm_init sees from iturb_rst that the file holds no GOTM
! arrays and calls gotm_internal_init). iturb is asked for only when the
! block is wanted, so that a tool that does not want it (rst2shy reads
! with flgrst 1111) and has no parameter table only skips the records.

	use mod_keps, only : tken,eps,brst_keps,visv_keps_rst,difv_keps_rst
	use mod_diff_visc_fric, only : visv,difv
	use mod_restart, only : restart_read_value

	use para
	implicit none

	integer, intent(in) :: iunit	!unit of the restart file
	logical, intent(in) :: bwant	!turbulence block wanted (flgrst)

	logical bapply		!apply the k-epsilon state
	integer iturb		!this run's closure
	integer i,ios,ierr

	logical, parameter :: bn = .false.

	iturb = 0
	bapply = .false.
	if( bwant ) then
	  iturb = nint(getpar('iturb'))
	  if( iturb == 2 ) bapply = .true.
	end if

	if( .not. bapply ) then
	  do i=1,4
	    read(iunit,iostat=ios)
	    call rst_check_read(ios,'k-epsilon state (skip)')
	  end do
	  if( bwant ) then
	    write(6,*) 'restart: k-epsilon state not applied (iturb = ' &
     &			,iturb,')'
	  else
	    write(6,*) 'restart: k-epsilon state not applied' &
     &			//' (turbulence not wanted)'
	  end if
	  return
	end if

	call keps_init		!rls, which the file does not hold
	call restart_read_value(iunit,bn,tken)
	call restart_read_value(iunit,bn,eps)
	call restart_read_value(iunit,bn,visv)
	call restart_read_value(iunit,bn,difv)

	! a multi-record file is read record by record: allocated once
	if( .not. allocated(visv_keps_rst) ) then
	  allocate(visv_keps_rst(lbound(visv,1):ubound(visv,1) &
     &			,lbound(visv,2):ubound(visv,2)),stat=ierr)
	  if( ierr /= 0 ) then
	    call shympi_abort_internal('rst_read_keps: allocation failed')
	  end if
	end if
	if( .not. allocated(difv_keps_rst) ) then
	  allocate(difv_keps_rst(lbound(difv,1):ubound(difv,1) &
     &			,lbound(difv,2):ubound(difv,2)),stat=ierr)
	  if( ierr /= 0 ) then
	    call shympi_abort_internal('rst_read_keps: allocation failed')
	  end if
	end if
	visv_keps_rst = visv
	difv_keps_rst = difv
	brst_keps = .true.

	write(6,*) 'restart: k-epsilon state applied (tken, eps, visv, difv)'

	end subroutine rst_read_keps

!*******************************************************************

	subroutine rst_check_read(ios,name)

! aborts cleanly (collective-safe) if a restart file record read
! failed partway through, instead of an uncontrolled crash (N24).
!
! this only covers reads once a record's header has already been
! confirmed to exist -- an end-of-file here means the record that
! was being written is truncated (e.g. a walltime-killed job), not a
! legitimate "no more records" condition (that is still handled at
! the header read in rst_read_record, which returns ierr=-1 and lets
! the caller fall back to the last complete record read so far)

	use shympi

	implicit none

	integer ios
	character*(*) name

	if( ios == 0 ) return

	write(6,*) 'error reading restart file record: ',trim(name)
	write(6,*) 'iostat = ',ios
	if( ios < 0 ) then
	  write(6,*) 'unexpected end of file - restart record is truncated'
	end if

	flush(6)
	call shympi_abort_internal( &
     &		'restart: truncated/failed read of '//trim(name))

	end subroutine rst_check_read

!*******************************************************************

	subroutine rst_read_vertical(iunit,nvers,nkn,nel,nlv)

! nkn,... are local values

	use mod_restart
	use shympi

	implicit none

	integer, intent(in) :: iunit
	integer, intent(in) :: nvers
	integer, intent(in) :: nkn,nel,nlv
	integer ierr
	integer ios
	integer nlvaux

	logical, parameter :: be = .true.
	logical, parameter :: bn = .false.

	! in the model nlv_global is already sized by shympi; standalone
	! tools (rstinf, rst2shy) read the file before any basin/shympi
	! sizing, so fall back to the file header's nlv there
	nlvaux = nlv_global
	if( nlvaux <= 0 ) nlvaux = nlv

	if( .not. allocated(hlvrst) ) then
	  allocate(hlvrst(nlvaux),stat=ierr)
	  if( ierr /= 0 ) then
	    write(6,*) 'rst_read_vertical: allocation failed (hlvrst)'
	    call shympi_abort_internal('rst_read_vertical: allocation failed')
	  end if
	  allocate(ilhrst(nel),stat=ierr)
	  if( ierr /= 0 ) then
	    write(6,*) 'rst_read_vertical: allocation failed (ilhrst)'
	    call shympi_abort_internal('rst_read_vertical: allocation failed')
	  end if
	  allocate(ilhkrst(nkn),stat=ierr)
	  if( ierr /= 0 ) then
	    write(6,*) 'rst_read_vertical: allocation failed (ilhkrst)'
	    call shympi_abort_internal('rst_read_vertical: allocation failed')
	  end if
	  hlvrst = 0.
	  ilhrst = 0
	  ilhkrst = 0
	end if

	! the writer writes the vertical structure when the WHOLE basin has
	! more than one level (nlv_global > 1, rst_write_record), so decide
	! on nlvaux: a process with one level of its own (nlv == 1) in a 3D
	! basin must read the three records too, or it reads them as the
	! records that follow (iwegv, znv, zenv, ...) (#278)
	if( nvers .ge. 14 .and. nlvaux == 1 ) then
	  hlvrst = 10000.
	  ilhrst = 1
	  ilhkrst = 1
	else
	  if( nvers .ge. 10 ) then
	    read(iunit,iostat=ios) hlvrst
	    call rst_check_read(ios,'hlv')
	  end if
	  if( nvers .ge. 13 ) then
	    call restart_read_value(iunit,be,ilhrst)
	    call restart_read_value(iunit,bn,ilhkrst)
	  end if
	end if

	return
	end

!*******************************************************************

	subroutine rst_get_vertical(nkn,nel,nlv,nvers,hlv,ilhv,ilhkv)

! validates the vertical layer structure just read from the restart
! file (hlvrst,ilhrst,ilhkrst, filled by rst_read_vertical) against
! the running basin's own vertical structure (hlv,ilhv,ilhkv) (N26).
!
! previously this routine was dead code (never called) and, when it
! was called, blindly overwrote the caller's hlv/ilhv/ilhkv with the
! restart file's values instead of checking them -- so a restart file
! written with a different vertical discretization (but the same nlv)
! was accepted silently and 3d fields ended up mapped onto the wrong
! layer geometry. this now aborts on any mismatch instead.
!
! nvers gates what was actually written to the file: hlv is only
! present from version 10 on, ilhv/ilhkv only from version 13 on (see
! rst_read_vertical) -- older files legitimately have nothing to
! validate here and must not be flagged as incompatible.
!
! nkn,nel are local, nlv and hlv those of the whole basin (nlv_global,
! hlv_global): the file holds the layer depths of the whole basin, and
! a process may have fewer levels of its own (#278). ilhrst/ilhkrst
! hold the values of the process's local elements and nodes (ghosts
! included), as ilhv/ilhkv.

	use mod_restart
	use shympi

	implicit none

	integer, intent(in) :: nkn,nel,nlv,nvers
	real, intent(in) :: hlv(nlv)
	integer, intent(in) :: ilhv(nel)
	integer, intent(in) :: ilhkv(nkn)

	logical bhlv,bilh

	if( nkn <= 0 .or. nel <= 0 .or. nlv <= 0 ) then
	  write(6,*) 'nkn,nel,nlv: ',nkn,nel,nlv
	  flush(6)
	  call shympi_abort_internal('rst_get_vertical: error in parameters')
	end if

	if( .not. allocated(hlvrst) ) then
	  write(6,*) 'rst_get_vertical: hlvrst not allocated'
	  flush(6)
	  call shympi_abort_internal( &
     &		'rst_get_vertical: hlvrst not allocated')
	end if
	if( nlv /= size(hlvrst) .or. &
     &      nkn /= size(ilhkrst) .or. &
     &      nel /= size(ilhrst) ) then
	  write(6,*) 'nkn: ',nkn,size(ilhkrst)
	  write(6,*) 'nel: ',nel,size(ilhrst)
	  write(6,*) 'nlv: ',nlv,size(hlvrst)
	  flush(6)
	  call shympi_abort_internal( &
     &		'restart: vertical structure array size mismatch')
	end if

	bhlv = ( nvers >= 10 )		!hlv only written from this version on
	bilh = ( nvers >= 13 )		!ilhv/ilhkv only written from here on

	if( bhlv ) then
	  if( any( hlv /= hlvrst ) ) then
	    write(6,*) 'restart file hlv:  ',hlvrst
	    write(6,*) 'running basin hlv: ',hlv
	    flush(6)
	    call shympi_abort_internal( &
     &	      'restart: vertical layer depths (hlv) incompatible'// &
     &	      ' with running basin')
	  end if
	end if

	if( bilh ) then
	  if( any( ilhv /= ilhrst ) ) then
	    write(6,*) 'restart: element layer counts (ilhv) incompatible'// &
     &	      ' with running basin'
	    flush(6)
	    call shympi_abort_internal( &
     &	      'restart: element layer counts (ilhv) incompatible'// &
     &	      ' with running basin')
	  end if
	  if( any( ilhkv /= ilhkrst ) ) then
	    write(6,*) 'restart: node layer counts (ilhkv) incompatible'// &
     &	      ' with running basin'
	    flush(6)
	    call shympi_abort_internal( &
     &	      'restart: node layer counts (ilhkv) incompatible'// &
     &	      ' with running basin')
	  end if
	end if

	return
	end

!*******************************************************************

	subroutine init_old_vars

! this copies vars just read to old so that they are available

	use mod_hydro_vel
	use mod_hydro
	!use mod_hydro_print
	!use mod_hydro_baro

	implicit none

	zeov = zenv
	zov = znv
	utlov = utlnv
	vtlov = vtlnv
	wlov = wlnv

        !call make_new_depth
        !call copy_depth
        !call make_new_depth

	!call ttov
	!call uvint
	!call uvtopr
	!call uvtop0

        !upro  = uprv
        !vpro  = vprv
        !uov   = unv
        !vov   = vnv
        !ulov  = ulnv
        !vlov  = vlnv

	end

!*******************************************************************
!*******************************************************************
!*******************************************************************

	function rst_is_rst_file(file)

! finds out if file is a restart file

	use mod_restart

	implicit none

	logical rst_is_rst_file
	character*(*) file

	integer idfile,nvers,nrec,ios,iu

	rst_is_rst_file = .false.

	open(newunit=iu,file=file,status='old',form='unformatted',iostat=ios)
	if( ios /= 0 ) return
	read(iu,iostat=ios) idfile,nvers,nrec
	if( ios /= 0 ) then
	  close(iu)
	  return
	end if
	close(iu)

	if( nvers <= 10 ) then
	  if( nrec /= 1 ) return
	else if( idfile /= idfrst ) then
	  return
	end if

	rst_is_rst_file = .true.

	return
	end

!*******************************************************************
!*******************************************************************
!*******************************************************************

        subroutine write_flags(iflag)

        use mod_restart

        implicit none

        integer iflag

        integer id,ivalue
        logical bread
        logical bit10_is_set
        integer bit10_return_value

        write(6,*) 'Meaning of iflag:'
        write(6,*) '         id        flag   set   description'

        do id=1,nidmax
          bread = bit10_is_set(iflag,id)
          ivalue = bit10_return_value(id)
          write(6,*) id,ivalue,'   ',bread,'  ',descript_rst(id)
        end do

        end

!*******************************************************************
!*******************************************************************
!*******************************************************************

	function rst_is_set(id,iflag)
	implicit none
	logical rst_is_set
	integer id,iflag
	logical bit10_is_set
	rst_is_set = .true.
	if( iflag == -1 ) return
	rst_is_set = bit10_is_set(iflag,id)
	end

	subroutine rst_add_flag(id,iflag)
	implicit none
	integer id,iflag
	integer bit10_return_value
	iflag = iflag + bit10_return_value(id)
	end

	function has_restart(id)
	implicit none
	logical has_restart
	integer id
	logical rst_use_restart
	has_restart = rst_use_restart(id)
	end

!*******************************************************************
!*******************************************************************
!*******************************************************************


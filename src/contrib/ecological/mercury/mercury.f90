
!--------------------------------------------------------------------------
!
!    Copyright (C) 2016  Georg Umgiesser
!    Copyright (C) 2017-2018,2020  Donata Melaku Canu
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

! mercury routines
!
! contents :
!
! revision log :
!
! 15.05.2016    ggu     started mercury from bio3d
! 17.05.2017    dmc     updated with merc_water
! 17.05.2017    dmc     and volatilization routine wind dependent
! 02.08.2018    dmc     add solids in water and at the bottom
! 05.09.2018    dmc	Hg0atm è immesso cost in mercury_react,
! ...                   da inserire come file esterno attraverso main
! 24.02.2020    dmc     tcek reads from subroutine init_crit_thre_erosio
! ...                   according to element type--> node
! 22.11.2020    ggu     some more on restart
! 21.03.2023    ggu     cleaning code
! 24.11.2026    arb     no headers for station debug files (#264)
! 28.12.2026    arb     no OpenMP over variables on several MPI processes
!
!********************************************************************
!
! notes :
!
! State variables used: (mercury) 
!
! State variables used: (mercury)
! Hg0           81      1
! Hg2           82      2
! Hg3           83      3
! msed1         84      4
! msed2         85      5 
!
!********************************************************************

!====================================================================
      module mercury
!====================================================================

      implicit none

      integer, parameter :: npstate = 3   !pelagic state variables
      integer, parameter :: nsstate = 2 !bottom state variables

      integer, parameter :: nsolwst = 2  !solids in w state variables
      integer, parameter :: nsolsst = 2  !solids at bottom state variables

      real, save, allocatable :: emp(:,:,:) !Hg pelagic state vector
      real, save, allocatable :: ems(:,:)   !Hg sediment state vector

      real, save, allocatable :: emsolw(:,:,:) !solids in water state vector
      real, save, allocatable :: emsols(:,:)   !solids at bottom state vector

      real, save, allocatable :: etau(:)    ! bottom friction vector           !claurent-OGS: created to produce outputs fields
      real, save, allocatable :: dZbed(:)   ! variations of the sea bed depth  !claurent-OGS: created to produce outputs fields
                                            ! due to erosion or deposition     !claurent-OGS: created to produce outputs fields 
      real, save, allocatable :: dZactiv(:) ! thickness of the active layer    !claurent-OGS: created to produce outputs fields

!       real, save, allocatable :: eload(:,:,:)   !atmospheric loading

	double precision, save :: da_out(4)

	integer, save :: iubp,iubs,iubsolw,iubsols

	logical, save :: brst_loaded = .false.	!state restored from restart

!====================================================================
	end module mercury
!====================================================================

        subroutine mercury_module

! general interface to mercury module

	use femtime

        implicit none

        real dt


	dt = dt_act
        call mercury3d(dt)

        end

!********************************************************************

	subroutine mercury3d(dt)

! eco-model cosimo

	use mod_diff_visc_fric
	use levels
	use basin
	use mercury
	use femtime
 
	use para
	use shympi, only: shympi_is_parallel
	implicit none

!	integer it	!time in seconds
	real dt		!time step in seconds


        character*10 what
        character*10 what2

	integer k,i,l,lmax
	integer imerc
        integer id,idc
	integer nintp,ivar
	integer nbc
	real t,s
	real u,v

	real epela(npstate)
	real esedi(nsstate)


	real esolw(nsolwst)
	real esols(nsolsst)

        real epload(npstate) !loading for each node
        real loadsup(npstate) 

! next array specifies boundary conditions if non are given
! mercury concentration are in mg/L equivalent to  g/m3

      real, save :: epbound(npstate) = (/0.0,0.0,0.0/)  !default bound cond. Hg in water
      real, save :: epinit(npstate) = (/0.08,5.9,0.02/) !default in. cond. Hg0,HgII,MeHg in water
      real, save :: esinit(nsstate) = (/3.0,0.06/)       !default in. cond. HgII, MeHg in sediment [mg/kg]
      real, save :: eploadin(npstate) = (/0.0,0.01,0.0/) !atm load kg/day

      real, save :: esolbound(nsolwst) = (/5.0,0.1/)   !default bound cond.solids in water  !grosati-OGS:calibration 
      real, save :: esolwinit(nsolwst) = (/3.0,1./)       !default in. cond. solids in water
      real, save :: esolsinit(nsolsst) = (/3.,0./)       !initial OC%, dummy var.  
!       esolsinit: initial value is the OC% in sediment. From this value
!       we compute the % of POM and weighted particle density

        real tpstot(npstate)              !for mass test
        real tsstot(nsstate)
        real tsoltot(nsolwst)
        real tsolstot(nsolsst)

	integer, save, allocatable :: idmerc(:)
	integer, save, allocatable :: ids4merc(:)

	logical bsurf,bbottom
	integer iunit
	integer j
        real qrad
        real dtday
        real area,vol
        logical has_output_d,next_output_d

        integer mode
        real ai,lsurf

        logical boxtype
        logical bcheck
        logical bresi,breact,bdecay
        integer ie,ii
        integer kspec
        integer nvar
        double precision dtime0,dtime
        real d          !element tickness 
        real depth      !element depth
        !real cbod,nh3,krear,sod
        real vel
        real windspeed,tempair
        real uws       !qss,tas,urs,tbs,ccs,ps !meteo_get_values
        real wx,wy        !get_wind
        real tday,t0,tsec
        real stp
        real mass
        real wsink
        real flux,conz(nlvdi)
        real conz1,conz2
        real Dpsink, Dssink
        real Dpsink_sum, Dssink_sum   !claurent-OGS: stores sum of sinks for multiple water levels above sea bed 

        logical t1
        real t2,t3,t4
        integer t5
        real t6, t7,t8,t9
        real t10(2)
        real t11,t12
        real vds,vdp

        real taubot(nkn)        !ottom stress from subssed.f simple_sed
        real tcek(nkn)          !node crit. threshold for erosion [N/m**2]

        real tau
        real Sres, Pres

        real Shgsil, Shgpom, Smhgsil, Smhgpom ! Deposition rates 
        real faq1,faq2,fdoc1,fdoc2      ! frazioni di merc in water

        real Hg2sed,MeHgsed,siltin,POMin
        real hgp1,hgp2,hgp,mehgp,por,k1tp,k2tp
        real mehgp1,mehgp2,hgd,mehgd,hgit,mehgt

        real silt,pom,vr,bvels,bvelp    !FIXME VARIABILI TEMPORANEE 
        real p_poc,p_pom,p_silt,OC_mg_g,pdens,DryD
        real ds_gm2s, dp_gm2s   !claurent-OGS: transfer of values between sed4merc routines to avoid double calculation 
        real Rhgsil,Rhgpom,Rmhgsil,Rmhgpom 

        integer nbnds

        real, save :: rkpar,difmol
        integer, save :: icall = 0
        integer itype
         
!------------------------------------------------------------------
!	initial and boundary conditions  [mg/l]			??
!	initial loadings                 [g/m**2/sec]		??
!------------------------------------------------------------------

	breact = .true.		!use reactor

        what = 'mercury'
        what2 = 's4mercury'

!-------------------------------------------------------------------
! initialization
!-------------------------------------------------------------------

	if( icall .le. -1 ) return

	if( icall .eq. 0 ) then
	  imerc = nint(getpar('imerc'))
	  if( imerc .le. 0 ) icall = -1
	  if( icall .le. -1 ) return
	  icall = 1

           call get_first_dtime(dtime0)
        dtime0=itanf

!       ___________________________________________________
!        initialization data transformed to variables units
!       ----------------------------------------------------
!       solids in sediment initialization

        p_poc=esolsinit(1)
        p_pom=p_poc*1.7
        p_silt=100.-p_pom
        OC_mg_g=10.0*p_poc
        pdens = ((1.25*p_POM)+(2.65*(100.0 - p_POM)))/100.0
        DryD=1.776-0.363*log(OC_mg_g)

        por=1.-(DryD/pdens)
        siltin=DryD*10.**6*p_silt/100.
        POMin=DryD*10.**6*p_pom/100.

        write(*,*) 'siltin', siltin, 'DryD', DryD

        esolsinit(1)=siltin     !GINEVRA FIXME, unità di misura
        esolsinit(2)=POMin

       write(*,*) 'esols', esolsinit

!       mercury in sediment initialization

        k1tp=10.**5. !FIXME parametro che deriva dalla kd, mettere 
!                   una routine unica per settare tutti i parametri        
        k2tp=14590.  !FIXME

        Hg2sed=esinit(1)   !ug(hg)/g(sed)
        MeHgsed=esinit(2)
        
        hgp1   = Hg2sed  * siltin  ! mg(hg)/kg(s)]
        hgp2   = Hg2sed  * POMin  
        mehgp1 = MeHgsed * siltin
        mehgp2 = MeHgsed * POMin
        
        hgp   = hgp1 + hgp2 
        mehgp = mehgp1 + mehgp2

        hgd   = (Hg2sed *(por/k1tp))*10.**6. ![ug(hg) m-3(w+s)]
        mehgd = (MeHgsed*(por/k2tp))*10.**6.


! ------------- total hg and mehg -----------------------

      hgit =  hgp + hgd      ! [ug m-3]or [ng(hg) l(w+s)-1]  Hg in particulate AND dissolved
      mehgt = mehgd + mehgp  ! [ug m-3]or [ng(hg) l(w+s)-1] MeHg in particulate AND dissolved
        
!      write(*,*) 'hgit',hgit, k, 'mercury.f'  
!      write(*,*) 'mehgt',mehgt,  'mercury.f'         
     
 
        esinit(1)=hgit
        esinit(2)=mehgt

!         --------------------------------------------------
!	  initialize state variables
!         --------------------------------------------------

	  if( .not. allocated(emp) ) then	!may be pre-allocated by restart
	  allocate(emp(nlvdi,nkndi,npstate))
	  allocate(ems(nkndi,nsstate))
	  allocate(emsolw(nlvdi,nkndi,nsolwst))
	  allocate(emsols(nkndi,nsolsst))
	  allocate(etau(nkndi))      !claurent-OGS: created to produce outputs fields
	  allocate(dZbed(nkndi))     !claurent-OGS: evolving sea-bed depth variation
	  allocate(dZactiv(nkndi))   !claurent-OGS: evolving active-layer thickness
	  end if


	  if( .not. brst_loaded ) then	!restart provides emp/ems/emsolw/emsols
           do i=1,npstate
            emp(:,:,i) = epinit(i)
          end do

           do i=1,nsstate
            ems(:,i) = esinit(i)
          end do

           do i=1,nsolwst
            emsolw(:,:,i) = esolwinit(i)
          end do

           do i=1,nsolsst
            emsols(:,i) = esolsinit(i)
          end do
          end if

          etau(:)=0.0                  !transient: recomputed each step
          if( .not. brst_loaded ) then !dZbed/dZactiv are evolving state -> restored
            dZbed(:)=0.0    ! [meters]
            dZactiv(:)=0.05 ! [meters]
          end if
!         --------------------------------------------------
!	  initial conditions from file (only for pelagic part)
!         --------------------------------------------------

	  if( .not. brst_loaded ) then	!restart takes precedence over IC files
	  nvar = npstate
	  call mercury_init_file('mercury pelagic','mercin' &
     &			,dtime0,nvar,nlvdi,nlv,nkn,epinit,emp)
	  nvar = nsolwst
	  call mercury_init_file('mercury solids','mercsolin' &
     &			,dtime0,nvar,nlvdi,nlv,nkn,esolwinit,emsolw)
	  end if

!         --------------------------------------------------
!	  set boundary conditions for all state variables
!         --------------------------------------------------

          nbc = nbnds()
          allocate(idmerc(nbc))
          idmerc = 0
	  call get_first_dtime(dtime0)
          nintp = 2
	  nvar = npstate
        !write(6,*) 'npstate', nvar,epbound,idmerc
          call bnds_init_new(what,dtime0,nintp,nvar,nkn,nlv &
     &                          ,epbound,idmerc)

          nbc = nbnds()
          allocate(ids4merc(nbc))
          ids4merc = 0
	  call get_first_dtime(dtime0)
          nintp = 2
	  nvar = nsolwst
          call bnds_init_new(what2,dtime0,nintp,nvar,nkn,nlv &
     &                          ,esolbound,ids4merc)
!         --------------------------------------------------
!	  initialize eco model
!         --------------------------------------------------

	  call mercury_init

!         --------------------------------------------------
!	  parameters for transport/diffusion resolution
!         --------------------------------------------------

          rkpar=getpar('chpar')
          difmol=getpar('difmol')

!         --------------------------------------------------
!	  initialize output 
!         --------------------------------------------------

	  call mercury_init_file_output
	  call mercury_write_file_output(dtime0)

	  write(6,*) 'mercury model initialized...'

	end if

!-------------------------------------------------------------------
! normal call
!-------------------------------------------------------------------

	wsink = 0.
        Shgsil=0
        Shgpom=0
        Smhgsil=0 
        Smhgpom=0
        Vdp=0
        Vds=0
        ds_gm2s=0
        dp_gm2s=0

!       FIX ME
        Sres=0
        Pres=0
        Vr=0
        Bvels=0
        Bvelp=0
        Rhgsil=0
        Rhgpom=0
        Rmhgsil=0
        Rmhgpom=0        
!------------------------------------------------------------------
!       compute loading/unit surface	!FIXME -> this could be done only once
!------------------------------------------------------------------

	call mercury_surface_loading(npstate,eploadin,loadsup)

!-------------------------------------------------------------------
!       time management
!-------------------------------------------------------------------

        t0 = 0.
        dtday = dt / 86400.

        tsec = it
        tday = it / 86400. + t0         !time in days, FEM 0 is day t0


! the header lines of the station debug files fort.250 to fort.282 and
! fort.350 to fort.382, written at the first step by every process,
! were removed with those files (#264)

!	-------------------------------------------------------------------
!	loop on elements for reactor
!	-------------------------------------------------------------------

        mode = +1               !new time level for volume and depth

	if( breact ) then	!use reactor ?

        !call simple_sedi_bottom_stress(taubot)  !claurent-OGS: get friction coefficient array only once for all nodes
        call bottom_stress(taubot)  !claurent-OGS: get friction coefficient array only once for all nodes
        call init_crit_thre_erosion(tcek)

	do k=1,nkn		!loop on nodes

          lmax = ilhkv(k)
	  call get_light(k,qrad)
          tau=taubot(k)    !claurent-OGS: get friction coeff at current k node
          etau(k)=tau      !claurent-OGS: store value to write 2Dfield in output
          call get_wind(k,wx,wy)
          uws=(wx*wx+wy*wy)**(1./2.)
                

          depth=0               !reinitialize the depth at each node
          Dssink_sum=0.0   !claurent-OGS
          Dpsink_sum=0.0   !claurent-OGS
          do l=1,lmax
        
            call dvanode(l,k,mode,d,vol,area)   !gets depth, volume and area
            call getts(l,k,t,s)                 !gets temp and salt
            call getuv(l,k,u,v)                 !gets velocities u/v
            vel = sqrt(u*u+v*v)

            id = 1000*k+l
	    bsurf = (l==1)
	    bbottom = (l==lmax)
                
            depth=depth+d   !compute the depth at the centre of the element

            !write(6,*) bsurf,bbottom, l,d,k,depth,area,vol, 'mercury'
            !write(6,*) epload(:),'epload' !
            !write(6,*) esolw,k, 'flux and conz,k' !

            epload(:) = loadsup(:)*area         !(g/m2)*m2 area of element
            epela(:) = emp(l,k,:)
            esolw(:) = emsolw(l,k,:)

            boxtype=.true.


        call sed4merc_water(bbottom,dtday,tday,vol,d,k,t,s,tau &
     &                          ,area,esolw, &
     &                          Dssink,Dpsink,Vds,Vdp,    &
     &                          ds_gm2s, dp_gm2s) !claurent-OGS:get values then send them to sed4merc_sed 
           
              Dssink_sum=Dssink_sum+Dssink !claurent-OGS: stores sum of sinks for multiple ... 
              Dpsink_sum=Dpsink_sum+Dpsink !claurent-OGS: ... water levels above sea bed 
           
!        write(86,*) Dssink, Dpsink, 'dssink and dpsink in mercury.f'
                emsolw(l,k,:) = esolw(:)

               conz1=esolw(1)
               conz2=esolw(2)
      call mercury_react(id,bsurf,bbottom,boxtype,dtday,vol &
     &                  ,d,k,t,uws,area,s,qrad,epela,epload &
     &                  ,Vds,Vdp,conz1,conz2,               &
     &                  Shgsil,Shgpom,Smhgsil,Smhgpom, &
     &                  faq1,faq2,fdoc1,fdoc2)

              emp(l,k,:) = epela(:)
           
          
        if (bbottom) then
        
          esedi(:)=ems(k,:)
          esols(:)=emsols(k,:)
        
!         write(6,*) esols, 'esols' 
!claurent-OGS: send sum instead of single sinks

          call sed4merc_sed(k,dtday,area,esolw,vol, &
     &                         tau,esols,Dssink_sum,Dpsink_sum, &
     &                           Sres,Pres,Vr,Bvels,Bvelp, &
     &                        ds_gm2s, dp_gm2s,tcek(k), &
     &                        dZbed(k),dZactiv(k)) 
          
          emsolw(l,k,:)=esolw(:)
          emsols(k,:)=esols(:)
        
      
          silt=esols(1)
          pom= esols(2)

!               write(*,*) 'silt_dopo_sed4merc', silt
         
          epload(:)=0
          esedi(:)=ems(k,:)          !Hg in sed
          epela(:)=emp(l,k,:)        !Hg in water
        
!         write(*,*) 'ems_before',ems(k,:)
!         write(*,*) 'esedi_before',esedi(:)
 
          call mercury_sed_react(dtday, &
     &                         k,t,area,esedi,epela, &
     &                  Shgsil, Shgpom, Smhgsil, Smhgpom, &
     &             faq1,faq2,fdoc1,fdoc2, &
     &             silt,pom,Vr,Bvels,Bvelp)
         

          ems(k,:) = esedi(:)
          emp(l,k,:) = epela(:)
 
!         write(*,*) 'silt_dopo_mercury_sed', silt
!         write(*,*) 'ems_after',ems(k,:)
!         write(*,*) 'esedi_after',esedi(:)

        end if ! bbottom
!           end if ! d>0.01
          end do
	end do

	end if	!breact
!	-------------------------------------------------------------------
!	advection and diffusion
!	-------------------------------------------------------------------

	dtime = it
	call bnds_read_new(what,idmerc,dtime)

! on several MPI processes the loop runs on this thread only: scal_adv
! makes MPI calls (halo exchange, stability maximum, sums), which MPI
! (MPI_THREAD_FUNNELED) allows only from the master thread
!$OMP PARALLEL PRIVATE(i) IF(.not. shympi_is_parallel())
!$OMP DO SCHEDULE(DYNAMIC)	

	do i=1,npstate

          call scal_adv(what,i &
     &                          ,emp(1,1,i),idmerc &
     &                          ,rkpar,wsink &
     &                          ,difhv,difv,difmol)

          call tsmass (emp(1,1,i),1,nlvdi,tpstot(i)) !mass control

	end do
!$OMP END DO NOWAIT   ! claurent-OGS: added end of parallel region as the PARALLEL...
!$OMP END PARALLEL    ! claurent-OGS: ...  region must be associated to only one loop		

	call bnds_read_new(what2,ids4merc,dtime)   ! claurent-OGS: read boundary conditions for solids 

!$OMP PARALLEL PRIVATE(i) IF(.not. shympi_is_parallel())
! claurent-OGS: added new parallel region as the PARALLEL...
!$OMP DO SCHEDULE(DYNAMIC) ! claurent-OGS: ...  region must be associated to only one loop		     
	do i=1,nsolwst

!claurent-OGS: sends solid boundary conditions

          call scal_adv(what2,i &
     &                          ,emsolw(1,1,i),ids4merc &
     &                          ,rkpar,wsink &
     &                          ,difhv,difv,difmol)

          call tsmass (emsolw(1,1,i),1,nlvdi,tpstot(i)) !mass control

	end do

!$OMP END DO NOWAIT	
!$OMP END PARALLEL	

        do i=1,nsstate
          call scalmass(ems(1,i),0.1,tsstot(i))   !mass ctrl sed
        end do

        do i=1,nsolsst
          call scalmass(emsols(1,i),0.1,tsstot(i))   !mass ctrl sed
        end do

! 6.8. dmc fin qui

!	-------------------------------------------------------------------
!	write of results
!	-------------------------------------------------------------------

	call mercury_write_file_output(dtime)

!	-------------------------------------------------------------------
!	debug output
!	-------------------------------------------------------------------

!	-------------------------------------------------------------------
!	end of routine
!	-------------------------------------------------------------------

	end

!*************************************************************
!*************************************************************
!*************************************************************

	subroutine mercury_init

! initializes mercury routines

	implicit none

	end

!*************************************************************

	subroutine mercury_init_file(what,file_init &
     &				,dtime,nvar,nlvddi,nlv,nkn,val0,val)

! initialization of mercury from file

        implicit none

	character*(*), intent(in) :: what
	character*(*), intent(in) :: file_init
        double precision, intent(in) :: dtime
        integer, intent(in) :: nvar
        integer, intent(in) :: nlvddi
        integer, intent(in) :: nlv
        integer, intent(in) :: nkn
        real, intent(in) :: val0(nvar)
        real, intent(inout) :: val(nlvddi,nkn,nvar)

        call tracer_file_init(what,file_init,dtime &
     &                          ,nvar,nlvddi,nlv,nkn,val0,val)

        end

!*************************************************************

        subroutine mercury_init_file_output

        use basin
        use levels
        use mercury

        implicit none

        integer nvar,id
        logical has_output_d

        call init_output_d('itmcon','idtcon',da_out)
        if( has_output_d(da_out) ) then
          nvar = npstate + nsstate+nsolwst+nsolsst
          call shyfem_init_scalar_file('merc',nvar,.false.,id)
          da_out(4) = id
        end if

        write(6,*) 'merc init file output done'

        end 

!*************************************************************

	subroutine mercury_write_file_output(dtime)

	use basin
	use levels
	use mercury

	implicit none

	double precision dtime

	integer nvar,id,idc,i
	logical next_output,next_output_d

        if( next_output_d(da_out) ) then                   
          id = nint(da_out(4))
          do i=1,npstate
            idc = 250 + i
            call shy_write_scalar_record(id,dtime,idc,nlvdi &
     &                                         ,emp(1,1,i))
          end do
          do i=1,nsstate
            idc = 270 + i
            call shy_write_scalar_record(id,dtime,idc,1 &
     &                                        ,ems(1,i))
          end do
          do i=1,nsolwst
            idc = 280 + i                         ! claurent-OGS: was 270 + i
            call shy_write_scalar_record(id,dtime,idc,1 &
     &                                        ,emsolw(1,1,i))
          end do
          do i=1,nsolsst
            idc = 290 + i                         ! claurent-OGS: was 270 + i
            call shy_write_scalar_record(id,dtime,idc,1 &
     &                                       ,emsols(1,i))
          end do

          idc = 297         ! claurent-OGS: created to produce outputs fields
          call shy_write_scalar_record(id,dtime,idc,1,dZbed(1))  !claurent-OGS
          idc = 298         ! claurent-OGS: created to produce outputs fields 
          call shy_write_scalar_record(id,dtime,idc,1,dZactiv(1)) !claurent-OGS
          idc = 299         ! claurent-OGS: created to produce outputs fields
          call shy_write_scalar_record(id,dtime,idc,1,etau(1))   !claurent-OGS

        end if

	end

!*************************************************************
!*************************************************************
!*************************************************************

       subroutine merc_euler(nstate,dt,vol,c,cold,cds) !

! new c is computed
! cold is returned which is just c before call

      implicit none

      integer nstate            !number of state variables
      real dt                  !time step [day]
      real vol            !volume [m**3]
      real volold,volnew      !volume [m**3]   ! claurent-OGS: differenciates volold and volnew
      real c(nstate)            !state variable [mg/L] == [g/m**3]
      real cold(nstate)      !old state variable (return)
      real cds(nstate)      !source term [g/day]

      integer i
      real mass            !mass [g]
      real mder            !derivative [g/day]
      real, parameter :: min_conc = 1.0e-10 !positivity floor (AQUABC MIN_CONCENTRATION)

      volold = vol
      volnew = vol

      do i=1,nstate
        cold(i) = c(i)
        mass = c(i) * volold
        mder = cds(i)
        c(i) = ( mass + dt * mder ) / volnew
        if( c(i) .lt. min_conc ) c(i) = min_conc !floor ALL states (F10)
      end do
      end
     
!*************************************************************

      subroutine merc_euler_sed(nstate,dt,volold,volnew,c,cold,cds) 

!laurent-OGS: differenciates volold and volnew
!      subroutine merc_euler(nstate,dt,vol,c,cold,cds) !

! new c is computed
! cold is returned which is just c before call

      implicit none

      integer nstate            !number of state variables
      real dt                  !time step [day]
      real vol            !volume [m**3]
      real volold,volnew      !volume [m**3]   ! claurent-OGS:
      real c(nstate)            !state variable [mg/L] == [g/m**3]
      real cold(nstate)      !old state variable (return)
      real cds(nstate)      !source term [g/day]

      integer i
      real mass            !mass [g]
      real mder            !derivative [g/day]
      real, parameter :: min_conc = 1.0e-10 !positivity floor (AQUABC MIN_CONCENTRATION)

!      volold = vol
!      volnew = vol

      do i=1,nstate
        cold(i) = c(i)
        mass = c(i) * volold
        mder = cds(i)
        c(i) = ( mass + dt * mder ) / volnew
        if( c(i) .lt. min_conc ) c(i) = min_conc !floor ALL states (F10)
      end do
      end
 
!*************************************************************
!*************************************************************
!*************************************************************

	subroutine mercury_surface_loading(npstate,eploadin,loadsup)

	use basin

	implicit none

	integer npstate
	real eploadin(npstate)
	real loadsup(npstate)

	integer mode
	integer k,l,i
	real d,vol,area,areatot

        loadsup=0
        mode=+1
        l=1

        areatot=0
        do k=1,nkn
          call dvanode(l,k,mode,d,vol,area)       !gets depth, volume, area
          areatot=areatot+area
        end do

        do i=1,npstate
          loadsup(i)=eploadin(i)*1000/areatot          !loading g/m2
        end do

        !write(6,*) loadsup(1),areatot,'loadsup1,areatot'
        !write(6,*) loadsup(2),areatot,'loadsup2,areatot'
        !write(6,*) loadsup(3),areatot,'loadsup3,areatot'

	end

!*************************************************************

        subroutine init_crit_thre_erosion(tcek)

        use basin

        implicit none

        integer ie, ii,k,ia
        real tce,tcek(nkn),tceaux
        
        tceaux=0.001
        tce=0.001

        do k=1,nkn
             tcek(k)=0.001
        end do 


        do ie=1,nel
          ia = iarv(ie)
          if( ia == 0 ) tce = 0.3      !FIXME
          if( ia== 1 )  tce = 0.3
          if( ia== 2 )  tce = 0.86
          if( ia== 3 )  tce = 0.86
          if( ia== 4 )  tce = 0.86
          if( ia== 5 )  tce = 0.86
          if( ia== 6 )  tce = 0.86
          if( ia== 7 )  tce = 0.86
          if( ia== 8 )  tce = 0.86
          if( ia== 9 )  tce = 0.86

!       mettere tutti gli if
          do ii=1,3
            k = nen3v(ii,ie) !3 nodi --> 1 elemento 
            tceaux=tcek(k)
!            tau = taubot(k)
!                val minimo              tcek(k)=minimo tra tce e tcek(k)
                tceaux=max(tceaux,tce)
                 tcek(k)=tceaux
!                 write(*,*) tce,k,tceaux,ia,ie
          end do
        end do

        end

!*************************************************************

! Mercury restart: serialize the pelagic/sediment Hg and solids state
! (emp/ems/emsolw/emsols) via the MPI-aware restart_write_value/read_value
! helpers, same pattern as write_restart_conz / weutro. Header is (nvers,narray)
! where narray = total node-array records that follow; read/skip consume exactly
! that. nvers>=2 = real state; nvers<2 = legacy stub (no state) handled cleanly.

        subroutine write_restart_mercury(iunit)
        use mercury
        use mod_restart
        implicit none
        integer iunit
	integer i
	integer, save :: nvers = 2
	integer narray
	logical, parameter :: belem = .false.
	narray = npstate + nsstate + nsolwst + nsolsst + 2  !+ dZbed, dZactiv
	call restart_write_value(iunit,nvers)	!bmaster-guarded (MPI-safe);
	call restart_write_value(iunit,narray)	!plain write(iunit) would have
						!ALL ranks write -> corrupt header
	do i=1,npstate
	  call restart_write_value(iunit,belem,emp(:,:,i))
	end do
	do i=1,nsstate
	  call restart_write_value(iunit,belem,ems(:,i))
	end do
	do i=1,nsolwst
	  call restart_write_value(iunit,belem,emsolw(:,:,i))
	end do
	do i=1,nsolsst
	  call restart_write_value(iunit,belem,emsols(:,i))
	end do
	call restart_write_value(iunit,belem,dZbed)	!evolving bed state
	call restart_write_value(iunit,belem,dZactiv)
        end

        subroutine skip_restart_mercury(iunit)
        implicit none
        integer, intent(in) :: iunit
	integer i,nvers,narray,ios
	read(iunit,iostat=ios) nvers
	call rst_check_read(ios,'mercury nvers')
	read(iunit,iostat=ios) narray
	call rst_check_read(ios,'mercury narray')
	do i=1,narray			!narray records follow (0 for legacy stub)
	  read(iunit,iostat=ios)
	  call rst_check_read(ios,'mercury')
	end do
        end

        subroutine read_restart_mercury(iunit)
        use mercury
        use mod_restart
        use levels, only : nlvdi
        use basin, only : nkndi
        implicit none
        integer iunit
	integer i,nvers,narray
	logical, parameter :: belem = .false.
	read(iunit) nvers
	read(iunit) narray
	if( nvers < 2 ) then		!legacy stub: no state stored
	  do i=1,narray
	    read(iunit)
	  end do
	  return			!brst_loaded stays .false. -> init uses epinit
	end if
	if( .not. allocated(emp) ) then	!runs before mercury3d allocates
	  allocate(emp(nlvdi,nkndi,npstate))
	  allocate(ems(nkndi,nsstate))
	  allocate(emsolw(nlvdi,nkndi,nsolwst))
	  allocate(emsols(nkndi,nsolsst))
	  allocate(etau(nkndi))
	  allocate(dZbed(nkndi))
	  allocate(dZactiv(nkndi))
	end if
	do i=1,npstate
	  call restart_read_value(iunit,belem,emp(:,:,i))
	end do
	do i=1,nsstate
	  call restart_read_value(iunit,belem,ems(:,i))
	end do
	do i=1,nsolwst
	  call restart_read_value(iunit,belem,emsolw(:,:,i))
	end do
	do i=1,nsolsst
	  call restart_read_value(iunit,belem,emsols(:,i))
	end do
	call restart_read_value(iunit,belem,dZbed)	!evolving bed state
	call restart_read_value(iunit,belem,dZactiv)
	brst_loaded = .true.
        end

!*************************************************************


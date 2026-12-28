
#------------------------------------------------------------------------
#
#    Copyright (C) 1985-2020  Georg Umgiesser
#
#    This file is part of SHYFEM.
#
#------------------------------------------------------------------------

#------------------------------------------------------------
#
# This is the Rules.make file for shyfem
#
#------------------------------------------------------------

#------------------------------------------------------------
# This file defines various parameters to be used
# during compilation. Please customize the first part
# of this file to your needs.
#------------------------------------------------------------

##############################################
# User defined parameters and flags
##############################################

##############################################
# Compiler profile
##############################################
#
# You can either compile with maximum speed
# or with checks enabled, depending on your
# application.
# If in doubt, please leave as it is.
#
##############################################

COMPILER_PROFILE = NORMAL
#COMPILER_PROFILE = CHECK
#COMPILER_PROFILE = SPEED

##############################################
# Compiler
##############################################
#
# Please choose a compiler. Compiler options are
# usually correct. You might check below.
#
# Available options for the Fortran compiler are:
#
# GNU_GFORTRAN		->	gfortran
# INTEL			->	ifort
# PORTLAND		->	pgf90
# IBM			->	xlf
# PGI			->	nvfortran
#
# Available options for the C compiler are:
#
# GNU_GCC		->	gcc
# INTEL			->	icc
# IBM			->	xlc
# PGI			->	nvc
#
##############################################

FORTRAN_COMPILER = GNU_GFORTRAN
#FORTRAN_COMPILER = INTEL
#FORTRAN_COMPILER = PORTLAND
#FORTRAN_COMPILER = IBM
#FORTRAN_COMPILER = PGI

C_COMPILER = GNU_GCC
#C_COMPILER = INTEL
#C_COMPILER = IBM
#C_COMPILER = PGI

INTEL_VERSION = IFORT
#INTEL_VERSION = IFX

##############################################
# Parallel compilation
##############################################
#
# For some compilers you can specify
# parallel execution of some parts of the
# code. This can be specified here. Please
# switch back to serial execution if you are
# in doubt of the results.
#
# If running in parallel you get a segmentation fault
# then you might have to run one of the following
# commands on the command line, before you run
# the model:
#
#	ulimit -a		# gives you the system settings
#	ulimit -s 32000		# sets stack to 32MB
#	ulimit -s unlimited	# sets stack to unlimited
#
# For the Intel compiler you may also try inserting a
# command similar to the following in your .bashrc file:
#
#       export KMP_STACKSIZE=32M
#
# There are two ways of parallelizing. One is OMP
# and the other is MPI. Please note that MPI is
# highly experimental and not recommended to be used
# at this stage.
#
##############################################

PARALLEL_OMP = false
#PARALLEL_OMP = true

# NODE only: NONE (no MPI) does not exist any more - the NODE binary
# runs on 1 process - and ELEM is not ready
PARALLEL_MPI = NODE
#PARALLEL_MPI = ELEM

##############################################
# Compatibility mapping for the documented
# MPI=/OMP= command-line flags (they were inert).
# Restricted to command-line origin so an exported
# MPI/OMP environment variable cannot silently trigger it.
##############################################

ifeq ($(origin OMP),command line)
  ifeq ($(OMP),true)
    PARALLEL_OMP = true
  else ifeq ($(OMP),false)
    PARALLEL_OMP = false
  else
    $(error OMP must be true or false (got OMP=$(OMP)))
  endif
endif

ifeq ($(origin MPI),command line)
  ifeq ($(MPI),true)
    PARALLEL_MPI = NODE
  else ifeq ($(MPI),false)
    $(error no MPI-free SHYFEM build exists (lagrange_mpi calls MPI unconditionally); the default NODE binary runs on 1 rank - just omit MPI=)
  else
    $(error MPI must be true (got MPI=$(MPI)))
  endif
endif

##############################################
# Partition library for domain decomposition
##############################################
#
# Here you specify the external module to be used
# for the partition of the grid. The software
# should be downloaded and installed separately.
#
# There are different options for the software:
#
#  - METIS: http://glaros.dtc.umn.edu/gkhome/views/metis
#  - ...
#
# The variable METISDIR and PARMETISDIR indicate the directory
# where the libraries and its include files can be found.
# This must be the directory where the directories
# lib, bin, include can be found.
# This is mandatory only if the library has been
# installed in a non-standard place.
#
# Please note that if PARTS = PARMETIS, both libraries
# metis and parmetis must be installed.
#
# PARTS = SDDA is refused: its partitioner
# (src/utils/shympi/shyparts_custom.f90) does not link.
#
##############################################

#PARTS = NONE
PARTS = METIS
#PARTS = PARMETIS
METISDIR = /usr
#METISDIR = ${METIS_HOME}
#METISDIR = /usr/local
#METISDIR = $(HOME)/lib/metis
#METISDIR = $(LD_LIBRARY_PATH)
PARMETISDIR = 
PARMETISDIR = ${PARMETIS_HOME}
#PARMETISDIR = /usr/local
#PARMETISDIR = $(HOME)/lib/parmetis
#PARMETISDIR = $(LD_LIBRARY_PATH)

##############################################
# Solver for matrix solution
##############################################
#
# Here you have to specify what solver you want
# to use for the solution of the system matrix.
# Two solvers build with the current code:
#
#   SPARSKIT  iterative, the default; serial and MPI
#   PETSC     PETSc library (needs PETSC_DIR, see below)
#
# GAUSS, PARDISO, PARALUTION and PETSC_AmgX are no longer
# supported: they all fall back to simsys_lp.f90, which
# predates the current solver interface and does not compile
# (upstream carries the same file). Choosing one of them stops
# the build with a message instead of a page of compile errors.
# If you are unsure what solver to use, leave
# the default which is SPARSKIT.
#
##############################################

SOLVER = SPARSKIT
#SOLVER = PETSC

##############################################
#
# PETSC and PETSC_AmgX solvers
#
##############################################

# PETSC_DIR it the path to the PETSc installation folder, it is 
# needed for both the PETSc and the PETSc_AmgX solvers
PETSC_DIR =
PETSC_DIR =${PETSC_HOME}

# The next 4 paths must be filled in for the PETSc_AmgX solver only.

# AMGX_C_WRAPPER_DIR is the path to the amgx-c-wrapper folder
# (https://github.com/tobiashuste/amgx-c-wrapper/ : 
# amgx-c-wrapper is a C interface for the C++ AmgXWrapper) 
AMGX_C_WRAPPER_DIR = ../amgx-c-wrapper/amgx-c-wrapper

# AMGX_WRAPPER_DIR is the path to the C++ AmgXWrapper folder 
# (https://github.com/barbagroup/AmgXWrapper : a wrapper that 
# simplifies the usage of AmgX when using AmgX together with PETSc)
AMGX_WRAPPER_DIR =

# AMGX_DIR is the path to the installation folder of NVIDIA/AmgX, 
# a GPU accelerated core solver library (https://github.com/NVIDIA/AMGX)
AMGX_DIR =

# CUDA_DIR is the path to the installation folder of CUDA where the following 
# libraries must be installed: cusolver cusparse cublas cuda cudart
CUDA_DIR =

##############################################
#
# Paralution solver
#
# In order to use the paralution solver
# please see the README file in fempara,
# set SOLVER = PARALUTION, set the GPU variable,
# and define the PARADIR directory below.
#
# this feature is still experimental - no support
#
##############################################

#PARADIR = $(HOME)/my_paralution

GPU=NONE
#GPU=OpenCL
#GPU=CUDA
#GPU=MIC

##############################################
# NetCDF library
##############################################
#
# If you want output in NetCDF format and have
# the library installed, then you can specify
# it here. Normally the place where the netcdf
# files reside can be found automatically. However,
# if the libraries are in some non standard 
# place the directory where the netcdf files
# (include and libraries) reside must also be 
# indicated.
#
# You can normally find the directory by one
# of the following commands:
#   ldconfig -p | grep libnetcdff
#   whereis libnetcdff
#   locate libnetcdff.a
# Do not include the final /lib part of the directory.
#
##############################################

NETCDF = false
#NETCDF = true
#NETCDFDIR =
NETCDFDIR = ${NETCDF_C_HOME}
NETCDFFDIR =${NETCDF_FORTRAN_HOME}

##############################################
# GOTM library
##############################################
#
# This software comes with a version of the
# GOTM turbulence model. It is needed if you
# want to run the model in 3D mode, unless you
# use constant vertical viscosity and diffusivity.
# If you have problems compiling the GOTM
# library, you can set GOTM to false. This will use
# an older version of the program without the
# need of the external library. However, this 
# option is not recommended.
#
##############################################

#GOTM = false
GOTM = true

##############################################
# Ecological models
##############################################
#
# The model also comes with code for some
# ecological models. You can activiate this
# code here. Choices are between EUTRO,
# ERSEM, AQUABC, and BFM.
# The BFM model is still experimental.
#
# The mercury module can be used by setting MERCURY = true
#
##############################################

ECOLOGICAL = NONE
#ECOLOGICAL = EUTRO
#ECOLOGICAL = AQUABC
#ECOLOGICAL = BFM

MERCURY = false
#MERCURY = true

##############################################
#
# BFM model - in order to use the BFM model
# please see the README file in src/contrib/ecological/bfm
# and set the BFMDIR directory below.
#
# this feature is still experimental - no support
#
##############################################

BFMDIR =
BFMDIR=$(BFM_HOME)

##############################################
# WW3 wave model
##############################################
#
# The model can be coupled with the WW3 wave model.
# This feature is still experimental. Use with care.
#
# Please specify in WW3DIR the base directory of WW3.
# The source code of WW3 should therefore be found in "$WW3DIR/model/src".
#
# The WW3 wave model also needs additional
# libraries metis and parmetis
#
##############################################

WW3 = false
#WW3 = true
WW3DIR = ${WW3_HOME}
#WW3DIR = /path/to/WW3
#
# WW3SWITCH names the WW3 switch file (under $WW3DIR/model/bin) whose
# switches are compiled into the binary as __WW3_SWITCHES__; if unset,
# a built-in default switch list is used
#
#WW3SWITCH = switch_itedev

##############################################
# Experimental features
##############################################

FLUID_MUD = false
#FLUID_MUD = true

##############################################
# ESMF-NUOPC
##############################################
#
# The model can be coupled with other earth
# components, e.g. atmospheric, hydrological
# or land models. This is realized thanks to
# the ESMF integrated system which must be
# already compiled and installed on your
# machine. If NUOPC is true, the code can be
# compiled as a library with with entry points
# that are coded in a "cap layer",
# see ESMF-NUOPC jargon. The cap layer
# contains subroutines to initialize, run and
# finalize SHYFEM. The cap layer is called by
# the coupler, that lunches the SHYFEM from
# "outside".
#
# Please specify if NUOPC is active and the
# base directory where ESMF library has been
# installed.
#
# The call:
# >> make nuopc
# generates the NUOPC-compliant SHYFEM library
# and produce a Makefile fragment call
# "src/shyfem/nuop_shyfem.mk" which exchanges
# useful variables to compile the coupler.
#
##############################################

NUOPC = false
ESMFDIR = ${ESMF_HOME}
#ESMFDIR = /path/to/esmf-8.6.0

##############################################
# end of user defined parameters and flags
##############################################

#------------------------------------------------------------
#------------------------------------------------------------
#------------------------------------------------------------
# Normally it should not be necessary to change anything beyond here.
#------------------------------------------------------------
#------------------------------------------------------------
#------------------------------------------------------------

##############################################
# DEFINE VERSION
##############################################

RULES_MAKE_VERSION = 1.11
DISTRIBUTION_TYPE = experimental

##############################################
# DEFINE DIRECTORIES (FEMDIR is defined in calling Makefile)
##############################################

DEFDIR  = $(HOME)
LIBDIR  = $(FEMDIR)/lib
BINDIR  = $(FEMDIR)/bin
MODDIR  = $(LIBDIR)/mod

LIBX = -L/usr/X11/lib -L/usr/lib/X11  -lX11

##############################################
# check compatibility of options
##############################################

RULES_MAKE_PARAMETERS = RULES_MAKE_OK
RULES_MAKE_MESSAGE = ""

ifeq ($(SOLVER),)
  RULES_MAKE_PARAMETERS = RULES_MAKE_PARAMETER_ERROR
  RULES_MAKE_MESSAGE = "No solver chosen. Please set SOLVER"
endif

# Only SPARSKIT and PETSC have a backend that matches the current solver
# interface; every other value falls back to simsys_lp.f90, which no
# longer compiles. Placed last among the solver checks so its message wins.
SUPPORTED_SOLVERS = SPARSKIT PETSC

ifneq ($(FORTRAN_COMPILER),INTEL)
  ifeq ($(SOLVER),PARDISO)
    RULES_MAKE_PARAMETERS = RULES_MAKE_PARAMETER_ERROR
    RULES_MAKE_MESSAGE = "Pardiso solver needs Intel compiler"
  endif
endif

ifneq ($(SOLVER),PARALUTION)
  ifneq ($(GPU),NONE)
    RULES_MAKE_PARAMETERS = RULES_MAKE_PARAMETER_ERROR
    RULES_MAKE_MESSAGE = "Use GPU=NONE without PARALUTION solver"
  endif
endif

ifeq ($(SOLVER),PARALUTION)
  ifneq ($(PARALLEL_OMP),true)
    RULES_MAKE_PARAMETERS = RULES_MAKE_PARAMETER_ERROR
    RULES_MAKE_MESSAGE = "Paralution solver needs PARALLEL_OMP=true"
  endif
  ifeq ($(PARADIR),)
    RULES_MAKE_PARAMETERS = RULES_MAKE_PARAMETER_ERROR
    RULES_MAKE_MESSAGE = "PARALUTION solver needs PARADIR directory"
  endif
endif

ifneq ($(SOLVER),)
  ifeq ($(filter $(SOLVER),$(SUPPORTED_SOLVERS)),)
    RULES_MAKE_PARAMETERS = RULES_MAKE_PARAMETER_ERROR
    RULES_MAKE_MESSAGE = "SOLVER=$(SOLVER) is not supported - its backend simsys_lp.f90 no longer builds. Use SOLVER=SPARSKIT, the default, or SOLVER=PETSC"
  endif
endif

ifeq ($(SOLVER),PETSC)
  ifeq ($(PETSC_DIR),)
    RULES_MAKE_PARAMETERS = RULES_MAKE_PARAMETER_ERROR
    RULES_MAKE_MESSAGE = "PETSC_DIR directory is empty"
  endif
endif

ifeq ($(C_COMPILER),INTEL)
  ifneq ($(FORTRAN_COMPILER),INTEL)
    RULES_MAKE_PARAMETERS = RULES_MAKE_PARAMETER_ERROR
    RULES_MAKE_MESSAGE = "INTEL C works only with INTEL Fortran compiler"
  endif
endif

ifeq ($(ECOLOGICAL),BFM)
  ifeq ($(BFMDIR),)
    RULES_MAKE_PARAMETERS = RULES_MAKE_PARAMETER_ERROR
    RULES_MAKE_MESSAGE = "BFM model needs BFMDIR directory"
  endif
  ifeq ($(NETCDF),false)
    RULES_MAKE_PARAMETERS = RULES_MAKE_PARAMETER_ERROR
    RULES_MAKE_MESSAGE = "BFM model needs NETCDF support"
  endif
endif

ifeq ($(PARALLEL_MPI),NODE)
  ifeq ($(PARTS),NONE)
    RULES_MAKE_PARAMETERS = RULES_MAKE_PARAMETER_ERROR
    RULES_MAKE_MESSAGE = "MPI parallelization PARTS = METIS"
  endif
endif

ifeq ($(PARTS),SDDA)
  RULES_MAKE_PARAMETERS = RULES_MAKE_PARAMETER_ERROR
  RULES_MAKE_MESSAGE = "PARTS=SDDA is not supported - its partitioner shyparts_custom.f90 does not link. Use PARTS=METIS, the default"
endif

ifeq ($(PARALLEL_MPI),ELEM)
  RULES_MAKE_PARAMETERS = RULES_MAKE_PARAMETER_ERROR
  RULES_MAKE_MESSAGE = "MPI on element partition is not yet ready"
else ifneq ($(PARALLEL_MPI),NODE)
  RULES_MAKE_PARAMETERS = RULES_MAKE_PARAMETER_ERROR
  # the recipe echoes the message unquoted: no ; ( ) or quotes in it
  RULES_MAKE_MESSAGE = "PARALLEL_MPI = $(PARALLEL_MPI) is not supported - only NODE: no MPI-free SHYFEM build exists and the NODE binary runs on 1 process"
endif

ifeq ($(WW3),true)
  ifneq ($(PARTS),PARMETIS)
    RULES_MAKE_PARAMETERS = RULES_MAKE_PARAMETER_ERROR
    RULES_MAKE_MESSAGE = "Please set PARTS = PARMETIS"
  endif
  ifneq ($(PARALLEL_MPI),NODE)
    RULES_MAKE_PARAMETERS = RULES_MAKE_PARAMETER_ERROR
    RULES_MAKE_MESSAGE = "PARALLEL_MPI must be set to NODE"
  endif
  ifneq ($(NETCDF),true)
    RULES_MAKE_PARAMETERS = RULES_MAKE_PARAMETER_ERROR
    RULES_MAKE_MESSAGE = "WW3 model needs NETCDF support"
  endif
endif

##############################################
# some utilities
##############################################

# do "make print-VARIABLE" to see value of $VARIABLE

print-% : ; @echo $* = $($*)

# can also use following construct:
#
# $(warning this is a warning)
# $(warning var=$(VAR))

#------------------------------------------------------------

##############################################
# COMPILER OPTIONS
##############################################

##############################################
# General Compiler options
##############################################

# if unsure please leave defaults
#
# PROFILE      insert profiling instructions
# DEBUG        insert debug information and run time checks
# OPTIMIZE     optimize program for speed
# WARNING      generate compiler warnings for unusual constructs
# BOUNDS       generate bounds check during run

CPROF = false

ifeq ($(COMPILER_PROFILE),NORMAL)
  CPROF = true
  PROFILE = false
  DEBUG = true
  OPTIMIZE = MEDIUM
  WARNING = true
  BOUNDS = false
  XFLAG = -DSHYFEM_NORMAL
endif

ifeq ($(COMPILER_PROFILE),CHECK)
  CPROF = true
  PROFILE = true
  DEBUG = true
  OPTIMIZE = NONE
  WARNING = true
  BOUNDS = true
  XFLAG = -DSHYFEM_CHECK
endif

ifeq ($(COMPILER_PROFILE),SPEED)
  CPROF = true
  PROFILE = false
  DEBUG = false
  OPTIMIZE = HIGH
  WARNING = false
  BOUNDS = false
  XFLAG = -DSHYFEM_SPEED
endif

# PGO (Profile-Guided Optimization) profiles for gfortran:
#   Step 1: make clean && make fem COMPILER_PROFILE=SPEED_PGO_GEN [flags]
#   Step 2: Run representative workload (generates .gcda files)
#   Step 3: make clean && make fem COMPILER_PROFILE=SPEED_PGO_USE [flags]
PGO_FLAGS =

ifeq ($(COMPILER_PROFILE),SPEED_PGO_GEN)
  CPROF = true
  PROFILE = false
  DEBUG = false
  OPTIMIZE = HIGH
  WARNING = false
  BOUNDS = false
  XFLAG = -DSHYFEM_SPEED
  PGO_FLAGS = -fprofile-generate
endif

ifeq ($(COMPILER_PROFILE),SPEED_PGO_USE)
  CPROF = true
  PROFILE = false
  DEBUG = false
  OPTIMIZE = HIGH
  WARNING = false
  BOUNDS = false
  XFLAG = -DSHYFEM_SPEED
  PGO_FLAGS = -fprofile-use -fprofile-correction
endif

ifeq ($(CPROF),false)
  RULES_MAKE_PARAMETERS = RULES_MAKE_PARAMETER_ERROR
  RULES_MAKE_MESSAGE = "COMPILER_PROFILE must be one of NORMAL,CHECK,SPEED,SPEED_PGO_GEN,SPEED_PGO_USE"
  $(warning COMPILER_PROFILE=$(COMPILER_PROFILE))
endif

##############################################
# determines major version for compilers
##############################################

GMV := $(shell $(BINDIR)/cmv.sh -quiet gfortran)
IMV := $(shell $(BINDIR)/cmv.sh -quiet intel)
GMV_LE_4  := $(shell [ $(GMV) -le 4 ] && echo true || echo false )
GMV_LE_8  := $(shell [ $(GMV) -le 8 ] && echo true || echo false )
IMV_LE_14 := $(shell [ $(IMV) -le 14 ] && echo true || echo false )

MVDEBUG := true
MVDEBUG := false
ifeq ($(MVDEBUG),true)
  $(info gfortran major version = $(GMV) )
  $(info gfortran major version <= 4: $(GMV_LE_4) )
  $(info gfortran major version <= 8: $(GMV_LE_8) )
  $(info intel major version = $(IMV) )
  $(info intel major version <= 14: $(IMV_LE_14) )
endif

##############################################
#
# GNU compiler (gfortran)
#
##############################################
#
# -Wall			warnings
# -pedantic		a lot of warnings
# -fautomatic		forget local variables
# -static		save local variables
# -no-automatic		save local variables
# -O			optimization
# -g			debug code
# -r8			double precision for old compiler
# -fdefault-real-8	double precision for new compiler
# -p			use profiling
#
# problems with stacksize (segmentation fault)
#	ulimit -a
#	ulimit -s 32000		(32MB)
#	ulimit -s unlimited
#
##############################################

##############################################
# special treatment because of compiler ideosyncracies
##############################################

# next solves incompatibility of option -Wtabs between version 4 and higher

WNOINIT = 
ifeq ($(GMV_LE_8),true)
  WNOINIT = -Wno-uninitialized
endif
WTABS = -Wno-tabs
FGNU_allow-argument-mismatch = -fallow-argument-mismatch
ifeq ($(GMV_LE_4),true)
  WTABS = -Wtabs
  FGNU_allow-argument-mismatch = 
endif

# next solves compiler warnings of possible not initialized code (version <= 8)

WNOUNINITIALIZED = 
ifeq ($(FORTRAN_COMPILER),GNU_GFORTRAN)
  ifeq ($(GMV_LE_8),true)
    WNOUNINITIALIZED = -Wno-uninitialized
  endif
endif

##############################################
# end of special treatment
##############################################

FGNU_GENERAL = -cpp
ifdef MODDIR
  FGNU_GENERAL += -J$(MODDIR)
endif
FGNU_GENERAL += $(XFLAG)

FGNU_PROFILE = 
ifeq ($(PROFILE),true)
  FGNU_PROFILE = -p
endif

FGNU_WARNING = 
ifeq ($(WARNING),true)

  ARON_ORIG = -g -ggdb -ffree-line-length-none -fbacktrace \
	-Wall -Wextra -Wconversion  -Wno-unused  -Wno-unused-dummy-argument \
	-fno-realloc-lhs -Werror=return-type  -Werror=unused-value \
	-Werror=strict-aliasing -Werror=type-limits -Werror=pedantic \
	-pedantic-errors -Werror=strict-aliasing -Werror=type-limits \
	-Werror=pedantic -pedantic-errors
  ARON_GENERAL = -g -ggdb -ffree-line-length-none -fbacktrace \
	-fno-realloc-lhs -Werror=return-type -Wsurprising \
	-Werror=strict-aliasing -Werror=type-limits
  ARON_UNUSED = -Wno-unused  -Wno-unused-dummy-argument -Werror=unused-value
  ARON_PEDANTIC = -Werror=pedantic -pedantic-errors
  ARON_STRICT = -Wextra -Wconversion -pedantic-errors
  GGU_INIT = -finit-integer=98765432 -finit-real=inf -finit-logical=true
  #GGU_INIT =

  FGNU_WARNING = -Wall $(WTABS) -Wno-conversion \
		$(ARON_GENERAL) $(ARON_UNUSED) \
		$(GGU_INIT) -ffpe-trap=zero,invalid,overflow

#			-Wconversion #-pedantic-errors
#			-Wconversion -Wdo-subscript
#			-Wno-conversion 
#			-Wdo-subscript
# -Wextra		-Wcompare-reals   -Wdo-subscript
# -pedantic-errors	Obsolescent feature

endif

FGNU_BOUNDS = 
ifeq ($(BOUNDS),true)
  FGNU_BOUNDS = -fcheck=all
endif

FGNU_NOOPT = 
ifeq ($(DEBUG),true)
  TRAP_LIST = zero,invalid,overflow
  #FGNU_NOOPT = -g -fbacktrace -ffpe-trap=$(TRAP_LIST)
  FGNU_NOOPT = -g -fbacktrace -ffpe-trap=$(TRAP_LIST) $(FGNU_BOUNDS)
endif

FGNU_OPT   = -O2
ifeq ($(OPTIMIZE),HIGH)
  FGNU_OPT   = -O3 -march=native -funroll-loops -ftree-vectorize
endif
ifeq ($(OPTIMIZE),NONE)
  FGNU_OPT   =
endif
FGNU_OPT += $(PGO_FLAGS)

FGNU_OMP   =
ifeq ($(PARALLEL_OMP),true)
  FGNU_OMP   =  -fopenmp
endif

#----------------------------------

ifeq ($(FORTRAN_COMPILER),GNU_GFORTRAN)
  FGNU		= gfortran
  FGNU95	= gfortran
  ifneq ($(PARALLEL_MPI),NONE)
    FGNU        = mpif90
    FGNU95      = mpif90
  endif
  F77		= $(FGNU)
  F95		= $(FGNU95)
  LINKER	= $(F77)
  # Always include -fopenmp for linking since code has unconditional omp_* calls
  LFLAGS	= $(FGNU_OPT) $(FGNU_PROFILE) $(FGNU_OMP) -fopenmp
  FFLAGS	= $(LFLAGS) $(FGNU_NOOPT) $(FGNU_WARNING) $(FGNU_GENERAL)
  FFLAG_SPECIAL	= $(LFLAGS) $(FGNU_WARNING) $(FGNU_GENERAL) \
				$(FGNU_allow-argument-mismatch)
  FINFOFLAGS	= --version
  MAJOR 	= $(GMV)
endif

##############################################
#
# PGI compiler (nvfortran)
#
##############################################
#
# for download see: https://developer.nvidia.com/nvidia-hpc-sdk-download
#
##############################################

FPGI_GENERAL = 
ifdef MODDIR
  FPGI_GENERAL = -module $(MODDIR)
endif
FPGI_GENERAL += $(XFLAG)

FPGI_OMP   =
ifeq ($(PARALLEL_OMP),true)
  FPGI_OMP   = -mp
endif

FPGI_BOUNDS = 
ifeq ($(BOUNDS),true)
  FPGI_BOUNDS = -check uninit 
  FPGI_BOUNDS = -Mbounds -Mchkptr -Mchkstk
endif

FPGI_PROFILE = 
ifeq ($(PROFILE),true)
  FPGI_PROFILE = -Mprof
endif

FPGI_NOOPT = -cpp
ifeq ($(DEBUG),true)
  FPGI_NOOPT = -g -traceback -Ktrap=fp -cpp
endif

FPGI_OPT   = -O
ifeq ($(OPTIMIZE),HIGH)
  FPGI_OPT   = -O3
endif
ifeq ($(OPTIMIZE),NONE)
  FPGI_OPT   = 
endif

FPGI_WARNING =

ifeq ($(FORTRAN_COMPILER),PGI)
  FPGI		= nvfortran
  F77		= $(FPGI)
  F95		= nvfortran
  LINKER	= $(FPGI)
  LFLAGS	= $(FPGI_OPT) $(FPGI_PROFILE) $(FPGI_OMP) $(FPGI_BOUNDS)
  FFLAGS	= $(LFLAGS) $(FPGI_NOOPT) $(FPGI_WARNING) $(FPGI_GENERAL)
  FFLAG_SPECIAL	= $(FFLAGS)
  FINFOFLAGS	= --version
endif
 
##############################################
#
# IBM compiler (xlf)
#
##############################################
#
# if you use xlf95  "-qnosave" is a default option
# xlf_r is thread safe
# all the compiler options are included in FIBM_OMP
# set PARALLEL_OMP = TRUE
##############################################

FIBM_PROFILE = 
ifeq ($(PROFILE),true)
  FIBM_PROFILE = 
endif
FIBM_GENERAL += $(XFLAG)

FIBM_WARNING = 
ifeq ($(WARNING),true)
  FIBM_NOOPT = 
endif

FIBM_NOOPT = 
ifeq ($(DEBUG),true)
  FIBM_NOOPT =
endif

FIBM_OPT   = -O
ifeq ($(OPTIMIZE),HIGH)
  FIBM_OPT   = -O3
endif
ifeq ($(OPTIMIZE),NONE)
  FIBM_OPT   = 
endif

FIBM_OMP   =
ifeq ($(PARALLEL_OMP),true)
     FIBM_OMP    = -qsmp=omp -qnosave -q64 -qmaxmem=-1 -NS32648 -qextname -qsource -qcache=auto -qstrict -O3 -qarch=pwr6 -qtune=pwr6
endif

#----------------------------------

ifeq ($(FORTRAN_COMPILER),IBM)
  FIBM		= xlf_r
  F77		= $(FIBM)
  F95		= xlf_r
  LINKER	= $(FIBM)
  FFLAGS	= $(FIBM_OMP) $(FIBM_GENERAL)
  FFLAG_SPECIAL	= $(FFLAGS)
  LFLAGS	= $(FIBM_OMP) -qmixed  -b64 -bbigtoc -bnoquiet -lpmapi -lessl -lmass -lmassvp4
endif
 
##############################################
#
# Portland compiler
#
##############################################

FPG_PROFILE = 
ifeq ($(PROFILE),true)
  FPG_PROFILE = -Mprof=func
endif
FPG_GENERAL += $(XFLAG)

FPG_WARNING = 
ifeq ($(WARNING),true)
  FPG_WARNING =
endif

FPG_NOOPT = -cpp
ifeq ($(DEBUG),true)
  FPG_NOOPT = -g -cpp
endif

FPG_OPT   = -O
ifeq ($(OPTIMIZE),HIGH)
  FPG_OPT   = -O3
endif
ifeq ($(OPTIMIZE),NONE)
  FPG_OPT   = 
endif

FPG_OMP   =
ifeq ($(PARALLEL_OMP),true)
  FPG_OMP   =  -mp
endif

#----------------------------------

ifeq ($(FORTRAN_COMPILER),PORTLAND)
  FPG		= pgf90
  FPG95		= pgf90
  F77		= $(FPG)
  F95		= $(FPG95)
  LINKER	= $(F77)
  LFLAGS	= $(FPG_OPT) $(FPG_PROFILE) $(FPG_OMP)
  FFLAGS	= $(LFLAGS) $(FPG_NOOPT) $(FPG_WARNING) $(FPG_GENERAL)
  FFLAG_SPECIAL	= $(FFLAGS)
  FINFOFLAGS	= -v
endif

##############################################
#
# INTEL compiler
#
##############################################
#
# -w    warnings	no warnings
# -CU   run time exception
# -dn   level n of diagnostics
# -O    optimization (O2 O3)
# -i8   integer 8 byte (-i2 -i4 -i8)
# -r8   real 8 byte    (-r4 -r8 -r16), also -autodouble
#
# -check none
# -check all
# -check bounds		(run time exception for out of bounds arrays)
# -check uninit		(run time exception for uninitialized values)
# -check pointer	(run time exception for zero pointers)
#
# -implicitnone
# -debug
# -openmp
# -openmp-profile
# -openmp-report	(1 2)
#
# -warn interfaces -gen-interfaces
#
# problems with stacksize (segmentation fault)
#	export KMP_STACKSIZE=32M
#
#############################################

# ERSEM FLAGS -------------------------------------

REAL_4B = real\(4\)
DEFINES += -DREAL_4B=$(REAL_4B)
DEFINES += -DFORTRAN95 
DEFINES += -DPRODUCTION -static
FINTEL_ERSEM = $(DEFINES) 

#-------------------------------------------------

FINTEL_GENERAL = -fpp
ifdef MODDIR
  FINTEL_GENERAL = -fpp -module $(MODDIR) -diag-disable=10448
endif
FINTEL_GENERAL += $(XFLAG)

FINTEL_PROFILE = 
ifeq ($(PROFILE),true)
  FINTEL_PROFILE = -p
endif

FINTEL_WARNING = 
ifeq ($(WARNING),true)
  FINTEL_WARNING =
  FINTEL_WARNING = -w
  FINTEL_WARNING = -warn interfaces,nouncalled -gen-interfaces
endif

FINTEL_BOUNDS = 
ifeq ($(BOUNDS),true)
  FINTEL_BOUNDS = -check uninit -check bounds -check pointer
endif

FINTEL_NOOPT = -g -traceback
ifeq ($(DEBUG),true)
  FINTEL_TRAP = -fp-trap-all=common
  FINTEL_TRAP = -ftrapuv -debug all -fpe0
  FINTEL_TRAP = -debug all # WW3_ARON
  FINTEL_NOOPT = -xP
  FINTEL_NOOPT = -CU -d1
  FINTEL_NOOPT = -CU -d5
  FINTEL_NOOPT = -g -traceback -O0
  FINTEL_NOOPT = -g -traceback
  FINTEL_NOOPT = -g -traceback $(FINTEL_BOUNDS) $(FINTEL_TRAP)
endif

# FINTEL_OPT   = -O -g -Mprof=time
# FINTEL_OPT   = -O3 -g -axSSE4.2 #-mcmodel=medium -shared-intel
# FINTEL_OPT   = -O3 -g -axAVX -mcmodel=medium -shared-intel
# FINTEL_OPT   = -O -g -fp-model precise -no-prec-div

FINTEL_OPT   = -O
ifeq ($(OPTIMIZE),HIGH)
  FINTEL_OPT   = -O3 -assume byterecl -no-wrap-margin
  #FINTEL_OPT   = -O3 -mcmodel=medium
  #FINTEL_OPT   = -O3 -mcmodel=large
endif
ifeq ($(OPTIMIZE),NONE)
  FINTEL_OPT   = 
endif

FINTEL_OMP   =
ifeq ($(PARALLEL_OMP),true)
  FINTEL_OMP   = -qopenmp
  ifeq ($(IMV_LE_14),true)
    FINTEL_OMP   = -openmp
  endif
  ifeq ($(MVDEBUG),true)
    $(info FINTEL_OMP = $(FINTEL_OMP) )
  endif
endif

ifeq ($(FORTRAN_COMPILER),INTEL)
  FINTEL	= ifort
  ifneq ($(PARALLEL_MPI),NONE)
    FINTEL      = mpiifort
  endif
  ifeq ($(INTEL_VERSION),IFX)
    FINTEL	= ifx
    ifneq ($(PARALLEL_MPI),NONE)
      FINTEL      = mpiifort -fc=ifx
    endif
  endif
  F77		= $(FINTEL)
  F95     	= $(F77)
  LINKER	= $(F77)
  LFLAGS	= $(FINTEL_OPT) $(FINTEL_PROFILE) $(FINTEL_OMP)
  FFLAGS	= $(LFLAGS) $(FINTEL_NOOPT) $(FINTEL_WARNING) $(FINTEL_GENERAL)
  FFLAG_SPECIAL = $(FINTEL_OMP) $(FINTEL_GENERAL)
  FINFOFLAGS	= -v
  MAJOR 	= $(IMV)
endif

##############################################
#
# C compiler
#
##############################################

ifeq ($(C_COMPILER),GNU_GCC)
  CC     = gcc
  CFLAGS = -O -Wall -pedantic
  CFLAGS = -O -Wall -pedantic -std=gnu99  #no warnings for c++ style comments
  LCFLAGS = -O 
  CINFOFLAGS = --version
endif

ifeq ($(C_COMPILER),PGI)
  CC     = nvc
  CFLAGS = -O -Wall -pedantic
  CFLAGS = -O -Wall -pedantic -std=gnu99  #no warnings for c++ style comments
  CFLAGS = -O -Wall
  LCFLAGS = -O 
  CINFOFLAGS = --version
endif

ifeq ($(C_COMPILER),INTEL)
  CC     = icc
  ifeq ($(INTEL_VERSION),IFX)
    CC	= icx
  endif
  CFLAGS = -O -g -traceback -check-uninit
  CFLAGS = -O -g -traceback
  LCFLAGS = -O 
  CINFOFLAGS = -v
endif

ifeq ($(C_COMPILER),IBM)
  CC     = xlc
#  CFLAGS = -O -traceback -check-uninit
  CFLAGS = -O
  LCFLAGS = -O 
  CINFOFLAGS = -v
endif

##############################################
#
# old stuff - do not bother
#
##############################################

##############################################
#
# profiling: use -p for linking ; example for ht
#
#   f77 -p -c subany.f ... 	(compiles with profiling)
#   f77 -p -o ht ...     	(links with profiling)
#   ht                   	(creates mon.out)
#   prof ht              	(elaborates mon.out)
#   gprof ht              	(elaborates mon.out)
#	-b	brief
#	-p	flat profile
#
##############################################


##############################################
# Private stuff
##############################################

#MAKEGENERAL = $(FEMDIR)/general/Makefile.general


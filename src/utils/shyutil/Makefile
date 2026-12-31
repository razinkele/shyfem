
#------------------------------------------------------------------------
#
#    Copyright (C) 1985-2020  Georg Umgiesser
#
#    This file is part of SHYFEM.
#
#------------------------------------------------------------------------

#--------------------------------------------- 

DIR	= shyutil

#--------------------------------------------- just for default
FEMDIR = ../../..
FEMBIN = $(FEMDIR)/bin
F77    = gfortran
FFLAGS =  -O -Wall -g
LINKER = $(F77)
#--------------------------------------------- include Rules.make

include $(FEMDIR)/Rules.make

#--------------------------------------------- libraries

LIBNAME = $(DIR)
LIBDIR  = $(FEMDIR)/lib

INCLUDE = -I$(FEMDIR)/include
FFLAGS += $(INCLUDE)

#--------------------------------------------- macros

MOD  = \

OBJ  = \
	version.o \
	basin.o \
	depth.o \
	grdutil.o \
	strings.o \
	fem_util.o \
	femfile_util.o \
	defnames.o \
	geom_dynamic.o \
	regular.o \
	expand.o \
	geom.o \
	levels.o \
	link_dummy.o \
	lnku.o \
	bnd.o \
	bnd_aux.o \
	bnd_dynamic.o \
	bnd_geom.o \
	sigma.o \
	line_util.o \
	simul.o \
	io_shy.o \
	io_ext.o \
	io_flx.o \
	io_lgr.o \
	zadaptutil.o \
	submask.o \
	topological.o \
	pkonst.o \
	mkonst.o \
	heat_const.o \
	evgeom.o \
	tvd.o \
	find.o \
	fast_find.o \
	quad_tree.o \
	shyaver.o \

OBJ_OBSOLETE = \
	links.o \
	link_dummy.o \

ALL = $(MOD) $(OBJ)

SPECIAL =       Makefile

MAKEDEPEND = $(FEMBIN)/mkdp.pl

#--------------------------------------------- EXES

LIB = $(LIBDIR)/lib$(LIBNAME).a

.PHONY: default all fem shyfem lib nothing test main_dummy cleanall clean \
	cleanobj cleanvar cleanlib depend check list save zip

default: lib
all:	lib
fem: shyfem
shyfem: lib
lib:	$(LIB) nothing

nothing:
	@true

$(LIB): $(ALL)
	ar rvs $(LIB) $(ALL)

LIBUTIL     = util

LIBLUT  = -L$(LIBDIR) -l$(LIBUTIL)
LIBFUT  = $(LIBDIR)/lib$(LIBUTIL).a

LIBL = $(LIBLUT)
LIBF = $(LIBFUT)

#--------------------------------------------- test compile

test: lib main_dummy

main_dummy:
	@echo " write(6,*) 'all dependencies ok'\n end" > main_dummy.f90
	$(F77) $(FFLAGS) -c $@.f90 
	$(F77) $(FFLAGS) $(INCLUDE) $(LFLAGS) $(ALL) $(LIBL) $@.o -o $@
	@echo "...running main_dummy"
	@./main_dummy
	@-rm -f main_dummy main_dummy.f90 main_dummy.o

#--------------------------------------------- clean

cleanall: clean cleanlib

clean: cleanobj cleanvar

cleanobj:
	-rm -f *.o
	-rm -f *.mod
	-rm -f *_genmod.f90

cleanvar:
	-rm -f main_dummy main_dummy.f90
	-rm -f a.out core
	-rm -f *.bak *.tmp
	-rm -f ggg hhh
	-rm -f mon.out nohup.out
	-rm -f fort.*
	-rm -f gmon.out
	-rm -f out.ps plot.ps

cleanlib:
	-rm -f $(LIB)

#--------------------------------------------- various

depend:
	@-$(MAKEDEPEND) -moddir=$(MODDIR) *.f90

check:
	$(FEMBIN)/fem3d/compile.sh -single *.f90
	$(FEMBIN)/fem3d/usemod.pl *.f90

list:
	pwd; ls

save:   zip
zip:	cleanall
	-zip $(DIR) $(SAVEFILES)

#--------------------------------------------- rules

.SUFFIXES: .F .f90

.c.o:
	$(CC) -c $(CFLAGS) $*.c

.f.o:
	$(F77) -c $(FFLAGS) $<

.f90.o:
	$(F77) -c $(FFLAGS) $<

.F.o:
	$(F77) -c -cpp $(FFLAGS) $<

#--------------------------------------------- makedepend

# DO NOT DELETE THIS LINE -- make depend depends on it.

../../../lib/mod/basin.mod: basin.o
../../../lib/mod/default_names.mod: defnames.o
../../../lib/mod/evgeom.mod: evgeom.o
../../../lib/mod/extfile.mod: io_ext.o
../../../lib/mod/fem_util.mod: femfile_util.o
../../../lib/mod/flxfile.mod: io_flx.o
../../../lib/mod/heat_const.mod: heat_const.o
../../../lib/mod/levels.mod: levels.o
../../../lib/mod/mkonst.mod: mkonst.o
../../../lib/mod/mod_bnd.mod: bnd.o
../../../lib/mod/mod_bnd_aux.mod: bnd_aux.o
../../../lib/mod/mod_bound_dynamic.mod: bnd_dynamic.o
../../../lib/mod/mod_bound_geom.mod: bnd_geom.o
../../../lib/mod/mod_depth.mod: depth.o
../../../lib/mod/mod_fast_find.mod: fast_find.o
../../../lib/mod/mod_geom.mod: geom.o
../../../lib/mod/mod_geom_dynamic.mod: geom_dynamic.o
../../../lib/mod/mod_quad_tree.mod: quad_tree.o
../../../lib/mod/mod_shyaver.mod: shyaver.o
../../../lib/mod/mod_tvd.mod: tvd.o
../../../lib/mod/pkonst.mod: pkonst.o
../../../lib/mod/regular.mod: regular.o
../../../lib/mod/shyfem_strings.mod: strings.o
../../../lib/mod/shyfem_version.mod: version.o
../../../lib/mod/shyfile.mod: io_shy.o
../../../lib/mod/sigma.mod: sigma.o
../../../lib/mod/simul.mod: simul.o
../../../lib/mod/zadapt.mod: zadaptutil.o
basin.o: ../../../lib/mod/mod_error_stop.mod \
		../../../lib/mod/mod_unf_check.mod 
evgeom.o: ../../../lib/mod/basin.mod ../../../lib/mod/mod_error_stop.mod
fast_find.o: ../../../lib/mod/basin.mod ../../../lib/mod/stack.mod
fem_util.o: ../../../lib/mod/basin.mod
find.o: ../../../lib/mod/basin.mod ../../../lib/mod/evgeom.mod \
		../../../lib/mod/mod_geom.mod 
grdutil.o: ../../../lib/mod/basin.mod ../../../lib/mod/grd.mod
heat_const.o: ../../../lib/mod/pkonst.mod
io_ext.o: ../../../lib/mod/mod_unf_check.mod
io_flx.o: ../../../lib/mod/mod_unf_check.mod
io_shy.o: ../../../lib/mod/mod_unf_check.mod
line_util.o: ../../../lib/mod/basin.mod
lnku.o: ../../../lib/mod/basin.mod ../../../lib/mod/mod_geom.mod
pkonst.o: ../../../lib/mod/mod_physical_constants.mod
quad_tree.o: ../../../lib/mod/basin.mod ../../../lib/mod/stack.mod
regular.o: ../../../lib/mod/basin.mod
shyaver.o: ../../../lib/mod/basin.mod
submask.o: ../../../lib/mod/basin.mod
topological.o: ../../../lib/mod/basin.mod \
		../../../lib/mod/mod_connect.mod \
		../../../lib/mod/mod_geom.mod 
zadaptutil.o: ../../../lib/mod/basin.mod \
		../../../lib/mod/levels.mod 

grdutil.o: ../../../lib/mod/mod_error_stop.mod
bnd_aux.o: ../../../lib/mod/mod_error_stop.mod
bnd_dynamic.o: ../../../lib/mod/mod_error_stop.mod
bnd.o: ../../../lib/mod/mod_error_stop.mod
bnd_geom.o: ../../../lib/mod/mod_error_stop.mod
defnames.o: ../../../lib/mod/mod_error_stop.mod
depth.o: ../../../lib/mod/mod_error_stop.mod
evgeom.o: ../../../lib/mod/mod_error_stop.mod
expand.o: ../../../lib/mod/mod_error_stop.mod
fast_find.o: ../../../lib/mod/mod_error_stop.mod
femfile_util.o: ../../../lib/mod/mod_error_stop.mod
find.o: ../../../lib/mod/mod_error_stop.mod
geom_dynamic.o: ../../../lib/mod/mod_error_stop.mod
geom.o: ../../../lib/mod/mod_error_stop.mod
io_ext.o: ../../../lib/mod/mod_error_stop.mod
io_flx.o: ../../../lib/mod/mod_error_stop.mod
io_lgr.o: ../../../lib/mod/mod_error_stop.mod
io_shy.o: ../../../lib/mod/mod_error_stop.mod
levels.o: ../../../lib/mod/mod_error_stop.mod
line_util.o: ../../../lib/mod/mod_error_stop.mod
lnku.o: ../../../lib/mod/mod_error_stop.mod
quad_tree.o: ../../../lib/mod/mod_error_stop.mod
regular.o: ../../../lib/mod/mod_error_stop.mod
shyaver.o: ../../../lib/mod/mod_error_stop.mod
sigma.o: ../../../lib/mod/mod_error_stop.mod
strings.o: ../../../lib/mod/mod_error_stop.mod
topological.o: ../../../lib/mod/mod_error_stop.mod
tvd.o: ../../../lib/mod/mod_error_stop.mod
zadaptutil.o: ../../../lib/mod/mod_error_stop.mod

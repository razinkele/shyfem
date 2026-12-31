
#--------------------------------------------------------------------------
#
#    Copyright (C) 1985-2020  Georg Umgiesser
#
#    This file is part of SHYFEM.
#
#--------------------------------------------------------------------------

EXES = ncgrid

.PHONY: default compile clean cleanall

default: ncgrid

ncgrid: compile
	./ncgrid.sh

compile:
	gfortran -o ncgrid ../../../../utils/generic/errorstop.f90 ncgrid.f90

clean:
	-rm -f $(EXES)
	-rm -f *.o *.mod
	-rm -f [xy]data.txt
	-rm -f [xy]header.txt
	-rm -f header.txt

cleanall: clean
	-rm -f ncgrid.grd


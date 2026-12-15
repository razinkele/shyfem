subroutine m1
#ifdef USE_MPI
	use mpi
	use mod_error_stop, only: error_stop
#endif
	implicit none
	call error_stop('m1','x')
end

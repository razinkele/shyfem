function f(x) result(r)
	use iso_fortran_env, only: real64 ; implicit none
	use mod_error_stop, only: error_stop
	real x, r
	r = 0
	if( x < 0 ) call error_stop('f','neg')
end function f

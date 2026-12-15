subroutine k1(i)
	implicit none
	integer i
	if(i>0) stop 'error stop k1: a; b ! c'
	goto (10,20) i
   10	if(i>1) stop 'error stop k1: lab' ! comment stop here
   20	print *, 'please stop now' ; stop 'error stop k1: x'
end

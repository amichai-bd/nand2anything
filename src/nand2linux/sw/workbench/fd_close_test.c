/* Compile every guard branch on the host with a recording syscall, not an RV32
 * syscall executed on the host. Existing service fixtures exercise real closure. */
#include <errno.h>
#include <limits.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/syscall.h>
#include <unistd.h>
static long observed;static unsigned first_seen,last_seen,flags_seen,calls;
static long fixture_syscall(long nr,...){
    va_list ap;va_start(ap,nr);first_seen=va_arg(ap,unsigned);last_seen=va_arg(ap,unsigned);flags_seen=va_arg(ap,unsigned);va_end(ap);
    observed=nr;calls++;errno=EPERM;return -1;
}
#define syscall fixture_syscall
#undef SYS_close_range
#define SYS_close_range 999
#define __riscv 1
#define __riscv_xlen 32
#define wb_close_from prefer_libc
#include "fd_close.h"
#undef wb_close_from
#undef SYS_close_range
#undef WB_FD_CLOSE_H
#define wb_close_from linux_rv32_fallback
#include "fd_close.h"
#undef wb_close_from
#undef WB_FD_CLOSE_H
#undef __riscv_xlen
#define __riscv_xlen 64
#define wb_close_from unsupported_rv64
#include "fd_close.h"
#undef wb_close_from
#undef WB_FD_CLOSE_H
#undef __riscv_xlen
#define __riscv_xlen 32
#undef __linux__
#define wb_close_from nonlinux_rv32
#include "fd_close.h"
#undef wb_close_from
#undef syscall
#define T(x) do{if(!(x)){fprintf(stderr,"FD GUARD FAIL %d: %s\n",__LINE__,#x);exit(1);}}while(0)
void fd_close_tests(void){
    T(prefer_libc(7)==-1&&errno==EPERM&&observed==999&&first_seen==7&&last_seen==UINT_MAX&&!flags_seen&&calls==1);
    T(linux_rv32_fallback(5)==-1&&errno==EPERM&&observed==436&&first_seen==5&&last_seen==UINT_MAX&&!flags_seen&&calls==2);
    T(unsupported_rv64(4)==-1&&errno==ENOSYS&&calls==2);
    T(nonlinux_rv32(4)==-1&&errno==ENOSYS&&calls==2);
    puts("PASS shared close_range guard prefers SYS, Linux RV32-only436, UINT_MAX/flags0 and syscall errors; unsupported remains ENOSYS");
}

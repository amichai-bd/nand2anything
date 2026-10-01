#ifndef WB_FD_CLOSE_H
#define WB_FD_CLOSE_H
#include <errno.h>
#include <limits.h>
#include <sys/syscall.h>
#include <unistd.h>
/* musl1.2.6 riscv32 omits close_range. Pinned Linux6.12.109 UAPI
 * asm-generic/unistd.h:781 defines __NR_close_range436. This Linux RV32-only
 * compatibility mapping changes neither syscall semantics nor fd bounds.
 * Prefer libc's mapping on every architecture where it is available. */
static inline int wb_close_from(unsigned first){
#if defined(SYS_close_range)
    return (int)syscall(SYS_close_range,first,UINT_MAX,0u);
#elif defined(__linux__) && defined(__riscv) && defined(__riscv_xlen) && __riscv_xlen == 32
    return (int)syscall(436,first,UINT_MAX,0u);
#else
    (void)first;
    errno=ENOSYS;
    return -1;
#endif
}
#endif

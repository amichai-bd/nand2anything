/* Linux UAPI, audited against retained Linux 6.12.109 and musl 1.2.6.
 * No libc/sysroot dependency for RV32; host backend uses libc syscall(), not
 * host termios/time layouts. Kernel TCGETS layout is 36 bytes on both backends. */
#ifndef N2L_LIVE_ABI_H
#define N2L_LIVE_ABI_H
#include <stdint.h>
#include <stddef.h>
struct term { uint32_t in, out, control, local; uint8_t line, cc[19]; };
struct win { uint16_t rows, cols, xp, yp; };
struct stamp { int64_t sec, ns; };
struct pollfd_ { int fd; int16_t events, revents; };
_Static_assert(sizeof(struct term) == 36, "kernel termios");
_Static_assert(sizeof(struct stamp) == 16, "kernel timespec64");
_Static_assert(sizeof(struct pollfd_) == 8, "kernel pollfd");
_Static_assert(sizeof(struct win) == 8, "kernel winsize");
#ifdef N2L_LIVE_RV32
#if !defined(__riscv) || __riscv_xlen != 32
#error RV32 Linux ILP32 required
#endif
static long call(long nr, long x0, long x1, long x2, long x3, long x4, long x5)
{
    register long a0 __asm__("a0")=x0, a1 __asm__("a1")=x1, a2 __asm__("a2")=x2;
    register long a3 __asm__("a3")=x3, a4 __asm__("a4")=x4, a5 __asm__("a5")=x5;
    register long a7 __asm__("a7")=nr;
    __asm__ volatile("ecall" : "+r"(a0) : "r"(a1),"r"(a2),"r"(a3),"r"(a4),"r"(a5),"r"(a7) : "memory");
    return a0;
}
#define NR_openat 56
#define NR_close 57
#define NR_read 63
#define NR_write 64
#define NR_ioctl 29
#define NR_fcntl 25
#define NR_clock 403
#define NR_poll 414
#define NR_clone 220
#define NR_exec 221
#define NR_setsid 157
#define NR_kill 129
#define NR_waitid 95
#define NR_dup3 24
#define NR_exit 94
#define NR_mmap 222
#define NR_unmap 215
#define NR_prctl 167
#else
#if !defined(__linux__) || !defined(__x86_64__)
#error Host raw-syscall tests support Linux x86_64 only
#endif
#include <unistd.h>
#include <sys/syscall.h>
#include <errno.h>
static long call(long n, long a, long b, long c, long d, long e, long f)
{ long r=syscall(n,a,b,c,d,e,f); return r < 0 ? -errno : r; }
#define NR_openat SYS_openat
#define NR_close SYS_close
#define NR_read SYS_read
#define NR_write SYS_write
#define NR_ioctl SYS_ioctl
#define NR_fcntl SYS_fcntl
#define NR_clock SYS_clock_gettime
#define NR_poll SYS_ppoll
#define NR_clone SYS_clone
#define NR_exec SYS_execve
#define NR_setsid SYS_setsid
#define NR_kill SYS_kill
#define NR_waitid SYS_waitid
#define NR_dup3 SYS_dup3
#define NR_exit SYS_exit_group
#define NR_mmap SYS_mmap
#define NR_unmap SYS_munmap
#define NR_prctl SYS_prctl
#endif
static int io(int fd, unsigned long cmd, void *arg) { return (int)call(NR_ioctl,fd,(long)cmd,(long)arg,0,0,0); }
static int flags(int fd, int cmd, int value) { return (int)call(NR_fcntl,fd,cmd,value,0,0,0); }
static inline int open_(const char *p, int f) { return (int)call(NR_openat,-100,(long)p,f,0,0,0); }
static int close_(int fd) { return fd < 0 ? 0 : (int)call(NR_close,fd,0,0,0,0,0); }
static long read_(int fd, void *p, size_t n) { return call(NR_read,fd,(long)p,(long)n,0,0,0); }
static long write_(int fd, const void *p, size_t n) { return call(NR_write,fd,(long)p,(long)n,0,0,0); }
static int clock_error;
static uint32_t now(void)
{
    struct stamp t;
    if (call(NR_clock,1,(long)&t,0,0,0,0)) { clock_error=1; return 0; }
    return (uint32_t)t.sec*1000u+(uint32_t)t.ns/1000000u;
}
static int reached(uint32_t end) { uint32_t t=now(); return clock_error || (int32_t)(t-end)>=0; }
static int poll_(struct pollfd_ *fds, int n, int ms)
{
    struct stamp t={ms/1000,(ms%1000)*1000000};
    return (int)call(NR_poll,(long)fds,n,(long)&t,0,8,0);
}
static int signal_(int pid, int sig) { return (int)call(NR_kill,pid,sig,0,0,0,0); }
static inline void exit_(int code) { (void)call(NR_exit,code,0,0,0,0,0); for (;;) {} }
#endif

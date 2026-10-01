/* Host-only fake MMIO/syscalls around the actual helper, never /dev/mem. */
#define _POSIX_C_SOURCE 200809L
#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <time.h>
#include <unistd.h>
static int mode, opened, mapped, unmapped, closed, clocks, writes;
static uint64_t ns = 1000;
static uint32_t memory[3072];
static int fake_open(const char *path, int flags, ...)
{
    assert(!strcmp(path,"/dev/mem") && flags==(O_RDONLY|O_SYNC));
    ++opened; return mode==1 ? -1 : 9;
}
static void *fake_map(void *p,size_t n,int prot,int flags,int fd,off_t offset)
{
    assert(!p && n==12288 && prot==PROT_READ && flags==MAP_SHARED && fd==9 && offset==0x30000000);
    ++mapped; return mode==2 ? MAP_FAILED : memory;
}
static int fake_unmap(void *p,size_t n)
{
    assert(p==memory && n==12288); ++unmapped;
    memset(memory,0,sizeof(memory)); return mode==3 ? -1 : 0;
}
static int fake_close(int fd){ assert(fd==9); ++closed; return mode==4 ? -1 : 0; }
static int fake_clock(clockid_t which,struct timespec *t)
{
    assert(which==CLOCK_MONOTONIC); ++clocks;
    if(mode==8) return -1;
    ns+=1000;
    if(mode==11 && clocks==4) ns=2000001000;
    if(mode==17 && clocks==5) ns=2000001000;
    if(mode==18 && clocks==4) ns=0;
    /* Rollback after cleanup, before write, and after full/partial output. */
    if(mode>=20 && mode<=23 && clocks==(mode==20 ? 7 : mode==21 ? 5 : mode==22 ? 6 : 7)) ns-=2000;
    if(mode>=24 && mode<=27 && clocks==(mode<26 ? 6 : 7))
        ns=UINT64_C(2000002000)+(mode%2); /* Exact deadline or one ns late. */
    t->tv_sec=(time_t)(ns/1000000000); t->tv_nsec=(long)(ns%1000000000); return 0;
}
static int fake_sleep(const struct timespec *t,struct timespec *remain)
{
    assert(t->tv_sec==0 && t->tv_nsec==50000000 && !remain);
    if(mode==9) return -1;
    ns+=mode==10 ? 0 : 50000000;
    if(mode==12) memory[1024]^=1;
    if(mode==13) memory[2048]^=1;
    if(mode==14) memory[1]^=1;
    if(mode==15) memory[2]=6; /* Raster STATUS legitimately changes. */
    return 0;
}
static ssize_t fake_write(int fd,const void *p,size_t n)
{
    assert(fd==1 && unmapped==1 && closed==1); ++writes;
    if(mode==6)return 0;
    if(mode==7)return -1;
    if(mode==16)return (ssize_t)n+1;
    if((mode==5 || mode==23) && n>97)n=97;
    return (ssize_t)fwrite(p,1,n,stdout);
}
#define open fake_open
#define mmap fake_map
#define munmap fake_unmap
#define close fake_close
#define clock_gettime fake_clock
#define nanosleep fake_sleep
#define write fake_write
#define main capture_main
#include "../../sw/vga_text/vga_capture.c"
#undef main
int main(int argc,char **argv)
{
    assert(argc==2);mode=atoi(argv[1]);
    memory[0]=1;memory[1]=0x70;memory[2]=1;memory[3]=0x10081e50;
    for(unsigned i=1024;i<3072;++i)memory[i]=0x01010101;
    int rc=capture_main(mode==19 ? 2 : 1,argv);
    if(mode==19){assert(!opened && !mapped && !writes);return rc;}
    assert(opened==1 && mapped==(mode!=1));
    assert(closed==(mode!=1) && unmapped==(mode!=1 && mode!=2));
    if(mode==0 || mode==5 || mode==15)assert(writes>0 && rc==0);
    else assert(rc!=0);
    return rc;
}

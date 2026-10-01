/* SPDX-License-Identifier: MIT */
#define _GNU_SOURCE
#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <stdarg.h>
#include <stdint.h>
#include <string.h>
#include <unistd.h>
#include <sys/ioctl.h>
#include <sys/syscall.h>
#include <linux/perf_event.h>
static int opened,closed,fail_id,health_bad,scope;
static int mock_open(const char *p,int flags) {assert(strstr(p,"/cpu/n2l_coherent") && flags==(O_RDONLY|O_CLOEXEC));opened++;return 40;}
static int mock_close(int fd) {assert(fd>=40);closed++;return 0;}
static ssize_t mock_pread(int fd,void *buf,size_t size,off_t offset) {
    assert(fd==40 && size==3 && offset==0);if(health_bad){errno=EIO;return -1;}memcpy(buf,"1\n",2);return 2;
}
static long mock_syscall(long n,...) {
    va_list args;va_start(args,n);struct perf_event_attr *a=va_arg(args,struct perf_event_attr *);
    assert(n==SYS_perf_event_open && a->size==sizeof(*a));
    assert(va_arg(args,int)==(scope?-1:0) && va_arg(args,int)==(scope?0:-1));
    (void)va_arg(args,int);(void)va_arg(args,unsigned long);va_end(args);
    assert(!a->exclude_idle && !a->exclude_user && !a->exclude_kernel && !a->exclude_hv && !a->exclude_guest && !a->exclude_host && !a->sample_period && !a->inherit);
    return 40+opened++;
}
static int mock_ioctl(int fd,unsigned long command,...) {
    va_list args;va_start(args,command);
    if(command==PERF_EVENT_IOC_ID) {
        if(fail_id){va_end(args);errno=ENOTTY;return -1;}
        *va_arg(args,uint64_t *)=(uint64_t)fd;
    } else { assert(va_arg(args,int)==PERF_IOC_FLAG_GROUP); }
    va_end(args);return 0;
}
static ssize_t mock_read(int fd,void *buf,size_t bytes) {
    uint64_t data[]={2,100,100,0x100000007ULL,41,17,42};assert(fd==41 && bytes==sizeof(data));memcpy(buf,data,bytes);return bytes;
}
#define open mock_open
#define close mock_close
#define pread mock_pread
#define syscall mock_syscall
#define ioctl mock_ioctl
#define read mock_read
#include "PERF_HEADER"
int main(void) {
    struct n2l_perf p;struct n2l_perf_sample s;
    uint32_t invalid[]={0},dups[]={1,1};
    assert(n2l_perf_open(&p,0,invalid,1)==-1 && errno==EINVAL && opened==0);
    assert(n2l_perf_open(&p,0,dups,2)==-1 && errno==EINVAL && opened==0);
    fail_id=1;assert(n2l_perf_open(&p,0,NULL,0)==-1 && errno==ENOTTY && opened==closed);
    opened=closed=0;fail_id=0;health_bad=1;assert(n2l_perf_open(&p,0,NULL,0)==-1 && errno==EIO && opened==closed);
    opened=closed=0;health_bad=0;scope=1;assert(n2l_perf_open(&p,scope,NULL,0)==0);
    assert(n2l_perf_start(&p)==0 && n2l_perf_stop(&p,&s)==0);
    assert(s.complete && s.value[0]==0x100000007ULL && s.value[1]==17);
    assert(n2l_perf_close(&p)==0 && opened==closed);
    return 0;
}

/* Host-test one-CPU clock (mailbox_native.c and the Python host, which loads this
 * same code as a shared library). The emulated guest pair, the daemon and its
 * forked worker, is pinned to one host CPU. Wall time on a shared host also
 * contains time other processes ran on that CPU, which the model does not have;
 * at `scale` times real time that foreign time would stretch every guest and
 * host deadline. This clock is wall time minus the time foreign tasks took from
 * the pair, times scale: foreign run time on the CPU (/proc/schedstat run time
 * less the daemon's and worker's own, /proc/<pid>/schedstat and reaped
 * children), but no more than the longest a pair task spent runnable and
 * waiting for the CPU (schedstat run delay; the longest, so two tasks waiting at
 * once count once), both taken over the same reading interval. Each interval
 * adds a non-negative amount, so the clock never runs backwards. Each side
 * (daemon, host) accumulates from its own readings of the shared baseline.
 * Foreign time while the pair is idle is not taken: the
 * model's time keeps flowing while the guest waits for the host. The pair's own
 * CPU and its contention with itself still count, so a slow guest stays slow. The
 * baseline is fixed once by the daemon in a small file both sides read. Any
 * missing /proc fact is fatal: the clock never falls back to plain wall time. */
#ifndef N2L_MAILBOX_NATIVE_CLOCK_H
#define N2L_MAILBOX_NATIVE_CLOCK_H
#include <setjmp.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

/* One reading, cumulative since boot (ns): wall time, run time of every task on
 * the CPU, the pair's own run time, the daemon's run delay, the worker's run
 * delay and the worker's pid (a new worker starts its own delay at 0). */
struct onecpu_reading { uint64_t wall, busy, pair, delay, child_delay; int64_t child; };
struct onecpu_base { struct onecpu_reading start; uint64_t scale; int32_t cpu, pid; };
/* Each side keeps its own state: the previous reading and the model time so far. */
struct onecpu_state { struct onecpu_reading last; uint64_t model; };

#ifdef N2L_MAILBOX_NATIVE_CLOCK_LIBRARY
static jmp_buf onecpu_failed;static const char *onecpu_why;   /* the library reports, the host raises */
static inline void onecpu_fatal(const char *what){onecpu_why=what;longjmp(onecpu_failed,1);}
#else
static inline void onecpu_fatal(const char *what){fprintf(stderr,"one-CPU clock unavailable: %s\n",what);exit(2);}
#endif
static inline uint64_t onecpu_wall_ns(void){
    struct timespec t;if(clock_gettime(CLOCK_MONOTONIC,&t)<0)onecpu_fatal("CLOCK_MONOTONIC");
    return (uint64_t)t.tv_sec*1000000000u+(uint64_t)t.tv_nsec;
}
/* Run time of every task on `cpu`: the 7th number of its /proc/schedstat line. */
static inline uint64_t onecpu_cpu_ns(int cpu){
    FILE *f=fopen("/proc/schedstat","r");char line[512],name[16];unsigned long long v[7];int found=0;
    if(!f)onecpu_fatal("/proc/schedstat");
    snprintf(name,sizeof name,"cpu%d ",cpu);
    while(!found&&fgets(line,sizeof line,f))
        found=!strncmp(line,name,strlen(name))&&sscanf(line+strlen(name),"%llu %llu %llu %llu %llu %llu %llu",
                                                        v,v+1,v+2,v+3,v+4,v+5,v+6)==7;
    fclose(f);if(!found)onecpu_fatal("/proc/schedstat cpu line");
    return v[6];
}
/* A task's run time and run delay (time runnable, waiting for a CPU). */
static inline int onecpu_task_ns(int pid,uint64_t *ns,uint64_t *delay){
    char path[64];unsigned long long v,d;snprintf(path,sizeof path,"/proc/%d/schedstat",pid);
    FILE *f=fopen(path,"r");if(!f)return -1;int ok=fscanf(f,"%llu %llu",&v,&d)==2;fclose(f);
    if(ok){*ns=v;*delay=d;}
    return ok?0:-1;
}
/* Daemon + live children (the worker) + children already reaped (cutime+cstime);
 * the daemon's run delay, and the first live child's (the worker's) delay and pid. */
static inline uint64_t onecpu_pair_ns(int pid,uint64_t *delay,uint64_t *child_delay,int64_t *child_pid){
    uint64_t total,child,wait;char path[96],text[1024];
    if(onecpu_task_ns(pid,&total,delay))onecpu_fatal("daemon schedstat");
    snprintf(path,sizeof path,"/proc/%d/task/%d/children",pid,pid);
    FILE *f=fopen(path,"r");if(!f)onecpu_fatal("daemon children");
    *child_delay=0;*child_pid=0;
    int c;while(fscanf(f,"%d",&c)==1)if(!onecpu_task_ns(c,&child,&wait)){   /* a child may exit meanwhile */
        total+=child;if(!*child_pid){*child_pid=c;*child_delay=wait;}
    }
    fclose(f);
    snprintf(path,sizeof path,"/proc/%d/stat",pid);f=fopen(path,"r");
    if(!f)onecpu_fatal("daemon stat");
    int read=fgets(text,sizeof text,f)!=NULL;fclose(f);
    if(!read)onecpu_fatal("daemon stat");
    char *p=strrchr(text,')');unsigned long long cut,cst;long tick=sysconf(_SC_CLK_TCK);
    /* After "pid (comm)": state is field 3, cutime and cstime are fields 16 and 17. */
    if(!p||tick<=0||sscanf(p+2,"%*c %*d %*d %*d %*d %*d %*u %*u %*u %*u %*u %*u %*u %llu %llu",&cut,&cst)!=2)
        onecpu_fatal("daemon stat fields");
    return total+(uint64_t)(cut+cst)*(1000000000u/(uint64_t)tick);
}
static inline struct onecpu_reading onecpu_read(int cpu,int pid){
    struct onecpu_reading r;r.wall=onecpu_wall_ns();r.busy=onecpu_cpu_ns(cpu);
    r.pair=onecpu_pair_ns(pid,&r.delay,&r.child_delay,&r.child);return r;
}
static inline struct onecpu_base onecpu_now_base(int cpu,int pid,uint64_t scale){
    struct onecpu_base b;memset(&b,0,sizeof b);b.start=onecpu_read(cpu,pid);b.scale=scale;b.cpu=cpu;b.pid=pid;return b;
}
/* The correction over one reading interval (all ns): wall time, run time of every
 * task on the CPU, the pair's own run time, and the longest pair task run delay
 * in that interval. Only foreign run time (busy - pair) is taken, and no more
 * than the pair was held back in the same interval. */
static inline uint64_t onecpu_corrected_ns(uint64_t wall,uint64_t busy,uint64_t pair,uint64_t waited){
    uint64_t foreign=busy>pair?busy-pair:0;
    if(foreign>waited)foreign=waited;
    return wall>foreign?wall-foreign:0;
}
static inline uint64_t onecpu_since(uint64_t now,uint64_t then){return now>then?now-then:0;}
/* Charges the interval since the previous reading. Accounting per interval keeps
 * foreign time from one interval (say while the pair was idle) from being set
 * against run delay in another; it needs frequent readings, which the daemon's
 * 10 ms poll loop and holds and the host's 0.5 ms sleeps provide. */
static inline void onecpu_advance(struct onecpu_state *s,const struct onecpu_reading *r){
    uint64_t waited=onecpu_since(r->delay,s->last.delay);
    uint64_t child=r->child==s->last.child?onecpu_since(r->child_delay,s->last.child_delay):r->child_delay;
    if(child>waited)waited=child;
    s->model+=onecpu_corrected_ns(onecpu_since(r->wall,s->last.wall),onecpu_since(r->busy,s->last.busy),
                                  onecpu_since(r->pair,s->last.pair),waited);
    s->last=*r;
}
/* Board milliseconds since the baseline; never decreases. */
static inline uint64_t onecpu_ms(const struct onecpu_base *b,struct onecpu_state *s){
    struct onecpu_reading r=onecpu_read(b->cpu,b->pid);onecpu_advance(s,&r);
    return s->model*b->scale/1000000u;
}
#ifdef N2L_MAILBOX_NATIVE_CLOCK_LIBRARY
/* The Python host's entry point: the same clock from the daemon's baseline file. */
/* UINT64_MAX on failure; onecpu_error() names the missing fact. */
uint64_t onecpu_clock_ms(const char *base_path){
    static struct onecpu_base b;static struct onecpu_state state;static char loaded[1024];
    if(setjmp(onecpu_failed))return UINT64_MAX;
    if(strcmp(loaded,base_path)){                                   /* each daemon has its own baseline */
        FILE *f=fopen(base_path,"rb");if(!f||strlen(base_path)>=sizeof loaded)onecpu_fatal("baseline file");
        int ok=fread(&b,sizeof b,1,f)==1;fclose(f);if(!ok)onecpu_fatal("baseline file");
        strcpy(loaded,base_path);state.last=b.start;state.model=0;
    }
    return onecpu_ms(&b,&state);
}
size_t onecpu_base_size(void){return sizeof(struct onecpu_base);}
/* Model ns after cumulative readings rows[0..n) (wall, busy, pair, delay,
 * child delay, child pid), starting from rows[0]: the accumulation itself. */
uint64_t onecpu_trajectory(const uint64_t *rows,unsigned n){
    struct onecpu_state s;memset(&s,0,sizeof s);
    for(unsigned i=0;i<n;i++){
        const uint64_t *v=rows+6*i;struct onecpu_reading r={v[0],v[1],v[2],v[3],v[4],(int64_t)v[5]};
        if(i)onecpu_advance(&s,&r);else s.last=r;
    }
    return s.model;
}
const char *onecpu_error(void){return onecpu_why;}
uint64_t onecpu_correct(uint64_t wall,uint64_t busy,uint64_t pair,uint64_t waited){
    return onecpu_corrected_ns(wall,busy,pair,waited);   /* the arithmetic, for injected readings */
}
#endif
#endif

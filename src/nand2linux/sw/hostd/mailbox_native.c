/* Native record harness: LE32 length + exact request on stdin, LE32 length +
 * response on stdout. No device, UART, /host mount or global path setup.
 * Caller supplies absolute temporary paths in the existing file protocol.
 * N2L_MAILBOX_TEST_DESCRIPTOR=1 puts the 32-byte descriptor digest between
 * length and request; a mismatch ends the harness unanswered, as hostd.c does. */
#include "mailbox.h"
#ifdef N2L_WORKBENCH_HOST_TEST
#include "worker_files.h"
#include "mailbox_native_clock.h"
#include <pthread.h>
#include <sched.h>
#include <string.h>
#include <time.h>
#endif
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
static struct mq_service service;
static volatile sig_atomic_t fault_worker;
static void fault(int sig){(void)sig;fault_worker=1;}
#ifdef N2L_WORKBENCH_HOST_TEST
/* Worker supervision time runs `scale` times faster than real time, so board-
 * length worker deadlines expire in a bounded test; mailbox.c keeps real time
 * unless one guest CPU is emulated. */
static unsigned long scale=1;
static uint64_t scaled_clock(void){
    struct timespec t;if(clock_gettime(CLOCK_MONOTONIC,&t)<0)return UINT64_MAX;
    return ((uint64_t)t.tv_sec*1000u+(uint64_t)t.tv_nsec/1000000u)*scale;
}
/* One emulated guest CPU: scaled time without other processes' time on that CPU
 * (mailbox_native_clock.h); the host reads the same clock from the same baseline. */
static struct onecpu_shared *onecpu;
static uint64_t onecpu_clock(void){return onecpu_ms(onecpu);}
static void *onecpu_sampler(void *unused){
    struct onecpu_state st={onecpu->base.start,0};struct timespec period={0,ONECPU_PERIOD_NS};(void)unused;
    for(;;){nanosleep(&period,NULL);struct onecpu_reading r=onecpu_read(onecpu->base.cpu,onecpu->base.pid);onecpu_publish(onecpu,&st,&r);}
    return NULL;
}
#endif
static int send_all(const void *p,size_t n){
    const unsigned char *b=p;
    while(n){ssize_t rc=write(1,b,n);if(rc<0&&errno==EINTR)continue;if(rc<=0)return -1;b+=rc;n-=rc;}
    return 0;
}
int main(int argc,char **argv){
    if(argc!=2)return 2;
    uint64_t epoch=strtoull(argv[1],NULL,0);if(!epoch)return 2;
#ifdef N2L_WORKBENCH_HOST_TEST
    const char *limit=getenv("N2L_MAILBOX_TEST_IO");
    if(limit)wb_test_io_limit=strtoul(limit,NULL,10);
    const char *clock_scale=getenv("N2L_MAILBOX_TEST_CLOCK_SCALE"),*hash=getenv("N2L_MAILBOX_TEST_HASH_NS_PER_BYTE");
    if(clock_scale&&(scale=strtoul(clock_scale,NULL,10))>1)wb_test_clock=scaled_clock;
    if(hash)wf_test_hash_ns_per_byte=strtoul(hash,NULL,10);
    /* One emulated guest CPU: the daemon and its forked worker share one host CPU,
     * the daemon clock scales with the worker's, the hold competes for that CPU,
     * and record bytes cost daemon CPU (window copy, SHA passes, caching). */
    const char *one=getenv("N2L_MAILBOX_TEST_ONE_CPU"),*block=getenv("N2L_MAILBOX_TEST_BLOCK_NS_PER_BYTE"),
               *record=getenv("N2L_MAILBOX_TEST_RECORD_NS_PER_BYTE");
    if(one&&strcmp(one,"0")){
        cpu_set_t cpus;int cpu=sched_getcpu();if(cpu<0)return 2;
        CPU_ZERO(&cpus);CPU_SET(cpu,&cpus);if(sched_setaffinity(0,sizeof(cpus),&cpus)<0)return 2;
        if(scale>1){
            const char *base=getenv("N2L_MAILBOX_TEST_CLOCK_BASE");if(!base)return 2;
            char staged[4096];if(snprintf(staged,sizeof staged,"%s.new",base)>=(int)sizeof staged)return 2;
            int fd=open(staged,O_RDWR|O_CREAT|O_TRUNC,0600);
            if(fd<0||ftruncate(fd,sizeof *onecpu)<0)return 2;
            void *m=mmap(NULL,sizeof *onecpu,PROT_READ|PROT_WRITE,MAP_SHARED,fd,0);close(fd);if(m==MAP_FAILED)return 2;
            onecpu=m;onecpu->base=onecpu_now_base(cpu,getpid(),scale);onecpu->sampled=onecpu->base.start.wall;
            if(rename(staged,base))return 2;   /* the host maps it only once it is complete */
            /* The sampler may run on any CPU: it is not part of the emulated pair. */
            pthread_t sampler;pthread_attr_t attr;cpu_set_t all;CPU_ZERO(&all);for(int c=0;c<CPU_SETSIZE;c++)CPU_SET(c,&all);
            if(pthread_attr_init(&attr)||pthread_attr_setaffinity_np(&attr,sizeof all,&all)||
               pthread_create(&sampler,&attr,onecpu_sampler,NULL))return 2;
            wb_test_clock=mq_test_clock=onecpu_clock;
        }
        mq_test_busy_hold=1;
    }
    if(block)wf_test_block_ns_per_byte=strtoul(block,NULL,10);
    unsigned long record_ns=record?strtoul(record,NULL,10):0;
#endif
    mq_init(&service,epoch);signal(SIGUSR1,fault);
    if(fcntl(0,F_SETFL,O_NONBLOCK)<0)return 2;
    const char *descriptor=getenv("N2L_MAILBOX_TEST_DESCRIPTOR");
    size_t head=descriptor&&strcmp(descriptor,"0")?36:4;
    static unsigned char input[MQ_MAX+36],response[MQ_MAX];size_t used=0,want=4;int result=0;
    for(;;){
        if(fault_worker){if(service.worker.worker>0)kill(service.worker.worker,SIGKILL);fault_worker=0;}
        mq_tick(&service);
        struct pollfd fd={0,POLLIN,0};int r=poll(&fd,1,10);
        if(r<0&&errno==EINTR)continue;
        if(r<0){result=3;break;}
        if(!r)continue;
        ssize_t n=read(0,input+used,want-used);
        if(n<0&&(errno==EAGAIN||errno==EINTR))continue;
        if(n<=0){if(n<0||used)result=4;break;}
        used+=(size_t)n;if(used!=want)continue;
        if(want==4){
            size_t bytes=(size_t)input[0]|(size_t)input[1]<<8|(size_t)input[2]<<16|(size_t)input[3]<<24;
            if(bytes<64||bytes>MQ_MAX){result=5;break;}want=head+bytes;continue;
        }
        const unsigned char *q=input+head;size_t count=want-head;
        if(head==36){unsigned char expected[32];mq_descriptor_digest(q,count,expected);if(memcmp(expected,input+4,32)){result=9;break;}}
        uint32_t seq=(uint32_t)q[8]|(uint32_t)q[9]<<8|(uint32_t)q[10]<<16|(uint32_t)q[11]<<24;size_t bytes;
#ifdef N2L_WORKBENCH_HOST_TEST
        wb_test_cpu((uint64_t)count*record_ns);
#endif
        if(mq_record(&service,seq,q,count,response,&bytes)<0){result=6;break;}
#ifdef N2L_WORKBENCH_HOST_TEST
        wb_test_cpu((uint64_t)bytes*record_ns);
#endif
        unsigned char prefix[4];for(unsigned i=0;i<4;i++)prefix[i]=(unsigned char)(bytes>>(8*i));
        if(send_all(prefix,4)||send_all(response,bytes)){result=7;break;}
        used=0;want=4;
    }
    mq_cleanup(&service);
    for(unsigned i=0;i<550&&service.active;i++){
        mq_tick(&service);if(service.worker.cleanup==WB_CLEAN_COMPLETE)break;poll(NULL,0,10);
    }
    if(service.active&&service.worker.cleanup!=WB_CLEAN_COMPLETE)result=8;
    if(result)fprintf(stderr,"mailbox harness exit %d\n",result);
#ifdef N2L_WORKBENCH_HOST_TEST
    for(unsigned i=0;i<2;i++)if(wb_test_stream[i].replies)
        fprintf(stderr,"stream %s replies=%u worst_elapsed_ms=%llu timeout_ms=%u\n",i?"NEXT":"CHUNK",
                wb_test_stream[i].replies,(unsigned long long)wb_test_stream[i].elapsed_ms,wb_test_stream[i].timeout_ms);
#endif
    return result;
}

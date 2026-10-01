#include "child_adapter.h"
#include "workbench_child_generated.h"
#include "child_golden.h"
#include <errno.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
#define T(x) do{if(!(x)){fprintf(stderr,"CHILD WIRE FAIL %d: %s errno=%d\n",__LINE__,#x,errno);exit(1);}}while(0)
static uint64_t now(void){struct timespec t;T(clock_gettime(CLOCK_MONOTONIC,&t)==0);return(uint64_t)t.tv_sec*1000+(uint64_t)t.tv_nsec/1000000;}
static uint64_t fake_time;
static uint64_t fake_clock(void){return fake_time;}
static void put32(unsigned char*p,uint32_t n){for(unsigned i=0;i<4;i++)p[i]=(unsigned char)(n>>(24-8*i));}
static void put16(unsigned char*p,unsigned n){p[0]=(unsigned char)(n>>8);p[1]=(unsigned char)n;}
static struct wa_header hdr(unsigned kind,uint32_t job,uint32_t req,size_t n){return(struct wa_header){42,job,req,0,(uint16_t)n,2,kind};}
static void init(struct wb*s,struct ca_adapter*a){struct wb_hooks hooks={0};T(wb_init(s,42,WB_CONTRACT,1000,hooks)==0);T(ca_init(a,s)==0);}
static void clean(struct wb*s){wb_cleanup_start(s);uint64_t end=now()+1000;while(s->cleanup!=WB_CLEAN_COMPLETE&&now()<end){wb_tick(s);usleep(1000);}T(s->cleanup==WB_CLEAN_COMPLETE);}
static int request(struct ca_adapter*a,unsigned op,uint32_t job,unsigned seq,unsigned offset,const void*data,size_t size){
    unsigned char p[137];p[0]=(unsigned char)op;put32(p+1,seq);put32(p+5,offset);if(size)memcpy(p+9,data,size);
    struct wa_header h=hdr(C_REQUEST_KIND,job,a->next_request,size+9);return ca_request(a,&h,p,size+9);
}
static void expose(struct ca_adapter*a){struct wa_header h;const unsigned char*d;size_t n;T(ca_event(a,&h,&d,&n)==1&&n==18);}
static int ack(struct ca_adapter*a,uint32_t gen){unsigned char p[4];put32(p,gen);struct wa_header h=hdr(C_ACK_KIND,a->reservation,a->request,4);return ca_ack(a,&h,p,4);}
static void consume(struct ca_adapter*a){expose(a);T(ack(a,a->current.generation)==0);}
static size_t descriptor(unsigned char*d,const char*self,const char*mode,const char*cwd){size_t at=4,n=strlen(cwd);put16(d,2);put16(d+2,(unsigned)n);memcpy(d+at,cwd,n);at+=n;
    n=strlen(self);put16(d+at,(unsigned)n);at+=2;memcpy(d+at,self,n);at+=n;
    n=strlen(mode);put16(d+at,(unsigned)n);at+=2;memcpy(d+at,mode,n);return at+n;
}
static void stage(struct ca_adapter*a,uint32_t job,const unsigned char*d,size_t n){
    unsigned char len[4];put32(len,(uint32_t)n);T(request(a,C_OP_BEGIN,job,0,0,len,4)==0);T(!a->service->child);consume(a);
    unsigned seq=1;for(size_t at=0;at<n;){size_t count=n-at;if(count>128)count=128;
        T(request(a,C_OP_DATA,job,seq++,(unsigned)at,d+at,count)==0);T(!a->service->child);consume(a);at+=count;}
    T(request(a,C_OP_COMMIT,job,0,0,NULL,0)==0);T(a->service->child_state==WB_RESERVED&&!a->service->child);consume(a);
}
static void wait_proof(struct wb*s){uint64_t end=now()+1000;while(!wb_exit_ready(s)&&now()<end){wb_tick(s);usleep(1000);}T(wb_exit_ready(s));}
void child_adapter_tests(const char*root,const char*self){
    struct wb s;struct ca_adapter a;struct wa_header h;const unsigned char*wire;size_t n;
    const enum ca_state states[]={CA_PREPARING,CA_RESERVED,CA_RUNNING,CA_EXITED,CA_LAUNCH_ERROR,CA_CANCELLED,CA_UNKNOWN};
    const unsigned char*events[]={child_event_PREPARING,child_event_RESERVED,child_event_RUNNING,child_event_EXITED,child_event_LAUNCH_ERROR,child_event_CANCELLED,child_event_UNKNOWN};
    for(unsigned i=0;i<7;i++){
        init(&s,&a);a.reservation=7;a.request=1;a.operation=CA_RUN;a.state=states[i];a.pending=1;a.deadline=UINT64_MAX;
        a.error=(states[i]==CA_LAUNCH_ERROR||states[i]==CA_UNKNOWN)?2:0;a.code=states[i]==CA_EXITED?23:-1;
        T(ca_event(&a,&h,&wire,&n)==1&&n==18&&!memcmp(wire,events[i],18));
    }
    init(&s,&a);
    for(unsigned i=0;i<3;i++){const struct child_golden*g=&child_goldens[i];h=hdr(C_REQUEST_KIND,7,a.next_request,g->size);
        T(ca_request(&a,&h,g->data,g->size)==0&&a.operation==g->op&&!s.child);consume(&a);}
    T(!strcmp(s.argv[0],"/bin/true")&&!strcmp(s.argv[1],"")&&!strcmp(s.argv[2],"a;$(literal)")&&(unsigned char)s.argv[3][0]==255);
    const struct child_golden*cancel=&child_goldens[4];h=hdr(C_REQUEST_KIND,7,a.next_request,cancel->size);
    T(ca_request(&a,&h,cancel->data,cancel->size)==0&&a.operation==CA_CANCEL&&!s.child);consume(&a);T(a.state==CA_IDLE&&s.child_state==WB_IDLE);clean(&s);
    puts("PASS child exact frozen descriptor/control and all7 event state goldens; literal/non-UTF8 argv; COMMIT never forks; unlaunched cancel");

    unsigned char d[8227];n=descriptor(d,self,"--fast",root);init(&s,&a);stage(&a,7,d,n);
    const struct child_golden*run=&child_goldens[3];h=hdr(C_REQUEST_KIND,7,a.next_request,run->size);
    T(ca_request(&a,&h,run->data,run->size)==0&&a.operation==CA_RUN&&s.child>0);
    /* Expose RUNNING immediately, then prove actual exit BEFORE its receipt. */
    expose(&a);T(a.state==CA_RUNNING);uint32_t running_gen=a.current.generation;
    wait_proof(&s);T(s.exit_code==23);T(ack(&a,running_gen)==0&&a.state==CA_RUNNING);
    expose(&a);T(a.state==CA_EXITED&&a.current.generation==running_gen+1);
    T(ack(&a,running_gen)==1&&a.pending);T(ack(&a,a.current.generation)==0&&s.child_state==WB_IDLE);
    /* No RUNNING exposure: a fast proved exit may be the direct RUN response. */
    stage(&a,8,d,n);T(request(&a,C_OP_RUN,8,0,0,NULL,0)==0);wait_proof(&s);expose(&a);T(a.state==CA_EXITED);T(ack(&a,a.current.generation)==0);
    T(wb_reservation_cancel(&s,42,8)<0);clean(&s);
    puts("PASS actual immediate child exit retains exposed RUNNING until ACK then next-generation EXITED; unexposed RUN may return terminal; exact re-arm");

    init(&s,&a);n=descriptor(d,self,"--pause",root);stage(&a,7,d,n);T(request(&a,C_OP_RUN,7,0,0,NULL,0)==0);consume(&a);
    uint64_t exec_end=now()+1000;while(s.exec_pipe>=0&&now()<exec_end){wb_tick(&s);usleep(1000);}T(s.exec_pipe<0&&!s.exec_error);
    const struct child_golden*cleanup=&child_goldens[5];h=hdr(C_REQUEST_KIND,7,a.next_request,cleanup->size);
    T(ca_request(&a,&h,cleanup->data,cleanup->size)==0&&a.operation==CA_CLEANUP);consume(&a);wait_proof(&s);expose(&a);
    T(a.state==CA_EXITED&&a.signal==SIGTERM);T(ack(&a,a.current.generation)==0);clean(&s);
    puts("PASS explicit child CLEANUP with actual signal exit, latest control identity and family-gated receipt");

    init(&s,&a);n=descriptor(d,"/not/a/real/executable","literal",root);stage(&a,7,d,n);T(request(&a,C_OP_RUN,7,0,0,NULL,0)==0);
    wait_proof(&s);expose(&a);T(a.state==CA_LAUNCH_ERROR&&a.error==ENOENT&&a.code==-1&&!a.signal);T(ack(&a,a.current.generation)==0);clean(&s);
    init(&s,&a);n=descriptor(d,self,"--bulk",root);stage(&a,7,d,n);T(request(&a,C_OP_RUN,7,0,0,NULL,0)==0);consume(&a);
    uint64_t end=now()+1000;size_t total=0;
    while((!wb_exit_ready(&s)||s.captured_size)&&now()<end){wb_tick(&s);const char*bytes;size_t count;
        T(wb_output_peek(&s,42,7,&bytes,&count)==0);total+=count;T(wb_output_consume(&s,42,7,count)==0);usleep(1000);}
    T(total==16384&&wb_exit_ready(&s));expose(&a);T(a.state==CA_EXITED);T(ack(&a,a.current.generation)==0);clean(&s);
    puts("PASS child exec errno terminal waits proof; PTY output fully consumed before terminal receipt");

    for(unsigned delta=29999;delta<=30001;delta++){
        init(&s,&a);ca_test_clock=fake_clock;fake_time=100;unsigned char length[4];put32(length,sizeof(child_descriptor));
        T(request(&a,C_OP_BEGIN,7,0,0,length,4)==0);expose(&a);uint32_t gen=a.current.generation;fake_time=100+delta;
        if(delta<30000){T(ack(&a,gen)==0);T(request(&a,C_OP_CANCEL,7,0,0,NULL,0)==0);consume(&a);}
        else{struct ca_adapter guessed=a;T(ack(&guessed,gen+1)<0&&guessed.fault);T(ack(&a,gen)<0&&a.fault&&a.state==CA_UNKNOWN&&a.pending);}
        ca_test_clock=NULL;clean(&s);
    }
    puts("PASS child immutable assembly before/equal/after deadline; unexposed next-generation ACK rejected and stale exposed receipt preserves UNKNOWN");

    init(&s,&a);n=descriptor(d,self,"--pause",root);stage(&a,7,d,n);T(request(&a,C_OP_RUN,7,0,0,NULL,0)==0);expose(&a);uint32_t gen=a.current.generation;
    T(kill(s.child,SIGKILL)==0);end=now()+1000;while(s.child_state!=WB_CHILD_UNKNOWN&&now()<end){wb_tick(&s);usleep(1000);}T(s.child_state==WB_CHILD_UNKNOWN);
    struct ca_adapter guessed=a;T(ack(&guessed,gen+1)<0&&guessed.fault);T(ack(&a,gen)<0&&a.state==CA_UNKNOWN&&a.pending&&a.fault);clean(&s);
    puts("PASS actual child reaper loss replaces RUNNING with UNKNOWN; guessed/stale ACK cannot consume or re-arm");

    init(&s,&a);const struct child_golden*begin=&child_goldens[0];h=hdr(C_REQUEST_KIND,7,1,begin->size);
    for(unsigned bad=0;bad<6;bad++){struct ca_adapter copy=a;struct wa_header badh=h;
        if(bad==0)badh.version=1;else if(bad==1)badh.request=2;else if(bad==2)badh.session++;else if(bad==3)badh.offset=1;else if(bad==4)badh.total++;else copy.next_request=0;
        T(ca_request(&copy,&badh,begin->data,begin->size)<0&&copy.fault&&!s.child);}
    T(ca_request(&a,&h,begin->data,begin->size)==0);consume(&a);
    T(request(&a,C_OP_DATA,7,2,0,child_descriptor,sizeof(child_descriptor))<0&&a.fault&&!s.child);clean(&s);
    init(&s,&a);a.next_generation=UINT32_MAX;h=hdr(C_REQUEST_KIND,7,1,begin->size);T(ca_request(&a,&h,begin->data,begin->size)==0);consume(&a);
    T(request(&a,C_OP_CANCEL,7,0,0,NULL,0)==0);T(ca_event(&a,&h,&wire,&n)<0&&a.fault);clean(&s);
    puts("PASS child malformed header/fragment gap and exhausted counters fault before fork without repair");
}

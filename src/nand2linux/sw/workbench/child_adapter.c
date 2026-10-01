#include "child_adapter.h"
#include "workbench_child_generated.h"
#include <errno.h>
#include <string.h>
#include <time.h>
_Static_assert(C_DESCRIPTOR_LIMIT==8227&&C_REQUEST_BYTES==9&&C_EVENT_BYTES==18&&C_ARGV_BYTES==4096&&C_CWD_BYTES==4095&&C_ARGC==32,"matched child bounds");
#ifdef N2L_WORKBENCH_HOST_TEST
uint64_t (*ca_test_clock)(void);
#endif
static uint64_t now(void){
#ifdef N2L_WORKBENCH_HOST_TEST
    if(ca_test_clock)return ca_test_clock();
#endif
    struct timespec t;if(clock_gettime(CLOCK_MONOTONIC,&t)<0)return UINT64_MAX;
    return(uint64_t)t.tv_sec*1000+(uint64_t)t.tv_nsec/1000000;
}
static uint32_t get32(const unsigned char*p){return(uint32_t)p[0]<<24|(uint32_t)p[1]<<16|(uint32_t)p[2]<<8|p[3];}
static unsigned get16(const unsigned char*p){return(unsigned)p[0]<<8|p[1];}
static void put32(unsigned char*p,uint32_t v){for(unsigned i=0;i<4;i++)p[i]=(unsigned char)(v>>(24-8*i));}
static int fault(struct ca_adapter*a,int e){a->fault=1;errno=e;return -1;}
static int same(const struct wa_tuple*a,const struct wa_tuple*b){return a->session==b->session&&a->job==b->job&&a->request==b->request&&a->generation==b->generation;}
static int header(const struct ca_adapter*a,const struct wa_header*h,unsigned kind,size_t n){return h&&h->version==2&&h->kind==kind&&h->session==a->session&&h->job&&h->request&&!h->offset&&h->total==n;}
static int op_decode(unsigned b,enum ca_operation*op){switch(b){
case C_OP_BEGIN:*op=CA_BEGIN;return 0;case C_OP_DATA:*op=CA_DATA;return 0;
case C_OP_COMMIT:*op=CA_COMMIT;return 0;case C_OP_RUN:*op=CA_RUN;return 0;
case C_OP_CANCEL:*op=CA_CANCEL;return 0;case C_OP_CLEANUP:*op=CA_CLEANUP;return 0;default:return -1;}}
static unsigned op_encode(enum ca_operation op){switch(op){case CA_BEGIN:return C_OP_BEGIN;case CA_DATA:return C_OP_DATA;case CA_COMMIT:return C_OP_COMMIT;case CA_RUN:return C_OP_RUN;case CA_CANCEL:return C_OP_CANCEL;case CA_CLEANUP:return C_OP_CLEANUP;}return 0;}
static unsigned state_encode(enum ca_state state){switch(state){case CA_PREPARING:return C_STATE_PREPARING;case CA_RESERVED:return C_STATE_RESERVED;case CA_RUNNING:return C_STATE_RUNNING;case CA_EXITED:return C_STATE_EXITED;case CA_LAUNCH_ERROR:return C_STATE_LAUNCH_ERROR;case CA_CANCELLED:return C_STATE_CANCELLED;case CA_UNKNOWN:return C_STATE_UNKNOWN;default:return 0;}}
static void change(struct ca_adapter*a,enum ca_state state,int e,int code,int sig){
    if(a->state==CA_UNKNOWN)return;
    a->state=state;a->error=e;a->code=code;a->signal=sig;a->pending=1;
}
static void refresh(struct ca_adapter*a){
    if(a->state==CA_PREPARING&&now()>=a->deadline)change(a,CA_UNKNOWN,ETIMEDOUT,-1,0);
    if(a->launched&&(a->state==CA_RUNNING)){
        if(a->service->child_state==WB_CHILD_UNKNOWN)change(a,CA_UNKNOWN,ECHILD,-1,0);
        else if(!(a->pending&&a->exposed)&&wb_exit_ready(a->service)&&!a->service->captured_size){
            if(a->service->exec_error)change(a,CA_LAUNCH_ERROR,a->service->exec_error,-1,0);
            else change(a,CA_EXITED,0,a->service->exit_code,a->service->exit_signal<0?0:a->service->exit_signal);
        }
    }
}
int ca_init(struct ca_adapter*a,struct wb*s){
    if(!a||!s||!s->session||s->child_state!=WB_IDLE||s->child||s->cleanup!=WB_CLEAN_NONE){errno=EINVAL;return -1;}
    memset(a,0,sizeof(*a));a->service=s;a->session=s->session;a->next_request=a->next_generation=1;a->code=-1;return 0;
}
static int reserve(struct ca_adapter*a){
    const unsigned char*d=a->descriptor;size_t n=a->used;if(n<8)return -1;
    unsigned argc=get16(d),cwdn=get16(d+2);size_t at=4,used=0;
    char cwd[4096],args[4096];const char*argv[33];
    if(!argc||argc>32||!cwdn||cwdn>4095||cwdn>n-at||d[at]!='/'||memchr(d+at,0,cwdn))return -1;
    memcpy(cwd,d+at,cwdn);cwd[cwdn]=0;at+=cwdn;
    for(unsigned i=0;i<argc;i++){
        if(n-at<2)return -1;
        unsigned len=get16(d+at);at+=2;
        if(len>n-at||len+1>sizeof(args)-used||memchr(d+at,0,len)||(!i&&(!len||d[at]!='/')))return -1;
        argv[i]=args+used;memcpy(args+used,d+at,len);args[used+len]=0;used+=len+1;at+=len;
    }
    argv[argc]=NULL;if(at!=n)return -1;
    /* Recheck after parsing and before the non-forking reservation mutation. */
    if(now()>=a->deadline){change(a,CA_UNKNOWN,ETIMEDOUT,-1,0);return -1;}
    return wb_reserve(a->service,a->reservation,argv,cwd);
}
int ca_validate_request(const unsigned char *d,size_t n){
    enum ca_operation op;
    if(!d||n<9||n>137||op_decode(d[0],&op)<0)return -1;
    uint32_t seq=get32(d+1),offset=get32(d+5);size_t bytes=n-9;
    if(op==CA_DATA)return !seq||!bytes||offset>8227||bytes>8227-offset?-1:0;
    return seq||offset||(op==CA_BEGIN?(bytes!=4||get32(d+9)<8||get32(d+9)>8227):bytes!=0)?-1:0;
}
int ca_request(struct ca_adapter*a,const struct wa_header*h,const unsigned char*d,size_t n){
    if(a->fault)return fault(a,EPROTO);
    if(!header(a,h,C_REQUEST_KIND,n)||!d||n<9||n>137||!a->next_request||h->request!=a->next_request)return fault(a,EPROTO);
    enum ca_operation op;if(op_decode(d[0],&op)<0)return fault(a,EPROTO);
    uint32_t seq=get32(d+1),offset=get32(d+5);size_t bytes=n-9;
    if(ca_validate_request(d,n)<0)return fault(a,EPROTO);
    refresh(a);if(a->pending||a->exposed||a->state==CA_UNKNOWN)return fault(a,EBUSY);
    if(op==CA_BEGIN){
        if(a->state!=CA_IDLE||h->job<=a->last_reservation||a->service->child_state!=WB_IDLE)return fault(a,EBUSY);
        uint64_t t=now();if(t>UINT64_MAX-30000)return fault(a,EOVERFLOW);
        a->reservation=a->last_reservation=h->job;a->expected=get32(d+9);a->used=0;a->sequence=1;a->deadline=t+30000;
    }else if(h->job!=a->reservation)return fault(a,ESTALE);
    a->operation=op;a->request=h->request;
    switch(op){
    case CA_BEGIN:change(a,CA_PREPARING,0,-1,0);break;
    case CA_DATA:
        if(a->state!=CA_PREPARING||seq!=a->sequence||offset!=a->used||bytes>a->expected-a->used)return fault(a,EPROTO);
        memcpy(a->descriptor+a->used,d+9,bytes);a->used+=bytes;a->sequence++;
        change(a,CA_PREPARING,0,-1,0);break;
    case CA_COMMIT:
        if(a->state!=CA_PREPARING||a->used!=a->expected)return fault(a,EPROTO);
        if(reserve(a)<0)return fault(a,EPROTO);
        change(a,CA_RESERVED,0,-1,0);break;
    case CA_RUN:
        if(a->state!=CA_RESERVED)return fault(a,EBUSY);
        if(wb_launch_pty(a->service)<0)change(a,CA_LAUNCH_ERROR,errno,-1,0);
        else{a->launched=1;change(a,CA_RUNNING,0,-1,0);}break;
    case CA_CANCEL:
        if(a->state!=CA_PREPARING&&a->state!=CA_RESERVED)return fault(a,EBUSY);
        if(a->state==CA_RESERVED&&wb_reservation_cancel(a->service,a->session,a->reservation)<0)return fault(a,errno);
        change(a,CA_CANCELLED,0,-1,0);break;
    case CA_CLEANUP:
        if(a->state!=CA_RUNNING||wb_child_cleanup_request(a->service,a->session,a->reservation)<0)return fault(a,EBUSY);
        change(a,CA_RUNNING,0,-1,0);break;
    }
    a->next_request=h->request==UINT32_MAX?0:h->request+1;
    /* Copy/parse may cross the immutable assembly deadline. No renewal. */
    if((op==CA_DATA||op==CA_COMMIT)&&now()>=a->deadline)change(a,CA_UNKNOWN,ETIMEDOUT,-1,0);
    return 0;
}
int ca_event(struct ca_adapter*a,struct wa_header*h,const unsigned char**d,size_t*n){
    if(a->fault)return fault(a,EPROTO);
    refresh(a);if(!a->pending)return 0;
    unsigned char out[18]={0};out[4]=(unsigned char)op_encode(a->operation);out[5]=(unsigned char)state_encode(a->state);
    if(!out[4]||!out[5]||a->error<0||a->error>4095)return fault(a,EPROTO);
    put32(out+6,(uint32_t)a->error);put32(out+10,(uint32_t)a->code);put32(out+14,(uint32_t)a->signal);
    if(!a->exposed||memcmp(out+4,a->event+4,14)){
        if(!a->next_generation)return fault(a,EOVERFLOW);
        uint32_t gen=a->next_generation;a->next_generation=gen==UINT32_MAX?0:gen+1;
        put32(out,gen);memcpy(a->event,out,18);a->current=(struct wa_tuple){a->session,a->reservation,a->request,gen};a->exposed=1;
    }
    *h=(struct wa_header){a->session,a->reservation,a->request,0,18,2,C_EVENT_KIND};*d=a->event;*n=18;return 1;
}
int ca_ack(struct ca_adapter*a,const struct wa_header*h,const unsigned char*d,size_t n){
    if(a->fault)return fault(a,EPROTO);
    if(!header(a,h,C_ACK_KIND,n)||!d||n!=4||!get32(d))return fault(a,EPROTO);
    struct wa_tuple received={h->session,h->job,h->request,get32(d)};
    if(a->last_ack_valid&&same(&received,&a->last_ack))return 1;
    if(!a->exposed||!same(&received,&a->current))return fault(a,ESTALE);
    struct wa_header event;const unsigned char*wire;size_t length;
    if(ca_event(a,&event,&wire,&length)!=1||!same(&received,&a->current))return fault(a,ESTALE);
    if(a->state==CA_EXITED||a->state==CA_LAUNCH_ERROR){
        if(a->launched){if(wb_child_exit_ack(a->service,a->session,a->reservation)<0)return fault(a,errno);}
        else if(wb_reservation_cancel(a->service,a->session,a->reservation)<0)return fault(a,errno);
        a->state=CA_IDLE;a->launched=0;
    }else if(a->state==CA_CANCELLED)a->state=CA_IDLE;
    a->last_ack=received;a->last_ack_valid=1;a->pending=a->exposed=0;
    if(a->state==CA_UNKNOWN)a->fault=1; /* receipt never authorizes reuse */
    return 0;
}

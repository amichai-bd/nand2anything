/* Cross-language envelope fixtures; only ordinary owned host worker processes. */
#include "wire_adapter.h"
#include "workbench_wire_generated.h"
#include "wire_golden.h"
#include <errno.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
#define T(x) do{if(!(x)){fprintf(stderr,"WIRE FAIL %d: %s errno=%d\n",__LINE__,#x,errno);exit(1);}}while(0)
static uint64_t now(void){struct timespec t;T(clock_gettime(CLOCK_MONOTONIC,&t)==0);return(uint64_t)t.tv_sec*1000+(uint64_t)t.tv_nsec/1000000;}
static void init(struct wb*s){struct wb_hooks h={0};T(wb_init(s,42,WB_CONTRACT,1000,h)==0);}
static void clean(struct wb*s){wb_cleanup_start(s);uint64_t end=now()+1000;while(s->cleanup!=WB_CLEAN_COMPLETE&&now()<end){wb_tick(s);usleep(1000);}T(s->cleanup==WB_CLEAN_COMPLETE);}
static void ready(struct wb*s){uint64_t end=now()+1000;while(!wb_file_event(s)&&now()<end){wb_tick(s);usleep(1000);}T(wb_file_event(s));}
static struct wa_header header(unsigned kind,unsigned request,unsigned size){return(struct wa_header){42,7,request,0,(uint16_t)size,W_VERSION,kind};}
static void put32(unsigned char*p,uint32_t n){p[0]=(unsigned char)(n>>24);p[1]=(unsigned char)(n>>16);p[2]=(unsigned char)(n>>8);p[3]=(unsigned char)n;}
static void put64(unsigned char*p,uint64_t n){put32(p,(uint32_t)(n>>32));put32(p+4,(uint32_t)n);}
static void event_fixture(struct wb*s,struct wa_adapter*a,enum wb_request op,unsigned state){
    init(s);T(wa_init(a,s)==0);a->mapping=(struct wa_mapping){7,1,9,op,WF_UPLOAD,1};
    a->used=1;a->slots[0]=(struct wa_slot){.external=1,.internal=9,.operation=op,.submitted=1};
    s->file_id=7;s->file_event=1;s->reply=(struct wb_packet){.id=9,.request=op,.length=128,.outcome=WB_UNKNOWN,.state=state,.cleanup=3,.phase=14,.error=5,.count=-7,.sequence=0x11223344,.offset=0x0102030405060708ull};
    for(unsigned j=0;j<128;j++)s->reply.data[j]=(unsigned char)j;
}
/* Wait until the one-credit worker answered and the adapter captured the reply
 * into its slot (the internal event is consumed at capture, never at receipt). */
static void captured(struct wb*s,struct wa_adapter*a,unsigned slot){
    uint64_t end=now()+1000;
    while(!a->slots[slot].event_valid&&now()<end){wb_tick(s);T(wa_pump(a)==0);usleep(1000);}
    T(a->slots[slot].event_valid&&!s->file_event);
}
static size_t chunk_request(unsigned char*out,uint32_t sequence,uint64_t offset,unsigned bytes){
    out[0]=W_OP_CHUNK;put32(out+1,sequence);put64(out+5,offset);
    for(unsigned j=0;j<bytes;j++)out[13+j]=(unsigned char)(sequence*16+j);
    return 13+bytes;
}
static void upload_fixture(struct wb*s,struct wa_adapter*a,const char*scratch){
    init(s);T(wb_worker_start(s,scratch)==0);T(wa_init(a,s)==0);
    a->mapping=(struct wa_mapping){7,0,0,WB_FILE_CHUNK,WF_UPLOAD,1};s->file_id=7;s->file_active=1;
}
void wire_tests(const char*root){
    char scratch[4096];T(strlen(root)+16<sizeof(scratch));strcpy(scratch,root);strcat(scratch,"/wire-scratch");
    for(unsigned i=0;i<sizeof(goldens)/sizeof(goldens[0]);i++){
        const struct wire_golden*g=&goldens[i];struct wb s;struct wa_adapter a;init(&s);T(wb_worker_start(&s,scratch)==0);T(wa_init(&a,&s)==0);
        T(a.window==WA_WINDOW);
        s.request_id=8; /* prove external1 maps to internal9, not native identity */
        if(g->op!=WB_FILE_BEGIN){a.mapping=(struct wa_mapping){7,0,0,g->op,WF_UPLOAD,1};s.file_id=7;s.file_active=1;}
        struct wa_header h=header(W_FILE_REQUEST,1,(unsigned)g->request_size);
        T(wa_request(&a,&h,g->request,g->request_size)==0);T(a.used==1&&a.slots[0].submitted&&a.slots[0].internal==9&&a.mapping.external==1&&s.outgoing.request==(unsigned)g->op);
        if(g->op==WB_FILE_BEGIN){struct wf_begin b;memcpy(&b,s.outgoing.data,sizeof(b));T(b.kind==1&&b.path_bytes==8&&b.length==3&&b.offset==0x0102030405060708ull);for(unsigned j=0;j<32;j++)T(b.sha256[j]==j);}
        if(g->op==WB_FILE_MODE){uint32_t mode;memcpy(&mode,s.outgoing.data,4);T(mode==0700);}
        clean(&s); /* queued records never execute filesystem operations in this vector test */
        event_fixture(&s,&a,g->op,i);const unsigned char*encoded;size_t n;
        T(wa_event(&a,&h,&encoded,&n)==1);T(n==g->event_size&&!memcmp(encoded,g->event,n));T(h.request==1&&h.job==7&&h.total==n);
        T(!s.file_event&&a.slots[0].tuple.generation==1);
        T(wa_event(&a,&h,&encoded,&n)==1&&a.next_generation==2); /* polling is not re-emission */
        wa_transmitted(&a);T(wa_event(&a,&h,&encoded,&n)==0); /* transmitted: nothing newer to expose */
    }
    puts("PASS all11 operation name mappings and exact frozen Python request/event vectors");
    struct wa_payload payload;unsigned char malformed[129]={0};
    T(wa_decode_payload(WB_FILE_BEGIN,goldens[0].request+13,55,&payload)<0);
    memcpy(malformed,goldens[0].request+13,56);malformed[15]=1;T(wa_decode_payload(WB_FILE_BEGIN,malformed,56,&payload)<0);
    memcpy(malformed,goldens[0].request+13,56);put32(malformed+4,4097);T(wa_decode_payload(WB_FILE_BEGIN,malformed,56,&payload)<0);
    put32(malformed,0777);T(wa_decode_payload(WB_FILE_MODE,malformed,4,&payload)<0);
    T(wa_decode_payload(WB_FILE_SEAL,malformed,1,&payload)<0);T(wa_decode_payload(WB_FILE_CHUNK,malformed,129,&payload)<0);
    struct wb_packet stat={.request=WB_FILE_COMMIT,.outcome=WB_OK,.state=WF_DONE,.length=sizeof(struct wf_stat)};
    struct wf_stat value={0x0102030405060708ull,0x1020304050607080ull,UINT64_MAX,0x81c0,0};memcpy(stat.data,&value,sizeof(value));size_t n;
    T(wa_encode_payload(WF_STAT,&stat,malformed,&n)==0&&n==32&&!memcmp(malformed,golden_stat,32));
    puts("PASS BEGIN/MODE malformed typed payload rejection and big-endian STAT golden");

    struct wb s;struct wa_adapter a;init(&s);T(wb_worker_start(&s,scratch)==0);T(wa_init(&a,&s)==0);
    const struct wire_golden*g=&goldens[0];struct wa_header h=header(W_FILE_REQUEST,1,(unsigned)g->request_size);
    for(unsigned bad=0;bad<8;bad++){
        struct wa_adapter copy=a;struct wa_header altered=h;
        if(bad==0)altered.version=1;else if(bad==1)altered.session=43;else if(bad==2)altered.job=0;
        else if(bad==3)altered.request=2;else if(bad==4)altered.offset=1;else if(bad==5)altered.total++;
        else if(bad==6)altered.kind=W_FILE_EVENT;else copy.next_request=0;
        T(wa_request(&copy,&altered,g->request,g->request_size)<0&&copy.fault);T(!s.worker_busy&&s.request_id==0);
    }
    T(wb_worker_request(&s,WB_PROBE,NULL,0)==0);uint64_t end=now()+1000;while(s.worker_busy&&now()<end){wb_tick(&s);usleep(1000);}T(!s.worker_busy);
    T(wa_request(&a,&h,g->request,g->request_size)==0&&a.slots[0].internal==2);ready(&s);
    unsigned char ack[4];put32(ack,1);struct wa_header receipt=header(W_FILE_EVENT_ACK,1,4);
    const unsigned char*encoded;T(wa_event(&a,&h,&encoded,&n)==1&&a.slots[0].tuple.generation==1&&!s.file_event);
    struct wa_adapter early=a; /* capture already happened: the copy shares no further state */
    T(wa_ack(&early,&receipt,ack,4)<0&&early.fault&&errno==ESTALE); /* receipt for an untransmitted event */
    wa_transmitted(&a);
    T(wa_ack(&a,&receipt,ack,4)==0&&a.consumed==1&&a.used==0);T(wa_ack(&a,&receipt,ack,4)==1); /* exact repeat inert */
    T(kill(s.worker,SIGKILL)==0);ready(&s);T(s.reply.outcome==WB_UNKNOWN);
    T(wa_event(&a,&h,&encoded,&n)==1&&a.used==1&&a.slots[0].tuple.generation==2&&h.request==1&&a.halted);
    T(wa_ack(&a,&receipt,ack,4)==1&&a.used==1&&a.slots[0].event_valid); /* old OK receipt cannot clear new UNKNOWN */
    struct wa_adapter wrong=a;put32(ack,3);T(wa_ack(&wrong,&receipt,ack,4)<0&&wrong.fault);
    put32(ack,2);T(wa_ack(&a,&receipt,ack,4)<0&&a.fault); /* the UNKNOWN was never transmitted: receipt is a guess */
    clean(&s);
    puts("PASS exact generation receipts, inert old ACK after actual idle worker death, no replay/credit revival");

    /* Actual worker loss replaces an exposed, still-unreceipted OK: the loss gets
     * its own generation and slot; the old receipt consumes only its own event. */
    init(&s);T(wb_worker_start(&s,scratch)==0);T(wa_init(&a,&s)==0);
    h=header(W_FILE_REQUEST,1,(unsigned)g->request_size);
    T(wa_request(&a,&h,g->request,g->request_size)==0);ready(&s);
    T(s.reply.outcome==WB_OK);T(wa_event(&a,&h,&encoded,&n)==1&&a.slots[0].tuple.generation==1);wa_transmitted(&a);
    T(kill(s.worker,SIGKILL)==0);end=now()+1000;
    while(s.worker&&now()<end){wb_tick(&s);usleep(1000);}
    T(!s.worker&&s.file_event&&s.reply.outcome==WB_UNKNOWN);
    T(wa_pump(&a)==0&&a.used==2&&a.slots[1].tuple.generation==2&&a.slots[1].event[5]==WB_UNKNOWN&&a.halted&&!s.file_event);
    struct wa_adapter guessed=a;put32(ack,2);
    T(wa_ack(&guessed,&receipt,ack,4)<0&&guessed.fault); /* unexposed generation cannot be receipted */
    put32(ack,1);T(wa_ack(&a,&receipt,ack,4)==0&&a.consumed==1&&!a.unknown_consumed&&a.used==1);
    T(a.slots[0].tuple.generation==2&&a.slots[0].event[5]==WB_UNKNOWN); /* the loss is preserved, never erased */
    T(wa_event(&a,&h,&encoded,&n)==1&&h.request==1);wa_transmitted(&a);
    put32(ack,2);T(wa_ack(&a,&receipt,ack,4)==0&&a.unknown_consumed&&a.used==0);clean(&s);
    puts("PASS actual loss replaces exposed pending OK; guessed unexposed ACK rejected and old receipt preserves UNKNOWN");

    /* Bounded streaming slots: W outstanding same-operation requests, in-order
     * events, one cumulative receipt, stale/duplicate receipts, credit bound. */
    upload_fixture(&s,&a,scratch);unsigned char request[13+WB_CHUNK];
    for(unsigned k=0;k<WA_WINDOW;k++){
        size_t size=chunk_request(request,k,(uint64_t)k*WB_CHUNK,WB_CHUNK);
        h=header(W_FILE_REQUEST,k+1,(unsigned)size);
        T(wa_request(&a,&h,request,size)==0&&a.used==k+1&&a.slots[k].external==k+1&&a.slots[k].sequence==k&&a.slots[k].offset==(uint64_t)k*WB_CHUNK);
        T(a.slots[k].submitted==(k==0)); /* only the head reaches the one-credit worker before a tick */
    }
    T(a.slots[0].submitted);
    {size_t size=chunk_request(request,WA_WINDOW,(uint64_t)WA_WINDOW*WB_CHUNK,WB_CHUNK);struct wa_adapter full=a;
     h=header(W_FILE_REQUEST,WA_WINDOW+1,(unsigned)size);T(wa_request(&full,&h,request,size)<0&&full.fault&&errno==EBUSY);}
    {unsigned char seal[13]={W_OP_SEAL};struct wa_adapter mixed=a;h=header(W_FILE_REQUEST,WA_WINDOW+1,13);
     T(wa_request(&mixed,&h,seal,13)<0&&mixed.fault&&errno==EBUSY);} /* non-streaming needs an empty adapter */
    for(unsigned k=0;k<WA_WINDOW;k++)captured(&s,&a,k); /* worker answers each slot in order (FAILED: no BEGIN) */
    for(unsigned k=0;k<WA_WINDOW;k++)T(a.slots[k].tuple.generation==k+1&&a.slots[k].tuple.request==k+1&&a.slots[k].event[4]==W_OP_CHUNK);
    T(wa_event(&a,&h,&encoded,&n)==1&&h.request==1);wa_transmitted(&a);
    T(wa_event(&a,&h,&encoded,&n)==1&&h.request==2);wa_transmitted(&a);
    T(wa_event(&a,&h,&encoded,&n)==1&&h.request==3); /* exposed but not yet transmitted */
    receipt=header(W_FILE_EVENT_ACK,3,4);put32(ack,3);{struct wa_adapter untransmitted=a;T(wa_ack(&untransmitted,&receipt,ack,4)<0&&untransmitted.fault);}
    receipt=header(W_FILE_EVENT_ACK,2,4);put32(ack,2);
    T(wa_ack(&a,&receipt,ack,4)==0&&a.consumed==2&&a.used==WA_WINDOW-2&&a.slots[0].tuple.generation==3); /* cumulative: older slot consumed too */
    T(wa_ack(&a,&receipt,ack,4)==1); /* duplicate of the last receipt is inert */
    receipt=header(W_FILE_EVENT_ACK,2,4);put32(ack,3);{struct wa_adapter mismatched=a;T(wa_ack(&mismatched,&receipt,ack,4)<0&&mismatched.fault);}
    T(wa_event(&a,&h,&encoded,&n)==1&&h.request==3);wa_transmitted(&a);
    T(wa_event(&a,&h,&encoded,&n)==1&&h.request==4);wa_transmitted(&a);
    /* Every retained slot is transmitted: a receipt for an already-consumed
     * generation now fails on tuple mismatch alone, a truly stale receipt. */
    receipt=header(W_FILE_EVENT_ACK,1,4);put32(ack,1);{struct wa_adapter stale=a;T(wa_ack(&stale,&receipt,ack,4)<0&&stale.fault&&errno==ESTALE);}
    receipt=header(W_FILE_EVENT_ACK,4,4);put32(ack,4);T(wa_ack(&a,&receipt,ack,4)==0&&a.consumed==2&&a.used==0);
    {size_t size=chunk_request(request,WA_WINDOW,(uint64_t)WA_WINDOW*WB_CHUNK,1);h=header(W_FILE_REQUEST,WA_WINDOW+1,(unsigned)size);
     T(wa_request(&a,&h,request,size)==0&&a.used==1&&a.slots[0].submitted);} /* credit refilled after the receipt */
    clean(&s);
    puts("PASS bounded slots: window admission, in-order events, cumulative receipt, stale/duplicate/untransmitted receipts");

    /* Worker loss mid-burst: the submitted slot becomes UNKNOWN, never-submitted
     * slots are dropped, admission halts; the host sees the exact prefix. */
    upload_fixture(&s,&a,scratch);
    {size_t size=chunk_request(request,0,0,WB_CHUNK);h=header(W_FILE_REQUEST,1,(unsigned)size);T(wa_request(&a,&h,request,size)==0);}
    captured(&s,&a,0);T(wa_event(&a,&h,&encoded,&n)==1);wa_transmitted(&a);
    for(unsigned k=1;k<3;k++){size_t size=chunk_request(request,k,(uint64_t)k*WB_CHUNK,WB_CHUNK);h=header(W_FILE_REQUEST,k+1,(unsigned)size);T(wa_request(&a,&h,request,size)==0);}
    T(a.used==3&&a.slots[1].submitted&&!a.slots[2].submitted);
    T(kill(s.worker,SIGKILL)==0);end=now()+1000;
    while(s.worker&&now()<end){wb_tick(&s);usleep(1000);}
    T(!s.worker&&s.file_event&&s.reply.outcome==WB_UNKNOWN);
    T(wa_pump(&a)==0&&a.halted&&a.used==2&&a.slots[1].event_valid&&a.slots[1].event[5]==WB_UNKNOWN&&!s.file_event);
    {size_t size=chunk_request(request,3,3*WB_CHUNK,WB_CHUNK);struct wa_adapter after=a;h=header(W_FILE_REQUEST,4,(unsigned)size);
     T(wa_request(&after,&h,request,size)<0&&after.fault&&errno==EBUSY);}
    T(wa_event(&a,&h,&encoded,&n)==1&&h.request==2);wa_transmitted(&a);
    receipt=header(W_FILE_EVENT_ACK,2,4);put32(ack,2);T(wa_ack(&a,&receipt,ack,4)==0&&a.consumed==2&&a.unknown_consumed&&a.used==0);
    clean(&s);
    puts("PASS worker loss mid-burst: UNKNOWN slot, dropped unsubmitted slots, halted admission");

    event_fixture(&s,&a,WB_FILE_NEXT,WF_READING);a.next_generation=UINT32_MAX;
    T(wa_event(&a,&h,&encoded,&n)==1&&a.slots[0].tuple.generation==UINT32_MAX&&!a.next_generation);
    /* A second reply after the generation space is exhausted must fault. */
    wa_transmitted(&a);a.used=2;a.slots[1]=(struct wa_slot){.external=1,.internal=10,.operation=WB_FILE_NEXT,.submitted=1};
    s.file_event=1;s.reply.id=10;s.reply.outcome=WB_OK;s.reply.state=WF_READING;
    T(wa_pump(&a)<0&&a.fault&&errno==EOVERFLOW);
    init(&s);T(wb_worker_start(&s,scratch)==0);T(wa_init(&a,&s)==0);a.next_request=UINT32_MAX;
    h=header(W_FILE_REQUEST,UINT32_MAX,(unsigned)g->request_size);T(wa_request(&a,&h,g->request,g->request_size)==0&&!a.next_request);
    h.request=1;T(wa_request(&a,&h,g->request,g->request_size)<0&&a.fault);clean(&s);
    puts("PASS request/generation exhaustion faults without wrap or sequence repair");
}

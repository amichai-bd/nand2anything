/* Mailbox transport for the existing supervised workbench worker/adapters. */
#include "mailbox.h"
#include "digest.h"
#include "../live/frame_codec.h"
#include "workbench_wire_generated.h"
#include "workbench_child_generated.h"
#include "wire.h"
#include <poll.h>
#include <string.h>
#include <time.h>

enum { OK, MALFORMED, UNSUPPORTED, STALE_EPOCH, BUSY, NO_SESSION, PROTOCOL, UNCERTAIN };
/* Highest record version this daemon accepts. The product build uses the
 * default 4; host tests build v2-only and v3-only daemons from these same
 * sources with a lower cap, so newer versions are refused exactly as an older
 * daemon refuses them (a bare version-2 MALFORMED response). */
#ifndef N2L_MAILBOX_MAX_VERSION
#define N2L_MAILBOX_MAX_VERSION 4
#endif
#if N2L_MAILBOX_MAX_VERSION < 2 || N2L_MAILBOX_MAX_VERSION > 4
#error "N2L_MAILBOX_MAX_VERSION must be 2, 3 or 4"
#endif
static unsigned le16(const unsigned char *p){return p[0]|(unsigned)p[1]<<8;}
static uint32_t le32(const unsigned char *p){return le16(p)|(uint32_t)le16(p+2)<<16;}
static uint64_t le64(const unsigned char *p){return le32(p)|(uint64_t)le32(p+4)<<32;}
static void put16(unsigned char *p,unsigned v){p[0]=v;p[1]=v>>8;}
static void put32(unsigned char *p,uint32_t v){put16(p,v);put16(p+2,v>>16);}
static void put64(unsigned char *p,uint64_t v){put32(p,v);put32(p+4,v>>32);}
static uint32_t be32(const unsigned char *p){return (uint32_t)p[0]<<24|(uint32_t)p[1]<<16|(uint32_t)p[2]<<8|p[3];}
static void big32(unsigned char *p,uint32_t v){p[0]=v>>24;p[1]=v>>16;p[2]=v>>8;p[3]=v;}
#ifdef N2L_WORKBENCH_HOST_TEST
uint64_t (*mq_test_clock)(void);
int mq_test_busy_hold;
#endif
static uint64_t now(void){
#ifdef N2L_WORKBENCH_HOST_TEST
    if(mq_test_clock)return mq_test_clock();
#endif
    struct timespec t;if(clock_gettime(CLOCK_MONOTONIC,&t))return UINT64_MAX;return (uint64_t)t.tv_sec*1000+t.tv_nsec/1000000;}
/* v4 records other than HELLO carry xxHash32 digests; HELLO of every version
 * and all v2/v3 records carry SHA-256, so an older daemon can still refuse a
 * v4 HELLO read-only. */
static enum wb_digest_kind record_kind(unsigned version,unsigned op){return version==4&&op!=1?WB_DIGEST_XXH32:WB_DIGEST_SHA256;}
static void digest(const unsigned char *p,size_t n,enum wb_digest_kind kind,unsigned char out[32]){
    struct wb_digest d;wb_digest_init(&d,kind);wb_digest_update(&d,p,32);wb_digest_update(&d,p+64,n-64);wb_digest_final(&d,out);
}
void mq_descriptor_digest(const unsigned char *q,size_t n,unsigned char out[32]){
    struct wb_digest d;wb_digest_init(&d,n>=8?record_kind(le16(q+4),le16(q+6)):WB_DIGEST_SHA256);
    wb_digest_update(&d,q,n);wb_digest_final(&d,out);
}
void mq_init(struct mq_service *m,uint64_t epoch){memset(m,0,sizeof(*m));m->epoch=epoch;}
void mq_cleanup(struct mq_service *m){if(m->active){
    if(!m->closing&&(m->worker.file_active||m->worker.worker_busy||m->files.used))m->uncertain=1;
    m->closing=1;if(m->initialized)wb_cleanup_start(&m->worker);
}}
void mq_tick(struct mq_service *m){
    if(!m->active||!m->initialized)return;
    wb_tick(&m->worker);
    /* Helpers' output is diagnostic only: finite retained prefix, drain every
     * tick so a verbose replacement helper cannot deadlock on its pipe. */
    if(m->worker.reservation){
        const char *p;size_t n;
        if(!wb_output_peek(&m->worker,m->nonce,m->worker.reservation,&p,&n)&&n){
            size_t keep=sizeof(m->diagnostic)-m->diagnostic_size;if(keep>n)keep=n;
            memcpy(m->diagnostic+m->diagnostic_size,p,keep);m->diagnostic_size+=keep;
            if(wb_output_consume(&m->worker,m->nonce,m->worker.reservation,n)<0)m->uncertain=1;
        }
    }
    if(!m->closing){
        if(wa_pump(&m->files)<0)m->uncertain=1;
        if((m->file_count&&now()>=m->file_deadlines[0]) ||
           (m->child_deadline&&now()>=m->child_deadline))m->uncertain=1;
        if(m->worker.child_state==WB_CHILD_UNKNOWN)m->uncertain=1;
    }
}
static size_t frame(unsigned char *out,unsigned kind,uint64_t nonce,uint32_t req,uint32_t job,const unsigned char *p,size_t n){
    if(n>WB_CHUNK+29)return 0;
    out[0]='N';out[1]='V';out[2]=2;out[3]=kind;big32(out+4,nonce>>32);big32(out+8,nonce);
    big32(out+12,req);big32(out+16,job);out[20]=out[21]=0;out[22]=n>>8;out[23]=n;
    if(n)memcpy(out+24,p,n);
    return 24+n;
}
struct incoming {struct wa_header h;const unsigned char *raw;size_t n;};
static int receipt(unsigned kind){return kind==W_FILE_EVENT_ACK||kind==C_ACK_KIND;}
/* Raw envelopes protected by the complete record digest; validate the whole
 * batch before dispatch. v2: u16 count 0..1. v3: u8 count 0..MQ_FRAMES, u8
 * wait 0..2; receipts precede requests, at most one receipt of each kind and
 * one child request, and file requests share one job with consecutive IDs. */
static int batch(const unsigned char *p,size_t n,uint64_t nonce,unsigned version,
                 struct incoming in[MQ_FRAMES],unsigned *count,unsigned *wait){
    if(n<2)return -1;
    if(version==2){if((*count=le16(p))>1)return -1;*wait=0;}
    else if((*count=p[0])>MQ_FRAMES||(*wait=p[1])>2)return -1;
    p+=2;n-=2;
    for(unsigned i=0;i<*count;i++){
        if(n<2)return -1;
        unsigned size=le16(p);p+=2;n-=2;
        if(size<24||size>24+WB_CHUNK+29||size>n)return -1;
        const unsigned char *r=p;in[i].raw=r;
        if(r[0]!='N'||r[1]!='V'||r[2]!=2)return -1;
        struct wa_header *h=&in[i].h;
        *h=(struct wa_header){(uint64_t)be32(r+4)<<32|be32(r+8),be32(r+16),be32(r+12),
            (uint16_t)((unsigned)r[20]<<8|r[21]),(uint16_t)((unsigned)r[22]<<8|r[23]),r[2],r[3]};
        in[i].n=size-24;
        if(h->session!=nonce||!h->job||!h->request||h->offset||h->total!=in[i].n)return -1;
        if(h->kind!=W_FILE_REQUEST&&h->kind!=W_FILE_EVENT_ACK&&h->kind!=C_REQUEST_KIND&&h->kind!=C_ACK_KIND)return -1;
        if(h->kind==W_FILE_REQUEST&&wa_validate_request(r+24,in[i].n)<0)return -1;
        /* v4 BEGIN digest field: xxHash32 in bytes 0..3, zero bytes 4..31. */
        if(version==4&&h->kind==W_FILE_REQUEST&&r[24]==W_OP_BEGIN)
            for(unsigned b=13+24+4;b<13+56;b++)if(r[24+b])return -1;
        if(h->kind==C_REQUEST_KIND&&ca_validate_request(r+24,in[i].n)<0)return -1;
        if((h->kind==W_FILE_EVENT_ACK||h->kind==C_ACK_KIND)&&(in[i].n!=4||!be32(r+24)))return -1;
        p+=size;n-=size;
    }
    if(n)return -1;
    unsigned file_ack=0,child_ack=0,child_request=0,requests=0,files=0;uint32_t job=0,next=0;
    for(unsigned i=0;i<*count;i++){
        const struct wa_header *h=&in[i].h;
        if(receipt(h->kind)){
            if(requests||(h->kind==W_FILE_EVENT_ACK?file_ack++:child_ack++))return -1;
            continue;
        }
        requests++;
        if(h->kind==C_REQUEST_KIND){if(child_request++)return -1;continue;}
        if(files++&&(h->job!=job||!next||h->request!=next))return -1;
        job=h->job;next=h->request+1;
    }
    return 0;
}
/* v3 whole-batch refusal before any side effect: receipt identity, the next
 * expected request ID and job, and credit/chain admission. */
static int admissible(const struct mq_service *m,const struct incoming *in,unsigned count){
    const struct wa_adapter *a=&m->files;unsigned released=0,requests=0;unsigned char ops[MQ_FRAMES];
    for(unsigned i=0;i<count;i++){
        const struct wa_header *h=&in[i].h;const unsigned char *body=in[i].raw+24;
        if(h->kind==W_FILE_EVENT_ACK){int r=wa_releasable(a,h,body,in[i].n);if(r<0)return -1;released=(unsigned)r;}
        else if(h->kind==W_FILE_REQUEST){
            if(!requests&&(h->request!=a->next_request||
               (body[0]!=W_OP_BEGIN&&(!a->mapping.valid||h->job!=a->mapping.job))))return -1;
            ops[requests++]=body[0];
        }
    }
    return requests?wa_admits(a,released,ops,requests):0;
}

static int dispatch(struct mq_service *m,const struct incoming *in){
    const struct wa_header *h=&in->h;const unsigned char *p=in->raw+24;int rc;
    switch(h->kind){
    case W_FILE_REQUEST:
        if(m->file_count==WA_WINDOW||wa_request(&m->files,h,p,in->n)<0)return -1;
        m->file_deadlines[m->file_count++]=now()+600000;return 0;
    case W_FILE_EVENT_ACK:
        rc=wa_ack(&m->files,h,p,in->n);if(rc<0)return -1;
        if(!rc){unsigned used=m->files.consumed;if(used>m->file_count)used=m->file_count;
            memmove(m->file_deadlines,m->file_deadlines+used,(m->file_count-used)*sizeof(uint64_t));m->file_count-=used;
            if(m->files.unknown_consumed)m->uncertain=1;
        }return 0;
    case C_REQUEST_KIND:
        if(m->child_deadline||ca_request(&m->child,h,p,in->n)<0)return -1;
        m->child_deadline=now()+600000;m->child_generation=0;return 0;
    case C_ACK_KIND:
        rc=ca_ack(&m->child,h,p,in->n);if(rc<0)return -1;
        if(!rc){m->child_deadline=0;m->child_generation=0;}return 0;
    }return -1;
}
/* Every admitted file request has its event (vacuously true when none). */
static int answered(const struct wa_adapter *a){
    for(unsigned i=0;i<a->used;i++)if(!a->slots[i].event_valid)return 0;
    return 1;
}
/* The oldest untransmitted file event is encoded and deliverable in order. */
static int deliverable(const struct wa_adapter *a){
    for(unsigned i=0;i<a->used;i++){if(!a->slots[i].event_valid)return 0;if(!a->slots[i].transmitted)return 1;}
    return 0;
}
/* v3 wait 1: first deliverable file event; wait 2: every admitted request
 * answered. Bounded by MQ_HOLD_MS inside the host's fixed 5 s response term; child
 * state is not peeked here because exposing it assigns its generation. */
static void hold(struct mq_service *m,unsigned wait){
    uint64_t end=now()+MQ_HOLD_MS;
    while(!m->uncertain&&!m->files.fault&&!answered(&m->files)&&!(wait==1&&deliverable(&m->files))&&now()<end){
#ifdef N2L_WORKBENCH_HOST_TEST
        if(!mq_test_busy_hold)
#endif
        poll(NULL,0,1);
        mq_tick(m);
    }
}
static unsigned events(struct mq_service *m,unsigned char *out,size_t *size){
    unsigned count=0,limit=m->version>=3?MQ_FRAMES:1,more=0;size_t used=2;
    struct wa_header h;const unsigned char *p;size_t n;
    int rc=ca_event(&m->child,&h,&p,&n);
    if(rc<0)return PROTOCOL;
    if(rc && be32(p)!=m->child_generation){
        size_t bytes=frame(out+used+2,h.kind,h.session,h.request,h.job,p,n);
        put16(out+used,bytes);used+=2+bytes;count++;m->child_generation=be32(p);
        if(!m->child_deadline)m->child_deadline=now()+600000;
    }
    for(;;){
        rc=wa_event(&m->files,&h,&p,&n);if(rc<0)return PROTOCOL;if(!rc)break;
        /* v3 flags events left for a later EXCHANGE (count or record bound). */
        if(count==limit||used+2+24+n>MQ_MAX-68){more=1;break;}
        size_t bytes=frame(out+used+2,h.kind,h.session,h.request,h.job,p,n);
        put16(out+used,bytes);used+=2+bytes;count++;wa_transmitted(&m->files);
        if(!m->file_count)m->file_deadlines[m->file_count++]=now()+600000;
    }
    if(m->version>=3){out[0]=(unsigned char)count;out[1]=(unsigned char)more;}else put16(out,count);
    *size=used;return OK;
}
int mq_record(struct mq_service *m,uint32_t seq,const unsigned char *q,size_t n,unsigned char out[MQ_MAX],size_t *out_size){
    if(n<64||n>MQ_MAX)return -1;
    uint32_t tx=le32(q+8);unsigned op=le16(q+6),version=le16(q+4),status=OK,applied=0;uint64_t nonce=le64(q+24);size_t payload=0;
    /* Unknown versions answer as v2, like a v2-only daemon, so a v3 or v4 host
     * can tell "older daemon" from a malformed record of its own version. */
    unsigned answer=version>=3&&version<=N2L_MAILBOX_MAX_VERSION?version:2;
    unsigned char hash[32];digest(q,n,record_kind(version,op),hash);
    if(!seq||!tx||!nonce)return -1;
    if(m->cached&&tx==m->last_tx&&nonce==m->last_nonce){
        if(seq==tx&&n==m->request_size&&!memcmp(q,m->request,n)){memcpy(out,m->response,m->response_size);*out_size=m->response_size;return 0;}
        status=PROTOCOL;goto reply;
    }
    if(memcmp(q,"N2MQ",4)||version<2||version>N2L_MAILBOX_MAX_VERSION||seq!=tx||le32(q+12)!=n-64||memcmp(hash,q+32,32)){status=MALFORMED;goto reply;}
    if(op!=1&&le64(q+16)!=m->epoch){status=STALE_EPOCH;goto reply;}
    if((op==3||op==4)&&(!m->active||nonce!=m->nonce)){status=NO_SESSION;goto reply;}
    /* A session keeps the version its OPEN negotiated; refused before high-water. */
    if((op==3||op==4)&&version!=m->version){status=MALFORMED;goto reply;}
    unsigned entry;
    for(entry=0;entry<m->seen_count;entry++)if(m->seen[entry].nonce==nonce)break;
    if(entry<m->seen_count&&tx<=m->seen[entry].tx){status=PROTOCOL;goto reply;}
    if(entry<m->seen_count)m->seen[entry].tx=tx;
    if(op==1){
        if(n!=64||le64(q+16)){status=MALFORMED;goto reply;}
        static const char hello2[]="n2l-mailbox-files-v2;block=65400;credit=1;receipt=600s";
        static const char hello3[]="n2l-mailbox-files-v3;block=65400;credit=2;frames=4;chain=3;limit=1048576;hold=1000ms;receipt=600s";
        static const char hello4[]="n2l-mailbox-files-v4;block=65400;credit=2;frames=4;chain=3;limit=1048576;hold=1000ms;receipt=600s;digest=xxh32";
        const char *hello=version==4?hello4:version==3?hello3:hello2;payload=strlen(hello);memcpy(out+68,hello,payload);
    }else if(op==2){
        if(n!=64){status=MALFORMED;goto reply;}
        if(m->active){status=BUSY;goto reply;}
        if(entry==m->seen_count){
            if(entry==256){status=BUSY;goto reply;}
            m->seen[entry].nonce=nonce;m->seen[entry].tx=tx;m->seen_count++;
        }
        m->nonce=nonce;m->active=1;m->initialized=m->closing=m->uncertain=0;m->version=version;
        m->file_count=0;m->child_deadline=0;m->child_generation=0;m->diagnostic_size=0;
        struct wb_hooks hooks={0};
        if(wb_init(&m->worker,nonce,WB_DELETE_CONTRACT,5000,hooks)<0){m->uncertain=1;status=UNCERTAIN;goto reply;}
        m->initialized=1;m->worker.digest=version==4?WB_DIGEST_XXH32:WB_DIGEST_SHA256;
        if(wa_init(&m->files,&m->worker)<0 || ca_init(&m->child,&m->worker)<0 ||
           wb_worker_start(&m->worker,"/host/.workbench-unused")<0){m->uncertain=1;status=UNCERTAIN;goto reply;}
        m->files.window=version>=3?MQ_CREDIT:1;m->files.chain=version>=3;
        static const unsigned char ready[]="N2LW2\0" WB_DELETE_CONTRACT "\0IDLE";
        unsigned char raw[220];size_t bytes=frame(raw,V_READY,nonce,0,0,ready,sizeof(ready)-1);
        big32(raw+bytes,nv_crc(raw,bytes));payload=nv_pack(raw,bytes+4,out+68);
    }else if(op==3||op==4){
        if(!m->active||nonce!=m->nonce){status=NO_SESSION;goto reply;}
        if(op==4){
            if(n!=64){status=MALFORMED;goto reply;}
            mq_cleanup(m);mq_tick(m);
            if(m->uncertain||m->worker.cleanup==WB_CLEAN_INCOMPLETE)status=UNCERTAIN;
            else if(m->worker.cleanup!=WB_CLEAN_COMPLETE||m->worker.worker||m->worker.child)status=BUSY;
            else m->active=0;
        }else{
            if(m->uncertain){status=UNCERTAIN;goto reply;}
            if(m->closing){status=BUSY;goto reply;}
            struct incoming in[MQ_FRAMES];unsigned count,wait;
            if(batch(q+64,n-64,nonce,m->version,in,&count,&wait)<0){status=MALFORMED;goto reply;}
            /* Refused whole: nothing dispatched, but host credit accounting has diverged. */
            if(m->version>=3&&admissible(m,in,count)<0){m->uncertain=1;status=PROTOCOL;goto reply;}
            for(;applied<count;applied++)if(dispatch(m,&in[applied])<0){m->uncertain=1;status=PROTOCOL;goto reply;}
            mq_tick(m);
            if(wait)hold(m,wait);
            if(m->uncertain){status=UNCERTAIN;goto reply;}
            status=events(m,out+68,&payload);if(status)m->uncertain=1;
        }
    }else status=UNSUPPORTED;
reply:
    /* v3 EXCHANGE refusals report the exact dispatched prefix: frames before
     * `applied` took effect once, frames from it on were never dispatched. */
    if(status){payload=0;if(answer>=3&&op==3){put32(out+68,applied);payload=4;}}
    memcpy(out,"N2MS",4);put16(out+4,answer);put16(out+6,op);put32(out+8,tx);put32(out+12,4+payload);
    put64(out+16,m->epoch);put64(out+24,nonce);put32(out+64,status);*out_size=68+payload;
    digest(out,*out_size,record_kind(answer,op),out+32);
    /* A changed duplicate must never replace the known original outcome. */
    if(!(m->cached&&tx==m->last_tx&&nonce==m->last_nonce)){
        memcpy(m->request,q,n);m->request_size=n;memcpy(m->response,out,*out_size);m->response_size=*out_size;
        m->last_tx=tx;m->last_nonce=nonce;m->cached=1;
    }
    return 0;
}

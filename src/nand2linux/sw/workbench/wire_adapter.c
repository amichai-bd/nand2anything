/* Matched application scalar conversion. No serial client, frame parser,
 * ownership transition, deadline renewal or operation replay. */
#include "wire_adapter.h"
#include <errno.h>
#include <limits.h>
#include <string.h>
static uint32_t get32(const unsigned char*p){return(uint32_t)p[0]<<24|(uint32_t)p[1]<<16|(uint32_t)p[2]<<8|p[3];}
static uint64_t get64(const unsigned char*p){return(uint64_t)get32(p)<<32|get32(p+4);}
static void put32(unsigned char*p,uint32_t value){for(unsigned i=0;i<4;i++)p[i]=(unsigned char)(value>>(24-8*i));}
static void put64(unsigned char*p,uint64_t value){put32(p,(uint32_t)(value>>32));put32(p+4,(uint32_t)value);}
static int invalid(void){errno=EINVAL;return -1;}
int wa_decode_payload(enum wb_request op,const unsigned char*wire,size_t length,struct wa_payload*out){
    if(!out || length>WB_CHUNK || (length&&!wire))return invalid();
    memset(out,0,sizeof(*out));
    switch(op){
    case WB_FILE_BEGIN:{
        if(length!=56)return invalid();
        struct wf_begin b={0};b.kind=get32(wire);b.path_bytes=get32(wire+4);
        b.length=get32(wire+8);b.reserved=get32(wire+12);b.offset=get64(wire+16);
        memcpy(b.sha256,wire+24,32); /* SHA is raw bytes, not native scalar layout. */
        if(b.kind<WF_UPLOAD || b.kind>WF_RMDIR || b.reserved || b.path_bytes<2 || b.path_bytes>WF_PATH ||
           b.length>WF_LIMIT || (b.kind==WF_READ && (!b.length || b.offset>(uint64_t)INT64_MAX-b.length)) ||
           (b.kind>=WF_DELETE && (b.length || b.offset)))return invalid();
        /* This copy is into internal worker IPC, never a UART serialization. */
        memcpy(out->bytes,&b,sizeof(b));out->length=sizeof(b);return 0;
    }
    case WB_FILE_MODE:{
        if(length!=4)return invalid();
        uint32_t mode=get32(wire);if(mode!=0600&&mode!=0700)return invalid();
        memcpy(out->bytes,&mode,sizeof(mode));out->length=sizeof(mode);return 0;
    }
    case WB_FILE_PATH:case WB_FILE_CHUNK:case WB_FILE_RETARGET:
        if(!length)return invalid();
        memcpy(out->bytes,wire,length);out->length=(unsigned)length;return 0;
    case WB_FILE_COMMIT:case WB_FILE_SEAL:case WB_FILE_PUBLISH:
    case WB_FILE_NEXT:case WB_FILE_CLOSE:case WB_FILE_CANCEL:
        return length?invalid():0;
    default:return invalid();
    }
}
int wa_encode_payload(enum wf_kind kind,const struct wb_packet*p,unsigned char wire[WB_CHUNK],size_t*length){
    if(!p || !wire || !length || p->length>WB_CHUNK)return invalid();
    if(kind==WF_STAT && p->request==WB_FILE_COMMIT && p->outcome==WB_OK && p->state==WF_DONE){
        if(p->length!=sizeof(struct wf_stat))return invalid();
        struct wf_stat st;memcpy(&st,p->data,sizeof(st)); /* worker IPC only */
        if(st.reserved)return invalid();
        put64(wire,st.size);put64(wire+8,st.device);put64(wire+16,st.inode);
        put32(wire+24,st.mode);put32(wire+28,0);*length=32;return 0;
    }
    memcpy(wire,p->data,p->length);*length=p->length;return 0;
}

/* Generated only from the exact matched Python codec. No protocol-number owner
 * is introduced here; names bind when root supplies its frozen generator. */
#include "workbench_wire_generated.h"
_Static_assert((W_CHUNK==128 && (WB_CHUNK==128 || WB_CHUNK==65400)) && W_REQUEST_BYTES==13 && W_EVENT_BYTES==29 && W_BEGIN_BYTES==56 && W_STAT_BYTES==32,"matched frozen wire shapes required");
static int fault(struct wa_adapter*a,int e){a->fault=1;errno=e;return -1;}
static int map_operation(unsigned op,enum wb_request*out){
    switch(op){
    case W_OP_BEGIN:*out=WB_FILE_BEGIN;return 0;
    case W_OP_PATH:*out=WB_FILE_PATH;return 0;
    case W_OP_COMMIT:*out=WB_FILE_COMMIT;return 0;
    case W_OP_CHUNK:*out=WB_FILE_CHUNK;return 0;
    case W_OP_SEAL:*out=WB_FILE_SEAL;return 0;
    case W_OP_MODE:*out=WB_FILE_MODE;return 0;
    case W_OP_PUBLISH:*out=WB_FILE_PUBLISH;return 0;
    case W_OP_RETARGET:*out=WB_FILE_RETARGET;return 0;
    case W_OP_NEXT:*out=WB_FILE_NEXT;return 0;
    case W_OP_CLOSE:*out=WB_FILE_CLOSE;return 0;
    case W_OP_CANCEL:*out=WB_FILE_CANCEL;return 0;
    default:return -1;
    }
}
static int operation_byte(enum wb_request op){
    switch(op){
    case WB_FILE_BEGIN:return W_OP_BEGIN;
    case WB_FILE_PATH:return W_OP_PATH;
    case WB_FILE_COMMIT:return W_OP_COMMIT;
    case WB_FILE_CHUNK:return W_OP_CHUNK;
    case WB_FILE_SEAL:return W_OP_SEAL;
    case WB_FILE_MODE:return W_OP_MODE;
    case WB_FILE_PUBLISH:return W_OP_PUBLISH;
    case WB_FILE_RETARGET:return W_OP_RETARGET;
    case WB_FILE_NEXT:return W_OP_NEXT;
    case WB_FILE_CLOSE:return W_OP_CLOSE;
    case WB_FILE_CANCEL:return W_OP_CANCEL;
    default:return -1;
    }
}
static int header_ok(const struct wa_adapter*a,const struct wa_header*h,unsigned kind,size_t n){
    return h && h->version==W_VERSION && h->kind==kind && h->session==a->session &&
        h->job && h->request && !h->offset && h->total==n;
}
static int same_tuple(const struct wa_tuple*a,const struct wa_tuple*b){
    return a->session==b->session&&a->job==b->job&&a->request==b->request&&a->generation==b->generation;
}
static int streaming(enum wb_request op){return op==WB_FILE_CHUNK||op==WB_FILE_NEXT;}
static int successor(enum wb_request last,enum wb_request op){
    switch(last){
    case WB_FILE_BEGIN:return op==WB_FILE_PATH;
    case WB_FILE_PATH:return op==WB_FILE_PATH||op==WB_FILE_COMMIT;
    case WB_FILE_SEAL:return op==WB_FILE_MODE||op==WB_FILE_PUBLISH;
    case WB_FILE_MODE:return op==WB_FILE_PUBLISH;
    case WB_FILE_RETARGET:return op==WB_FILE_RETARGET||op==WB_FILE_PUBLISH;
    default:return 0;
    }
}
/* One more request behind `used` retained slots whose newest is `last`. A slot
 * list is either one streaming operation or one chain, never a mix. */
static int follows(const struct wa_adapter*a,unsigned used,enum wb_request last,enum wb_request op){
    if(streaming(op)&&op==last)return a->window>=2&&used<a->window;
    return a->chain&&used<WA_WINDOW&&successor(last,op);
}
int wa_init(struct wa_adapter*a,struct wb*s){
    if(!a||!s||!s->session)return invalid();
    if(s->file_active||s->file_event||s->worker_busy){errno=EBUSY;return -1;}
    memset(a,0,sizeof(*a));a->service=s;a->session=s->session;a->next_request=a->next_generation=1;
    a->window=WA_WINDOW;return 0;
}
/* Hand one queued slot to the one-credit worker. Only the oldest unsubmitted
 * slot may go, and only while no earlier slot still awaits its reply. */
static int submit(struct wa_adapter*a){
    for(unsigned i=0;i<a->used;i++){
        struct wa_slot*x=&a->slots[i];
        if(x->submitted && !x->event_valid)return 0; /* worker reply still pending */
        if(x->submitted)continue;
        if(a->halted || wb_file_event(a->service) || a->service->worker_busy)return 0;
        if(wb_file_request(a->service,a->session,a->mapping.job,x->operation,x->sequence,x->offset,x->payload.bytes,x->payload.length)<0)return fault(a,errno);
        x->submitted=1;x->internal=a->service->request_id;
        a->mapping.external=x->external;a->mapping.internal=x->internal;a->mapping.operation=x->operation;
        return 0;
    }
    return 0;
}
/* One guardian serial decode scratch for validation and admission; bounded BSS. */
static struct wa_payload scratch;
int wa_validate_request(const unsigned char *data,size_t n){
    enum wb_request op;
    if(!data||n<13||n>13+WB_CHUNK||map_operation(data[0],&op)<0)return -1;
    return wa_decode_payload(op,data+13,n-13,&scratch);
}
int wa_request(struct wa_adapter*a,const struct wa_header*h,const unsigned char*data,size_t n){
    if(a->fault)return fault(a,EPROTO);
    if(!header_ok(a,h,W_FILE_REQUEST,n)||!data||n<13||n>13+WB_CHUNK||!a->next_request||h->request!=a->next_request)return fault(a,EPROTO);
    enum wb_request op;struct wa_payload *payload=&scratch;
    if(map_operation(data[0],&op)<0||wa_decode_payload(op,data+13,n-13,payload)<0)return fault(a,EPROTO);
#ifdef N2L_MAILBOX_BLOCK
    if(op==WB_FILE_BEGIN){
        /* The session's digest kind rides internally in reserved. An xxHash32
         * digest field is 4 value bytes and 28 zero bytes. */
        struct wf_begin b;memcpy(&b,payload->bytes,sizeof(b));
        if(a->service->digest==WB_DIGEST_XXH32)for(unsigned i=4;i<32;i++)if(b.sha256[i])return fault(a,EPROTO);
        b.reserved=a->service->digest;memcpy(payload->bytes,&b,sizeof(b));
    }
#endif
    if(a->halted)return fault(a,EBUSY);
    if(a->used){
        /* Only same-operation streaming requests share the window, or admitted
         * chain successors; anything else (including behind a late unsolicited
         * UNKNOWN still unreceipted) is a credit fault. */
        if(!a->mapping.valid||h->job!=a->mapping.job||!follows(a,a->used,a->slots[a->used-1].operation,op))return fault(a,EBUSY);
    }else if(wb_file_event(a->service)||a->service->worker_busy)return fault(a,EBUSY);
    enum wf_kind kind=a->mapping.kind;
    if(op==WB_FILE_BEGIN){struct wf_begin begin;memcpy(&begin,payload->bytes,sizeof(begin));kind=(enum wf_kind)begin.kind;}
    else if(!a->mapping.valid||h->job!=a->mapping.job)return fault(a,ESTALE);
    struct wa_slot*x=&a->slots[a->used];memset(x,0,sizeof(*x));
    x->external=h->request;x->operation=op;x->sequence=get32(data+1);x->offset=get64(data+5);x->payload=*payload;
    a->used++;
    a->mapping=(struct wa_mapping){h->job,h->request,a->mapping.internal,op,kind,1};
    a->next_request=h->request==UINT32_MAX?0:h->request+1;
    return submit(a);
}
/* Encode the worker's current reply into the slot that owns it and consume the
 * internal event so the next queued slot can proceed. The external receipt
 * later releases the slot; internal consumption never grants host credit. */
static int capture(struct wa_adapter*a){
    const struct wb_packet*p=wb_file_event(a->service);
    if(!p)return 0;
    struct wa_slot*x=NULL;
    for(unsigned i=0;i<a->used;i++)if(a->slots[i].submitted&&!a->slots[i].event_valid){x=&a->slots[i];break;}
    if(!x){
        /* Unsolicited late UNKNOWN (worker loss after every receipt): it needs a
         * slot too, attributed to the last submitted external request. */
        if(a->used>=a->window||!a->mapping.valid||p->outcome!=WB_UNKNOWN)return fault(a,ESTALE);
        x=&a->slots[a->used++];memset(x,0,sizeof(*x));
        x->external=a->mapping.external;x->internal=p->id;x->operation=(enum wb_request)p->request;x->submitted=1;
    }
    if(x->internal!=p->id||a->mapping.job!=a->service->file_id||x->operation!=(enum wb_request)p->request)return fault(a,ESTALE);
    int op=operation_byte((enum wb_request)p->request);unsigned char *encoded=x->event;size_t bytes;
    if(op<0||p->outcome<WB_OK||p->outcome>WB_UNKNOWN||p->state>WF_UNCERTAIN||p->cleanup>WB_CLEAN_INCOMPLETE||p->phase>WF_IDENTITY||p->error<0||p->error>4095||
       wa_encode_payload(a->mapping.kind,p,encoded+29,&bytes)<0)return fault(a,EPROTO);
    encoded[4]=(unsigned char)op;encoded[5]=(unsigned char)p->outcome;encoded[6]=(unsigned char)p->state;
    encoded[7]=(unsigned char)p->cleanup;encoded[8]=(unsigned char)p->phase;
    put32(encoded+9,(uint32_t)p->error);put32(encoded+13,(uint32_t)p->count);
    put32(encoded+17,p->sequence);put64(encoded+21,p->offset);bytes+=29;
    if(!a->next_generation)return fault(a,EOVERFLOW);
    uint32_t generation=a->next_generation;a->next_generation=generation==UINT32_MAX?0:generation+1;
    put32(encoded,generation);x->event_length=bytes;x->event_valid=1;
    x->tuple=(struct wa_tuple){a->session,a->mapping.job,x->external,generation};
    if(wb_file_event_consume(a->service,a->session,a->mapping.job,x->internal)<0)return fault(a,errno);
    if(p->outcome==WB_UNKNOWN){
        /* Later queued slots were never handed to the worker: drop them so the
         * host's fault sees exactly the possibly-delivered prefix, no replay. */
        a->halted=1;
        for(unsigned i=0;i<a->used;i++)if(!a->slots[i].submitted){a->used=i;break;}
    }
    return 1;
}
int wa_pump(struct wa_adapter*a){
    if(a->fault)return fault(a,EPROTO);
    if(capture(a)<0)return -1;
    return submit(a);
}
int wa_event(struct wa_adapter*a,struct wa_header*h,const unsigned char**data,size_t*n){
    if(a->fault)return fault(a,EPROTO);
    if(wa_pump(a)<0)return -1;
    for(unsigned i=0;i<a->used;i++){
        struct wa_slot*x=&a->slots[i];
        if(!x->event_valid)return 0; /* strictly in order: nothing newer goes first */
        if(x->transmitted)continue;
        *h=(struct wa_header){a->session,x->tuple.job,x->tuple.request,0,(uint16_t)x->event_length,W_VERSION,W_FILE_EVENT};
        *data=x->event;*n=x->event_length;return 1;
    }
    return 0;
}
void wa_transmitted(struct wa_adapter*a){
    for(unsigned i=0;i<a->used;i++)if(a->slots[i].event_valid&&!a->slots[i].transmitted){a->slots[i].transmitted=1;return;}
}
int wa_ack(struct wa_adapter*a,const struct wa_header*h,const unsigned char*data,size_t n){
    if(a->fault)return fault(a,EPROTO);
    if(!header_ok(a,h,W_FILE_EVENT_ACK,n)||!data||n!=4||!get32(data))return fault(a,EPROTO);
    struct wa_tuple received={h->session,h->job,h->request,get32(data)};
    a->consumed=0;
    if(a->last_ack_valid&&same_tuple(&received,&a->last_ack))return 1; /* inert */
    if(wa_pump(a)<0)return -1;
    unsigned at=a->used;
    for(unsigned i=0;i<a->used;i++){
        struct wa_slot*x=&a->slots[i];
        if(!x->event_valid||!x->transmitted)break; /* a receipt cannot reach an unsent event */
        if(same_tuple(&received,&x->tuple)){at=i;break;}
    }
    if(at>=a->used)return fault(a,ESTALE); /* stale, guessed or not-yet-transmitted receipt */
    a->unknown_consumed=0;
    for(unsigned i=0;i<=at;i++)if(a->slots[i].event[5]==WB_UNKNOWN)a->unknown_consumed=1;
    a->consumed=at+1;
    memmove(a->slots,a->slots+a->consumed,(a->used-a->consumed)*sizeof(a->slots[0]));
    a->used-=a->consumed;
    a->last_ack=received;a->last_ack_valid=1;
    return submit(a);
}
int wa_releasable(const struct wa_adapter*a,const struct wa_header*h,const unsigned char*data,size_t n){
    if(a->fault||!header_ok(a,h,W_FILE_EVENT_ACK,n)||!data||n!=4||!get32(data))return -1;
    struct wa_tuple received={h->session,h->job,h->request,get32(data)};
    if(a->last_ack_valid&&same_tuple(&received,&a->last_ack))return 0;
    /* Only transmitted events can be receipted, so a later pump cannot change this. */
    for(unsigned i=0;i<a->used;i++){
        const struct wa_slot*x=&a->slots[i];
        if(!x->event_valid||!x->transmitted)break;
        if(same_tuple(&received,&x->tuple))return (int)i+1;
    }
    return -1;
}
int wa_admits(const struct wa_adapter*a,unsigned released,const unsigned char*ops,unsigned count){
    if(a->fault||a->halted||released>a->used||!ops)return -1;
    unsigned used=a->used-released;
    enum wb_request last=used?a->slots[a->used-1].operation:WB_WRITE;
    for(unsigned i=0;i<count;i++){
        enum wb_request op;
        if(map_operation(ops[i],&op)<0)return -1;
        if(used&&!follows(a,used,last,op))return -1;
        used++;last=op;
    }
    return 0;
}

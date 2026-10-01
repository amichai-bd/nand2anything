/* Included by the one relay loop, after its framing and UART state.
 * Application adapters never own a transport. Revision-1 builds omit this. */
#include "workbench_wire_generated.h"
#include "workbench_child_generated.h"

static struct wb workbench_service;
static struct wa_adapter workbench_files;
static struct ca_adapter workbench_child;
struct workbench_receipt {
    uint32_t generation, deadline;
    int waiting, sent;
};
/* file_receipt carries no state: it is only the workbench_out marker that tells
 * output completion a FILE event (owned by the adapter's slots) was written. */
static struct workbench_receipt file_receipt, child_receipt;
static struct workbench_receipt *workbench_out;
static uint32_t workbench_file_at;
/* One absolute 7 s (hash 60 s) bound per admitted FILE slot, oldest first; released by the
 * host's cumulative receipt (wa_ack ->consumed). Never renewed by a reply. */
static uint32_t file_deadlines[WA_WINDOW];
static unsigned file_deadline_count;
static int workbench_initialized, workbench_input_ready;

static void diagnostic_extra(void)
{
    const struct wb *s=&workbench_service;
    const struct wa_slot *slot=&workbench_files.slots[0];
    diagnose(9,(uint32_t)s->worker,(uint32_t)s->worker_busy,
             (uint32_t)s->file_event,(uint32_t)s->operation_error);
    diagnose(10,workbench_files.used,slot->external,
             (uint32_t)(slot->submitted | (slot->event_valid<<1) | (slot->transmitted<<2)),
             file_deadline_count);
}

static uint64_t workbench_owner(void)
{ return (uint64_t)get32(owner)<<32 | get32(owner+4); }

static int workbench_init(void)
{
    struct wb_hooks hooks={0};
    if(wb_init(&workbench_service,workbench_owner(),WB_DELETE_CONTRACT,5000,hooks)<0)return -1;
    workbench_initialized=1;
    /* Legacy WB_WRITE's pathname is never consumed by the typed FILE adapter.
     * Starting W creates pipes/process only; each FILE job owns its own path. */
    if(wb_worker_start(&workbench_service,"/host/.workbench-unused")<0)return -1;
    if(wa_init(&workbench_files,&workbench_service)<0 ||
       ca_init(&workbench_child,&workbench_service)<0)return -1;
    workbench_file_at=now();
    return clock_error ? -1 : 0;
}

static void workbench_debt(unsigned bytes)
{
    uint32_t t=now();
    if((int32_t)(t-workbench_file_at)>0)workbench_file_at=t;
    unsigned ms=(bytes*1000u+2047u)/2048u;
    workbench_file_at+=ms<20?20:ms;
}

static void workbench_tick(void)
{
    if(!workbench_initialized)return;
    wb_tick(&workbench_service);
    if(healthy && wa_pump(&workbench_files)<0)relay_fault(10000+__LINE__);
    if((file_deadline_count && reached(file_deadlines[0])) ||
       (child_receipt.waiting && reached(child_receipt.deadline)))relay_fault(10000+__LINE__);
    if(!healthy || stopping || quarantined)return;
    if(!vga_size && workbench_service.reservation) {
        const char *data;size_t size;
        int rc=wb_output_peek(&workbench_service,workbench_service.session,
                             workbench_service.reservation,&data,&size);
        if(rc<0)relay_fault(10000+__LINE__);
        else if(size) {
            if(size>sizeof(vga_output)) {relay_fault(10000+__LINE__);return;}
            copy(vga_output,data,(unsigned)size);vga_size=(unsigned)size;vga_offset=0;
        }
    }
}

static int workbench_cleanup(void)
{
    if(!workbench_initialized)return 0;
    workbench_input_ready=0;
    wb_cleanup_start(&workbench_service);
    for(unsigned i=0;i<550;i++) {
#ifdef N2L_LIVE_LOCAL_INPUT
        if(local_teardown_expired())return -1;
#endif
        wb_tick(&workbench_service);
#ifdef N2L_LIVE_LOCAL_INPUT
        if(local_teardown_expired())return -1;
#endif
        if(!workbench_service.child && !workbench_service.worker &&
           workbench_service.cleanup==WB_CLEAN_COMPLETE)return 0;
        if(poll_(0,0,10)<0)break;
    }
    return -1;
}

static int workbench_packet(unsigned kind,uint32_t seq,uint32_t job,
                            const uint8_t *data,unsigned size)
{
    if(kind<W_FILE_REQUEST || kind>C_ACK_KIND)return 0;
    struct wa_header h={workbench_owner(),job,seq,0,(uint16_t)size,2,kind};
    struct workbench_receipt *receipt;
    int rc;
    if(kind==W_FILE_REQUEST) {
        /* Admission (one credit, or the advertised streaming window) is the
         * adapter's decision; the bridge only binds the absolute deadline. */
        if(file_deadline_count>=WA_WINDOW || wa_request(&workbench_files,&h,data,size)<0) {relay_fault(10000+__LINE__);return 1;}
        diagnose(3,seq,job,workbench_files.used,file_deadline_count);
        if(size>=13)diagnose(8,data[0],get32(data+1),get32(data+9),size-13);
        /* wa_request validated the typed wire opcode before classification.
         * Wire operation numbers differ from wb_request's internal IPC enum. */
        unsigned hash=data[0]==W_OP_SEAL || data[0]==W_OP_MODE ||
                      data[0]==W_OP_PUBLISH || data[0]==W_OP_CANCEL;
        file_deadlines[file_deadline_count++]=now()+(hash?60000:7000);
        workbench_debt(size+30);
        return 1;
    }
    if(kind==C_REQUEST_KIND) {
        receipt=&child_receipt;
        if(receipt->waiting) {relay_fault(10000+__LINE__);return 1;}
        if(size && data[0]==C_OP_CLEANUP) {
            workbench_input_ready=0;
            if(key_count) {relay_fault(10000+__LINE__);return 1;}
        }
        rc=ca_request(&workbench_child,&h,data,size);
        if(rc<0) {relay_fault(10000+__LINE__);return 1;}
        receipt->waiting=1;receipt->sent=0;receipt->generation=0;
        receipt->deadline=now()+7000;
        return 1;
    }
    if(kind==W_FILE_EVENT_ACK) {
        if(size!=4 || (file_deadline_count && reached(file_deadlines[0]))) {relay_fault(10000+__LINE__);return 1;}
        rc=wa_ack(&workbench_files,&h,data,size);
        if(rc<0) {relay_fault(10000+__LINE__);return 1;}
        if(rc==0) {
            unsigned consumed=workbench_files.consumed;
            if(consumed>file_deadline_count)consumed=file_deadline_count; /* late UNKNOWN slots carry no request deadline */
            for(unsigned i=consumed;i<file_deadline_count;i++)file_deadlines[i-consumed]=file_deadlines[i];
            file_deadline_count-=consumed;
            if(workbench_files.unknown_consumed)relay_fault(10000+__LINE__);
        }
        diagnose(6,seq,job,workbench_files.consumed,file_deadline_count);
        workbench_debt(size+30);
        return 1;
    }
    if(kind!=C_ACK_KIND) {relay_fault(10000+__LINE__);return 1;}
    receipt=&child_receipt;
    /* Only the exact already-consumed receipt is inert, even while a later
     * operation is pending. Never refresh adapters to manufacture a match. */
    const struct wa_tuple *last=&workbench_child.last_ack;
    if(size==4 && workbench_child.last_ack_valid && h.session==last->session && job==last->job &&
       seq==last->request && get32(data)==last->generation)return 1;
    if(!receipt->waiting || !receipt->sent || size!=4 ||
       get32(data)!=receipt->generation || reached(receipt->deadline)) {relay_fault(10000+__LINE__);return 1;}
    int unknown=workbench_child.state==CA_UNKNOWN;
    rc=ca_ack(&workbench_child,&h,data,size);
    if(rc<0) {relay_fault(10000+__LINE__);return 1;}
    if(rc==0) {
        receipt->waiting=0;receipt->sent=0;receipt->generation=0;
        workbench_input_ready=workbench_child.state==CA_RUNNING &&
                              workbench_child.operation!=CA_CLEANUP;
    }
    if(unknown)relay_fault(10000+__LINE__);
    return 1;
}

static int workbench_file_event(void)
{
    struct wa_header h;const unsigned char *data;size_t size;
    int rc=wa_event(&workbench_files,&h,&data,&size);
    if(rc<0) {relay_fault(10000+__LINE__);return 0;}
    if(!rc)return 0;
    /* An unsolicited UNKNOWN after every receipt still needs a finite bound. */
    if(!file_deadline_count) {file_deadlines[file_deadline_count++]=now()+7000;}
    if(reached(file_deadlines[0])) {relay_fault(10000+__LINE__);return 0;}
    diagnose(4,h.request,h.job,workbench_files.used,(uint32_t)size);
    encode(h.kind,h.request,h.job,0,(unsigned)size,data,(unsigned)size);
    workbench_out=&file_receipt;
    workbench_debt(out_size);
    return 1;
}

static int workbench_child_event(void)
{
    struct wa_header h;const unsigned char *data;size_t size;
    struct workbench_receipt *receipt=&child_receipt;
    int rc=ca_event(&workbench_child,&h,&data,&size);
    if(rc<0) {relay_fault(10000+__LINE__);return 0;}
    if(!rc)return 0;
    uint32_t generation=get32(data);
    if(receipt->sent && generation==receipt->generation)return 0;
    if(!receipt->waiting) {receipt->waiting=1;receipt->deadline=now()+7000;}
    if(reached(receipt->deadline)) {relay_fault(10000+__LINE__);return 0;}
    if(data[5]!=C_STATE_RUNNING) {
        workbench_input_ready=0;
        if(key_count) {relay_fault(10000+__LINE__);return 0;}
    }
    encode(h.kind,h.request,h.job,0,(unsigned)size,data,(unsigned)size);
    receipt->generation=generation;receipt->sent=0;workbench_out=receipt;
    return 1;
}

static int workbench_output(void)
{
    if(workbench_child_event())return 1;
    if(reached(workbench_file_at))return workbench_file_event();
    return 0;
}

static void workbench_output_complete(void)
{
    if(!workbench_out)return;
    if(workbench_out==&file_receipt) {
        /* Transmission completes this event; the slot waits for the receipt. */
        if(file_deadline_count && reached(file_deadlines[0]))relay_fault(10000+__LINE__);
        else {
            wa_transmitted(&workbench_files);
            diagnose(5,workbench_files.used,file_deadline_count,0,0);
        }
    } else if(reached(workbench_out->deadline))relay_fault(10000+__LINE__);
    else workbench_out->sent=1;
    workbench_out=NULL;
}

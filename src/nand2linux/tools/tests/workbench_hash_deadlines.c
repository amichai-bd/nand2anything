/* Actual bridge/adapter admission and receipt paths, no startup/device/worker.
 * Synthetic worker identity is never signalled, dispatched or reaped. */
#define N2L_LIVE_HOST_TEST
#define N2L_LIVE_WORKBENCH
#define main relay_main_not_called
#include "../../sw/live/relay.c"
#undef main
#include <assert.h>

static void initialize(void)
{
    zero(owner,sizeof(owner));owner[7]=1;
    healthy=1;clock_error=0;file_deadline_count=0;workbench_out=NULL;
    workbench_service=(struct wb){.session=1,.worker=1,.file_id=1,
        .timeout_ms=5000,.hash_timeout_ms=55000};
    assert(wa_init(&workbench_files,&workbench_service)==0);
    workbench_files.mapping=(struct wa_mapping){.job=1,.kind=WF_UPLOAD,.valid=1};
}
int main(void)
{
    for(unsigned op=W_OP_BEGIN;op<=W_OP_CANCEL;op++)for(unsigned late=0;late<2;late++){
        initialize();uint8_t data[69]={0};data[0]=(uint8_t)op;unsigned size=13;
        if(op==W_OP_BEGIN){workbench_service.file_id=0;size+=56;put32(data+13,WF_UPLOAD);put32(data+17,2);}
        if(op==W_OP_MODE){size+=4;put32(data+13,0600);}
        if(op==W_OP_PATH||op==W_OP_CHUNK||op==W_OP_RETARGET){data[13]='x';size++;}
        uint32_t before=now();
        assert(workbench_packet(W_FILE_REQUEST,1,1,data,size)==1&&healthy);
        uint32_t after=now();assert(after-before<250);
        unsigned ms=op==W_OP_SEAL||op==W_OP_MODE||op==W_OP_PUBLISH||op==W_OP_CANCEL?60000:7000;
        assert(file_deadline_count==1&&file_deadlines[0]-before>=ms&&file_deadlines[0]-after<=ms);
        uint32_t bound=file_deadlines[0];
        /* A synthetic completed worker record exercises actual event encoding,
         * generation and receipt handling, not filesystem success. */
        workbench_service.reply=workbench_service.outgoing;
        workbench_service.reply.outcome=WB_OK;workbench_service.reply.state=WF_RECEIVING;
        workbench_service.reply.length=0;workbench_service.file_event=1;
        workbench_service.worker_busy=0;
        assert(workbench_file_event()==1&&file_deadlines[0]==bound);
        wa_transmitted(&workbench_files);
        uint8_t ack[4];put32(ack,1);
        if(late)file_deadlines[0]=now();
        assert(workbench_packet(W_FILE_EVENT_ACK,1,1,ack,4)==1);
        assert(late?(!healthy&&file_deadline_count==1):(healthy&&!file_deadline_count));
    }
    initialize();uint8_t bad[13]={255};
    assert(workbench_packet(W_FILE_REQUEST,1,1,bad,sizeof(bad))==1);
    assert(!healthy&&!file_deadline_count&&!workbench_service.worker_busy);
    return 0;
}

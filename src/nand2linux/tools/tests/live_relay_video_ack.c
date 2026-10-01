/* Offline actual relay state-machine tests; no startup or device calls. */
#define N2L_LIVE_HOST_TEST
#define main relay_main_not_called
#include "../../sw/live/relay.c"
#undef main
#include <assert.h>

static void initialize(void)
{
    zero(owner,sizeof(owner));owner[7]=1;
    healthy=1;quarantined=stopping=clock_error=0;
    lease_deadline=now()+10000;lease_seq=1;
    have_base=have_retired_video=inflight=0;full_required=have_latest=1;
    video_seq=base_seq=ctrl_count=out_size=out_offset=0;
    for(unsigned i=0;i<V_CELLS;i++) latest[i]=(uint8_t)(i%251);
    prepare_video();
}
static void ack(uint32_t sequence,uint32_t checksum)
{
    uint8_t data[4];put32(data,checksum);
    encode(V_VIDEO_ACK,sequence,0,0,4,data,4);
    packet(outgoing,out_size-1);
    out_size=out_offset=0;
}
static void replacement(void)
{
    /* Main-loop expiry calls this exact function. No fake time claim. */
    retire_video();latest[0]^=1;have_latest=1;prepare_video();
}
int main(void)
{
    initialize();uint32_t old_crc=target_crc;
    replacement();
    uint32_t deadline=video_deadline,lease=lease_deadline,current_crc=target_crc;
    ack(1,old_crc);
    assert(healthy && inflight && video_seq==2 && !have_base && base_seq==0);
    assert(video_deadline==deadline && lease_deadline==lease && target_crc==current_crc);
    /* Duplicate old acknowledgments cannot extend lifetime or change the base. */
    ack(1,old_crc);assert(healthy && video_deadline==deadline && !have_base);
    while(video_offset<video_size) { next_output();output_complete(); }
    ack(2,current_crc);
    assert(healthy && !inflight && have_base && base_seq==2 && equal(base,target,V_CELLS));

    initialize();old_crc=target_crc;replacement();ack(1,old_crc^1);assert(!healthy);
    initialize();old_crc=target_crc;replacement();ack(17,old_crc);assert(!healthy);
    initialize();old_crc=target_crc;replacement();healthy=0;ack(1,old_crc);assert(!healthy);
    initialize();old_crc=target_crc;replacement();quarantined=1;ack(1,old_crc);assert(!healthy);
    initialize();old_crc=target_crc;replacement();
    uint8_t data[4];put32(data,old_crc);owner[7]=2;
    encode(V_VIDEO_ACK,1,0,0,4,data,4);owner[7]=1;
    packet(outgoing,out_size-1);assert(!healthy);

    /* Repeated RESYNC with no current image must retain the last abandoned id. */
    initialize();old_crc=target_crc;retire_video();retire_video();
    ack(1,old_crc);assert(healthy && !have_base && !inflight);
    /* Only one retired identity is retained, not arbitrary historical traffic. */
    initialize();old_crc=target_crc;replacement();replacement();
    ack(1,old_crc);assert(!healthy);
    return 0;
}

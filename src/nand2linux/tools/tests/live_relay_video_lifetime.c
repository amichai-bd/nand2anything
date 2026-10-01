/* Actual C lifetime transitions; offline, no startup/devices/target execution. */
#define N2L_LIVE_HOST_TEST
#define main relay_main_not_called
#include "../../sw/live/relay.c"
#undef main
#include <assert.h>

static uint32_t fake_words[TEXT_WORDS];
static void initialize(void)
{
    healthy=1;clock_error=quarantined=stopping=0;
    window=fake_words;lease_deadline=now()+10000;
    inflight=have_base=have_retired_video=0;have_latest=full_required=1;
    video_seq=ctrl_count=out_size=out_offset=0;
    for(unsigned i=0;i<V_CELLS;i++) latest[i]=(uint8_t)(i%251);
    prepare_video();
}

int main(void)
{
    initialize();uint32_t sending_deadline=video_deadline;
    assert(!video_transmitted);
    while(video_offset<video_size) {
        next_output();
        assert(!video_transmitted && video_deadline==sending_deadline);
        /* Partial writes never call output_complete or restart the timer. */
        out_offset=1;
        assert(!video_transmitted && video_deadline==sending_deadline);
        output_complete();
        if(video_offset<video_size) assert(video_deadline==sending_deadline);
    }
    assert(video_transmitted && healthy);
    assert(video_deadline==video_image_deadline);
    assert((int32_t)(video_deadline-now())<=V_VIDEO_IMAGE_MS);
    video_deadline=now()-1;expire_video();
    assert(healthy && !inflight && have_retired_video && full_required);

    initialize();next_output();video_deadline=now()-1;expire_video();
    assert(!healthy && inflight && !have_retired_video && !video_transmitted);
    /* A final write returning past send deadline cannot revive the image. */
    initialize();
    while(video_offset<video_size) {
        next_output();
        if(video_offset==video_size) { video_deadline=now()-1;output_complete();break; }
        output_complete();
    }
    assert(!healthy && !video_transmitted);
    /* Old final fragment still draining after RESYNC belongs only to old seq. */
    initialize();
    while(video_offset<video_size) {
        next_output();if(video_offset==video_size) break;output_complete();
    }
    assert(out_video_last && out_video_seq==1);
    retire_video();have_latest=1;prepare_video();
    sending_deadline=video_deadline;output_complete();
    assert(video_seq==2 && !video_transmitted && video_deadline==sending_deadline);
    /* A valid ACK read after expiry is retired, never committed as the base. */
    initialize();
    while(video_offset<video_size) { next_output();output_complete(); }
    uint8_t ack[4];put32(ack,target_crc);
    video_deadline=video_image_deadline=now()-1;
    encode(V_VIDEO_ACK,video_seq,0,0,4,ack,4);
    packet(outgoing,out_size-1);
    assert(healthy && !have_base && base_seq==0 && !inflight && have_retired_video);
    /* Timely ACK still commits the exact transmitted image. */
    initialize();
    while(video_offset<video_size) { next_output();output_complete(); }
    put32(ack,target_crc);encode(V_VIDEO_ACK,video_seq,0,0,4,ack,4);
    packet(outgoing,out_size-1);
    assert(healthy && have_base && base_seq==video_seq && !inflight);
    /* Input arriving after send expiry cannot revive or use expired authority. */
    initialize();key_count=0;input_seq=0;video_deadline=now()-1;
    uint8_t key='x';encode(V_INPUT,1,0,0,1,&key,1);
    packet(outgoing,out_size-1);
    assert(!healthy && key_count==0 && input_seq==0);
    return 0;
}

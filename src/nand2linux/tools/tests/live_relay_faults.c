/* Host-only ASan/UBSan focused peer negatives; no real device paths used. */
#define N2L_LIVE_HOST_TEST
#define main relay_main_not_called
#include "../../sw/live/relay.c"
#undef main
#include <assert.h>

int main(void)
{
    owner[7]=1;healthy=1;quarantined=0;lease_seq=0;
    lease_deadline=now()+1;
    encode(V_LEASE,1,0,0,0,0,0);
    (void)poll_(0,0,5); /* valid buffered renewal arrives after poll crosses expiry */
    packet(outgoing,out_size-1);
    assert(!healthy && lease_seq==0);

    healthy=1;lease_deadline=now()+1000;input_seq=0;
    uint8_t x='x';encode(V_INPUT,1,0,0,1,&x,1);
    packet(outgoing,out_size-1);
    assert(key_count==1);
    /* Same-iteration corrupt record followed by master POLLOUT: must not write. */
    uint8_t malformed[222];malformed[0]=221;
    for(unsigned i=1;i<221;i++) malformed[i]='x';malformed[221]=1;
    packet(malformed,sizeof(malformed));assert(!healthy);
    int pipes[2];assert(pipe(pipes)==0);master=pipes[1];
    deliver_keys();
    struct pollfd_ p={pipes[0],1,0};assert(poll_(&p,1,0)==0);
    assert(keys[0].done==0 && key_count==1);
    close_(pipes[0]);close_(pipes[1]);
    return 0;
}

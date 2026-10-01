/* Deterministic actual client C tests; local socketpair, never a device. */
#define _GNU_SOURCE
#include <assert.h>
#include <time.h>
static unsigned long fake_ms;
static int test_clock(clockid_t id,struct timespec *t)
{ assert(id==CLOCK_MONOTONIC);t->tv_sec=fake_ms/1000;t->tv_nsec=(fake_ms%1000)*1000000;return 0; }
#define clock_gettime test_clock
#include "../../sw/linux/buildroot/package/n2l-console/src/input.c"
#undef clock_gettime
static void pair(struct ci_client *c,int f[2])
{ assert(socketpair(AF_UNIX,SOCK_SEQPACKET|SOCK_NONBLOCK,0,f)==0);memset(c,0,sizeof(*c));c->fd=f[0];fake_ms=1; }
static struct ci_packet ack(unsigned op,unsigned epoch,unsigned res)
{return (struct ci_packet){.magic=CI_MAGIC,.version=CI_VERSION,.op=op,.epoch=epoch,.reservation=res};}
int main(void)
{
    struct ci_client c;int f[2];struct ci_packet p;
    /* A zero-result deadline never becomes grace after a queued success. */
    pair(&c,f);assert(request(&c,CI_ENABLE,17)==0);assert(ci_step(&c)==0);
    p=ack(CI_ENABLED,1,17);assert(ci_send(f[1],&p)==1);
    fake_ms=c.deadline;assert(ci_step(&c)<0&&c.failed);close(f[0]);close(f[1]);
    /* Exact ACK then actual data; stale reservation is a sticky failure. */
    pair(&c,f);assert(request(&c,CI_ENABLE,17)==0);assert(ci_step(&c)==0);
    p=ack(CI_ENABLED,1,17);assert(ci_send(f[1],&p)==1);assert(ci_step(&c)==0&&!c.waiting);
    p=ack(CI_DATA,1,17);p.size=3;memcpy(p.data,"abc",3);
    assert(ci_send(f[1],&p)==1);assert(ci_step(&c)==0&&c.used==3&&!memcmp(c.data,"abc",3));
    assert(ci_select(&c,0)==0&&c.used==0);assert(ci_step(&c)==0);
    /* In-flight old data precedes PAUSED, is discarded, not sent to next owner. */
    assert(ci_send(f[1],&p)==1);assert(ci_step(&c)==0&&!c.used&&c.waiting);
    p=ack(CI_PAUSED,2,0);assert(ci_send(f[1],&p)==1);assert(ci_step(&c)==0&&!c.waiting);
    p=ack(CI_DATA,1,17);p.size=1;assert(ci_send(f[1],&p)==1);assert(ci_step(&c)<0&&c.failed);
    assert(ci_select(&c,18)<0);close(f[0]);close(f[1]);
    /* Wrong epoch ACK and malformed short packets are not admissions. */
    pair(&c,f);assert(request(&c,CI_CLAIM,0)==0);assert(ci_step(&c)==0);
    p=ack(CI_CLAIMED,2,0);assert(ci_send(f[1],&p)==1);assert(ci_step(&c)<0);close(f[0]);close(f[1]);
    pair(&c,f);assert(send(f[1],"x",1,0)==1);assert(ci_step(&c)<0);close(f[0]);close(f[1]);
    return 0;
}

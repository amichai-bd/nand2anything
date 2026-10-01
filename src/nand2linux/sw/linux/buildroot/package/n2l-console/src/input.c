/* Local handoff client, shared with the opt-in relay. */
#ifndef _GNU_SOURCE
#define _GNU_SOURCE
#endif
#include "input.h"
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <time.h>
#include <unistd.h>

uint64_t ci_now(void)
{
    struct timespec t;
    if(clock_gettime(CLOCK_MONOTONIC,&t)<0 || t.tv_sec<0)return UINT64_MAX;
    return (uint64_t)t.tv_sec*1000u+(unsigned long)t.tv_nsec/1000000u;
}
int ci_send(int fd,const struct ci_packet *p)
{
    ssize_t n=send(fd,p,sizeof(*p),MSG_DONTWAIT|MSG_NOSIGNAL);
    if(n==(ssize_t)sizeof(*p))return 1;
    if(n<0 && (errno==EAGAIN||errno==EINTR))return 0;
    errno=EPROTO;return -1;
}
int ci_recv(int fd,struct ci_packet *p)
{
    ssize_t n=recv(fd,p,sizeof(*p),MSG_DONTWAIT|MSG_TRUNC);
    if(n<0 && (errno==EAGAIN||errno==EINTR))return 0;
    if(n!=(ssize_t)sizeof(*p)||p->magic!=CI_MAGIC||p->version!=CI_VERSION||p->size>CI_CHUNK){errno=EPROTO;return -1;}
    return 1;
}
static int fault(struct ci_client *c){c->failed=1;c->used=c->offset=0;errno=EPROTO;return -1;}
static int request(struct ci_client *c,unsigned op,unsigned reservation)
{
    if(c->failed||c->waiting||c->released)return fault(c);
    uint64_t t=ci_now();if(t==UINT64_MAX)return fault(c);
    c->used=c->offset=0;c->wanted=reservation;c->pending_op=op;
    c->outgoing=(struct ci_packet){.magic=CI_MAGIC,.version=CI_VERSION,.op=op,
        .epoch=c->epoch,.reservation=reservation};
    c->deadline=t+CI_CONTROL_MS;c->waiting=1;c->to_send=1;return 0;
}
int ci_open(struct ci_client *c,const char *path)
{
    memset(c,0,sizeof(*c));c->fd=-1;
    struct sockaddr_un addr={.sun_family=AF_UNIX};
    if(!path||strlen(path)>=sizeof(addr.sun_path)){errno=EINVAL;return -1;}
    memcpy(addr.sun_path,path,strlen(path)+1);
    c->fd=socket(AF_UNIX,SOCK_SEQPACKET|SOCK_CLOEXEC|SOCK_NONBLOCK,0);
    if(c->fd<0)return -1;
    if(connect(c->fd,(struct sockaddr*)&addr,sizeof(addr))<0){ci_close(c);return -1;}
    return request(c,CI_CLAIM,0);
}
int ci_step(struct ci_client *c)
{
    if(c->failed||c->fd<0)return -1;
    if(c->waiting && ci_now()>=c->deadline)return fault(c);
    if(c->to_send){int rc=ci_send(c->fd,&c->outgoing);if(rc<0)return fault(c);if(rc)c->to_send=0;}
    if(c->used)return 0; /* One local chunk; never drain unboundedly. */
    struct ci_packet p;int rc=ci_recv(c->fd,&p);if(rc<=0)return rc<0?fault(c):0;
    if(c->waiting && ci_now()>=c->deadline)return fault(c); /* late successful ACK fails */
    if(p.op==CI_DATA){
        if(!p.size||p.epoch!=c->epoch||p.reservation!=c->reservation)return fault(c);
        if(c->waiting)return 0; /* Old owner data ahead of its ordered PAUSE ACK. */
        if(!c->reservation)return fault(c);
        memcpy(c->data,p.data,p.size);c->used=p.size;c->offset=0;return 0;
    }
    unsigned expected=c->pending_op+1;
    if(!c->waiting||c->to_send||p.op!=expected||p.size||p.epoch!=c->epoch+1||!p.epoch||p.reservation!=c->wanted)return fault(c);
    c->epoch=p.epoch;c->reservation=c->wanted;c->waiting=0;
    if(p.op==CI_RELEASED)c->released=1;
    return 0;
}
int ci_select(struct ci_client *c,uint32_t reservation)
{
    if(c->failed)return -1;
    if(c->waiting)return 0;
    if(c->reservation==reservation)return 0;
    return request(c,reservation?CI_ENABLE:CI_PAUSE,reservation);
}
int ci_release(struct ci_client *c){return request(c,CI_RELEASE,0);}
void ci_close(struct ci_client *c){if(c->fd>=0)close(c->fd);c->fd=-1;}

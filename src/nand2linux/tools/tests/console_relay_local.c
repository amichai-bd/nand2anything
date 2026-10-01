/* Actual relay delivery function against a real PTY, without device startup. */
#define N2L_LIVE_HOST_TEST
#define N2L_LIVE_LOCAL_INPUT
#define main relay_main_not_called
#include "../../sw/live/relay.c"
#undef main
#include <assert.h>
#include <fcntl.h>
#include <pty.h>
#include <sys/socket.h>
#include <string.h>
#include <termios.h>
static void data(int fd,uint32_t reservation,const char *bytes)
{
    struct ci_packet p={.magic=CI_MAGIC,.version=CI_VERSION,.op=CI_DATA,
        .epoch=1,.reservation=reservation,.size=(uint32_t)strlen(bytes)};
    memcpy(p.data,bytes,p.size);assert(ci_send(fd,&p)==1);
}
int main(void)
{
    assert(serial_baud_supported(0x1002)); /* B115200 */
    assert(serial_baud_supported(0x1005)); /* B500000 */
    assert(serial_baud_supported(0x100b)); /* B2000000 */
    assert(!serial_baud_supported(0x100a));
    assert(serial_baud_supported(0x100b|0x2000)); /* preserve other c_cflag bits */
    /* No-wait success still fails at an exhausted absolute control budget. */
    assert(local_wait_until(ci_now())<0);
    local_teardown_deadline=ci_now();assert(local_teardown_expired());
    local_teardown_deadline=0;
    int pair[2],peer;
    assert(socketpair(AF_UNIX,SOCK_SEQPACKET|SOCK_NONBLOCK,0,pair)==0);
    assert(openpty(&master,&peer,NULL,NULL,NULL)==0);
    struct termios t;assert(tcgetattr(peer,&t)==0);cfmakeraw(&t);
    assert(tcsetattr(peer,TCSANOW,&t)==0);assert(fcntl(peer,F_SETFL,O_NONBLOCK)==0);
    local_input=(struct ci_client){.fd=pair[0],.epoch=1,.reservation=1};
    healthy=1;stopping=quarantined=clock_error=0;child=123;child_exited=0;
#ifdef N2L_LIVE_WORKBENCH
    /* Only delivery state is seeded: no worker/child lifecycle is claimed. */
    workbench_input_ready=1;workbench_child.state=CA_RUNNING;
    workbench_service=(struct wb){.session=42,.reservation=1,
        .child_state=WB_RUNNING,.input=master,.cleanup=WB_CLEAN_NONE};
#endif
    lease_deadline=now()+10000;
    data(pair[1],1,"a\003\033[A");deliver_local();
    char buf[32];assert(read(peer,buf,sizeof(buf))==5&&!memcmp(buf,"a\003\033[A",5));
    assert(ctrl_count==0&&input_seq==0); /* No fabricated host acceptance. */
    /* A pending partial host chunk excludes local writes until completed. */
    keys[0].done=1;key_count=1;key_head=0;data(pair[1],1,"held");deliver_local();
    assert(read(peer,buf,sizeof(buf))<0&&errno==EAGAIN&&local_input.used==4);
    key_count=0;deliver_local();assert(read(peer,buf,sizeof(buf))==4&&!memcmp(buf,"held",4));
#ifdef N2L_LIVE_WORKBENCH
    /* Replacing the current reservation never writes a buffered old chunk. */
    memcpy(local_input.data,"old",3);local_input.used=3;
    workbench_service.reservation=2;deliver_local();
    assert(!local_input.used&&local_input.waiting);
    assert(read(peer,buf,sizeof(buf))<0&&errno==EAGAIN);
    deliver_local();struct ci_packet enabled;
    assert(ci_recv(pair[1],&enabled)==1&&enabled.op==CI_ENABLE&&enabled.reservation==2);
    enabled.op=CI_ENABLED;enabled.epoch=2;
    assert(ci_send(pair[1],&enabled)==1);deliver_local();
    assert(!local_input.waiting&&local_input.reservation==2);
#endif
    /* Child exit revokes buffered local input and requests PAUSE. */
    memcpy(local_input.data,"obsolete",8);local_input.used=8;child_exited=1;
#ifdef N2L_LIVE_WORKBENCH
    workbench_child.state=CA_EXITED;workbench_service.child_state=WB_EXITED;
#endif
    deliver_local();assert(local_input.used==0&&local_input.waiting);
    assert(read(peer,buf,sizeof(buf))<0&&errno==EAGAIN);
    deliver_local(); /* Next nonblocking turn sends the queued PAUSE. */
    struct ci_packet p;assert(ci_recv(pair[1],&p)==1&&p.op==CI_PAUSE&&p.reservation==0);
    close(pair[0]);close(pair[1]);close(master);close(peer);
    return 0;
}

/* One boot PTY, one persistent VT reader; #74. Buildroot-owned recipe source. */
#define _GNU_SOURCE
#include "input.h"
#include <errno.h>
#include <fcntl.h>
#include <linux/kd.h>
#include <linux/vt.h>
#include <poll.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/prctl.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <sys/un.h>
#include <sys/wait.h>
#include <termios.h>
#include <unistd.h>
#ifndef SYS_close_range
#if defined(__riscv) && __riscv_xlen == 32
#define SYS_close_range 436 /* Pinned Linux RV32 UAPI; failures refuse startup. */
#else
#error close_range syscall number required for this supported platform
#endif
#endif
#ifndef SO_PEERPIDFD
#define SO_PEERPIDFD 77 /* Pinned Linux 6.12 asm-generic/socket.h; no PID fallback. */
#endif

enum destination { BOOT, RELAY, DISABLED };
struct queue { unsigned char bytes[4096]; size_t size, done; };
struct console {
    int master, vt, display, listen, peer, pidfd, boot, peer_pid, peer_group;
    int released, claimed, vt_active, local_fault;
    int input_turn;
    enum destination destination;
    uint32_t epoch, reservation;
    uint64_t handshake_deadline;
    struct ci_packet reply, data;
    int reply_pending, data_pending;
    struct termios at_claim;
    struct queue uart, key, output;
    size_t display_done;
};
static volatile sig_atomic_t stopping;
static void stop(int sig){(void)sig;stopping=1;}
static int nonblock(int fd){int n=fcntl(fd,F_GETFL);return n<0?-1:fcntl(fd,F_SETFL,n|O_NONBLOCK);}
static void clear_local(struct console *c)
{
    c->key.size=c->key.done=0;c->data_pending=0;
}
static void disable(struct console *c)
{
    c->destination=DISABLED;clear_local(c);c->local_fault=1;
}
static int same_term(const struct termios *a,const struct termios *b)
{
    return a->c_iflag==b->c_iflag && a->c_oflag==b->c_oflag &&
           a->c_cflag==b->c_cflag && a->c_lflag==b->c_lflag &&
           a->c_line==b->c_line && !memcmp(a->c_cc,b->c_cc,sizeof(a->c_cc)) &&
           cfgetispeed(a)==cfgetispeed(b) && cfgetospeed(a)==cfgetospeed(b);
}
static int flush_vt(struct console *c)
{
#ifdef N2L_CONSOLE_HOST_TEST
    /* Fake VT is a PTY too: same flush/termios semantics, no physical ioctl. */
#endif
    return tcflush(c->vt,TCIFLUSH);
}
static int active_vt(struct console *c)
{
#ifdef N2L_CONSOLE_HOST_TEST
    (void)c;
    /* Explicit host-only phase input models VT selection, never kernel state. */
    static int selected=1;
    const char *control=getenv("N2L_TEST_ACTIVE_FD");
    if(control){
        unsigned char value;ssize_t n=read(atoi(control),&value,1);
        if(n==1){if(value>1)return -1;selected=value;}
        else if(n==0 || (errno!=EAGAIN&&errno!=EINTR))return -1;
    }
    return selected;
#else
    struct vt_stat v;
    return ioctl(c->vt,VT_GETSTATE,&v)<0?-1:v.v_active==1;
#endif
}
static int queue_read(int fd,struct queue *q,size_t limit)
{
    if(q->size)return 0;
    ssize_t n=read(fd,q->bytes,limit);
    if(n>0){q->size=(size_t)n;q->done=0;return 0;}
    return n<0 && (errno==EAGAIN||errno==EINTR)?0:-1;
}
static int queue_write(int fd,struct queue *q)
{
    if(!q->size)return 0;
    ssize_t n=write(fd,q->bytes+q->done,q->size-q->done);
    if(n>0){q->done+=(size_t)n;if(q->done==q->size)q->done=q->size=0;return 0;}
    return n<0 && (errno==EAGAIN||errno==EINTR)?0:-1;
}
static void peer_step(struct console *c)
{
    if(c->peer<0)return;
    if(c->handshake_deadline && ci_now()>=c->handshake_deadline){disable(c);return;}
    if(c->reply_pending){
        int n=ci_send(c->peer,&c->reply);
        if(n<0){disable(c);return;}
        if(n){
            if(ci_now()>=c->handshake_deadline){disable(c);return;}
            c->reply_pending=0;c->handshake_deadline=0;
        }
        return;
    }
    struct ci_packet p;int n=ci_recv(c->peer,&p);
    if(n<0){if(!c->released)disable(c);return;}
    if(!n)return;
    if(p.size || p.epoch!=c->epoch || c->released){disable(c);return;}
    if(!c->claimed){
        if(p.op!=CI_CLAIM||p.reservation||c->epoch){disable(c);return;}
        c->claimed=1;
    }else if(p.op==CI_ENABLE){
        if(!p.reservation){disable(c);return;}
    }else if((p.op!=CI_PAUSE && p.op!=CI_RELEASE)||p.reservation){disable(c);return;}
    c->destination=DISABLED;clear_local(c);
    if(flush_vt(c)<0 || c->epoch==UINT32_MAX){disable(c);return;}
    ++c->epoch;c->reservation=p.reservation;
    c->reply=(struct ci_packet){.magic=CI_MAGIC,.version=CI_VERSION,.op=p.op+1,
        .epoch=c->epoch,.reservation=p.reservation};
    c->reply_pending=1;c->handshake_deadline=ci_now()+CI_CONTROL_MS;
    if(p.op==CI_ENABLE)c->destination=RELAY;
    if(p.op==CI_RELEASE)c->released=1;
}
static int accept_peer(struct console *c)
{
    int fd=accept4(c->listen,NULL,NULL,SOCK_CLOEXEC|SOCK_NONBLOCK);
    if(fd<0)return errno==EAGAIN||errno==EINTR?0:-1;
    if(c->peer>=0||c->local_fault||c->destination!=BOOT){close(fd);disable(c);return 0;}
    struct ucred cred;socklen_t size=sizeof(cred);
    if(getsockopt(fd,SOL_SOCKET,SO_PEERCRED,&cred,&size)<0||size!=sizeof(cred)||
       cred.uid!=getuid()||getsid(cred.pid)!=c->boot||getpgid(cred.pid)!=tcgetpgrp(c->master)){
        close(fd);disable(c);return 0;
    }
    int pidfd=-1;socklen_t pid_size=sizeof(pidfd);
    if(getsockopt(fd,SOL_SOCKET,SO_PEERPIDFD,&pidfd,&pid_size)<0 || pid_size!=sizeof(pidfd)){
        close(fd);disable(c);return 0;
    }
    if(pidfd<0||tcgetattr(c->master,&c->at_claim)<0){if(pidfd>=0)close(pidfd);close(fd);disable(c);return 0;}
    c->peer=fd;c->pidfd=pidfd;c->peer_pid=cred.pid;c->peer_group=getpgid(cred.pid);
    c->destination=DISABLED;clear_local(c);c->handshake_deadline=ci_now()+CI_CONTROL_MS;
    return 0;
}
static void peer_exit(struct console *c)
{
    if(c->pidfd<0)return;
    struct pollfd p={c->pidfd,POLLIN,0};
    if(poll(&p,1,0)<=0||!(p.revents&POLLIN))return;
    if(!c->released||c->reply_pending||c->local_fault){disable(c);return;}
    struct termios restored;pid_t group=tcgetpgrp(c->master);
    /* The shell must regain foreground ownership; death alone never selects BOOT. */
    if(group!=c->boot||getpgid(c->boot)!=c->boot||getsid(c->boot)!=c->boot)return;
    if(tcgetattr(c->master,&restored)<0||!same_term(&restored,&c->at_claim)){disable(c);return;}
    if(flush_vt(c)<0){disable(c);return;}
    close(c->peer);close(c->pidfd);c->peer=c->pidfd=-1;
    c->epoch=c->reservation=0;c->claimed=c->released=0;
    c->destination=BOOT;clear_local(c);
}
static int pump(struct console *c)
{
    int boot_done=0,boot_result=1,output_eof=0;
    uint64_t drain_deadline=0;
    while(!stopping){
        uint64_t t=ci_now();if(t==UINT64_MAX)return -1;
        if(!boot_done){
            int status;pid_t exited=waitpid(c->boot,&status,WNOHANG);
            if(exited==c->boot){boot_done=1;boot_result=WIFEXITED(status)&&WEXITSTATUS(status)==0?0:-1;drain_deadline=t+CI_CONTROL_MS;c->destination=DISABLED;clear_local(c);}
            if(exited<0)return -1;
        }
        if(drain_deadline && t>=drain_deadline)return -1;
        if(boot_done && output_eof && !c->output.size)return boot_result;
        struct pollfd fds[]={{0,c->uart.size?0:POLLIN,0},
            {c->master,(short)((c->output.size||output_eof?0:POLLIN)|((c->uart.size||c->key.size)?POLLOUT:0)),0},
            {c->vt,(short)((c->destination!=DISABLED&&!c->key.size&&!c->data_pending)?POLLIN:0),0},
            {c->listen,POLLIN,0},{c->peer,POLLIN,0}};
        int rc=poll(fds,5,10);if(rc<0 && errno!=EINTR)return -1;
        /* Ownership controls precede any pending keyboard delivery. */
        if(fds[3].revents&POLLIN && accept_peer(c)<0)return -1;
        if(!c->local_fault)peer_step(c);
        peer_exit(c);
        int active=active_vt(c);if(active<0){disable(c);active=0;}
        if(active!=c->vt_active){clear_local(c);if(active&&flush_vt(c)<0)disable(c);c->vt_active=active;}
        if(fds[0].revents&POLLIN && queue_read(0,&c->uart,CI_CHUNK)<0)return -1;
        if(c->vt_active && c->destination!=DISABLED && fds[2].revents&POLLIN && queue_read(c->vt,&c->key,CI_CHUNK)<0)disable(c);
        if(c->destination==RELAY && !c->reply_pending && !c->data_pending && c->key.size){
            c->data=(struct ci_packet){.magic=CI_MAGIC,.version=CI_VERSION,.op=CI_DATA,
                .epoch=c->epoch,.reservation=c->reservation,.size=(uint32_t)c->key.size};
            memcpy(c->data.data,c->key.bytes,c->key.size);c->data_pending=1;c->key.size=c->key.done=0;
        }
        if(c->destination==RELAY && c->vt_active && !c->reply_pending && c->data_pending){
            int n=ci_send(c->peer,&c->data);if(n<0)disable(c);else if(n)c->data_pending=0;
        }
        if(fds[1].revents&POLLOUT){
            /* Finish partial chunks before switching producers; UART otherwise first. */
            if(c->destination==BOOT && c->vt_active && c->key.done){if(queue_write(c->master,&c->key)<0)return -1;}
            else if(c->uart.size && (c->uart.done||!c->key.size||!(c->input_turn++&1))){if(queue_write(c->master,&c->uart)<0)return -1;}
            else if(c->destination==BOOT && c->vt_active && queue_write(c->master,&c->key)<0)return -1;
        }
        if(!output_eof && !c->output.size && fds[1].revents&(POLLIN|POLLHUP)){
            /* PTY EIO/HUP may precede waitpid's exit notification. Preserve
             * the exit-status proof rather than treating that ordering as a
             * successful shell exit or an immediate transport failure. */
            ssize_t n=read(c->master,c->output.bytes,sizeof(c->output.bytes));
            if(n>0){c->output.size=(size_t)n;c->output.done=0;}
            else if(!n || (n<0&&errno==EIO)){
                output_eof=1;if(!drain_deadline)drain_deadline=t+CI_CONTROL_MS;
            }else if(errno!=EAGAIN&&errno!=EINTR)return -1;
            c->display_done=0;
        }
        if(c->output.size){
            /* Two independent cursors: never duplicate either output after EAGAIN. */
            if(c->output.done<c->output.size){
                ssize_t n=write(1,c->output.bytes+c->output.done,c->output.size-c->output.done);
                if(n>0)c->output.done+=(size_t)n;else if(n==0||(errno!=EAGAIN&&errno!=EINTR))return -1;
            }
            if(c->display_done<c->output.size){
                ssize_t n=write(c->display,c->output.bytes+c->display_done,c->output.size-c->display_done);
                if(n>0)c->display_done+=(size_t)n;else if(n==0||(errno!=EAGAIN&&errno!=EINTR))return -1;
            }
            if(c->output.done==c->output.size&&c->display_done==c->output.size)c->output.size=c->output.done=0;
        }
    }
    return -1;
}

int main(int argc,char **argv)
{
    const char *directory="/run/n2l-console",*socket_path=CI_SOCKET;
    char *const normal_argv[]={"/bin/sh","-l",NULL};char **shell=(char **)normal_argv;
    struct console c={.master=-1,.vt=-1,.display=-1,.listen=-1,.peer=-1,.pidfd=-1,.boot=-1,.destination=BOOT};
    int result=1,uart_set=0,vt_set=0,uart_flags=-1,stdout_flags=-1,owns_path=0;
    struct termios uart_saved,vt_saved;
#ifdef N2L_CONSOLE_HOST_TEST
    if(argc<6)return 2;
    directory=argv[1];socket_path=argv[2];c.vt=atoi(argv[3]);c.display=atoi(argv[4]);shell=argv+5;
#else
    if(argc!=1)return 2;
    (void)argv;
#endif
    /* EEXIST means uncertain ownership. Never unlink, fallback or spawn a shell. */
    if(mkdir(directory,0700)<0)goto done;
    owns_path=1;
    struct sockaddr_un addr={.sun_family=AF_UNIX};
    if(strlen(socket_path)>=sizeof(addr.sun_path))goto done;
    strcpy(addr.sun_path,socket_path);
    c.listen=socket(AF_UNIX,SOCK_SEQPACKET|SOCK_CLOEXEC|SOCK_NONBLOCK,0);
    if(c.listen<0||bind(c.listen,(struct sockaddr*)&addr,sizeof(addr))<0||chmod(socket_path,0600)<0||listen(c.listen,1)<0)goto done;
#ifndef N2L_CONSOLE_HOST_TEST
    c.vt=open("/dev/tty1",O_RDONLY|O_NOCTTY|O_NONBLOCK|O_CLOEXEC);
    c.display=open("/dev/tty1",O_WRONLY|O_NOCTTY|O_NONBLOCK|O_CLOEXEC);
    int mode;
    if(c.vt<0||c.display<0||ioctl(c.vt,KDGKBMODE,&mode)<0||(mode!=K_XLATE&&mode!=K_UNICODE))goto done;
#endif
    if(tcgetattr(0,&uart_saved)<0||tcgetattr(c.vt,&vt_saved)<0)goto done;
    uart_flags=fcntl(0,F_GETFL);stdout_flags=fcntl(1,F_GETFL);
    if(uart_flags<0||stdout_flags<0)goto done;
    struct termios raw=uart_saved;cfmakeraw(&raw);
    if(tcsetattr(0,TCSANOW,&raw)<0)goto done;
    uart_set=1;
    /* O_NONBLOCK supplies bounded reads; VMIN=1 makes an emptied stale
     * readiness notification EAGAIN, not a zero-length pseudo-EOF. */
    raw=vt_saved;raw.c_iflag=0;raw.c_lflag=0;raw.c_cc[VMIN]=1;raw.c_cc[VTIME]=0;
    if(tcsetattr(c.vt,TCSANOW,&raw)<0)goto done;
    vt_set=1;
    if(nonblock(0)<0||nonblock(1)<0||nonblock(c.vt)<0||nonblock(c.display)<0||flush_vt(&c)<0)goto done;
    c.master=posix_openpt(O_RDWR|O_NOCTTY|O_NONBLOCK|O_CLOEXEC);
    if(c.master<0||grantpt(c.master)<0||unlockpt(c.master)<0)goto done;
    int slave=ioctl(c.master,TIOCGPTPEER,O_RDWR|O_NOCTTY|O_CLOEXEC);
    struct winsize size={30,80,0,0};
    if(slave<0||tcsetattr(slave,TCSANOW,&uart_saved)<0||ioctl(slave,TIOCSWINSZ,&size)<0){if(slave>=0)close(slave);goto done;}
    if(prctl(PR_SET_CHILD_SUBREAPER,1,0,0,0)<0){close(slave);goto done;}
    struct sigaction sa={0};sa.sa_handler=stop;sigemptyset(&sa.sa_mask);
    if(sigaction(SIGTERM,&sa,NULL)<0||sigaction(SIGINT,&sa,NULL)<0||signal(SIGPIPE,SIG_IGN)==SIG_ERR){close(slave);goto done;}
    c.boot=fork();
    if(c.boot==0){
        if(setsid()<0||ioctl(slave,TIOCSCTTY,0)<0) _exit(126);
        for(int fd=0;fd<3;fd++)if(dup2(slave,fd)<0)_exit(126);
        if(syscall(SYS_close_range,3,~0u,0)<0)_exit(126);
        if(setenv("N2L_CONSOLE_INPUT",socket_path,1)<0||
           setenv("N2L_CONSOLE_CONTRACT","persistent-v1",1)<0||setenv("TERM","linux",1)<0)_exit(126);
        signal(SIGINT,SIG_DFL);signal(SIGTERM,SIG_DFL);signal(SIGPIPE,SIG_DFL);
        execvp(shell[0],shell);_exit(127);
    }
    close(slave);if(c.boot<0)goto done;
    c.vt_active=active_vt(&c);if(c.vt_active<0)goto done;
    result=pump(&c)==0?0:1;
done:
    if(stopping)c.local_fault=1; /* Interrupted ownership cannot be restarted implicitly. */
    if(vt_set&&tcsetattr(c.vt,TCSANOW,&vt_saved)<0){result=1;c.local_fault=1;}
    if(uart_set&&tcsetattr(0,TCSANOW,&uart_saved)<0){result=1;c.local_fault=1;}
    if(uart_flags>=0&&fcntl(0,F_SETFL,uart_flags)<0){result=1;c.local_fault=1;}
    if(stdout_flags>=0&&fcntl(1,F_SETFL,stdout_flags)<0){result=1;c.local_fault=1;}
    if(c.peer>=0)close(c.peer);
    if(c.pidfd>=0)close(c.pidfd);
    if(c.master>=0)close(c.master);
    if(c.listen>=0)close(c.listen);
    /* Live/unreaped descendants or local uncertainty retain stale marker. */
    int status;pid_t left=waitpid(-1,&status,WNOHANG);
    if(owns_path && !c.local_fault && c.peer<0 && left<0 && errno==ECHILD){
        if(unlink(socket_path)<0&&errno!=ENOENT)result=1;
        if(rmdir(directory)<0)result=1;
    }
    return c.local_fault?1:result;
}

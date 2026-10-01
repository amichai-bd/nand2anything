/* A reservation owns R -> C/descendants, while file W remains G's other child.
 * R has no UART/VGA descriptors. Optional PTY slave exists only until C forks. */
#include "service.h"
#include "fd_close.h"
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <signal.h>
#include <string.h>
#include <sys/prctl.h>
#include <sys/ioctl.h>
#include <termios.h>
#include <sys/syscall.h>
#include <sys/wait.h>
#include <unistd.h>
struct child_record { uint32_t magic,kind; int32_t code,signal; };
_Static_assert(sizeof(struct child_record)==16,"bounded reaper record");
enum { CHILD_MAGIC=0x103c11du, CHILD_EXIT=1, CHILD_FAMILY, CHILD_ERROR };
static int error(int e){errno=e;return -1;}
static void shut(int*fd){if(*fd>=0){close(*fd);*fd=-1;}}
static int nonblock(int fd){int flags=fcntl(fd,F_GETFL);return flags<0?-1:fcntl(fd,F_SETFL,flags|O_NONBLOCK);}

static void exec_error(int fd,int e){(void)!write(fd,&e,sizeof(e));_exit(127);}
static void report(unsigned kind,int code,int signal){
    struct child_record record={CHILD_MAGIC,kind,code,signal};
    size_t used=0;while(used<sizeof(record)){
        ssize_t n=write(6,(char*)&record+used,sizeof(record)-used);
        if(n>0)used+=(size_t)n;else if(n<0&&errno==EINTR)continue;else _exit(125);
    }
}
static void keep_reaper(int sig){(void)sig;}
static void reservation_reaper(struct wb*s,int input,int output,int execfd,int status,int pty){
    int a=fcntl(input,F_DUPFD_CLOEXEC,16),b=fcntl(output,F_DUPFD_CLOEXEC,16);
    int c=fcntl(execfd,F_DUPFD_CLOEXEC,16),d=fcntl(status,F_DUPFD_CLOEXEC,16);
    if(a<0||b<0||c<0||d<0)exec_error(execfd,errno);
    if(dup3(a,3,O_CLOEXEC)<0||dup3(b,4,O_CLOEXEC)<0||dup3(c,5,O_CLOEXEC)<0||dup3(d,6,O_CLOEXEC)<0)exec_error(c,errno);
    close(0);close(1);close(2);
    if(wb_close_from(7)<0||setsid()<0||prctl(PR_SET_CHILD_SUBREAPER,1,0,0,0)<0)exec_error(5,errno);
    /* Explicit group SIGTERM leaves R alive to produce family proof. C's caught
     * dispositions reset at exec. No normal-exit signal or automatic escalation. */
    struct sigaction action={0};action.sa_handler=keep_reaper;sigemptyset(&action.sa_mask);
    if(sigaction(SIGTERM,&action,NULL)<0)exec_error(5,errno);
    if(pty){
        /* R owns the session. Terminal signals must reach C without killing R;
         * caught dispositions revert to defaults when C executes. */
        if(sigaction(SIGINT,&action,NULL)<0||sigaction(SIGQUIT,&action,NULL)<0||
           sigaction(SIGTSTP,&action,NULL)<0||ioctl(3,TIOCSCTTY,0)<0||
           tcsetpgrp(3,getpgrp())<0)exec_error(5,errno);
    }
    pid_t child=fork();
    if(child<0){int e=errno;report(CHILD_ERROR,e,0);exec_error(5,e);}
    if(!child){
        if(dup2(3,0)<0||dup2(4,1)<0||dup2(4,2)<0)exec_error(5,errno);
        if(dup3(5,3,O_CLOEXEC)<0)exec_error(5,errno);
        if(wb_close_from(4)<0||chdir(s->cwd)<0)exec_error(3,errno);
        extern char**environ;char *terminal_env[129];char **env=environ;
        if(pty){unsigned used=0;
            for(unsigned i=0;environ[i];i++)if(strncmp(environ[i],"TERM=",5)){
                if(used>=127)exec_error(3,E2BIG);
                terminal_env[used++]=environ[i];
            }
            terminal_env[used++]="TERM=linux";terminal_env[used]=NULL;env=terminal_env;
        }
        execve(s->argv[0],s->argv,env);exec_error(3,errno);
    }
    close(3);close(4);close(5); /* R must not keep child output/exec fds open. */
    int status_code;pid_t got;
    do{got=waitpid(child,&status_code,0);}while(got<0&&errno==EINTR);
    if(got!=child){report(CHILD_ERROR,errno,0);_exit(125);}
    if(WIFEXITED(status_code))report(CHILD_EXIT,WEXITSTATUS(status_code),0);
    else if(WIFSIGNALED(status_code))report(CHILD_EXIT,-1,WTERMSIG(status_code));
    else{report(CHILD_ERROR,EPROTO,0);_exit(125);}
    /* Blocking is confined to R. Every surviving/escaped descendant keeps R
     * alive; ECHILD is scoped to this reservation, excluding file worker W. */
    for(;;){got=waitpid(-1,&status_code,0);if(got>0)continue;if(got<0&&errno==EINTR)continue;
        if(got<0&&errno==ECHILD)break;
        report(CHILD_ERROR,errno,0);_exit(125);
    }
    report(CHILD_FAMILY,0,0);close(6);_exit(0);
}
static int launch(struct wb*s,int pty){
    if(s->child_state!=WB_RESERVED)return error(EBUSY);
    int in[2],out[2],execfd[2],status[2];int*fds[]={in,out,execfd,status};unsigned made=0;
    for(;made<4;made++)if(pipe2(fds[made],O_CLOEXEC)<0)break;
    if(made<4){int e=errno;while(made){made--;close(fds[made][0]);close(fds[made][1]);}return error(e);}
    if(nonblock(in[1])<0||nonblock(out[0])<0||nonblock(execfd[0])<0||nonblock(status[0])<0){int e=errno;for(unsigned i=0;i<4;i++){close(fds[i][0]);close(fds[i][1]);}return error(e);}
    if(pty){
        int master=open("/dev/ptmx",O_RDWR|O_NOCTTY|O_NONBLOCK|O_CLOEXEC),slave=-1,copy=-1;
        int unlock=0;
        if(master>=0 && ioctl(master,TIOCSPTLCK,&unlock)==0)
            slave=ioctl(master,TIOCGPTPEER,O_RDWR|O_NOCTTY|O_CLOEXEC);
        struct termios t;struct winsize size={30,80,0,0};
        if(slave>=0 && tcgetattr(slave,&t)==0){
            t.c_iflag=ICRNL|IXON;t.c_oflag=OPOST|ONLCR;
            t.c_lflag=ISIG|ICANON|ECHO|ECHOE|ECHOK|IEXTEN;
            t.c_cc[VINTR]=3;t.c_cc[VQUIT]=28;t.c_cc[VERASE]=127;t.c_cc[VKILL]=21;
            t.c_cc[VEOF]=4;t.c_cc[VTIME]=0;t.c_cc[VMIN]=1;
            t.c_cc[VSTART]=17;t.c_cc[VSTOP]=19;t.c_cc[VSUSP]=26;
            if(tcsetattr(slave,TCSANOW,&t)==0 && ioctl(slave,TIOCSWINSZ,&size)==0)
                copy=fcntl(master,F_DUPFD_CLOEXEC,3);
        }
        if(copy<0){int e=errno;if(master>=0)close(master);if(slave>=0)close(slave);
            for(unsigned i=0;i<4;i++){close(fds[i][0]);close(fds[i][1]);}return error(e);}
        close(in[0]);close(in[1]);close(out[0]);close(out[1]);
        in[0]=slave;in[1]=copy;out[0]=master;out[1]=slave;
    }
    pid_t r=fork();if(!r)reservation_reaper(s,in[0],out[1],execfd[1],status[1],pty);
    int saved=errno;close(in[0]);if(!pty)close(out[1]);close(execfd[1]);close(status[1]);
    if(r<0){close(in[1]);close(out[0]);close(execfd[0]);close(status[0]);return error(saved);}
    s->child=r;s->input=in[1];s->output=out[0];s->exec_pipe=execfd[0];s->reaper_pipe=status[0];
    s->pty=pty;s->child_state=WB_RUNNING;s->family_proven=s->reaper_exited=s->reaper_ok=0;s->reaper_received=0;
    return 0;
}
int wb_launch(struct wb*s){return launch(s,0);}
int wb_launch_pty(struct wb*s){return launch(s,1);}
ssize_t wb_input_write(struct wb*s,uint64_t session,uint32_t reservation,const void*data,size_t size){
    if(session!=s->session||reservation!=s->reservation)return error(ESTALE);
    if(s->child_state!=WB_RUNNING||s->input<0||s->cleanup!=WB_CLEAN_NONE)return error(EBUSY);
    if(!data||!size||size>WB_CHUNK)return error(EINVAL);
    /* One nonblocking attempt; caller retains only the unwritten suffix.
     * No local queue, automatic retry, or terminal input injection. */
    return write(s->input,data,size);
}
void wb_child_reaped(struct wb*s,int status){
    s->reaper_exited=1;s->reaper_ok=WIFEXITED(status)&&WEXITSTATUS(status)==0;
    if(!s->reaper_ok)s->child_state=WB_CHILD_UNKNOWN;
}
void wb_child_poll(struct wb*s){
    if(s->reaper_pipe>=0){
        ssize_t n=read(s->reaper_pipe,s->reaper_record+s->reaper_received,sizeof(s->reaper_record)-s->reaper_received);
        if(n>0){s->reaper_received+=(size_t)n;if(s->reaper_received==sizeof(s->reaper_record)){
            struct child_record r;memcpy(&r,s->reaper_record,sizeof(r));s->reaper_received=0;
            if(r.magic!=CHILD_MAGIC)s->child_state=WB_CHILD_UNKNOWN;
            else if(r.kind==CHILD_EXIT && s->child_state==WB_RUNNING &&
                ((r.code>=0&&r.code<=255&&!r.signal)||(r.code==-1&&r.signal>0&&r.signal<=64))){
                s->exit_code=r.code;s->exit_signal=r.signal?r.signal:-1;s->child_state=WB_EXITED;
            }else if(r.kind==CHILD_FAMILY && s->child_state==WB_EXITED && !s->family_proven && !r.code && !r.signal)s->family_proven=1;
            else {s->child_state=WB_CHILD_UNKNOWN;if(r.kind==CHILD_ERROR)s->exec_error=r.code;}
        }}else if(n==0){shut(&s->reaper_pipe);if(s->reaper_received||!s->family_proven)s->child_state=WB_CHILD_UNKNOWN;}
        else if(errno!=EAGAIN&&errno!=EINTR){s->child_state=WB_CHILD_UNKNOWN;shut(&s->reaper_pipe);}
    }
    if(s->child && !s->reaper_exited){
        siginfo_t info={0};if(waitid(P_PID,(id_t)s->child,&info,WEXITED|WNOHANG|WNOWAIT)==0 && info.si_pid){
            s->reaper_exited=1;s->reaper_ok=info.si_code==CLD_EXITED&&info.si_status==0;
            if(!s->reaper_ok)s->child_state=WB_CHILD_UNKNOWN;
        }
    }
}
int wb_exit_ready(const struct wb*s){return s->child_state==WB_EXITED && s->exec_pipe<0 && s->output_eof &&
    s->family_proven && s->reaper_exited && s->reaper_ok && s->reaper_pipe<0;}
int wb_child_exit_ack(struct wb*s,uint64_t session,uint32_t reservation){
    if(session!=s->session||reservation!=s->reservation)return error(ESTALE);
    if(!wb_exit_ready(s)||s->captured_size||s->cleanup!=WB_CLEAN_NONE)return error(EBUSY);
    int status;pid_t got=waitpid(s->child,&status,WNOHANG);if(got!=s->child)return error(ECHILD);
    if(!WIFEXITED(status)||WEXITSTATUS(status)){s->child_state=WB_CHILD_UNKNOWN;return error(EPROTO);}
    s->child=0;shut(&s->input);s->child_state=WB_IDLE;s->output_eof=0;
    s->exit_code=s->exit_signal=-1;s->exec_error=0;s->family_proven=s->reaper_exited=s->reaper_ok=0;
    return 0;
}
int wb_child_cleanup_request(struct wb*s,uint64_t session,uint32_t reservation){
    if(session!=s->session||reservation!=s->reservation)return error(ESTALE);
    if(!s->child || s->reaper_exited || s->child_state==WB_CHILD_UNKNOWN)return error(EBUSY);
    /* Leader R is retained, so this process-group identity cannot be recycled.
     * Escaped descendants/ignored SIGTERM remain incomplete. No hidden SIGKILL. */
    return kill(-s->child,SIGTERM);
}
int wb_output_peek(const struct wb*s,uint64_t session,uint32_t reservation,const char**data,size_t*size){
    if(session!=s->session||reservation!=s->reservation)return error(ESTALE);
    *data=s->captured;*size=s->captured_size>WB_CHUNK?WB_CHUNK:s->captured_size;return 0;
}
int wb_output_consume(struct wb*s,uint64_t session,uint32_t reservation,size_t size){
    if(session!=s->session||reservation!=s->reservation)return error(ESTALE);
    if(size>s->captured_size)return error(EINVAL);
    memmove(s->captured,s->captured+size,s->captured_size-size);s->captured_size-=size;s->captured[s->captured_size]=0;return 0;
}

int wb_reservation_cancel(struct wb*s,uint64_t session,uint32_t reservation){
    if(session!=s->session||reservation!=s->reservation)return error(ESTALE);
    if(s->child_state!=WB_RESERVED||s->child||s->input>=0||s->output>=0||s->exec_pipe>=0||s->reaper_pipe>=0||s->cleanup!=WB_CLEAN_NONE)return error(EBUSY);
    s->child_state=WB_IDLE;return 0;
}

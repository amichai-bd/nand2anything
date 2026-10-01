/* Actual host C/fork/exec fault fixtures. No UART/device/target execution. */
#include "service.h"
#include <errno.h>
#include <fcntl.h>
#include <signal.h>
#include <poll.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/prctl.h>
#include <sys/ioctl.h>
#include <termios.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>
#define CHECK(x) do { if(!(x)){fprintf(stderr,"FAIL line%d: %s errno=%d\n",__LINE__,#x,errno);exit(1);} } while(0)
void file_tests(const char *root);
void fd_close_tests(void);
#ifdef N2L_WORKBENCH_CHILD_TEST
void child_adapter_tests(const char *root,const char *self);
#endif
#ifdef N2L_WORKBENCH_WIRE_TEST
void wire_tests(const char *root);
#endif
static char self[4096],root[4096],file[4096];
static unsigned lease_count,input_count,video_count;
static uint64_t now(void){struct timespec t;CHECK(clock_gettime(CLOCK_MONOTONIC,&t)==0);return(uint64_t)t.tv_sec*1000u+(uint64_t)t.tv_nsec/1000000u;}
static void lease(void*p){(void)p;lease_count++;}
static void input(void*p){(void)p;input_count++;}
static void video(void*p){(void)p;video_count++;}
static void init(struct wb*s){struct wb_hooks h={lease,input,video,NULL};CHECK(wb_init(s,42,WB_CONTRACT,100,h)==0);CHECK(s->child_state==WB_IDLE);}
static void tick(struct wb*s){wb_tick(s);usleep(1000);}
static void cleaned(struct wb*s){
    wb_cleanup_start(s);uint64_t end=now()+1000;
    while(s->cleanup!=WB_CLEAN_COMPLETE && now()<end)tick(s);
    CHECK(s->cleanup==WB_CLEAN_COMPLETE);
}
static void wait_reply(struct wb*s){uint64_t end=now()+1000;while(s->worker_busy&&now()<end)tick(s);CHECK(!s->worker_busy);}
static void wait_exit(struct wb*s){uint64_t end=now()+1000;while(!wb_exit_ready(s)&&now()<end)tick(s);CHECK(wb_exit_ready(s));}
static int child_mode(int argc,char**argv){
    if(!strcmp(argv[1],"--pty")||!strcmp(argv[1],"--pty-signal")||!strcmp(argv[1],"--pty-block")){
        for(int fd=0;fd<3;fd++)CHECK(isatty(fd));
        CHECK(getsid(0)==getppid());CHECK(tcgetpgrp(0)==getpgrp());
        int tty=open("/dev/tty",O_RDWR|O_CLOEXEC);CHECK(tty>=0);close(tty);
        for(int fd=3;fd<256;fd++)CHECK(fcntl(fd,F_GETFD)<0&&errno==EBADF);
        struct winsize size;CHECK(ioctl(0,TIOCGWINSZ,&size)==0&&size.ws_row==30&&size.ws_col==80);
        CHECK(getenv("TERM")&&!strcmp(getenv("TERM"),"linux"));
        if(!strcmp(argv[1],"--pty-block")){
            struct termios t;CHECK(tcgetattr(0,&t)==0);cfmakeraw(&t);CHECK(tcsetattr(0,TCSANOW,&t)==0);
        }
        CHECK(write(1,"PTY-ready\n",10)==10);
        if(strcmp(argv[1],"--pty")){for(;;)pause();}
        char line[32];CHECK(read(0,line,sizeof(line))==6&&!memcmp(line,"hello\n",6));
        CHECK(write(1,"\033[31mPTY-output\033[0m\n",20)==20);return 37;
    }
    if(!strcmp(argv[1],"--probe")){
        CHECK(argc==5);CHECK(!strcmp(argv[2],"a;$(literal)"));CHECK(!strcmp(argv[3],""));
        struct sigaction action;CHECK(sigaction(SIGPIPE,NULL,&action)==0&&action.sa_handler==SIG_DFL);
        char cwd[4096];CHECK(getcwd(cwd,sizeof(cwd)));CHECK(!strcmp(cwd,argv[4]));
        for(int fd=3;fd<256;fd++)CHECK(fcntl(fd,F_GETFD)<0&&errno==EBADF);
        puts("literal argv/cwd/fds OK");return 23;
    }
    if(!strcmp(argv[1],"--fast"))return 23;
    if(!strcmp(argv[1],"--bulk")){
        char data[128];memset(data,'z',sizeof(data));for(unsigned i=0;i<128;i++)CHECK(write(1,data,sizeof(data))==(ssize_t)sizeof(data));return 31;
    }
    if(!strcmp(argv[1],"--signal")){raise(SIGTERM);return 99;}
    if(!strcmp(argv[1],"--pause")){for(;;)pause();}
    if(!strcmp(argv[1],"--desc")||!strcmp(argv[1],"--escape")){
        int ready[2];CHECK(pipe(ready)==0);pid_t d=fork();CHECK(d>=0);
        if(!d){close(ready[0]);if(!strcmp(argv[1],"--escape"))CHECK(setsid()>0);CHECK(write(ready[1],"x",1)==1);close(ready[1]);for(;;)pause();}
        close(ready[1]);char ch;CHECK(read(ready[0],&ch,1)==1);close(ready[0]);
        printf("desc:%ld\n",(long)d);fflush(stdout);return 17;
    }
    return 98;
}
static void pty_tests(void){
    struct wb s;init(&s);char pty_file[4096];CHECK(snprintf(pty_file,sizeof(pty_file),"%s/pty-worker",root)<(int)sizeof(pty_file));CHECK(wb_worker_start(&s,pty_file)==0);pid_t w=s.worker;
    const char*args[]={self,"--pty",NULL};CHECK(wb_reserve(&s,1,args,root)==0);
    CHECK(wb_launch_pty(&s)==0);uint64_t end=now()+1000;
    while(!strstr(s.captured,"PTY-ready\r\n")&&now()<end)tick(&s);
    CHECK(strstr(s.captured,"PTY-ready\r\n"));
    CHECK(wb_input_write(&s,41,1,"x",1)<0&&errno==ESTALE);
    CHECK(wb_input_write(&s,42,1,"hello\n",6)==6);wait_exit(&s);
    CHECK(s.exit_code==37&&!s.exec_error&&strstr(s.captured,"hello\r\n"));
    CHECK(strstr(s.captured,"\033[31mPTY-output\033[0m\r\n"));
    CHECK(wb_child_exit_ack(&s,42,1)<0&&errno==EBUSY);
    CHECK(wb_output_consume(&s,42,1,s.captured_size)==0);CHECK(wb_child_exit_ack(&s,42,1)==0);
    CHECK(s.worker==w);CHECK(wb_worker_request(&s,WB_PROBE,NULL,0)==0);wait_reply(&s);CHECK(s.operation==WB_OK);
    puts("PASS real PTY controlling terminal/80x30/TERM/canonical echo/ANSI bytes/fd isolation/exact receipt and worker survival");
    const char*sig[]={self,"--pty-signal",NULL};CHECK(wb_reserve(&s,2,sig,root)==0);CHECK(wb_launch_pty(&s)==0);
    end=now()+1000;while(!strstr(s.captured,"PTY-ready")&&now()<end)tick(&s);CHECK(strstr(s.captured,"PTY-ready"));
    CHECK(wb_input_write(&s,42,2,"\003",1)==1);wait_exit(&s);CHECK(s.exit_signal==SIGINT&&s.reaper_ok);
    CHECK(wb_output_consume(&s,42,2,s.captured_size)==0);CHECK(wb_child_exit_ack(&s,42,2)==0);
    puts("PASS PTY Ctrl-C signals foreground child while reservation reaper proves family completion");
    const char*bulk[]={self,"--bulk",NULL};CHECK(wb_reserve(&s,3,bulk,root)==0);CHECK(wb_launch_pty(&s)==0);
    end=now()+1000;while(s.captured_size<sizeof(s.captured)-1&&now()<end)tick(&s);
    CHECK(s.captured_size==sizeof(s.captured)-1);size_t total=0;end=now()+1000;
    while((!wb_exit_ready(&s)||s.captured_size)&&now()<end){const char*data;size_t n;
        CHECK(wb_output_peek(&s,42,3,&data,&n)==0);for(size_t i=0;i<n;i++)CHECK(data[i]=='z');
        total+=n;CHECK(wb_output_consume(&s,42,3,n)==0);tick(&s);
    }
    CHECK(total==16384&&wb_exit_ready(&s));CHECK(wb_child_exit_ack(&s,42,3)==0);
    puts("PASS PTY bounded output backpressure delivers all16384 bytes before re-arm");
    const char*block[]={self,"--pty-block",NULL};CHECK(wb_reserve(&s,4,block,root)==0);CHECK(wb_launch_pty(&s)==0);
    end=now()+1000;while(!strstr(s.captured,"PTY-ready")&&now()<end)tick(&s);CHECK(strstr(s.captured,"PTY-ready"));
    char data[128];memset(data,'x',sizeof(data));int blocked=0;
    for(unsigned i=0;i<4096;i++){ssize_t n=wb_input_write(&s,42,4,data,sizeof(data));
        if(n<0){CHECK(errno==EAGAIN);blocked=1;break;}CHECK(n>0&&n<=128);
    }
    CHECK(blocked);CHECK(wb_child_cleanup_request(&s,42,4)==0);wait_exit(&s);
    CHECK(s.exit_signal==SIGTERM);CHECK(wb_output_consume(&s,42,4,s.captured_size)==0);
    CHECK(wb_child_exit_ack(&s,42,4)==0);cleaned(&s);
    puts("PASS PTY input backpressure reports EAGAIN without blocking or replay; explicit child cleanup");
    init(&s);const char*missing[]={"/definitely/missing/pty-child",NULL};CHECK(wb_reserve(&s,1,missing,root)==0);
    CHECK(wb_launch_pty(&s)==0);wait_exit(&s);CHECK(s.exec_error==ENOENT&&s.exit_code==127);cleaned(&s);
    puts("PASS PTY exec errno and slave-close EIO remain distinct from successful exit");
    init(&s);const char*desc[]={self,"--escape",NULL};CHECK(wb_reserve(&s,1,desc,root)==0);CHECK(wb_launch_pty(&s)==0);
    end=now()+1000;while((s.child_state!=WB_EXITED||!strstr(s.captured,"desc:"))&&now()<end)tick(&s);
    CHECK(s.child_state==WB_EXITED&&!s.family_proven);char*line=strstr(s.captured,"desc:");CHECK(line);
    pid_t d=(pid_t)strtol(line+5,NULL,10);CHECK(d>0&&kill(d,0)==0&&!wb_exit_ready(&s));
    CHECK(wb_child_exit_ack(&s,42,1)<0);CHECK(kill(d,SIGTERM)==0);wait_exit(&s);
    CHECK(wb_output_consume(&s,42,1,s.captured_size)==0);CHECK(wb_child_exit_ack(&s,42,1)==0);cleaned(&s);
    puts("PASS PTY escaped descendant survives normal exit and blocks receipt until reservation ECHILD proof");
    init(&s);CHECK(wb_reserve(&s,1,sig,root)==0);CHECK(wb_launch_pty(&s)==0);
    end=now()+1000;while(!strstr(s.captured,"PTY-ready")&&now()<end)tick(&s);CHECK(strstr(s.captured,"PTY-ready"));
    CHECK(kill(s.child,SIGKILL)==0);end=now()+1000;
    while(s.child_state!=WB_CHILD_UNKNOWN&&now()<end)tick(&s);
    CHECK(s.child_state==WB_CHILD_UNKNOWN&&!wb_exit_ready(&s));CHECK(wb_child_exit_ack(&s,42,1)<0);cleaned(&s);
    puts("PASS PTY reaper death retains UNKNOWN and forbids re-arm without family proof");
}
static uint64_t fake_time, crossing_time;
static uint64_t fake_clock(void){return fake_time;}
static void cross_clock(void){fake_time=crossing_time;}
static void cross_hook(void*p){(void)p;cross_clock();}
static void force_worker_reap(struct wb*s){
    CHECK(s->worker>0);CHECK(kill(s->worker,SIGKILL)==0);
    siginfo_t info={0};CHECK(waitid(P_PID,(id_t)s->worker,&info,WEXITED|WNOWAIT)==0);
    CHECK(info.si_pid==s->worker);wb_test_before_reap=NULL;
}
static void deadline_tests(void){
    /* Exercise the actual admission function, with no dispatch or process I/O.
     * Synthetic nonzero worker is used only for wb_worker_request's live check. */
    static const char*const contracts[]={WB_CONTRACT,WB_HASH_CONTRACT,WB_DELETE_CONTRACT};
    {struct wb s;struct wb_hooks h={0};CHECK(wb_init(&s,42,WB_HASH_CONTRACT ";file-delete-v2",5000,h)<0&&errno==EINVAL);}
    for(unsigned profile=0;profile<3;profile++)for(unsigned op=WB_FILE_BEGIN;op<=WB_FILE_CANCEL;op++){
        struct wb s;struct wb_hooks h={0};
        CHECK(wb_init(&s,42,contracts[profile],5000,h)==0);
        s.worker=1;fake_time=1000;wb_test_clock=fake_clock;
        CHECK(wb_worker_request(&s,(enum wb_request)op,NULL,0)==0);
        unsigned heavy=op==WB_FILE_SEAL||op==WB_FILE_MODE||op==WB_FILE_PUBLISH||op==WB_FILE_CANCEL;
        CHECK(s.worker_deadline==1000+(profile&&heavy?55000:5000));
        CHECK(s.timeout_ms==5000); /* cleanup is not extended */
        fake_time=2000;
        CHECK(wb_worker_request(&s,(enum wb_request)op,NULL,0)<0&&errno==EBUSY);
        CHECK(s.worker_deadline==1000+(profile&&heavy?55000:5000));
        wb_test_clock=NULL;
    }
    for(unsigned op=WB_FILE_SEAL;op<=WB_FILE_CANCEL;op++){
        if(!wb_hash_request((enum wb_request)op))continue;
        for(unsigned offset=54999;offset<=55001;offset++){
            struct wb s;struct wb_hooks h={lease,input,video,NULL};
            CHECK(wb_init(&s,42,WB_HASH_CONTRACT,100,h)==0);
            CHECK(wb_worker_start(&s,file)==0);
            fake_time=1000;crossing_time=1000+offset;wb_test_clock=fake_clock;
            CHECK(wb_worker_request(&s,(enum wb_request)op,NULL,0)==0);
            CHECK(write(s.request_pipe,&s.outgoing,sizeof(s.outgoing))==(ssize_t)sizeof(s.outgoing));
            s.sent=sizeof(s.outgoing);
            struct pollfd ready={s.channel,POLLIN,0};CHECK(poll(&ready,1,1000)==1);
            wb_test_after_read=cross_clock;unsigned before=input_count;wb_tick(&s);
            CHECK(input_count==before+1);
            CHECK(offset<55000?s.operation!=WB_UNKNOWN:s.operation==WB_UNKNOWN);
            CHECK(s.worker_deadline==56000&&s.request_id==1);
            wb_test_clock=NULL;wb_test_after_read=NULL;cleaned(&s);
        }
    }
    puts("PASS hash55 ordinary5 admission matrix; fixed deadlines/read equality/no replay/input service");
    for(int hook=0;hook<2;hook++)for(unsigned offset=99;offset<=101;offset++){
        struct wb s;init(&s);CHECK(wb_worker_start(&s,file)==0);
        fake_time=1000;crossing_time=1000+offset;wb_test_clock=fake_clock;
        CHECK(wb_worker_request(&s,WB_PROBE,NULL,0)==0);
        /* Flush only the queued request; leave the complete reply for the gate. */
        CHECK(write(s.request_pipe,&s.outgoing,sizeof(s.outgoing))==(ssize_t)sizeof(s.outgoing));
        s.sent=sizeof(s.outgoing);
        struct pollfd ready={s.channel,POLLIN,0};CHECK(poll(&ready,1,1000)==1);
        if(hook)s.hooks.video=cross_hook;else wb_test_after_read=cross_clock;
        wb_tick(&s);
        CHECK(s.operation==(offset<100?WB_OK:WB_UNKNOWN));
        CHECK(s.request_id==1);
        if(offset>=100){
            CHECK(s.worker_stopping);
            CHECK(wb_worker_request(&s,WB_PROBE,NULL,0)<0&&errno==EBUSY);
        }
        wb_test_clock=NULL;wb_test_after_read=NULL;s.hooks.video=video;
        cleaned(&s);CHECK(s.operation==(offset<100?WB_OK:WB_UNKNOWN));
    }
    puts("PASS deterministic hook/read before/equal/after deadline; UNKNOWN, no replay");
    struct wb s;init(&s);CHECK(wb_worker_start(&s,file)==0);
    CHECK(wb_worker_request(&s,WB_STALL,NULL,0)==0);
    /* Stop between the targeted WNOHANG and catch-all reaper deterministically. */
    s.cleanup=WB_CLEAN_PENDING;s.cleanup_deadline=now()+1000;
    wb_test_before_reap=force_worker_reap;wb_tick(&s);
    CHECK(!s.worker&&!s.worker_busy&&s.channel==-1);
    CHECK(s.operation==WB_UNKNOWN&&s.cleanup==WB_CLEAN_COMPLETE);
    puts("PASS catch-all reaper clears worker identity/credit/fd and preserves UNKNOWN");
}
static void pause_worker(struct wb*s){
    CHECK(kill(s->worker,SIGSTOP)==0);int status;
    CHECK(waitpid(s->worker,&status,WUNTRACED)==s->worker&&WIFSTOPPED(status));
}
static void pipe_tests(void){
    struct wb s;
    /* Force real short reads/writes at BOTH endpoints, across multiple ticks. */
    wb_test_io_limit=7;init(&s);s.timeout_ms=1000;
    CHECK(wb_worker_start(&s,file)==0);
    CHECK(wb_worker_request(&s,WB_PROBE,NULL,0)==0);
    tick(&s);CHECK(s.sent==7&&s.worker_busy);
    CHECK(wb_worker_request(&s,WB_PROBE,NULL,0)<0&&errno==EBUSY);
    wait_reply(&s);CHECK(s.operation==WB_OK&&s.received==sizeof(s.reply));
    cleaned(&s);wb_test_io_limit=0;
    puts("PASS pipe short writes/reads accumulate fixed records at both endpoints; one credit");

    for(int partial=0;partial<2;partial++){
        init(&s);CHECK(wb_worker_start(&s,file)==0);pause_worker(&s);
        int response[2];CHECK(pipe2(response,O_CLOEXEC|O_NONBLOCK)==0);
        close(s.channel);s.channel=response[0];
        CHECK(wb_worker_request(&s,WB_PROBE,NULL,0)==0);s.sent=sizeof(s.outgoing);
        wb_tick(&s);CHECK(s.worker_busy&&s.received==0&&s.operation==WB_OP_IDLE); /* EAGAIN */
        if(partial){CHECK(write(response[1],&s.outgoing,11)==11);wb_tick(&s);CHECK(s.received==11&&s.worker_busy);}
        close(response[1]);wb_tick(&s);CHECK(s.operation==WB_UNKNOWN&&s.worker_stopping);
        CHECK(wb_worker_request(&s,WB_PROBE,NULL,0)<0&&errno==EBUSY);
        cleaned(&s);CHECK(s.operation==WB_UNKNOWN);
    }
    puts("PASS response EAGAIN and empty/partial EOF -> UNKNOWN without replay");

    init(&s);CHECK(wb_worker_start(&s,file)==0);pause_worker(&s);
    int request[2];CHECK(pipe2(request,O_CLOEXEC|O_NONBLOCK)==0);
    close(s.request_pipe);s.request_pipe=request[1];
    unsigned char fill[512]={0};ssize_t n;size_t filled=0;
    while((n=write(request[1],fill,sizeof(fill)))>0)filled+=(size_t)n;
    CHECK(errno==EAGAIN&&filled>0);
    CHECK(wb_worker_request(&s,WB_PROBE,NULL,0)==0);
    unsigned before=lease_count;wb_tick(&s);
    CHECK(s.sent==0&&s.worker_busy&&s.operation==WB_OP_IDLE&&lease_count==before+1);
    size_t drained=0;while((n=read(request[0],fill,sizeof(fill)))>0)drained+=(size_t)n;
    CHECK(errno==EAGAIN&&drained==filled);wb_tick(&s);
    CHECK(s.sent==sizeof(s.outgoing)&&s.worker_busy);
    struct wb_packet got;CHECK(read(request[0],&got,sizeof(got))==(ssize_t)sizeof(got));
    CHECK(got.id==1);CHECK(read(request[0],&got,sizeof(got))<0&&errno==EAGAIN);
    close(request[0]);cleaned(&s);CHECK(s.operation==WB_UNKNOWN);
    puts("PASS full request pipe backpressure resumes exactly once; hooks progress");

    init(&s);CHECK(wb_worker_start(&s,file)==0);pause_worker(&s);
    CHECK(pipe2(request,O_CLOEXEC|O_NONBLOCK)==0);close(s.request_pipe);s.request_pipe=request[1];close(request[0]);
    CHECK(wb_worker_request(&s,WB_PROBE,NULL,0)==0);wb_tick(&s);
    CHECK(s.operation==WB_UNKNOWN&&s.worker_stopping);cleaned(&s);
    puts("PASS broken request pipe handled without guardian SIGPIPE death");

    init(&s);CHECK(wb_worker_start(&s,file)==0);
    CHECK(wb_worker_request(&s,WB_WRITE,"x",1)==0);
    CHECK(write(s.request_pipe,&s.outgoing,11)==11);close(s.request_pipe);s.request_pipe=-1;
    s.sent=sizeof(s.outgoing); /* worker sees truncated request then EOF */
    uint64_t end=now()+1000;while(s.worker&&now()<end)tick(&s);
    CHECK(!s.worker&&s.operation==WB_UNKNOWN);cleaned(&s);
    CHECK(access(file,F_OK)<0&&errno==ENOENT);
    puts("PASS worker rejects partial request EOF without executing it");
}
static void worker_tests(void){
    struct wb s;init(&s);CHECK(wb_worker_start(&s,file)==0);
    CHECK(wb_worker_start(&s,file)<0&&errno==EBUSY);
    CHECK(wb_worker_request(&s,WB_PROBE,NULL,0)==0);wait_reply(&s);
    CHECK(s.operation==WB_OK&&s.reply.error==0);
    const unsigned char binary[]={0,255,1,10,0,42};
    CHECK(wb_worker_request(&s,WB_WRITE,binary,sizeof(binary))==0);
    CHECK(wb_worker_request(&s,WB_WRITE,binary,sizeof(binary))<0&&errno==EBUSY);
    wait_reply(&s);CHECK(s.operation==WB_OK&&s.reply.count==(int)sizeof(binary));
    int fd=open(file,O_RDONLY);CHECK(fd>=0);unsigned char got[sizeof(binary)];CHECK(read(fd,got,sizeof(got))==(ssize_t)sizeof(got));close(fd);CHECK(!memcmp(got,binary,sizeof(got)));
    unsigned before=lease_count;CHECK(wb_worker_request(&s,WB_STALL,NULL,0)==0);
    uint64_t end=now()+1000;while(s.worker&&now()<end)tick(&s);
    CHECK(!s.worker&&s.operation==WB_UNKNOWN);CHECK(lease_count>before+5);
    CHECK(lease_count==input_count&&lease_count==video_count);
    cleaned(&s);CHECK(s.operation==WB_UNKNOWN);puts("PASS worker fd/credit/binary/stall/deadline and independent cleanup");

    init(&s);CHECK(wb_worker_start(&s,file)==0);CHECK(wb_worker_request(&s,WB_STALL,NULL,0)==0);
    wb_worker_cancel(&s);cleaned(&s);CHECK(s.operation==WB_UNKNOWN);puts("PASS explicit worker cancellation");
    init(&s);CHECK(wb_worker_start(&s,file)==0);CHECK(wb_worker_request(&s,WB_STALL,NULL,0)==0);
    CHECK(kill(s.worker,SIGKILL)==0);end=now()+1000;while(s.worker&&now()<end)tick(&s);
    CHECK(!s.worker&&s.operation==WB_UNKNOWN);cleaned(&s);puts("PASS actual worker death");
    init(&s);CHECK(wb_worker_start(&s,file)==0);CHECK(wb_worker_request(&s,WB_PROBE,NULL,0)==0);
    CHECK(write(s.request_pipe,&s.outgoing,sizeof(s.outgoing))==(ssize_t)sizeof(s.outgoing));s.sent=sizeof(s.outgoing);
    usleep(130000);tick(&s);CHECK(s.operation==WB_UNKNOWN);cleaned(&s);puts("PASS late queued reply cannot extend deadline");
}
static void child_tests(void){
    struct wb s;init(&s);const char*args[]={self,"--probe","a;$(literal)","",root,NULL};
    CHECK(wb_reserve(&s,1,args,root)==0);CHECK(wb_reserve(&s,2,args,root)<0&&errno==EBUSY);
    CHECK(wb_launch(&s)==0);wait_exit(&s);CHECK(s.exit_code==23&&s.exit_signal==-1&&!s.exec_error);
    CHECK(strstr(s.captured,"literal argv/cwd/fds OK"));CHECK(wb_reserve(&s,2,args,root)<0);
    cleaned(&s);puts("PASS exclusive idle reservation/literal exec/fd closure/status");
    init(&s);const char*missing[]={"/nonexistent-n2l103-executable",NULL};
    CHECK(wb_reserve(&s,1,missing,root)==0);CHECK(wb_launch(&s)==0);wait_exit(&s);
    CHECK(s.exec_error==ENOENT&&s.exit_code==127&&s.exit_signal==-1);cleaned(&s);puts("PASS exec errno distinct from exit127");
    init(&s);const char*sig[]={self,"--signal",NULL};CHECK(wb_reserve(&s,1,sig,root)==0);CHECK(wb_launch(&s)==0);wait_exit(&s);
    CHECK(s.exit_signal==SIGTERM&&s.exit_code==-1);cleaned(&s);puts("PASS actual child signal death");
    for(int escape=0;escape<2;escape++){
        init(&s);const char*desc[]={self,escape?"--escape":"--desc",NULL};CHECK(wb_reserve(&s,1,desc,root)==0);CHECK(wb_launch(&s)==0);
        uint64_t end=now()+1000;while((s.child_state!=WB_EXITED||!strstr(s.captured,"desc:"))&&now()<end)tick(&s);
        CHECK(s.child_state==WB_EXITED&&s.exit_code==17);CHECK(!s.output_eof);
        char*line=strstr(s.captured,"desc:");CHECK(line);pid_t d=(pid_t)strtol(line+5,NULL,10);CHECK(d>0);
        wb_cleanup_start(&s);
        if(escape){
            end=now()+1000;while(s.cleanup==WB_CLEAN_PENDING&&now()<end)tick(&s);
            CHECK(s.cleanup==WB_CLEAN_INCOMPLETE);CHECK(getpgid(d)==d);CHECK(kill(d,SIGKILL)==0);
            cleaned(&s);puts("PASS escaped surviving descendant blocks cleanup, owned fixture teardown");
        }else{cleaned(&s);puts("PASS child exit does not hide descendant-held output; group reaped");}
    }
}
static void reusable_child(void){
    struct wb s;init(&s);CHECK(wb_worker_start(&s,file)==0);pid_t worker=s.worker;
    for(unsigned id=1;id<=2;id++){
        const char*args[]={self,"--probe","a;$(literal)","",root,NULL};
        CHECK(wb_reserve(&s,id,args,root)==0);CHECK(wb_launch(&s)==0);
        CHECK(wb_child_exit_ack(&s,42,id)<0&&errno==EBUSY);wait_exit(&s);
        CHECK(s.exit_code==23&&s.family_proven&&s.worker==worker);
        CHECK(wb_child_exit_ack(&s,43,id)<0&&errno==ESTALE);
        CHECK(wb_child_exit_ack(&s,42,id)<0&&errno==EBUSY); /* buffered output unconsumed */
        const char*data;size_t count;CHECK(wb_output_peek(&s,42,id,&data,&count)==0);
        CHECK(count&&strstr(data,"literal argv/cwd/fds OK"));CHECK(wb_output_consume(&s,42,id,count)==0);
        CHECK(wb_child_exit_ack(&s,42,id)==0&&s.child_state==WB_IDLE&&s.worker==worker);
        CHECK(wb_child_exit_ack(&s,42,id)<0&&errno==EBUSY);
        CHECK(wb_worker_request(&s,WB_PROBE,NULL,0)==0);wait_reply(&s);CHECK(s.operation==WB_OK);
    }
    const char*bulk[]={self,"--bulk",NULL};CHECK(wb_reserve(&s,3,bulk,root)==0);CHECK(wb_launch(&s)==0);
    uint64_t end=now()+1000;while(s.captured_size<sizeof(s.captured)-1&&now()<end)tick(&s);
    CHECK(s.captured_size==sizeof(s.captured)-1&&s.operation!=WB_FAILED);
    size_t total=0;end=now()+2000;
    while((!wb_exit_ready(&s)||s.captured_size)&&now()<end){
        const char*data;size_t count;CHECK(wb_output_peek(&s,42,3,&data,&count)==0);
        for(size_t i=0;i<count;i++)CHECK(data[i]=='z');
        total+=count;
        CHECK(wb_output_consume(&s,42,3,count)==0);tick(&s);
    }
    CHECK(total==16384&&s.exit_code==31&&wb_exit_ready(&s));CHECK(wb_child_exit_ack(&s,42,3)==0);
    cleaned(&s);puts("PASS repeated reservation re-arm retains file worker; output backpressure preserves16384 bytes");

    init(&s);const char*desc[]={self,"--escape",NULL};CHECK(wb_reserve(&s,1,desc,root)==0);CHECK(wb_launch(&s)==0);
    end=now()+1000;while((s.child_state!=WB_EXITED||!strstr(s.captured,"desc:"))&&now()<end)tick(&s);
    CHECK(s.child_state==WB_EXITED&&!s.family_proven);pid_t d=(pid_t)strtol(strstr(s.captured,"desc:")+5,NULL,10);
    CHECK(d>0&&kill(d,0)==0);CHECK(wb_child_exit_ack(&s,42,1)<0&&errno==EBUSY);
    CHECK(wb_child_cleanup_request(&s,42,1)==0);tick(&s);CHECK(kill(d,0)==0); /* escaped descendant not falsely claimed gone */
    CHECK(kill(d,SIGKILL)==0);wait_exit(&s);CHECK(s.family_proven);
    CHECK(wb_output_consume(&s,42,1,s.captured_size)==0);CHECK(wb_child_exit_ack(&s,42,1)==0);cleaned(&s);
    puts("PASS escaped descendant keeps slot occupied until actual family ECHILD, no automatic kill");

    init(&s);const char*pause_args[]={self,"--pause",NULL};CHECK(wb_reserve(&s,1,pause_args,root)==0);CHECK(wb_launch(&s)==0);
    CHECK(kill(s.child,SIGKILL)==0);end=now()+1000;while(s.child_state!=WB_CHILD_UNKNOWN&&now()<end)tick(&s);
    CHECK(s.child_state==WB_CHILD_UNKNOWN&&!s.family_proven);CHECK(wb_child_exit_ack(&s,42,1)<0&&errno==EBUSY);
    cleaned(&s);puts("PASS reservation reaper death without proof remains UNKNOWN; no re-arm");
}
static void guardian_death(void){
    int report[2],raw[2];CHECK(pipe(report)==0);CHECK(pipe(raw)==0);
    pid_t g=fork();CHECK(g>=0);
    if(!g){
        close(report[0]);struct wb s;init(&s);CHECK(wb_worker_start(&s,file)==0);
        const char*args[]={self,"--pause",NULL};CHECK(wb_reserve(&s,1,args,root)==0);CHECK(wb_launch(&s)==0);
        pid_t ids[2]={s.worker,s.child};CHECK(write(report[1],ids,sizeof(ids))==(ssize_t)sizeof(ids));for(;;)pause();
    }
    close(report[1]);pid_t ids[2];CHECK(read(report[0],ids,sizeof(ids))==(ssize_t)sizeof(ids));close(report[0]);
    CHECK(kill(g,SIGKILL)==0);int status;CHECK(waitpid(g,&status,0)==g&&WIFSIGNALED(status));
    /* Actual waiting parent can read residual input after G dies: NOT quarantine. */
    CHECK(write(raw[1],"framed",6)==6);char bytes[6];CHECK(read(raw[0],bytes,6)==6&&!memcmp(bytes,"framed",6));
    close(raw[0]);close(raw[1]);
    /* Outer test subreaper owns the orphaned processes and always tears down. */
    for(unsigned i=0;i<2;i++){
        CHECK(ids[i]>0);(void)kill(ids[i],SIGKILL);
        siginfo_t info={0};CHECK(waitid(P_PID,(id_t)ids[i],&info,WEXITED|WNOWAIT)==0);
        (void)kill(-ids[i],SIGKILL);CHECK(waitpid(ids[i],&status,0)==ids[i]);
    }
    /* R may have forked C before dying; it is now our owned adopted child. */
    uint64_t end=now()+1000;
    while(now()<end){pid_t p=waitpid(-1,&status,WNOHANG);if(p<0&&errno==ECHILD)break;if(!p)usleep(1000);}

    puts("PASS actual guardian death -> UNKNOWN; parent input inheritance limitation demonstrated");
}
int main(int argc,char**argv){
    if(argc>1&&argv[1][0]=='-')return child_mode(argc,argv);
    CHECK(argc==2);CHECK(realpath(argv[0],self));CHECK(realpath(argv[1],root));
    CHECK(strlen(root)+32<sizeof(file));
    strcpy(file,root);strcat(file,"/owned-worker-file");
    /* Fake UART/VGA/PTY sentinels, ordinary pipes only. No device is opened. */
    int sentinel[2];CHECK(pipe(sentinel)==0);
    for(int fd=200;fd<203;fd++)CHECK(dup2(sentinel[0],fd)==fd);
    fd_close_tests();deadline_tests();pipe_tests();lease_count=input_count=video_count=0;
    worker_tests();child_tests();reusable_child();guardian_death();file_tests(root);pty_tests();
#ifdef N2L_WORKBENCH_WIRE_TEST
    wire_tests(root);
#endif
#ifdef N2L_WORKBENCH_CHILD_TEST
    child_adapter_tests(root,self);
#endif
    for(int fd=200;fd<203;fd++)close(fd);
    close(sentinel[0]);close(sentinel[1]);
    int status;CHECK(waitpid(-1,&status,WNOHANG)<0&&errno==ECHILD);
    puts("ALL HOST_TEST CASES PASS; no children remain");return 0;
}

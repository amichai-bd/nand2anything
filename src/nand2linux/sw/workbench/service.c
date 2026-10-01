/* Linux/POSIX C11 service prototype. See README.md for RV32/musl dependencies.
 * Never call filesystem operations from wb_tick. No transport is owned here. */
#include "service.h"
#include "fd_close.h"
#include "worker_files.h"
#include <errno.h>
#include <stddef.h>
#include <fcntl.h>
#include <limits.h>
#include <signal.h>
#include <stdlib.h>
#include <string.h>
#include <sys/prctl.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <sys/wait.h>
#include <unistd.h>
#include <time.h>

#ifdef N2L_WORKBENCH_HOST_TEST
uint64_t (*wb_test_clock)(void);
void (*wb_test_after_read)(void);
size_t wb_test_io_limit;
void (*wb_test_before_reap)(struct wb *);
static uint64_t cpu_ns(void) {
    struct timespec t;
    return clock_gettime(CLOCK_THREAD_CPUTIME_ID,&t)<0?UINT64_MAX:(uint64_t)t.tv_sec*1000000000u+(uint64_t)t.tv_nsec;
}
void wb_test_cpu(uint64_t ns) {
    /* Busy, not sleeping: emulated guest work competes for a shared CPU. */
    uint64_t end=cpu_ns();if(end==UINT64_MAX)return;end+=ns;
    while(cpu_ns()<end){}
}
struct wb_test_stream wb_test_stream[2];
static uint64_t test_started;
static unsigned test_timeout;
#endif
static uint64_t monotonic_ms(void) {
#ifdef N2L_WORKBENCH_HOST_TEST
    if(wb_test_clock)return wb_test_clock();
#endif
    struct timespec t;
    /* Clock failure expires pending work, never authorizes success. */
    if(clock_gettime(CLOCK_MONOTONIC,&t)<0)return UINT64_MAX;
    return (uint64_t)t.tv_sec*1000u+(uint64_t)t.tv_nsec/1000000u;
}
static uint64_t deadline(unsigned timeout) {
    uint64_t now=monotonic_ms();
    return now>UINT64_MAX-timeout ? UINT64_MAX : now+timeout;
}
static int fail(int error) { errno=error; return -1; }
static void close_fd(int *fd) { if (*fd>=0) { close(*fd); *fd=-1; } }
/* Caught SIGPIPE makes pipe failure an errno; exec resets caught dispositions. */
static void broken_pipe(int signal) { (void)signal; }
static size_t ipc_size(size_t n) {
#ifdef N2L_WORKBENCH_HOST_TEST
    if(wb_test_io_limit && n>wb_test_io_limit)return wb_test_io_limit;
#endif
    return n;
}
static ssize_t ipc_read(int fd,void *p,size_t n) {return read(fd,p,ipc_size(n));}
static ssize_t ipc_write(int fd,const void *p,size_t n) {return write(fd,p,ipc_size(n));}
static size_t packet_size(const struct wb_packet *p) {
#ifdef N2L_MAILBOX_BLOCK
    return offsetof(struct wb_packet,data)+p->length;
#else
    (void)p;return sizeof(*p);
#endif
}
static size_t receive_size(const struct wb_packet *p,size_t used) {
#ifdef N2L_MAILBOX_BLOCK
    if(used<offsetof(struct wb_packet,data))return offsetof(struct wb_packet,data);
#endif
    (void)used;return packet_size(p);
}
/* Only the owned worker may block. Header first, then bounded actual payload;
 * the guardian below retains partial I/O on nonblocking pipes. */
static int worker_record(int fd,struct wb_packet *p,int writing) {
    size_t used=0;
    size_t want=writing?packet_size(p):receive_size(p,0);
    while(used<want) {
        unsigned char *at=(unsigned char *)p+used;
        ssize_t n=writing?ipc_write(fd,at,want-used):ipc_read(fd,at,want-used);
        if(n>0)used+=(size_t)n;
        else if(n<0 && errno==EINTR)continue;
        else return -1; /* EOF, including truncated record, or broken pipe. */
        if(!writing && used==want){
            if(p->length>WB_CHUNK)return -1;
            want=receive_size(p,used);
        }
    }
    return 0;
}
static int nonblock(int fd) {
    int flags=fcntl(fd,F_GETFL); return flags<0 ? -1 : fcntl(fd,F_SETFL,flags|O_NONBLOCK);
}

static int absolute(const char *s, size_t bound) {
    if (!s || s[0]!='/' || strnlen(s,bound)==bound) return 0;
    /* Literal absolute paths; resolution/access is left to Linux. */
    return 1;
}
int wb_init(struct wb *s,uint64_t session,const char *contract,unsigned timeout,struct wb_hooks hooks) {
    if (!session || !contract || (strcmp(contract,WB_CONTRACT) && strcmp(contract,WB_HASH_CONTRACT) &&
        strcmp(contract,WB_DELETE_CONTRACT)) || !timeout || timeout>5000)
        return fail(EINVAL);
    struct sigaction action={0};action.sa_handler=broken_pipe;sigemptyset(&action.sa_mask);
    if(sigaction(SIGPIPE,&action,NULL)<0)return -1;
    if (prctl(PR_SET_CHILD_SUBREAPER,1,0,0,0)<0) return -1;
    memset(s,0,sizeof(*s)); s->session=session; s->timeout_ms=timeout; s->hooks=hooks;
    s->hash_timeout_ms=strcmp(contract,WB_CONTRACT)?WB_HASH_MS:timeout; /* hash and delete contracts both carry file-hash-v1/55/60 */
    s->channel=s->request_pipe=s->input=s->output=s->exec_pipe=s->reaper_pipe=-1;
    s->exit_code=s->exit_signal=-1;
    return 0;
}
int wb_reserve(struct wb *s,uint32_t id,const char *const argv[],const char *cwd) {
    if (s->child_state!=WB_IDLE || s->cleanup!=WB_CLEAN_NONE) return fail(EBUSY);
    if (!id || id<=s->reservation || !argv || !absolute(argv[0],4096) || !absolute(cwd,4096))
        return fail(EINVAL);
    size_t used=0; unsigned i;
    for(i=0;i<32 && argv[i];i++) {
        size_t length=strnlen(argv[i],sizeof(s->arguments));
        if(length==sizeof(s->arguments) || length+1>sizeof(s->arguments)-used) return fail(E2BIG);
        s->argv[i]=s->arguments+used; memcpy(s->argv[i],argv[i],length+1); used+=length+1;
    }
    if(!i || argv[i]) return fail(E2BIG);
    s->argv[i]=NULL; strcpy(s->cwd,cwd); s->reservation=id; s->child_state=WB_RESERVED;
    return 0;
}
static void worker(int request,int response,const char *path) {
    int a=fcntl(request,F_DUPFD_CLOEXEC,16),b=fcntl(response,F_DUPFD_CLOEXEC,16);
    if(a<0 || b<0 || dup3(a,3,O_CLOEXEC)<0 || dup3(b,4,O_CLOEXEC)<0)_exit(125);
    close(0);close(1);close(2);
    if(wb_close_from(5)<0) _exit(125);
    int file=-1;struct wf files;wf_init(&files);
    for(;;) {
        static struct wb_packet p; /* worker-private after fork; never a large stack copy */
        if(worker_record(3,&p,0)<0 || p.length>WB_CHUNK)break;
        p.error=0;p.count=0;
        if(p.request>=WB_FILE_BEGIN && p.request<=WB_FILE_CANCEL)wf_dispatch(&files,&p);
        else if(p.request==WB_PROBE) {
            /* Probe before opening a file: only IPC fd3/4 may survive fork. */
            for(int n=0;n<256;n++) if(n!=3 && n!=4 && fcntl(n,F_GETFD)>=0) {p.error=EBADF;break;}
        } else if(p.request==WB_WRITE) {
            if(file<0) file=open(path,O_WRONLY|O_CREAT|O_EXCL|O_CLOEXEC|O_NOFOLLOW,0600);
            if(file<0) p.error=errno;
            else { ssize_t n=write(file,p.data,p.length); if(n<0)p.error=errno;else p.count=(int)n; }
        } else if(p.request==WB_STALL) {
#ifdef N2L_WORKBENCH_HOST_TEST
            for(;;) pause(); /* Actual blocked owned worker, only in test build. */
#else
            p.error=ENOTSUP;
#endif
        } else p.error=EINVAL;
        if(worker_record(4,&p,1)<0)break;
    }
    wf_dispose(&files);
    if(file>=0)close(file);
    close(3);close(4);_exit(0);
}
int wb_worker_start(struct wb *s,const char *path) {
    if(s->worker || s->cleanup!=WB_CLEAN_NONE) return fail(EBUSY);
    if(!absolute(path,4096)) return fail(EINVAL);
    int request[2],response[2];
    if(pipe2(request,O_CLOEXEC)<0)return -1;
    if(pipe2(response,O_CLOEXEC)<0){int e=errno;close(request[0]);close(request[1]);return fail(e);}
    if(nonblock(request[1])<0 || nonblock(response[0])<0) {
        int e=errno;close(request[0]);close(request[1]);close(response[0]);close(response[1]);return fail(e);
    }
    pid_t pid=fork();
    if(pid==0)worker(request[0],response[1],path);
    int saved=errno;close(request[0]);close(response[1]);
    if(pid<0){close(request[1]);close(response[0]);return fail(saved);}
    s->worker=pid;s->request_pipe=request[1];s->channel=response[0];
    s->worker_stopping=0;s->worker_busy=0;s->sent=s->received=0;
    return 0;
}
int wb_hash_request(enum wb_request request) {
    return request==WB_FILE_SEAL || request==WB_FILE_MODE ||
           request==WB_FILE_PUBLISH || request==WB_FILE_CANCEL;
}
static unsigned request_timeout(const struct wb *s,enum wb_request request,unsigned length) {
#ifdef N2L_MAILBOX_BLOCK
    /* SEAL, MODE and CANCEL rehash the job's file once; PUBLISH rehashes it twice.
     * A CHUNK moves its length and a NEXT up to one block through the worker. */
    if(wb_hash_request(request)){
        uint64_t passes=request==WB_FILE_PUBLISH?2:1,per_byte=s->digest?WB_XXH_US_PER_BYTE:WB_HASH_US_PER_BYTE;
        return s->hash_timeout_ms+(unsigned)(passes*s->file_bytes*per_byte/1000u);
    }
    if(request==WB_FILE_CHUNK)return s->timeout_ms+length*WB_STREAM_US_PER_BYTE/1000u;
    if(request==WB_FILE_NEXT)return s->timeout_ms+WB_CHUNK*WB_NEXT_US_PER_BYTE/1000u;
    return s->timeout_ms;
#else
    (void)length;return wb_hash_request(request)?s->hash_timeout_ms:s->timeout_ms;
#endif
}
#ifdef N2L_WORKBENCH_HOST_TEST
/* Keeps each streaming kind's reply with the largest elapsed/deadline ratio. */
static void stream_elapsed(uint32_t request) {
    if(request!=WB_FILE_CHUNK && request!=WB_FILE_NEXT)return;
    struct wb_test_stream *w=&wb_test_stream[request==WB_FILE_NEXT];
    uint64_t elapsed=monotonic_ms()-test_started;w->replies++;
    if(!w->timeout_ms || elapsed*w->timeout_ms>w->elapsed_ms*test_timeout){w->elapsed_ms=elapsed;w->timeout_ms=test_timeout;}
}
#endif
int wb_worker_request(struct wb *s,enum wb_request request,const void *data,unsigned length) {
    if(!s->worker || s->worker_busy || s->worker_stopping || s->file_event || s->cleanup!=WB_CLEAN_NONE)return fail(EBUSY);
    if(request<WB_WRITE || request>WB_FILE_CANCEL || (request>WB_STALL && request<WB_FILE_BEGIN) || length>WB_CHUNK || (length && !data) || s->request_id==UINT32_MAX)return fail(EINVAL);
    struct wb_packet *p=&s->outgoing;memset(p,0,sizeof(*p));p->id=s->request_id+1;p->request=(uint32_t)request;p->length=length;
    if(length)memcpy(p->data,data,length);
    s->sent=s->received=0;
    memset(&s->incoming,0,sizeof(s->incoming));
    s->request_id=p->id;s->pending_request=p->request;s->pending_length=p->length;s->worker_busy=1;s->operation=WB_OP_IDLE;s->operation_error=0;
    /* Bind once at admission, not on progress, result or file-state guesses. */
    unsigned timeout=request_timeout(s,request,length);
    s->worker_deadline=deadline(timeout);
#ifdef N2L_WORKBENCH_HOST_TEST
    test_started=monotonic_ms();test_timeout=timeout;
#endif
    return 0;
}
static void file_unknown(struct wb*s,int error) {
    if(!s->file_active || (s->file_event && s->reply.outcome==WB_UNKNOWN))return;
    s->reply=s->file_request;s->reply.outcome=WB_UNKNOWN;s->reply.state=WF_UNCERTAIN;
    s->reply.cleanup=WB_CLEAN_INCOMPLETE;s->reply.error=error;s->reply.length=0;s->reply.count=0;
    s->file_event=1;s->descriptor_active=0;s->operation=WB_UNKNOWN;
}
int wb_file_request(struct wb*s,uint64_t session,uint32_t job,enum wb_request op,
                    uint32_t sequence,uint64_t offset,const void*data,unsigned length) {
    if(session!=s->session || !job || (op!=WB_FILE_BEGIN && job!=s->file_id))return fail(ESTALE);
    if(op<WB_FILE_BEGIN || op>WB_FILE_CANCEL)return fail(EINVAL);
    if(s->descriptor_active && monotonic_ms()>=s->descriptor_deadline){file_unknown(s,ETIMEDOUT);wb_worker_cancel(s);return fail(ETIMEDOUT);}
    if(s->file_event)return fail(EBUSY);
    if(op==WB_FILE_BEGIN && (job<=s->file_last_id || (s->file_id && s->reply.state!=WF_DONE && s->reply.state!=WF_CANCELLED)))return fail(EBUSY);
    if(wb_worker_request(s,op,data,length)<0)return -1;
    s->outgoing.sequence=sequence;s->outgoing.offset=offset;s->file_request=s->outgoing;
    if(op==WB_FILE_RETARGET && !s->descriptor_active){s->descriptor_active=1;s->descriptor_deadline=deadline(30000);}
    if(op==WB_FILE_BEGIN){
        struct wf_begin begin={0};if(length==sizeof(begin))memcpy(&begin,data,sizeof(begin));
        s->file_active=1;s->file_id=s->file_last_id=job;s->file_bytes=begin.length;
        s->descriptor_active=1;s->descriptor_deadline=deadline(30000);
    }
    return 0;
}
const struct wb_packet *wb_file_event(const struct wb*s){return s->file_event?&s->reply:NULL;}
int wb_file_event_consume(struct wb*s,uint64_t session,uint32_t job,uint32_t request){
    if(session!=s->session || job!=s->file_id || !s->file_event || request!=s->reply.id)return fail(ESTALE);
    s->file_event=0;return 0;
}
void wb_worker_cancel(struct wb *s) {
    if(s->worker && !s->worker_stopping) {
        /* A lost write acknowledgement stays UNKNOWN; never replay. */
        if(s->worker_busy)s->operation=WB_UNKNOWN;
        if(s->file_active)file_unknown(s,ECANCELED);
        s->worker_stopping=1;(void)kill(s->worker,SIGKILL);
    }
}
void wb_cleanup_start(struct wb *s) {
    if(s->cleanup!=WB_CLEAN_NONE)return;
    s->cleanup=WB_CLEAN_PENDING;s->cleanup_deadline=deadline(s->timeout_ms);
    wb_worker_cancel(s);
    if(s->child) {
        /* Leader has not been reaped, so its PID cannot be reused. */
        (void)kill(-s->child,SIGKILL);(void)kill(s->child,SIGKILL);
    }
    close_fd(&s->input);
}
static void poll_output(struct wb *s) {
    if(s->output<0)return;
    char buffer[256];size_t available=sizeof(s->captured)-1-s->captured_size;
    if(!available)return; /* Bounded backpressure, never truncate successful output. */
    size_t want=available<sizeof(buffer)?available:sizeof(buffer);
    ssize_t n=read(s->output,buffer,want);
    if(n>0) {
        memcpy(s->captured+s->captured_size,buffer,(size_t)n);s->captured_size+=(size_t)n;
        s->captured[s->captured_size]=0;
    } else if(n==0 || (n<0 && s->pty && errno==EIO)) {s->output_eof=1;close_fd(&s->output);}
    else if(errno!=EAGAIN && errno!=EINTR){s->operation=WB_FAILED;s->operation_error=errno;}
}
static void worker_reaped(struct wb *s) {
    if(s->worker_busy)s->operation=WB_UNKNOWN;
    if(s->file_active)file_unknown(s,EPIPE);
    s->worker=0;s->worker_busy=0;close_fd(&s->channel);close_fd(&s->request_pipe);
}
void wb_tick(struct wb *s) {
    if(s->hooks.lease)s->hooks.lease(s->hooks.opaque);
    if(s->hooks.input)s->hooks.input(s->hooks.opaque);
    if(s->hooks.video)s->hooks.video(s->hooks.opaque);
    /* Each tick has finite nonblocking work. Filesystem I/O exists only in W. */
    poll_output(s);
    if(s->exec_pipe>=0) {
        int error=0;ssize_t n=read(s->exec_pipe,&error,sizeof(error));
        if(n==(ssize_t)sizeof(error)){s->exec_error=error;close_fd(&s->exec_pipe);}
        else if(n==0)close_fd(&s->exec_pipe);
        else if(n>0 || (errno!=EAGAIN && errno!=EINTR)){s->exec_error=EPROTO;close_fd(&s->exec_pipe);}
    }
    wb_child_poll(s);
    if(s->descriptor_active && monotonic_ms()>=s->descriptor_deadline){file_unknown(s,ETIMEDOUT);wb_worker_cancel(s);}
    if(s->worker) {
        if(s->worker_busy && !s->worker_stopping && monotonic_ms()>=s->worker_deadline) {s->operation=WB_UNKNOWN;wb_worker_cancel(s);}
        if(s->worker_busy && !s->worker_stopping) {
            if(s->sent<packet_size(&s->outgoing)) {
                ssize_t n=ipc_write(s->request_pipe,(unsigned char *)&s->outgoing+s->sent,packet_size(&s->outgoing)-s->sent);
                if(n>0)s->sent+=(size_t)n;
                else if(n==0 || (errno!=EAGAIN && errno!=EINTR))wb_worker_cancel(s);
            }
            if(s->worker_stopping || monotonic_ms()>=s->worker_deadline) {
                wb_worker_cancel(s);
            } else if(s->sent==packet_size(&s->outgoing)) {
                ssize_t n=ipc_read(s->channel,(unsigned char *)&s->incoming+s->received,receive_size(&s->incoming,s->received)-s->received);
                int read_error=errno;
#ifdef N2L_WORKBENCH_HOST_TEST
                if(wb_test_after_read)wb_test_after_read();
#endif
                /* Final clock sample follows hooks/output/write/read, including
                 * partial progress. Never use a caller's old time snapshot. */
                if(monotonic_ms()>=s->worker_deadline)wb_worker_cancel(s);
                else if(n>0) {
                    s->received+=(size_t)n;
                    if(s->incoming.length>WB_CHUNK){wb_worker_cancel(s);}
                    else if(s->received==receive_size(&s->incoming,s->received)) {
                        struct wb_packet *p=&s->incoming;
                        int is_file=s->pending_request>=WB_FILE_BEGIN;
                        int valid=p->id==s->request_id && p->request==s->pending_request && p->error>=0 && p->error<=4095;
                        if(is_file)valid=valid && p->length<=WB_CHUNK && p->outcome>=WB_OK && p->outcome<=WB_UNKNOWN && p->state<=WF_UNCERTAIN;
                        else valid=valid && p->length==s->pending_length && p->count>=0 && (unsigned)p->count<=p->length;
                        if(valid){
                            if(is_file && s->descriptor_active && monotonic_ms()>=s->descriptor_deadline){file_unknown(s,ETIMEDOUT);wb_worker_cancel(s);}
                            else {
                                s->reply=*p;s->worker_busy=0;s->operation=is_file?(enum wb_operation)p->outcome:(p->error?WB_FAILED:WB_OK);s->operation_error=p->error;
#ifdef N2L_WORKBENCH_HOST_TEST
                                stream_elapsed(s->pending_request);
#endif
                                if(is_file){s->file_event=1;s->file_active=p->state!=WF_DONE && p->state!=WF_CANCELLED;if(p->state!=WF_ASSEMBLY && !(p->request==WB_FILE_RETARGET && p->state==WF_CONFLICT))s->descriptor_active=0;}
                            }
                        }else wb_worker_cancel(s);
                    }
                } else if(n==0 || (read_error!=EAGAIN && read_error!=EINTR))wb_worker_cancel(s);
            }
        }

        int status;pid_t pid=waitpid(s->worker,&status,WNOHANG);
        if(pid==s->worker) {
            worker_reaped(s);
        }
    }
    if(s->cleanup==WB_CLEAN_PENDING || s->cleanup==WB_CLEAN_INCOMPLETE) {
        int no_children=0;
#ifdef N2L_WORKBENCH_HOST_TEST
        if(wb_test_before_reap)wb_test_before_reap(s);
#endif
        for(unsigned i=0;i<8;i++) {
            int status;pid_t pid=waitpid(-1,&status,WNOHANG);
            if(pid>0){
                if(pid==s->worker)worker_reaped(s);
                if(pid==s->child) {
                    wb_child_reaped(s,status);
                    s->child=0;
                }
                continue;
            }
            if(pid<0 && errno==ECHILD)no_children=1;
            break;
        }
        if(no_children && s->output<0) {
            s->cleanup=WB_CLEAN_COMPLETE;close_fd(&s->exec_pipe);close_fd(&s->channel);close_fd(&s->request_pipe);close_fd(&s->reaper_pipe);
        } else if(monotonic_ms()>=s->cleanup_deadline)s->cleanup=WB_CLEAN_INCOMPLETE;
    }
}

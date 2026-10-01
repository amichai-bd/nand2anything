/* n2l-hostd: the Linux daemon of the UART host bridge file drop (issue #162).
 *
 * Loop: read one record from /dev/n2l_hostwin (the 80-byte descriptor and the chunk
 * bytes; the read blocks until the host commits), apply the drop protocol below, then
 * write the record's SEQ back as the ACK (four bytes) so the mailbox's pending level
 * and the interrupt clear. Protocol (hostbridge/HAS.md "Drop protocol"):
 *   - a chunk whose NAME and SHA256 equal the file being assembled is appended to
 *     /.host-rw/.n2l-hostd-XXXXXX; any other NAME/SHA256 starts a fresh exclusive temporary;
 *   - after every chunk the running SHA-256 of the assembled bytes is compared with the
 *     record's SHA256 (the digest of the complete file); on a match the .part becomes
 *     /host/NAME (mode 0444, atomic no-replace hard link) — no chunk count travels;
 *   - a chunk that fails validation (bad NAME) is logged, the .part discarded, and the
 *     chunk still acknowledged: a misbehaving host never wedges the interrupt.
 * /.host-rw is the tmpfs behind the readonly /host bind; /etc/inittab mounts it
 * before this daemon starts. The mount is checked
 * here. The RPC guardian in mailbox.c adds a bounded independent session and
 * reuses the existing isolated workbench worker; it never reads the UART.
 * With arguments it is only the console's Inbox check (inbox_check.h).
 * Contract: wiki/src/nand2linux/hostbridge/LINUX.md.
 */
#include "hostd.h"
#include <errno.h>
#include <fcntl.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/statvfs.h>
#include <unistd.h>
#ifndef N2L_HOSTD_TEST
#include "inbox_check.h"
#include "mailbox.h"
#include "readiness.h"
#include "../linux/buildroot/package/n2l-hostwin/src/n2l_hostwin_uapi.h"
#include <sys/ioctl.h>
#include <sys/random.h>
#include <poll.h>
#include <signal.h>
#endif

static uint32_t le32(const unsigned char *p){return (uint32_t)p[0]|(uint32_t)p[1]<<8|(uint32_t)p[2]<<16|(uint32_t)p[3]<<24;}

void hostd_decode(const unsigned char head[HOSTD_DESC_BYTES], struct hostd_desc *out){
    out->seq=le32(head);out->size=le32(head+4);out->offset=le32(head+8);out->capability=le32(head+12);
    memcpy(out->name,head+16,HOSTD_NAME_BYTES);memcpy(out->sha256,head+48,HOSTD_DIGEST_BYTES);
}

int hostd_valid_name(const unsigned char name[HOSTD_NAME_BYTES], char out[HOSTD_NAME_BYTES]){
    size_t n=0;
    while(n<HOSTD_NAME_BYTES&&name[n])n++;
    if(n==0||n>HOSTD_NAME_BYTES-1)return 0;          /* empty, or no terminating NUL */
    for(size_t i=n;i<HOSTD_NAME_BYTES;i++)if(name[i])return 0;   /* padding must be NUL */
    for(size_t i=0;i<n;i++)if(name[i]=='/')return 0;
    if(n>=5&&!memcmp(name,".n2l-",5))return 0;
    if((n==1&&name[0]=='.')||(n==2&&name[0]=='.'&&name[1]=='.'))return 0;
    memcpy(out,name,n);out[n]=0;return 1;
}

__attribute__((format(printf,2,3)))
static void say(const struct hostd_state *st,const char *fmt,...){
    char line[160];va_list ap;va_start(ap,fmt);vsnprintf(line,sizeof line,fmt,ap);va_end(ap);if(st->log)st->log(line);
}

static int path_of(const struct hostd_state *st,const char *name,const char *suffix,char *out,size_t cap){
    int n=snprintf(out,cap,"%s/%s%s",st->root,name,suffix);return n>0&&(size_t)n<cap?0:-1;
}

int hostd_init(struct hostd_state *st,const char *root,int (*log)(const char *line)){
    if(strlen(root)>=HOSTD_ROOT_MAX)return -1;
    memset(st,0,sizeof *st);strcpy(st->root,root);st->fd=-1;st->log=log;return 0;
}

void hostd_discard(struct hostd_state *st){
    if(st->fd<0)return;
    close(st->fd);st->fd=-1;
    unlink(st->temporary);
    st->name[0]=0;st->assembled=0;
}

static int start_part(struct hostd_state *st,const char *name,const unsigned char digest[HOSTD_DIGEST_BYTES]){
    hostd_discard(st);
    if(path_of(st,".n2l-hostd-XXXXXX","",st->temporary,sizeof st->temporary))return -1;
    st->fd=mkostemp(st->temporary,O_CLOEXEC);
    if(st->fd<0)return -1;
    strcpy(st->name,name);memcpy(st->digest,digest,HOSTD_DIGEST_BYTES);wb_sha_init(&st->sha);st->assembled=0;
    return 0;
}

static int write_all(int fd,const unsigned char *data,size_t n){
    while(n){ssize_t w=write(fd,data,n);if(w<0){if(errno==EINTR)continue;return -1;}data+=w;n-=(size_t)w;}
    return 0;
}

enum hostd_result hostd_apply(struct hostd_state *st,const struct hostd_desc *desc,const unsigned char *data){
    char name[HOSTD_NAME_BYTES],final[HOSTD_ROOT_MAX+HOSTD_NAME_BYTES+8];
    unsigned char digest[HOSTD_DIGEST_BYTES];
    if(!hostd_valid_name(desc->name,name)){
        say(st,"seq %lu: illegal NAME; chunk discarded",(unsigned long)desc->seq);
        hostd_discard(st);return HOSTD_REJECTED;
    }
    if(desc->size>HOSTD_WINDOW_BYTES){say(st,"%s: chunk size %lu exceeds the window; discarded",name,(unsigned long)desc->size);hostd_discard(st);return HOSTD_REJECTED;}
    int continues=st->fd>=0&&strcmp(st->name,name)==0&&memcmp(st->digest,desc->sha256,HOSTD_DIGEST_BYTES)==0;
    if(!continues&&start_part(st,name,desc->sha256)){say(st,"%s: cannot create .part (errno %d)",name,errno);hostd_discard(st);return HOSTD_FAILED;}
    if(st->assembled+desc->size>262144u){say(st,"%s: file exceeds 256 KiB; discarded",name);hostd_discard(st);return HOSTD_REJECTED;}
    if(write_all(st->fd,data,desc->size)){say(st,"%s: write failed (errno %d)",name,errno);hostd_discard(st);return HOSTD_FAILED;}
    wb_sha_update(&st->sha,data,desc->size);st->assembled+=desc->size;
    wb_sha_final(&st->sha,digest);
    if(memcmp(digest,st->digest,HOSTD_DIGEST_BYTES)!=0){say(st,"%s: chunk appended, %lu bytes so far",name,(unsigned long)st->assembled);return HOSTD_APPENDED;}
    if(fchmod(st->fd,0444)||fsync(st->fd)||path_of(st,name,"",final,sizeof final)||link(st->temporary,final)){
        say(st,"%s: cannot publish (errno %d)",name,errno);hostd_discard(st);return HOSTD_FAILED;}
    unlink(st->temporary);
    close(st->fd);st->fd=-1;
    say(st,"%s: complete, %lu bytes",name,(unsigned long)st->assembled);
    st->name[0]=0;st->assembled=0;return HOSTD_COMPLETED;
}

#ifndef N2L_HOSTD_TEST
#define HOSTD_DEVICE "/dev/n2l_hostwin"
#define HOSTD_ROOT "/.host-rw"
#define HOSTD_READY "/run/n2l-hostd.ready"
#define HOSTD_INBOX "/tmp/n2l-inbox"
static unsigned char record[HOSTD_RECORD_MAX];
static struct mq_service mailbox;
static unsigned char reply[12+MQ_MAX];

static int log_stderr(const char *line){return fprintf(stderr,"n2l-hostd: %s\n",line)<0?-1:0;}

static volatile sig_atomic_t stopping;
static void stop_service(int sig){(void)sig;stopping=1;}
static ssize_t epoch_random(void *out,size_t bytes,unsigned flags){
    if(stopping){errno=ECANCELED;return -1;}
    ssize_t count=getrandom(out,bytes,flags);
    if(stopping){errno=ECANCELED;return -1;}
    return count;
}
static int entropy_wait(unsigned ms){
    if(stopping){errno=ECANCELED;return -1;}
    return poll(NULL,0,(int)ms);
}
static void entropy_waiting(void){log_stderr("obtaining strong random epoch; mailbox Files not ready");}

static int read_record(int fd,struct hostd_desc *desc){
    for(;;){
        ssize_t n=read(fd,record,sizeof record);
        if(n<0){
            if(errno==EINTR)continue;
            if(errno==EAGAIN)return 1;
            if(errno==EIO){log_stderr("driver discarded an out-of-window chunk");continue;}
            return -1;
        }
        if(n<(ssize_t)HOSTD_DESC_BYTES){log_stderr("short record");return -1;}
        hostd_decode(record,desc);
        if((size_t)n!=HOSTD_DESC_BYTES+desc->size){log_stderr("record length disagrees with SIZE");return -1;}
        return 0;
    }
}

int main(int argc,char **argv){
    /* Any argument selects the check mode; only the argument-free inittab
     * invocation may become the daemon. */
    const char *inbox=HOSTD_INBOX;
#ifdef N2L_HOSTD_CHECK_TEST
    if(getenv("N2L_HOSTD_CHECK_INBOX"))inbox=getenv("N2L_HOSTD_CHECK_INBOX"); /* native test seam only */
#endif
    if(argc>1)return hostd_check(inbox,argc,argv,stdout);
    struct hostd_state st;struct hostd_desc desc;struct stat root,parent,view;struct statvfs rw,ro;
    if(stat(HOSTD_ROOT,&root)||!S_ISDIR(root.st_mode)||stat("/",&parent)||root.st_dev==parent.st_dev){
        log_stderr(HOSTD_ROOT " is not a mounted directory (inittab mounts the tmpfs)");return 1;}
    if(lstat("/host",&view)||!S_ISDIR(view.st_mode)||view.st_dev!=root.st_dev||view.st_ino!=root.st_ino||
       statvfs(HOSTD_ROOT,&rw)||statvfs("/host",&ro)||(rw.f_flag&ST_RDONLY)||
       (ro.f_flag&(ST_RDONLY|ST_NOEXEC))!=(ST_RDONLY|ST_NOEXEC)){
        log_stderr("readonly,noexec /host and writable /.host-rw bind pair required");return 1;}
    if(hostd_init(&st,HOSTD_ROOT,log_stderr))return 1;
    int fd=open(HOSTD_DEVICE,O_RDWR|O_CLOEXEC|O_NONBLOCK);
    if(fd<0){log_stderr("cannot open " HOSTD_DEVICE);return 1;}
    __u32 abi=0;uint64_t epoch=0;
    if(ioctl(fd,N2L_HOSTWIN_GET_ABI,&abi)||abi!=N2L_HOSTWIN_ABI){log_stderr("mailbox ABI 2 required");return 1;}
    struct sigaction action={0};action.sa_handler=stop_service;sigemptyset(&action.sa_mask);
    if(sigaction(SIGTERM,&action,NULL)||sigaction(SIGINT,&action,NULL))return 1;
    /* Own the device before removing a predecessor's readiness record. Wait
     * alive for CRNG initialization instead of churning inittab respawns. */
    if(unlink(HOSTD_READY)<0&&errno!=ENOENT){log_stderr("cannot clear stale readiness");return 1;}
    struct hostd_entropy_ops entropy={epoch_random,entropy_wait,entropy_waiting};
    if(hostd_wait_epoch(&epoch,&entropy)<0){log_stderr("fresh daemon epoch unavailable");return 1;}
    if(hostd_prepare_inbox(HOSTD_INBOX,0)<0){log_stderr("private root-owned0700 Inbox required");return 1;}
    mq_init(&mailbox,epoch);
    if(stopping)return 1;
    if(hostd_publish_ready(HOSTD_READY,epoch,0)<0){log_stderr("cannot publish readiness");return 1;}
    log_stderr("mailbox Files ready");
    for(;!stopping;){
        mq_tick(&mailbox);
        struct pollfd pfd={fd,POLLIN,0};
        int ready=poll(&pfd,1,10);
        if(ready<0&&errno==EINTR)continue;
        if(ready<0||(pfd.revents&(POLLERR|POLLHUP|POLLNVAL)))break;
        if(!ready)continue;
        int got=read_record(fd,&desc);if(got>0)continue;if(got<0)break;
        static const unsigned char marker[32]=N2L_RPC_MARKER;
        if(!memcmp(desc.name,marker,sizeof(marker))){
            size_t bytes;unsigned char hash[32];
            mq_descriptor_digest(record+HOSTD_DESC_BYTES,desc.size,hash);
            /* Bad descriptor identity stays unresolved, with no window write. */
            if(desc.offset||desc.size>MQ_MAX||memcmp(hash,desc.sha256,32)||
               mq_record(&mailbox,desc.seq,record+HOSTD_DESC_BYTES,desc.size,reply+12,&bytes)<0)break;
            memcpy(reply,"N2LR",4);memcpy(reply+4,record,4);
            for(unsigned i=0;i<4;i++)reply[8+i]=(unsigned char)(bytes>>(8*i));
            if(write(fd,reply,12+bytes)!=(ssize_t)(12+bytes)){log_stderr("response write failed");break;}
        }else{
            /* No legacy assembly may interleave with an RPC worker session. */
            if(mailbox.active){log_stderr("legacy record during RPC session; leaving pending");break;}
            hostd_apply(&st,&desc,record+HOSTD_DESC_BYTES);
            if(write(fd,record,4)!=4){log_stderr("ACK write failed");break;}
        }
    }
    unlink(HOSTD_READY);
    mq_cleanup(&mailbox);
    for(unsigned i=0;i<550&&mailbox.active;i++){
        mq_tick(&mailbox);if(mailbox.worker.cleanup==WB_CLEAN_COMPLETE)break;
        poll(NULL,0,10);
    }
    hostd_discard(&st);close(fd);return 1;
}
#endif

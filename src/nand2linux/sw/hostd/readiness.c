#include "readiness.h"
#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/random.h>
#include <sys/stat.h>
#include <unistd.h>
int hostd_wait_epoch(uint64_t *epoch,const struct hostd_entropy_ops *ops){
    ops->waiting();
    for(;;){
        *epoch=0;
        ssize_t count=ops->random(epoch,sizeof(*epoch),0);
        if(count==(ssize_t)sizeof(*epoch)&&*epoch)return 0;
        if(count<0&&errno==EINTR)continue;
        if(count>=0&&count!=(ssize_t)sizeof(*epoch)){errno=EIO;return -1;}
        if(count<0&&errno!=EAGAIN)return -1;
        if(ops->wait(100)<0&&errno!=EINTR)return -1;
    }
}
/* Provision only a missing private Inbox. Never repair an unexpected object.
 * The owner argument permits unprivileged native fixtures; production passes0. */
int hostd_prepare_inbox(const char *path,uid_t owner){
    struct stat named,opened;
    if(lstat(path,&named)<0){
        if(errno!=ENOENT)return -1;
        if(mkdir(path,0700)<0)return -1;
        if(lstat(path,&named)<0)return -1;
    }
    if(!S_ISDIR(named.st_mode)||named.st_uid!=owner||(named.st_mode&07777)!=0700){errno=EPERM;return -1;}
    int fd=open(path,O_RDONLY|O_DIRECTORY|O_NOFOLLOW|O_CLOEXEC);if(fd<0)return -1;
    int rc=fstat(fd,&opened);int saved=errno;close(fd);errno=saved;
    if(rc)return -1;
    if(opened.st_dev!=named.st_dev||opened.st_ino!=named.st_ino||opened.st_uid!=owner||
       !S_ISDIR(opened.st_mode)||(opened.st_mode&07777)!=0700){errno=ESTALE;return -1;}
    return 0;
}
/* Linux field22 is process birth in clock ticks. Pair it with PID so a stale
 * record after SIGKILL cannot authorize a reused PID's unrelated process. */
static int birth(uint64_t *value){
    char text[1024];int fd=open("/proc/self/stat",O_RDONLY|O_CLOEXEC);
    if(fd<0)return -1;
    ssize_t n=read(fd,text,sizeof(text)-1);int saved=errno;close(fd);errno=saved;
    if(n<=0||n==(ssize_t)sizeof(text)-1){errno=EIO;return -1;}text[n]=0;
    char *p=strrchr(text,')');if(!p){errno=EIO;return -1;}p++;
    for(unsigned field=3;field<22;field++){
        while(*p==' ')p++;
        while(*p&&*p!=' ')p++;
        if(!*p){errno=EIO;return -1;}
    }
    char *end;errno=0;*value=strtoull(p,&end,10);
    if(errno||end==p){errno=EIO;return -1;}
    return 0;
}
int hostd_publish_ready(const char *path,uint64_t epoch,uid_t owner){
    uint64_t started;char temporary[512],line[128];
    if(!epoch){errno=EINVAL;return -1;}
    if(birth(&started)<0)return -1;
    int len=snprintf(temporary,sizeof(temporary),"%s.XXXXXX",path);
    if(len<0||(size_t)len>=sizeof(temporary)){errno=ENAMETOOLONG;return -1;}
    int fd=mkostemp(temporary,O_CLOEXEC);if(fd<0)return -1;
    len=snprintf(line,sizeof(line),"n2l-mailbox-files-v2 %ld %" PRIu64 " %016" PRIx64 "\n",(long)getpid(),started,epoch);
    int rc=-1;size_t used=0;struct stat identity;
    if(fstat(fd,&identity)<0)goto done;
    if(identity.st_uid!=owner||!S_ISREG(identity.st_mode)){errno=EPERM;goto done;}
    if(len<0||(size_t)len>=sizeof(line)){errno=EOVERFLOW;goto done;}
    while(used<(size_t)len){
        ssize_t n=write(fd,line+used,(size_t)len-used);
        if(n<0&&errno==EINTR)continue;
        if(n<=0){if(!n)errno=EIO;goto done;}used+=(size_t)n;
    }
    if(fchmod(fd,0600)||fsync(fd)||rename(temporary,path))goto done;
    rc=0;
done:
    {int saved=errno;close(fd);if(rc)unlink(temporary);errno=saved;}
    return rc;
}

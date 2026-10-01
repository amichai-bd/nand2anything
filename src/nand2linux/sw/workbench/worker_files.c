/* Worker-only Linux syscalls. No UART, network, shell or target RAM access. */
#include "worker_files.h"
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <stdio.h>
#include <string.h>
#include <sys/syscall.h>
#include <unistd.h>
_Static_assert(sizeof(off_t)==8,"64-bit Linux file offsets required");
#ifdef N2L_WORKBENCH_HOST_TEST
#include <time.h>
int wf_test_fail_phase, wf_test_stall_phase, wf_test_fail_errno;
size_t wf_test_write_limit;
unsigned long wf_test_hash_ns_per_byte, wf_test_block_ns_per_byte;
#endif
/* Emulated slow-guest CPU cost of streaming block bytes (host-test builds). */
static void block_cost(size_t n){
#ifdef N2L_WORKBENCH_HOST_TEST
    if(wf_test_block_ns_per_byte)wb_test_cpu((uint64_t)n*wf_test_block_ns_per_byte);
#else
    (void)n;
#endif
}
static int phase(struct wb_packet*p,enum wf_phase where){
    p->phase=where;
#ifdef N2L_WORKBENCH_HOST_TEST
    if(wf_test_stall_phase==(int)where)for(;;)pause();
    if(wf_test_fail_phase==(int)where){errno=wf_test_fail_errno?wf_test_fail_errno:EIO;return -1;}
#endif
    return 0;
}
static void failed(struct wf*f,struct wb_packet*p,int error,int uncertain){
    p->error=error;p->outcome=uncertain?WB_UNKNOWN:WB_FAILED;
    f->state=uncertain?WF_UNCERTAIN:WF_FAILED;
}
static int close_one(int*fd){if(*fd<0)return 0;int old=*fd;*fd=-1;return close(old);}
void wf_init(struct wf*f){memset(f,0,sizeof(*f));f->fd=f->parent=-1;}
void wf_dispose(struct wf*f){(void)close_one(&f->fd);(void)close_one(&f->parent);}
static int canonical(const char*p,size_t n){
    if(n<2 || n>WF_PATH || p[0]!='/' || p[n-1] || memchr(p,0,n-1))return 0;
    if(n==2)return 1;
    const char*start=p+1;
    for(const char*q=start;;q++)if(*q=='/' || !*q){
        size_t len=(size_t)(q-start);
        if(!len || (len==1&&start[0]=='.') || (len==2&&start[0]=='.'&&start[1]=='.'))return 0;
        if(!*q)break;
        start=q+1;
    }
    return 1;
}
/* Identity/hash verification reduces accidental stale-path deletion. It is NOT
 * atomic with unlink/link, and root can race it. Never claim confinement. */
static int identity(struct wf*f,struct wb_packet*p){
    if(phase(p,WF_IDENTITY)<0)return -1;
    struct stat fdst,pathst;
    if(fstat(f->fd,&fdst)<0 || fstatat(f->parent,f->temp,&pathst,AT_SYMLINK_NOFOLLOW)<0)return -1;
    if(!S_ISREG(pathst.st_mode) || pathst.st_dev!=f->identity.st_dev || pathst.st_ino!=f->identity.st_ino ||
       fdst.st_dev!=pathst.st_dev || fdst.st_ino!=pathst.st_ino || fdst.st_size<0 || (uint64_t)fdst.st_size!=f->offset){errno=ESTALE;return -1;}
    wf_hash hash;WF_HASH_INIT(&hash,f);unsigned char buf[4096],actual[32],expected[32];
    uint64_t at=0;
    while(at<f->offset){size_t count=sizeof(buf);if(count>f->offset-at)count=(size_t)(f->offset-at);
        ssize_t n=pread(f->fd,buf,count,(off_t)at);if(n<=0){if(!n)errno=ESTALE;return -1;}
        WF_HASH_UPDATE(&hash,buf,(size_t)n);at+=(uint64_t)n;
#ifdef N2L_WORKBENCH_HOST_TEST
        /* Emulated slow-guest rehash rate; n*rate stays below one second. */
        if(wf_test_hash_ns_per_byte){struct timespec t={0,(long)((unsigned long)n*wf_test_hash_ns_per_byte)};nanosleep(&t,NULL);}
#endif
    }
    WF_HASH_FINAL(&hash,actual);WF_HASH_FINAL(&f->hash,expected);
    if(memcmp(actual,expected,32)){errno=ESTALE;return -1;}return 0;
}
static int open_nofollow_path(const char*path,int leaf_flags){
    /* Traverse every component by directory fd. O_NOFOLLOW on only the final
     * absolute open would still permit an intermediate symlink escape. */
    int parent=open("/",O_RDONLY|O_DIRECTORY|O_CLOEXEC);
    if(parent<0)return -1;
    if(!strcmp(path,"/"))return parent;
    for(const char*part=path+1;*part;){
        const char*slash=strchr(part,'/');size_t length=slash?(size_t)(slash-part):strlen(part);
        if(!length || length>255){close(parent);errno=ENAMETOOLONG;return -1;}
        char name[256];memcpy(name,part,length);name[length]=0;
        int flags=slash?(O_RDONLY|O_DIRECTORY|O_CLOEXEC|O_NOFOLLOW):(leaf_flags|O_CLOEXEC|O_NOFOLLOW);
        int next=openat(parent,name,flags);int saved=errno;close(parent);
        if(next<0){errno=saved;return -1;}
        parent=next;
        if(!slash)break;
        part=slash+1;
    }
    return parent;
}
static int open_parent(struct wf*f){
    char*slash=strrchr(f->path,'/');size_t n=strlen(slash+1);
    if(!n || n>255){errno=ENAMETOOLONG;return -1;}memcpy(f->name,slash+1,n+1);
    if(slash==f->path)f->parent=open("/",O_RDONLY|O_DIRECTORY|O_CLOEXEC);
    else {*slash=0;f->parent=open_nofollow_path(f->path,O_RDONLY|O_DIRECTORY);*slash='/';}
    return f->parent<0?-1:0;
}
static int open_job(struct wf*f,struct wb_packet*p){
    if(phase(p,WF_OPEN)<0)return -1;
    if(f->begin.kind==WF_MKDIR || f->begin.kind==WF_RMDIR){
        struct stat st;
        if(open_parent(f)<0)return -1;
        if(f->begin.kind==WF_MKDIR){
            if(mkdirat(f->parent,f->name,0700)<0){
                if(errno!=EEXIST || fstatat(f->parent,f->name,&st,AT_SYMLINK_NOFOLLOW)<0 || !S_ISDIR(st.st_mode)){
                    if(errno==EEXIST)errno=ENOTDIR;
                    return -1;
                }
            }else f->published=1;
        }else{
            if(fstatat(f->parent,f->name,&st,AT_SYMLINK_NOFOLLOW)<0)return -1;
            if(!S_ISDIR(st.st_mode)){errno=ENOTDIR;return -1;}
            if(unlinkat(f->parent,f->name,AT_REMOVEDIR)<0)return -1;
            f->published=1;
        }
        if(phase(p,WF_SYNC_DIR)<0 || fsync(f->parent)<0 || phase(p,WF_CLOSE_CALL)<0 || close_one(&f->parent)<0)return -1;
        f->state=WF_DONE;return 0;
    }
    if(f->begin.kind==WF_DELETE){
        /* Host-only delete of one published regular file through the rw view; never a
         * directory or symlink. Once the name is gone any later failure is UNKNOWN. */
        struct stat st;
        if(open_parent(f)<0)return -1;
        if(phase(p,WF_STAT_CALL)<0 || fstatat(f->parent,f->name,&st,AT_SYMLINK_NOFOLLOW)<0)return -1;
        if(!S_ISREG(st.st_mode)){errno=EINVAL;return -1;}
        if(phase(p,WF_UNLINK)<0 || unlinkat(f->parent,f->name,0)<0)return -1;
        f->published=1;
        if(phase(p,WF_SYNC_DIR)<0 || fsync(f->parent)<0 || phase(p,WF_CLOSE_CALL)<0 || close_one(&f->parent)<0)return -1;
        f->state=WF_DONE;return 0;
    }
    if(f->begin.kind==WF_UPLOAD){
        if(open_parent(f)<0)return -1;
        /* Each worker has one active job; request IDs never repeat in session. */
        int used=snprintf(f->temp,sizeof(f->temp),".n2l-%ld-%u.tmp",(long)getpid(),p->id);
        if(used<0 || (size_t)used>=sizeof(f->temp)){errno=EOVERFLOW;return -1;}
        f->fd=openat(f->parent,f->temp,O_RDWR|O_CREAT|O_EXCL|O_NOFOLLOW|O_CLOEXEC,0600);
        if(f->fd<0)return -1;
        f->owned=1; /* Failed identity capture leaves cleanup UNKNOWN, never blind unlink. */
        if(phase(p,WF_STAT_CALL)<0 || fstat(f->fd,&f->identity)<0)return -1;
        f->state=WF_RECEIVING;return 0;
    }
    f->fd=open_nofollow_path(f->path,O_RDONLY|O_NONBLOCK|(f->begin.kind==WF_LIST?O_DIRECTORY:0));
    if(f->fd<0)return -1;
    if(f->begin.kind==WF_READ){
        if(f->begin.offset && (phase(p,WF_SEEK)<0 || lseek(f->fd,(off_t)f->begin.offset,SEEK_SET)<0))return -1;
        f->offset=f->begin.offset;f->state=WF_READING;
    }else if(f->begin.kind==WF_LIST)f->state=WF_LISTING;
    else {
        struct stat st;if(phase(p,WF_STAT_CALL)<0 || fstat(f->fd,&st)<0)return -1;
        struct wf_stat result={.size=(uint64_t)st.st_size,.device=(uint64_t)st.st_dev,.inode=(uint64_t)st.st_ino,.mode=(uint32_t)st.st_mode};
        memcpy(p->data,&result,sizeof(result));p->length=sizeof(result);f->state=WF_DONE;
        if(phase(p,WF_CLOSE_CALL)<0 || close_one(&f->fd)<0)return -1;
    }
    return 0;
}
static int list_next(struct wf*f,struct wb_packet*p){
    if(phase(p,WF_GETDENTS)<0)return -1;
    if(f->dir_at==f->dir_used){
        ssize_t n=syscall(SYS_getdents64,f->fd,f->directory,sizeof(f->directory));if(n<0)return -1;
        f->dir_at=0;f->dir_used=(size_t)n;
        if(!n){f->state=WF_DONE;return close_one(&f->fd);}
    }
    unsigned char*entry=f->directory+f->dir_at;uint16_t length;
    if(f->dir_used-f->dir_at<20){errno=EPROTO;return -1;}
    memcpy(&length,entry+16,2);
    if(length<20 || length>f->dir_used-f->dir_at){errno=EPROTO;return -1;}
    unsigned char*end=memchr(entry+19,0,length-19);if(!end){errno=EPROTO;return -1;}
    f->name_size=(size_t)(end-(entry+19));
    if(f->name_size>255 || f->name_at>f->name_size){errno=EPROTO;return -1;}
    size_t count=f->name_size-f->name_at;if(count>WB_CHUNK)count=WB_CHUNK;
    memcpy(p->data,entry+19+f->name_at,count);p->length=(uint32_t)count;p->count=(int32_t)f->name_size;
    p->offset=f->name_at;p->sequence=f->sequence;f->name_at+=count;
    if(f->name_at==f->name_size){f->dir_at+=length;f->name_at=0;f->sequence++;}
    return 0;
}
void wf_dispatch(struct wf*f,struct wb_packet*p){
    /* Only request scalars are copied; upload bytes remain in the caller-owned packet. */
    const struct { uint32_t request,length,sequence; uint64_t offset; unsigned char *data; } in={p->request,p->length,p->sequence,p->offset,p->data};p->error=0;p->outcome=WB_OK;p->length=0;p->count=0;p->phase=WF_NONE;p->cleanup=WB_CLEAN_NONE;
    int error=0,uncertain=0;
    switch(in.request){
    case WB_FILE_BEGIN:
        if(f->fd>=0 || f->parent>=0 || (f->state!=WF_IDLE&&f->state!=WF_DONE&&f->state!=WF_CANCELLED)){error=EBUSY;break;}
        if(in.length!=sizeof(struct wf_begin)){error=EINVAL;break;}
        wf_init(f);memcpy(&f->begin,in.data,sizeof(f->begin));
        if(f->begin.kind<WF_UPLOAD || f->begin.kind>WF_RMDIR || f->begin.reserved>WF_DIGEST_MAX ||
           f->begin.path_bytes<2 || f->begin.path_bytes>WF_PATH || f->begin.length>WF_LIMIT ||
           (f->begin.kind==WF_READ && (!f->begin.length || f->begin.offset>(uint64_t)INT64_MAX-f->begin.length)) ||
           (f->begin.kind>=WF_DELETE && (f->begin.length || f->begin.offset))){error=EINVAL;break;}
        WF_HASH_INIT(&f->hash,f);f->state=WF_ASSEMBLY;break;
    case WB_FILE_PATH:
        if(f->state!=WF_ASSEMBLY || !in.length || in.length>WB_CHUNK || in.offset!=f->assembled ||
           in.length>f->begin.path_bytes-f->assembled){error=EINVAL;break;}
        memcpy(f->path+f->assembled,in.data,in.length);f->assembled+=in.length;p->offset=f->assembled;break;
    case WB_FILE_COMMIT:
        if(f->state!=WF_ASSEMBLY || f->assembled!=f->begin.path_bytes || !canonical(f->path,f->assembled)){error=EINVAL;break;}
        if(open_job(f,p)<0)error=errno;
        break;
    case WB_FILE_CHUNK:
        if(f->state!=WF_RECEIVING || !in.length || in.length>WB_CHUNK || in.sequence!=f->sequence ||
           in.offset!=f->offset || in.length>f->begin.length-f->offset){error=EINVAL;break;}
        for(size_t used=0;used<in.length;){
            size_t count=in.length-used;
#ifdef N2L_WORKBENCH_HOST_TEST
            if(wf_test_write_limit && count>wf_test_write_limit)count=wf_test_write_limit;
#endif
            if(phase(p,WF_WRITE_CALL)<0){error=errno;break;}
            ssize_t n=write(f->fd,in.data+used,count);
            if(n<=0){error=n?errno:EIO;break;}
            WF_HASH_UPDATE(&f->hash,in.data+used,(size_t)n);used+=(size_t)n;f->offset+=(uint64_t)n;
        }
        if(!error)f->sequence++;
        block_cost(in.length);p->offset=f->offset;p->sequence=f->sequence;break;
    case WB_FILE_SEAL:{
        unsigned char digest[32];WF_HASH_FINAL(&f->hash,digest);
        if(f->state!=WF_RECEIVING || f->offset!=f->begin.length){error=EINVAL;break;}
        p->phase=WF_HASH;if(memcmp(digest,f->begin.sha256,32)){error=EBADMSG;break;}
        if(identity(f,p)<0){error=errno;uncertain=1;break;}
        if(phase(p,WF_SYNC_FILE)<0 || fsync(f->fd)<0){error=errno;break;}
        f->state=WF_SEALED;break;}
    case WB_FILE_MODE:{
        uint32_t mode=0;if(in.length==sizeof(mode))memcpy(&mode,in.data,sizeof(mode));
        if(f->state!=WF_SEALED || (mode!=0600&&mode!=0700)){error=EINVAL;break;}
        if(identity(f,p)<0){error=errno;uncertain=1;break;}
        if(phase(p,WF_MODE_CALL)<0 || fchmod(f->fd,(mode_t)mode)<0 || phase(p,WF_SYNC_FILE)<0 || fsync(f->fd)<0)error=errno;
        break;}
    case WB_FILE_RETARGET:
        if(f->state!=WF_CONFLICT || !in.length || in.length>WB_CHUNK || in.offset!=f->name_at ||
           in.length>sizeof(f->name)-f->name_at || memchr(in.data,'/',in.length)){error=EINVAL;break;}
        if(memchr(in.data,0,in.length) && (in.data[in.length-1] || memchr(in.data,0,in.length-1))){error=EINVAL;break;}
        memcpy(f->name+f->name_at,in.data,in.length);f->name_at+=in.length;
        if(!in.data[in.length-1]){
            if(f->name_at<2 || !strcmp(f->name,".") || !strcmp(f->name,"..")){error=EINVAL;break;}
            f->state=WF_SEALED;f->name_at=0;
        }
        break;
    case WB_FILE_PUBLISH:
        if(f->state!=WF_SEALED){error=EINVAL;break;}
        if(identity(f,p)<0){error=errno;uncertain=1;break;}
        if(phase(p,WF_LINK)<0 || linkat(f->parent,f->temp,f->parent,f->name,0)<0){
            if(errno==EEXIST){f->state=WF_CONFLICT;f->name_at=0;p->error=EEXIST;p->outcome=WB_FAILED;break;}
            error=errno;uncertain=1;break;
        }
        f->published=1;
        if(identity(f,p)<0 || phase(p,WF_UNLINK)<0 || unlinkat(f->parent,f->temp,0)<0){error=errno;uncertain=1;break;}
        f->owned=0;
        if(phase(p,WF_SYNC_DIR)<0 || fsync(f->parent)<0 || phase(p,WF_CLOSE_CALL)<0 || close_one(&f->fd)<0 || close_one(&f->parent)<0){error=errno;uncertain=1;break;}
        f->state=WF_DONE;break;
    case WB_FILE_NEXT:
        if(f->state==WF_LISTING){if(in.sequence!=f->sequence || in.offset!=f->name_at){error=EINVAL;break;}if(list_next(f,p)<0)error=errno;}
        else if(f->state==WF_READING){
            if(in.sequence!=f->sequence || in.offset!=f->offset){error=EINVAL;break;}
            uint64_t used=f->offset-f->begin.offset;size_t count=f->begin.length-(size_t)used;if(count>WB_CHUNK)count=WB_CHUNK;
            ssize_t n=0;if(count){if(phase(p,WF_READ_CALL)<0){error=errno;break;}n=read(f->fd,p->data,count);}
            if(n<0){error=errno;break;}
            block_cost((size_t)n);p->offset=f->offset;p->sequence=f->sequence++;
            if(n){WF_HASH_UPDATE(&f->hash,p->data,(size_t)n);p->length=(uint32_t)n;p->count=(int32_t)n;f->offset+=(uint64_t)n;}
            else{WF_HASH_FINAL(&f->hash,p->data);p->length=32;p->count=0;f->state=WF_DONE;if(phase(p,WF_CLOSE_CALL)<0 || close_one(&f->fd)<0)error=errno;}
        }else error=EINVAL;
        break;
    case WB_FILE_CLOSE:
        if(f->begin.kind==WF_UPLOAD || f->state==WF_UNCERTAIN){error=EINVAL;break;}
        if(phase(p,WF_CLOSE_CALL)<0 || close_one(&f->fd)<0)error=errno;else f->state=WF_DONE;
        break;
    case WB_FILE_CANCEL:
        if(f->published || f->state==WF_UNCERTAIN){error=ESTALE;uncertain=1;break;}
        if(f->owned){
            if(identity(f,p)<0 || phase(p,WF_UNLINK)<0 || unlinkat(f->parent,f->temp,0)<0){error=errno;uncertain=1;break;}
            f->owned=0;
        }
        if(phase(p,WF_CLOSE_CALL)<0 || close_one(&f->fd)<0 || close_one(&f->parent)<0){error=errno;uncertain=1;break;}
        f->state=WF_CANCELLED;p->cleanup=WB_CLEAN_COMPLETE;break;
    default:error=EINVAL;
    }
    if(error)failed(f,p,error,uncertain||f->published||f->state==WF_UNCERTAIN);
    if(error && (in.request==WB_FILE_CANCEL || f->published))p->cleanup=WB_CLEAN_INCOMPLETE;
    p->state=f->state;
}

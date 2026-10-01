/* Already-present check mode of n2l-hostd; contract in inbox_check.h. */
#include "inbox_check.h"
#include "digest.h"
#include <errno.h>
#include <fcntl.h>
#include <stdint.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

static void mode_string(mode_t m,char out[11]){
    static const char rwx[]="rwxrwxrwx";
    out[0]='-';
    for(unsigned i=0;i<9;i++)out[1+i]=m&(0400u>>i)?rwx[i]:'-';
    if(m&S_ISUID)out[3]=m&S_IXUSR?'s':'S';
    if(m&S_ISGID)out[6]=m&S_IXGRP?'s':'S';
    if(m&S_ISVTX)out[9]=m&S_IXOTH?'t':'T';
    out[10]=0;
}
static int valid_name(const char *name){
    size_t n=strlen(name);
    return n&&n<=255&&!strchr(name,'/')&&strcmp(name,".")&&strcmp(name,"..")&&strncmp(name,".n2l-",5);
}
static int parse_size(const char *text,uint32_t *size){
    size_t n=strlen(text);uint64_t value=0;
    if(!n||n>7||(n>1&&text[0]=='0'))return -1;
    for(size_t i=0;i<n;i++){if(text[i]<'0'||text[i]>'9')return -1;value=value*10+(uint64_t)(text[i]-'0');}
    if(value>HOSTD_CHECK_MAX)return -1;
    *size=(uint32_t)value;return 0;
}
/* The worker rehash's read size; keeps the daemon inside the 1 MiB load profile. */
static unsigned char block[4096] __attribute__((aligned(16)));
int hostd_check(const char *inbox,int argc,char **argv,FILE *out){
    uint32_t size;
    if(argc!=4||strcmp(argv[1],"--check")||!valid_name(argv[2])||parse_size(argv[3],&size)){
        fputs("N2LCHECK:usage " HOSTD_CHECK_MARKER "\n",out);return 0;
    }
    struct stat dir,before,after;int fd=-1;
    int parent=open(inbox,O_RDONLY|O_DIRECTORY|O_NOFOLLOW|O_CLOEXEC);
    if(parent<0||fstat(parent,&dir)||!S_ISDIR(dir.st_mode))goto absent;
    fd=openat(parent,argv[2],O_RDONLY|O_NOFOLLOW|O_NONBLOCK|O_CLOEXEC);
    if(fd<0||fstat(fd,&before)||!S_ISREG(before.st_mode)||before.st_size!=(off_t)size)goto absent;
    struct wb_xxh32 h;wb_xxh32_init(&h);uint64_t total=0;
    for(;;){
        ssize_t n=read(fd,block,sizeof block);
        if(n<0&&errno==EINTR)continue;
        if(n<0)goto absent;
        if(!n)break;
        total+=(uint64_t)n;if(total>size)goto absent;
        wb_xxh32_update(&h,block,(size_t)n);
    }
    if(total!=size||fstat(fd,&after)||after.st_ino!=before.st_ino||after.st_dev!=before.st_dev||after.st_size!=before.st_size)goto absent;
    char mode[11];mode_string(after.st_mode,mode);
    fprintf(out,"N2LCHECK:xxh32=%08lx %llu %s %lu %lu %s/%s\n",(unsigned long)wb_xxh32_final(&h),
            (unsigned long long)after.st_ino,mode,(unsigned long)after.st_nlink,(unsigned long)size,inbox,argv[2]);
    close(fd);close(parent);return 0;
absent:
    if(fd>=0)close(fd);
    if(parent>=0)close(parent);
    fputs("N2LCHECK:absent\n",out);return 0;
}

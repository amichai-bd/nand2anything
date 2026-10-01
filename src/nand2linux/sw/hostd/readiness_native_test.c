#include "readiness.h"
#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <stdlib.h>
#include <stdio.h>
#include <string.h>
#include <sys/random.h>
#include <sys/stat.h>
#include <unistd.h>
static const char *path;
static unsigned attempts,waits,announced;
static ssize_t random_fixture(void *out,size_t bytes,unsigned flags){
    assert(access(path,F_OK)<0&&errno==ENOENT); /* no readiness during wait */
    assert(bytes==8);attempts++;
    assert(flags==0); /* Strong blocking RNG for every attempt, no insecure flag. */
    if(attempts==1){errno=EAGAIN;return -1;}
    if(attempts==2){errno=EINTR;return -1;}
    uint64_t value=attempts==3?0:0x0123456789abcdefull;memcpy(out,&value,8);return 8;
}
static int wait_fixture(unsigned ms){assert(ms==100);waits++;return 0;}
static void waiting_fixture(void){announced++;}
static ssize_t error_fixture(void *out,size_t size,unsigned flags){(void)out;(void)size;(void)flags;errno=ENOSYS;return -1;}
static ssize_t short_fixture(void *out,size_t size,unsigned flags){(void)out;(void)size;(void)flags;return 4;}
int main(int argc,char **argv){
    assert(argc==2);path=argv[1];uint64_t epoch;
    char inbox[1024];assert(snprintf(inbox,sizeof(inbox),"%s-inbox",path)>0);
    assert(!hostd_prepare_inbox(inbox,getuid()));
    struct stat original,current;assert(!lstat(inbox,&original));
    assert(S_ISDIR(original.st_mode)&&(original.st_mode&07777)==0700);
    assert(!hostd_prepare_inbox(inbox,getuid()));
    assert(!lstat(inbox,&current)&&current.st_ino==original.st_ino);
    assert(!chmod(inbox,0755));assert(hostd_prepare_inbox(inbox,getuid())<0);
    assert(!stat(inbox,&current)&&(current.st_mode&07777)==0755); /* no silent chmod */
    assert(!rmdir(inbox));assert(!symlink("/",inbox));
    assert(hostd_prepare_inbox(inbox,getuid())<0);assert(!lstat(inbox,&current)&&S_ISLNK(current.st_mode));
    assert(!unlink(inbox));int file=open(inbox,O_CREAT|O_EXCL|O_WRONLY,0600);assert(file>=0);close(file);
    assert(hostd_prepare_inbox(inbox,getuid())<0);assert(!lstat(inbox,&current)&&S_ISREG(current.st_mode));
    assert(!unlink(inbox));assert(!hostd_prepare_inbox(inbox,getuid()));
    assert(hostd_prepare_inbox(inbox,getuid()+1)<0);assert(!rmdir(inbox));
    struct hostd_entropy_ops ops={error_fixture,wait_fixture,waiting_fixture};
    assert(hostd_wait_epoch(&epoch,&ops)<0&&errno==ENOSYS);
    ops.random=short_fixture;assert(hostd_wait_epoch(&epoch,&ops)<0&&errno==EIO);
    assert(!waits&&announced==2&&access(path,F_OK)<0);announced=0;
    ops.random=random_fixture;
    assert(!hostd_wait_epoch(&epoch,&ops));
    assert(epoch==0x0123456789abcdefull&&attempts==4&&waits==2&&announced==1);
    assert(access(path,F_OK)<0&&errno==ENOENT);
    assert(!hostd_publish_ready(path,epoch,getuid()));
    struct stat st;assert(!stat(path,&st)&&(st.st_mode&0777)==0600);
    puts("READY");fflush(stdout);
    assert(getchar()=='\n');assert(!unlink(path));
    puts("PASS strong entropy wait, EINTR/EAGAIN/zero, error refusal, atomic readiness and cleanup");
    return 0;
}

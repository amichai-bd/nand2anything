/* Host-only actual PTY consumer of the local API; not the production relay. */
#define _GNU_SOURCE
#include "../../sw/linux/buildroot/package/n2l-console/src/input.h"
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/ioctl.h>
#include <sys/wait.h>
#include <termios.h>
#include <unistd.h>
static int settle(struct ci_client *c)
{
    while(c->waiting){if(ci_step(c)<0)return -1;poll(NULL,0,1);}return 0;
}
int main(void)
{
    struct ci_client c;
    if(ci_open(&c,getenv("N2L_CONSOLE_INPUT"))<0||settle(&c)<0)return 2;
    if(getenv("CI_TEST_ABORT"))_exit(23); /* No RELEASE: fail-closed witness. */
    int master=posix_openpt(O_RDWR|O_NOCTTY|O_NONBLOCK|O_CLOEXEC);
    if(master<0||grantpt(master)<0||unlockpt(master)<0)return 3;
    int slave=ioctl(master,TIOCGPTPEER,O_RDWR|O_NOCTTY|O_CLOEXEC);
    struct termios t;if(slave<0||tcgetattr(slave,&t)<0)return 4;
    cfmakeraw(&t);if(tcsetattr(slave,TCSANOW,&t)<0)return 5;
    pid_t child=fork();if(child<0)return 6;
    if(!child){
        close(master);if(setsid()<0||ioctl(slave,TIOCSCTTY,0)<0)_exit(7);
        unsigned char b[32];
        for(;;){
            ssize_t n=read(slave,b,sizeof(b));if(n<=0)_exit(0);
            dprintf(slave,"INNER[%d]",getpid());
            for(ssize_t i=0;i<n;i++)dprintf(slave,"%02x",b[i]);
            dprintf(slave,"\n");
        }
    }
    close(slave);
    if(ci_select(&c,17)<0||settle(&c)<0)return 8;
    printf("LOCAL_READY[%d]\n",child);fflush(stdout);
    uint64_t end=ci_now()+5000;int quit=0,result=0;
    while(!quit&&ci_now()<end){
        if(ci_step(&c)<0){result=9;break;}
        if(c.used){
            if(c.data[c.offset]=='~'){quit=1;c.used=c.offset=0;break;}
            ssize_t n=write(master,c.data+c.offset,c.used-c.offset);
            if(n>0){c.offset+=(unsigned)n;if(c.offset==c.used)c.used=c.offset=0;}
            else if(errno!=EAGAIN&&errno!=EINTR){result=10;break;}
        }
        unsigned char b[256];ssize_t n=read(master,b,sizeof(b));
        if(n>0){if(write(1,b,(size_t)n)!=n){result=11;break;}}
        poll(NULL,0,1);
    }
    if(!quit)result=12;
    if(ci_select(&c,0)<0||settle(&c)<0)result=13;
    kill(child,SIGTERM);if(waitpid(child,NULL,0)!=child)result=14;close(master);
    if(!result&&(ci_release(&c)<0||settle(&c)<0))result=15;
    ci_close(&c);return result;
}

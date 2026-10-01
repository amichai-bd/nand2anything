/* Opt-in metadata only. No UART writes and no filesystem I/O in the live loop. */
#ifdef N2L_LIVE_WORKBENCH
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>
struct relay_diagnostic {
    uint32_t rows[64][6];
    unsigned enabled, next, count, first_fault, stop;
    uint32_t received, packets;
    char path[256];
};
static struct relay_diagnostic diagnostic;
static void diagnostic_extra(void);
/* Stage: RX=1, decoded envelope=2, FILE admitted=3, event prepared=4,
 * event transmitted=5, ACK consumed=6, first fault=7, FILE operation=8. */
static void diagnose(unsigned stage,uint32_t a,uint32_t b,uint32_t c,uint32_t d)
{
    if(!diagnostic.enabled || diagnostic.first_fault)return;
    uint32_t *row=diagnostic.rows[diagnostic.next];
    row[0]=now();row[1]=stage;row[2]=a;row[3]=b;row[4]=c;row[5]=d;
    diagnostic.next=(diagnostic.next+1)%64;
    if(diagnostic.count<64)diagnostic.count++;
}
static void diagnostic_init(const char *identity)
{
    const char *enabled=getenv("N2L_RELAY_DIAG");
    if(!enabled || enabled[0]!='1' || enabled[1])return;
    const char *directory="/tmp";
#ifdef N2L_LIVE_HOST_TEST
    directory=getenv("N2L_TEST_DIAG_DIR");
    if(!directory || directory[0]!='/')return;
#endif
    int n=snprintf(diagnostic.path,sizeof(diagnostic.path),"%s/n2l-relay-%s.diag",directory,identity);
    if(n<0 || (size_t)n>=sizeof(diagnostic.path))return;
    diagnostic.enabled=1;
}
static void relay_fault(unsigned site)
{
    if(diagnostic.enabled && !diagnostic.first_fault){
        diagnostic_extra();
        diagnose(7,site,diagnostic.received,diagnostic.packets,lease_seq);
        diagnostic.first_fault=site;
    }
    healthy=0;
}
static void diagnostic_dump(int result)
{
    if(!diagnostic.enabled)return;
    /* A single bounded regular-file write after END/local release. Never
     * replace an existing file or let diagnostic failure change the outcome. */
    char text[4096];
    int used=snprintf(text,sizeof(text),"N2L-RELAY-DIAG/1\nresult=%d fault=%u stop=%u rx=%u packets=%u\n",
                      result,diagnostic.first_fault,diagnostic.stop,diagnostic.received,diagnostic.packets);
    if(used<0 || (size_t)used>=sizeof(text))return;
    unsigned first=(diagnostic.next+64-diagnostic.count)%64;
    for(unsigned i=0;i<diagnostic.count;i++){
        const uint32_t *r=diagnostic.rows[(first+i)%64];
        int n=snprintf(text+used,sizeof(text)-(size_t)used,"%08x %08x %08x %08x %08x %08x\n",
                       r[0],r[1],r[2],r[3],r[4],r[5]);
        if(n<0 || (size_t)n>=sizeof(text)-(size_t)used)return;
        used+=n;
    }
    int fd=open(diagnostic.path,O_WRONLY|O_CREAT|O_EXCL|O_NOFOLLOW|O_CLOEXEC,0600);
    if(fd<0)return;
    ssize_t written=write(fd,text,(size_t)used);
    (void)close(fd);
    if(written!=used)return; /* best-effort diagnostic only; never alter relay outcome */
}
#else
#define diagnose(stage,a,b,c,d) ((void)0)
#define diagnostic_init(identity) ((void)0)
#define diagnostic_dump(result) ((void)0)
static void relay_fault(unsigned site) { (void)site;healthy=0; }
#endif

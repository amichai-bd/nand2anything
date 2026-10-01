/* Foreground N2LV relay. Parent stdout/stderr MUST remain silent.
 * Build wire.h from tools/n2l_live.py:c_definitions; no target libc required.
 * This is not a daemon or a second UART reader. See live/README.md. */
#ifndef _GNU_SOURCE
#define _GNU_SOURCE
#endif
#include "abi.h"
#include "wire.h"
#include "../vga_text/text_window.h"
#ifdef N2L_LIVE_LOCAL_INPUT
#include <stdlib.h>
#include "../linux/buildroot/package/n2l-console/src/input.h"
_Static_assert(CI_CHUNK==V_INPUT_CHUNK,"local/host input chunk contract");
static struct ci_client local_input={.fd=-1};
static unsigned local_turn;
static uint64_t local_teardown_deadline;
static int local_teardown_expired(void)
{ return local_teardown_deadline && ci_now()>=local_teardown_deadline; }
static int local_wait(void)
{
    /* ci_step checks before/after receipt; a late successful ACK is failure. */
    while(local_input.waiting){
        if(ci_step(&local_input)<0)return -1;
        if(local_input.waiting && poll_(0,0,10)<0)return -1;
    }
    return 0;
}
static int local_wait_until(uint64_t deadline)
{
    if(ci_now()>=deadline)return -1;
    if(local_input.waiting && local_input.deadline>deadline)local_input.deadline=deadline;
    if(local_wait()<0)return -1;
    return ci_now()>=deadline?-1:0;
}
#endif
#ifdef N2L_LIVE_WORKBENCH
#include <errno.h>
#include <string.h>
#include "child_adapter.h"
#define RELAY_VERSION 2
#else
#define RELAY_VERSION 1
#endif

static void copy(void *dst, const void *src, unsigned n)
{ uint8_t *d=dst; const uint8_t *s=src; while(n--) *d++=*s++; }
static void zero(void *dst, unsigned n) { uint8_t *d=dst; while(n--) *d++=0; }
static int equal(const void *a, const void *b, unsigned n)
{ const uint8_t *x=a,*y=b; while(n--) if(*x++!=*y++) return 0; return 1; }
static unsigned length(const char *s) { unsigned n=0; while(s[n]) ++n; return n; }
/* Pure bit check; host tests call it too (unused in other HOST_TEST builds). Line count kept: relay_fault(__LINE__). */
static inline __attribute__((unused)) int serial_baud_supported(uint32_t control)
{
    /* Linux asm-generic CBAUD: accept only the console's explicit rates. */
    uint32_t baud=control&0x100f;
    return baud==0x1002 || baud==0x1005 || baud==0x100b;
}

/* Clang may lower aggregate initialization/copy to these even freestanding. */
#if !defined(N2L_LIVE_WORKBENCH) && !defined(N2L_LIVE_LOCAL_INPUT)
void *memcpy(void *d,const void *s,size_t n) { copy(d,s,(unsigned)n); return d; }
void *memset(void *d,int c,size_t n) { uint8_t *p=d; while(n--) *p++=(uint8_t)c; return d; }
#endif
static uint32_t get32(const uint8_t *p) { return (uint32_t)p[0]<<24|(uint32_t)p[1]<<16|(uint32_t)p[2]<<8|p[3]; }
static unsigned get16(const uint8_t *p) { return (unsigned)p[0]<<8|p[1]; }
static void put32(uint8_t *p,uint32_t n) { p[0]=n>>24;p[1]=n>>16;p[2]=n>>8;p[3]=n; }
static void put16(uint8_t *p,unsigned n) { p[0]=n>>8;p[1]=n; }
#include "frame_codec.h"
#define crc nv_crc
static uint8_t owner[8];
static int uart=-1, vga=-1, master=-1, slave=-1, memory=-1, child=-1, saved_flags=-1;
static struct term saved_term;
static int raw_set, healthy=1, stopping, quarantined;
static int child_exited;
static volatile uint32_t *window;
static uint8_t base[V_CELLS], target[V_CELLS], latest[V_CELLS], update[V_MAX_UPDATE];
static int have_base, have_latest, full_required=1, inflight;
static uint32_t video_seq, base_seq, target_crc, video_deadline, lease_deadline, lease_seq, input_seq;
static uint32_t video_image_deadline;
static uint32_t retired_video_seq, retired_video_crc;
static int have_retired_video;
static unsigned video_size, video_offset, video_kind;
static uint8_t outgoing[V_MAX_WIRE];
static unsigned out_size, out_offset;
static int video_transmitted, out_video_last;
static uint32_t out_video_seq;
struct control { uint8_t kind, size, data[V_PAYLOAD]; uint32_t seq, base; };
static struct control controls[8];
static unsigned ctrl_head, ctrl_count;
struct key { uint32_t seq; unsigned size, done; uint8_t data[V_INPUT_CHUNK]; };
static struct key keys[V_INPUT_WINDOW];
static unsigned key_head,key_count;
static uint8_t vga_output[4096];
static unsigned vga_size, vga_offset;

#include "diagnostic.h"

static int authorized(void)
{
    if(!healthy || quarantined || clock_error || reached(lease_deadline)) { relay_fault(__LINE__);return 0; }
    return 1;
}

static void control(unsigned kind,uint32_t seq,const uint8_t *data,unsigned n)
{
    if(ctrl_count==8 || n>V_PAYLOAD) { relay_fault(__LINE__); return; }
    struct control *c=&controls[(ctrl_head+ctrl_count)%8];
    c->kind=(uint8_t)kind;c->seq=seq;c->size=(uint8_t)n;c->base=0;
    if(n) copy(c->data,data,n);
    ++ctrl_count;
}
static void encode(unsigned kind,uint32_t seq,uint32_t b,unsigned offset,unsigned total,const uint8_t *data,unsigned size)
{
    if(size>V_PAYLOAD || (size && !data)) {relay_fault(__LINE__);return;}
    uint8_t raw[220];
    raw[0]='N';raw[1]='V';raw[2]=RELAY_VERSION;raw[3]=(uint8_t)kind;copy(raw+4,owner,8);
    put32(raw+12,seq);put32(raw+16,b);put16(raw+20,offset);put16(raw+22,total);
    if(size) copy(raw+24,data,size);
    put32(raw+24+size,crc(raw,24+size));
    out_size=nv_pack(raw,28+size,outgoing);out_offset=0;
    out_video_last=0;
}
#ifdef N2L_LIVE_WORKBENCH
#include "workbench_bridge.h"
#endif
static void sample(void)
{
    uint32_t words[TEXT_WORDS];text_words(window,words);
    for(unsigned i=0;i<TEXT_WORDS;i++)
        for(unsigned b=0;b<4;b++) latest[4*i+b]=(uint8_t)(words[i]>>(8*b));
    have_latest=1;
}
static void retire_video(void)
{
    /* A complete ACK can already be travelling when expiry/RESYNC abandons
     * this image. Recognize only its exact identity, never advance the base. */
    if(inflight) {
        retired_video_seq=video_seq;retired_video_crc=target_crc;
        have_retired_video=1;
    }
    inflight=0;full_required=1;
}
static void prepare_video(void)
{
    if(inflight || !have_latest) return;
    have_latest=0;
    if(have_base && !full_required && equal(base,latest,V_CELLS)) return;
    copy(target,latest,V_CELLS);
    unsigned n=0;
    if(have_base && !full_required) {
        for(unsigned i=0;i<V_CELLS;) {
            if(base[i]==target[i]) { ++i;continue; }
            unsigned start=i;
            while(i<V_CELLS && base[i]!=target[i]) ++i;
            if(n+4+i-start>=V_CELLS) { n=V_CELLS;break; }
            put16(update+n,start);put16(update+n+2,i-start);n+=4;
            copy(update+n,target+start,i-start);n+=i-start;
        }
    } else n=V_CELLS;
    video_kind=V_DELTA;
    if(n>=V_CELLS) { n=V_CELLS;copy(update,target,n);video_kind=V_FULL; }
    target_crc=crc(target,V_CELLS);put32(update+n,target_crc);video_size=n+4;
    video_offset=0;inflight=1;video_transmitted=0;
    if(++video_seq==0) { relay_fault(__LINE__);return; }
    uint32_t created=now();
    video_deadline=created+V_VIDEO_SEND_MS;
    video_image_deadline=created+V_VIDEO_IMAGE_MS;
}
static void next_output(void)
{
    if(out_size) return;
    if(ctrl_count) {
        struct control *c=&controls[ctrl_head];
        encode(c->kind,c->seq,c->base,0,c->size,c->data,c->size);
        ctrl_head=(ctrl_head+1)%8;--ctrl_count;return;
    }
#ifdef N2L_LIVE_WORKBENCH
    if(healthy && !stopping && !quarantined && workbench_output()) return;
#endif
    if(inflight && video_offset<video_size && healthy && !stopping && !quarantined) {
        unsigned size=video_size-video_offset;if(size>V_PAYLOAD) size=V_PAYLOAD;
        encode(video_kind,video_seq,video_kind==V_FULL?0:base_seq,video_offset,video_size,update+video_offset,size);
        video_offset+=size;
        out_video_last=video_offset==video_size;out_video_seq=video_seq;
    }
}
static void output_complete(void)
{
#ifdef N2L_LIVE_WORKBENCH
    workbench_output_complete();
#endif
    /* Encoding a final fragment is not transmission. Start ACK waiting only
     * when its last byte was accepted by the UART write, for this image. */
    if(out_video_last && inflight && out_video_seq==video_seq) {
        uint32_t completed=now();
        if(clock_error || (int32_t)(completed-video_deadline)>=0) relay_fault(__LINE__);
        else { video_transmitted=1;video_deadline=video_image_deadline; }
    }
    out_size=out_offset=0;out_video_last=0;
}
static void expire_video(void)
{
    if(!inflight || !reached(video_deadline)) return;
    if(!video_transmitted) {
        /* Do not repeatedly replace a partly transmitted image and starve its
         * completion. Hard send expiry revokes authority; no hidden retry. */
        relay_fault(__LINE__);
    } else {
        retire_video();sample();
    }
}
static void packet(const uint8_t *encoded,unsigned n)
{
    uint8_t raw[220];unsigned r=nv_unpack(encoded,n,raw);
    if(r<28 || raw[0]!='N' || raw[1]!='V' || raw[2]!=RELAY_VERSION || !equal(raw+4,owner,8) || crc(raw,r-4)!=get32(raw+r-4)) { relay_fault(__LINE__);return; }
    unsigned kind=raw[3],size=r-28;uint32_t seq=get32(raw+12);
    uint32_t packet_base=get32(raw+16);
#ifdef N2L_LIVE_WORKBENCH
    diagnostic.packets++;
#endif
    diagnose(2,kind,seq,packet_base,size);
    if(get16(raw+20) || get16(raw+22)!=size) { relay_fault(__LINE__);return; }
#ifndef N2L_LIVE_WORKBENCH
    if(packet_base) { relay_fault(__LINE__);return; }
#endif
    if(kind==V_STOP && !size && !seq && !packet_base) {
#ifdef N2L_LIVE_WORKBENCH
        diagnostic.stop=1;
#endif
        stopping=1;return;
    }
    if(stopping || !authorized()) return;
    /* Poll/read may cross the image deadline. Retire expired images before
     * accepting ACKs; a send timeout must revoke input authority as well. */
    expire_video();
    if(!authorized()) return;
#ifdef N2L_LIVE_WORKBENCH
    if(workbench_packet(kind,seq,packet_base,raw+24,size)) return;
    if(kind==V_INPUT) {
        if(!workbench_input_ready || packet_base!=workbench_service.reservation) { relay_fault(__LINE__);return; }
    } else if(packet_base) { relay_fault(__LINE__);return; }
#endif
    if(kind==V_LEASE && !size && seq==lease_seq+1) {
        lease_seq=seq;lease_deadline=now()+8000;control(V_LEASE_ACK,seq,0,0);
    } else if(kind==V_INPUT && seq==input_seq+1 && size>0 && size<=V_INPUT_CHUNK && key_count<V_INPUT_WINDOW) {
        struct key *k=&keys[(key_head+key_count)%V_INPUT_WINDOW];
        k->seq=seq;k->size=size;k->done=0;copy(k->data,raw+24,size);++key_count;input_seq=seq;
    } else if(kind==V_VIDEO_ACK && inflight && video_transmitted && seq==video_seq && size==4 && get32(raw+24)==target_crc) {
        copy(base,target,V_CELLS);base_seq=seq;have_base=1;inflight=0;full_required=0;
    } else if(kind==V_VIDEO_ACK && have_retired_video && seq==retired_video_seq && size==4 && get32(raw+24)==retired_video_crc) {
        /* Owner, record CRC, header shape and live authority were checked above.
         * Consuming this stale ACK changes no image, lease or deadline state. */
    } else if(kind==V_RESYNC && !size && !seq) {
        retire_video();sample();
    } else relay_fault(__LINE__);
}
static int reap(void)
{
    uint8_t info[128];zero(info,sizeof(info));
    long r=call(NR_waitid,1,child,(long)info,4|1,0,0); /* P_PID, WEXITED|WNOHANG */
    if(r==-10) return 1; /* ECHILD */
    if(r<0) return -1;
#ifdef N2L_LIVE_RV32
    unsigned pos=12;
#else
    unsigned pos=16;
#endif
    return info[pos]||info[pos+1]||info[pos+2]||info[pos+3];
}
static void deliver_keys(void)
{
    if(!key_count || stopping || !authorized()) return;
    struct key *k=&keys[key_head];
#ifdef N2L_LIVE_WORKBENCH
    long n=wb_input_write(&workbench_service,workbench_service.session,
                         workbench_service.reservation,k->data+k->done,k->size-k->done);
    if(n<0)n=-errno;
#else
    long n=write_(master,k->data+k->done,k->size-k->done);
#endif
    if(n>0 && (unsigned long)n<=k->size-k->done) {
        k->done+=(unsigned)n;
        if(!authorized()) return; /* retain partial/full delivery, no success ACK */
        if(k->done==k->size) {
            uint8_t size[2];put16(size,k->size);control(V_INPUT_ACK,k->seq,size,2);
#ifdef N2L_LIVE_WORKBENCH
            if(ctrl_count) controls[(ctrl_head+ctrl_count-1)%8].base=workbench_service.reservation;
#endif
            key_head=(key_head+1)%V_INPUT_WINDOW;--key_count;
        }
    } else if(n!=-11 && n!=-4) relay_fault(__LINE__);
}
#ifdef N2L_LIVE_LOCAL_INPUT
static void deliver_local(void)
{
    if(local_input.fd<0)return;
    uint32_t destination=0;
    if(!stopping && authorized()) {
#ifdef N2L_LIVE_WORKBENCH
        if(workbench_input_ready && workbench_child.state==CA_RUNNING)
            destination=workbench_service.reservation;
#else
        if(child>0 && !child_exited)destination=1;
#endif
    }
    if(!destination || destination!=local_input.reservation)
        local_input.used=local_input.offset=0;
    if(ci_step(&local_input)<0 || ci_select(&local_input,destination)<0){relay_fault(__LINE__);return;}
    if(!destination||local_input.waiting||local_input.reservation!=destination||!local_input.used||!authorized())return;
    /* Alternate bounded turns; never interleave a partly accepted host chunk. */
    if(key_count && (keys[key_head].done || !(local_turn++&1)))return;
    long n;
#ifdef N2L_LIVE_WORKBENCH
    n=wb_input_write(&workbench_service,workbench_service.session,destination,
                    local_input.data+local_input.offset,local_input.used-local_input.offset);
    if(n<0)n=-errno;
#else
    n=write_(master,local_input.data+local_input.offset,local_input.used-local_input.offset);
#endif
    if(n>0 && (unsigned long)n<=local_input.used-local_input.offset){
        local_input.offset+=(unsigned)n;
        if(local_input.offset==local_input.used)local_input.used=local_input.offset=0;
        (void)authorized(); /* Never turn consumed local bytes into a host ACK. */
    }else if(n!=-11&&n!=-4)relay_fault(__LINE__);
}
#endif
static int cleanup_child(void)
{
#ifdef N2L_LIVE_WORKBENCH
    return workbench_cleanup();
#endif
    if(child<0) return 0;
    int foreground=0;
    if(master>=0 && io(master,0x540f,&foreground)<0) foreground=0;
    /* Only the owned child session's foreground group; never the outer shell. */
    if(foreground>0 && foreground!=child) {
        long sid=call(
#ifdef N2L_LIVE_RV32
            156,
#else
            SYS_getsid,
#endif
            foreground,0,0,0,0,0);
        if(sid==child) (void)signal_(-foreground,9); else foreground=0;
    }
    (void)signal_(-child,9);(void)signal_(child,9);
    /* Bounded poll count also terminates on broken CLOCK_MONOTONIC. */
    for(unsigned tries=0;tries<100;tries++) {
#ifdef N2L_LIVE_LOCAL_INPUT
        if(local_teardown_expired())break;
#endif
        int r=reap();if(r>0) { child=-1;return 0; }
        if(r<0 || poll_(0,0,10)<0) break;
    }
    return -1;
}
static int startup(char **env)
{
    char path[128];long n=call(
#ifdef N2L_LIVE_RV32
        78,
#else
        SYS_readlinkat,
#endif
        -100,(long)"/proc/self/fd/0",(long)path,sizeof(path),0,0);
    if(n<10 || !equal(path,"/dev/pts/",9)) return -1;
    if(io(0,0x5401,&saved_term)<0 || (saved_flags=flags(0,3,0))<0) return -1;
#ifdef N2L_LIVE_LOCAL_INPUT
    const char *input_path=getenv("N2L_CONSOLE_INPUT");
    if(input_path){
        if(ci_open(&local_input,input_path)<0||local_wait()<0)return -1;
        /* Entry only, before READY: no accepted host frame is discarded. */
        if(io(0,0x540b,(void*)0)<0)return -1; /* TCFLSH / TCIFLUSH */
    }
#endif
#ifdef N2L_LIVE_HOST_TEST
    /* Test harness supplies ONLY pipes and a regular memory fixture. */
    extern char *getenv(const char *);
    const char *names[]={"N2L_TEST_UART_FD","N2L_TEST_VGA_FD","N2L_TEST_MEMORY_FD"};
    int *dest[]={&uart,&vga,&memory};
    for(unsigned i=0;i<3;i++) {
        char *value=getenv(names[i]);unsigned fd=0;
        if(!value || !*value) return -1;
        while(*value) { if(*value<'0'||*value>'9'||fd>6553) return -1;fd=fd*10+(unsigned)(*value++-'0'); }
        *dest[i]=flags((int)fd,1030,3);
        if(*dest[i]<0) return -1;
    }
    if(flags(uart,4,flags(uart,3,0)|0x800)<0 || flags(vga,4,flags(vga,3,0)|0x800)<0) return -1;
#else
    uart=open_("/dev/ttyS0",1|0x800|0x100|0x80000);
    vga=open_("/dev/tty1",1|0x800|0x100|0x80000);
    memory=open_("/dev/mem",04010000|0x80000);
    if(uart<0 || vga<0 || memory<0) return -1;
    struct term serial_term;
    if(io(uart,0x5401,&serial_term)<0 || !serial_baud_supported(serial_term.control) || (serial_term.out&1)) return -1;
    struct {uint16_t active,signal,state;} vt;
    if(io(vga,0x5603,&vt)<0 || vt.active!=1) return -1;
#endif
    long map=call(NR_mmap,0,PAGE,1,1,memory,
#ifdef N2L_LIVE_HOST_TEST
                  0
#elif defined(N2L_LIVE_RV32)
                  TEXT_BASE/4096
#else
                  TEXT_BASE
#endif
    );
    if((unsigned long)map>=(unsigned long)-4095 || !map) return -1;
    window=(volatile uint32_t *)map;
#ifdef N2L_LIVE_WORKBENCH
    (void)env;
    if(workbench_init()<0) return -1;
    struct term raw=saved_term;raw.in=0;raw.out=0;raw.local=0;raw.cc[5]=0;raw.cc[6]=1;
    if(io(0,0x5402,&raw)<0) return -1;
    raw_set=1;
    return flags(0,4,saved_flags|0x800)<0 ? -1 : 0;
#else
    master=open_("/dev/ptmx",2|0x100|0x800|0x80000);int unlock=0;
    if(master<0 || io(master,0x40045431,&unlock)<0) return -1;
    slave=(int)call(NR_ioctl,master,0x5441,2|0x100|0x80000,0,0,0);
    if(slave<0) return -1;
    struct term normal=saved_term;
    normal.in=0x500;normal.out=5;normal.local=0x800b|0x10|0x20;
    normal.cc[0]=3;normal.cc[1]=28;normal.cc[2]=127;normal.cc[3]=21;normal.cc[4]=4;
    normal.cc[5]=0;normal.cc[6]=1;normal.cc[8]=17;normal.cc[9]=19;normal.cc[10]=26;
    struct win size={30,80,0,0};
    if(io(slave,0x5402,&normal)<0 || io(slave,0x5414,&size)<0) return -1;
    struct term raw=saved_term;raw.in=0;raw.out=0;raw.local=0;raw.cc[5]=0;raw.cc[6]=1;
    if(io(0,0x5402,&raw)<0) return -1;
    raw_set=1;
    if(flags(0,4,saved_flags|0x800)<0) return -1;
    child=(int)call(NR_clone,17,0,0,0,0,0);
    if(child<0) return -1;
    if(child==0) {
        if(call(NR_setsid,0,0,0,0,0,0)<0 || io(slave,0x540e,0)<0) exit_(126);
        for(int fd=0;fd<3;fd++) if(call(NR_dup3,slave,fd,0,0,0,0)<0) exit_(126);
        /* Fixed inherited fd ceiling is not enough: close_range covers every fd. */
        if(call(
#ifdef N2L_LIVE_RV32
            436,
#else
            SYS_close_range,
#endif
            3,~0u,0,0,0,0)<0) exit_(126);
        if(call(NR_prctl,1,9,0,0,0,0)<0) exit_(126); /* parent-death SIGKILL */
        char *args[]={"/bin/sh","-i",0};char *environment[129];unsigned e=0;
        for(unsigned j=0;env[j];j++) {
            if(e>=127) exit_(126);
            if(length(env[j])<5 || !equal(env[j],"TERM=",5)) environment[e++]=env[j];
        }
        environment[e++]="TERM=linux";environment[e]=0;
        (void)call(NR_exec,(long)args[0],(long)args,(long)environment,0,0,0);exit_(126);
    }
    close_(slave);slave=-1;return 0;
#endif
}
static int relay(int argc,char **argv,char **env)
{
#ifdef N2L_LIVE_LOCAL_INPUT
    /* Capability-only path: no startup, termios, UART, mmap or child effects. */
    if(argc==2 && length(argv[1])==24 && equal(argv[1],"--console-input-contract",24)) {
        static const char capability[]="N2L-CONSOLE-INPUT/1\n";
        return write_(1,capability,sizeof(capability)-1)==sizeof(capability)-1?0:1;
    }
#endif
    if(argc!=2 || length(argv[1])!=16) return 2;
    for(unsigned i=0;i<16;i++) {
        char c=argv[1][i];unsigned x=c>='0'&&c<='9'?(unsigned)(c-'0'):c>='a'&&c<='f'?(unsigned)(c-'a'+10):99;
        if(x>15) return 2;
        owner[i/2]=(uint8_t)((owner[i/2]<<4)|x);
    }
    diagnostic_init(argv[1]);
    int result=1;
#ifdef N2L_LIVE_LOCAL_INPUT
    int local_cleanup_ok=1, end_complete=0;
#endif
    if(startup(env)<0) goto done;
    lease_deadline=now()+8000;
    if(clock_error) goto done;
#ifdef N2L_LIVE_WORKBENCH
    static const uint8_t ready[]="N2LW2\0" WB_DELETE_CONTRACT "\0IDLE";
    control(V_READY,0,ready,sizeof(ready)-1);
#else
    control(V_READY,0,0,0);
#endif
    uint32_t next_sample=now(), write_deadline=now()+2000;
    uint8_t encoded[V_MAX_WIRE];unsigned encoded_size=0, scanned=0;
    while(!stopping) {
#ifdef N2L_LIVE_WORKBENCH
        workbench_tick();
#endif
        if(!healthy || clock_error || reached(lease_deadline)) {
            /* Fail closed: expired host cannot return late frames into a shell.
             * Reap child, retain outer raw ownership until explicit STOP arrives.
             * No auto-reconnect/recovery is authorized by this quarantine. */
            if(!quarantined) { quarantined=1;relay_fault(__LINE__);(void)cleanup_child(); }
        }
        if(!quarantined && lease_seq) {
            if(reached(next_sample)) { sample();next_sample=now()+200; }
            expire_video();
            prepare_video();
        }
        next_output();
        struct pollfd_ fds[4]={{0,1,0},{child_exited?-1:master,quarantined?0:1,0},{uart,out_size?4:0,0},{vga,vga_size?4:0,0}};
        if(key_count && !quarantined) fds[1].events|=4;
        if(vga_size) fds[1].events&=~1;
        int pr=poll_(fds,4,10);
        if(pr<0 && pr!=-4) { relay_fault(__LINE__);continue; }
        (void)authorized(); /* poll may cross lease; never revive it with buffered renewal */
        if(fds[0].revents&1) {
            uint8_t in[128];long n=read_(0,in,sizeof(in));
#ifdef N2L_LIVE_WORKBENCH
            if(n>0)diagnostic.received+=(uint32_t)n;
#endif
            diagnose(1,(uint32_t)n,encoded_size,scanned,lease_seq);
            if(n<=0 && n!=-11 && n!=-4) relay_fault(__LINE__);
            for(long i=0;i<n;i++) {
                if(++scanned>V_SCAN_LIMIT) { relay_fault(__LINE__);scanned=0;encoded_size=0; }
                if(in[i]) {
                    if(encoded_size<V_MAX_WIRE) encoded[encoded_size++]=in[i]; else relay_fault(__LINE__);
                } else { packet(encoded,encoded_size);encoded_size=0;scanned=0; }
            }
        }
#ifdef N2L_LIVE_WORKBENCH
        if(key_count && workbench_input_ready
#ifdef N2L_LIVE_LOCAL_INPUT
           && !local_input.offset
#endif
        ) deliver_keys();
#else
        if(fds[1].revents&4
#ifdef N2L_LIVE_LOCAL_INPUT
           && !local_input.offset
#endif
        ) deliver_keys();
#endif
#ifdef N2L_LIVE_LOCAL_INPUT
        deliver_local();
#endif
        if(!quarantined && !vga_size && (fds[1].revents&17)) {
            long n=read_(master,vga_output,sizeof(vga_output));
            if(n>0) { vga_size=(unsigned)n;vga_offset=0; }
                else if(n==0 || n==-5) {
                    /* Shell exit: wait for host STOP before returning to original shell.
                     * Frames queued by the host must not land in its restored input. */
                    int exited=reap();
                    if(exited>0) { child=-1;child_exited=1;control(V_CHILD_EXIT,0,0,0); }
                    else if(exited<0) relay_fault(__LINE__);
                } else if(n!=-11 && n!=-4) { relay_fault(__LINE__); }
        }
        if(vga_size && (fds[3].revents&4)) {
            long n=write_(vga,vga_output+vga_offset,vga_size-vga_offset);
            if(n>0) {
#ifdef N2L_LIVE_WORKBENCH
                if(wb_output_consume(&workbench_service,workbench_service.session,
                                    workbench_service.reservation,(size_t)n)<0)relay_fault(__LINE__);
#endif
                vga_offset+=(unsigned)n;if(vga_offset==vga_size) vga_size=0;
            }
            else if(n!=-11 && n!=-4) relay_fault(__LINE__);
        }
        if(out_size && (fds[2].revents&4)) {
            long n=write_(uart,outgoing+out_offset,out_size-out_offset);
            if(n>0) { out_offset+=(unsigned)n;write_deadline=now()+2000;if(out_offset==out_size) output_complete(); }
            else if(n!=-11 && n!=-4) relay_fault(__LINE__);
        }
        if(out_size && reached(write_deadline)) relay_fault(__LINE__);
    }
    if(stopping && healthy && !quarantined && !clock_error && !key_count) result=0;
done:
#ifdef N2L_LIVE_LOCAL_INPUT
    /* A failed live session may still complete STOP cleanup. Keep that proof
     * separate from the session result so a completed END can release the
     * persistent local owner without claiming the failed session succeeded. */
    /* Existing host STOP deadline is 6s. One 5.5s absolute budget covers
     * local pause, child cleanup, pending output and END, not 7s per step. */
    local_teardown_deadline=ci_now()+5500;
    if(local_input.fd>=0){
        local_input.used=local_input.offset=0;
        if(local_wait_until(local_teardown_deadline)<0||ci_select(&local_input,0)<0||
           local_wait_until(local_teardown_deadline)<0){result=1;local_cleanup_ok=0;}
    }
#endif
    if(cleanup_child()<0){
        result=1;
#ifdef N2L_LIVE_LOCAL_INPUT
        local_cleanup_ok=0;
#endif
    }
    if(window && call(NR_unmap,(long)window,PAGE,0,0,0,0)<0){
        result=1;
#ifdef N2L_LIVE_LOCAL_INPUT
        local_cleanup_ok=0;
#endif
    }
    close_(memory);close_(slave);close_(master);close_(vga);
    if(raw_set) {
        int tr=io(0,0x5402,&saved_term), fr=flags(0,4,saved_flags);
        if(tr<0 || fr<0){
            result=1;
#ifdef N2L_LIVE_LOCAL_INPUT
            local_cleanup_ok=0;
#endif
        }
    }
    if(raw_set && uart>=0) {
        /* STOP is the host's final record. END is not acknowledged. */
        uint8_t status=(uint8_t)result;
        /* Finish an already-started independent frame before END, never splice. */
        for(unsigned tries=0;out_offset<out_size && tries<100;tries++) {
#ifdef N2L_LIVE_LOCAL_INPUT
            if(local_teardown_expired())break;
#endif
            long n=write_(uart,outgoing+out_offset,out_size-out_offset);
            if(n>0) out_offset+=(unsigned)n;
            else if(n!=-11 && n!=-4) break;
            if(out_offset<out_size) (void)poll_(0,0,10);
        }
        if(out_offset!=out_size) {
#ifdef N2L_LIVE_LOCAL_INPUT
            ci_close(&local_input);
#endif
            close_(uart);return 1;
        }
        encode(V_END,0,0,0,1,&status,1);
        for(unsigned tries=0;out_offset<out_size && tries<100;tries++) {
#ifdef N2L_LIVE_LOCAL_INPUT
            if(local_teardown_expired())break;
#endif
            long n=write_(uart,outgoing+out_offset,out_size-out_offset);
            if(n>0) out_offset+=(unsigned)n;
            else if(n!=-11 && n!=-4) break;
            if(out_offset<out_size) (void)poll_(0,0,10);
        }
        if(out_offset!=out_size) result=1;
#ifdef N2L_LIVE_LOCAL_INPUT
        else end_complete=1;
#endif
    }
#ifdef N2L_LIVE_LOCAL_INPUT
    if(local_teardown_expired()){result=1;local_cleanup_ok=0;}
    if(local_input.fd>=0){
        /* Release only after complete END and successful cleanup, including
         * when END truthfully reports an earlier live-session failure. Host
         * still refuses END status 1. This final exchange gets at most 2.5s. */
        uint64_t release_deadline=ci_now()+2500;
        if(!raw_set||uart<0||!local_cleanup_ok||!end_complete || ci_release(&local_input)<0 ||
           local_wait_until(release_deadline)<0)result=1;
        ci_close(&local_input);
    }
#endif
    close_(uart);
    diagnostic_dump(result);
    return result;
}
#if defined(N2L_LIVE_RV32) && !defined(N2L_LIVE_WORKBENCH) && !defined(N2L_LIVE_LOCAL_INPUT)
void start(long *stack) { int argc=(int)*stack;char **argv=(char **)(stack+1);exit_(relay(argc,argv,argv+argc+1)); }
__asm__(".text\n.globl _start\n_start:\nmv a0,sp\nandi sp,sp,-16\ncall start\n");
#else
int main(int argc,char **argv,char **env) { return relay(argc,argv,env); }
#endif

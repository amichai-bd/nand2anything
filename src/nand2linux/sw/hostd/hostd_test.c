/* Native unit test of n2l-hostd's assembly logic (issue #162): injected records over a
 * temporary directory instead of /dev/n2l_hostwin and /host. Compiled with
 * -DN2L_HOSTD_TEST (no main in hostd.c) by src/nand2linux/tools/tests/test_n2l_hostd.py:
 *   cc -std=c11 -D_GNU_SOURCE -DN2L_HOSTD_TEST -Wall -Wextra -Werror -I sw/workbench \
 *      sw/hostd/hostd.c sw/hostd/hostd_test.c sw/workbench/sha256.c -o hostd_test
 *   ./hostd_test <fresh empty directory>
 * Prints one PASS line per case and "ALL HOSTD CASES PASS"; a failure aborts with its line. */
#include "hostd.h"
#include <dirent.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

#define T(x) do{if(!(x)){fprintf(stderr,"HOSTD FAIL %d: %s\n",__LINE__,#x);exit(1);}}while(0)

static char root[HOSTD_ROOT_MAX];
static char last_log[160];
static unsigned logs;
static int record_log(const char *line){snprintf(last_log,sizeof last_log,"%s",line);logs++;return 0;}

static void digest_of(const unsigned char *data,size_t n,unsigned char out[32]){struct wb_sha256 s;wb_sha_init(&s);wb_sha_update(&s,data,n);wb_sha_final(&s,out);}

static struct hostd_desc desc(uint32_t seq,const char *name,const unsigned char *whole,size_t whole_len,uint32_t size){
    struct hostd_desc d={.seq=seq,.size=size,.offset=0,.capability=0x4d420100u};
    memset(d.name,0,sizeof d.name);memcpy(d.name,name,strlen(name));digest_of(whole,whole_len,d.sha256);return d;
}

static long file_size(const char *name){char p[HOSTD_ROOT_MAX+64];struct stat st;snprintf(p,sizeof p,"%s/%s",root,name);return stat(p,&st)?-1:(long)st.st_size;}
static int file_mode(const char *name){char p[HOSTD_ROOT_MAX+64];struct stat st;snprintf(p,sizeof p,"%s/%s",root,name);return stat(p,&st)?-1:(int)(st.st_mode&0777);}
static int read_file(const char *name,unsigned char *out,size_t cap){
    char p[HOSTD_ROOT_MAX+64];snprintf(p,sizeof p,"%s/%s",root,name);int fd=open(p,O_RDONLY);if(fd<0)return -1;
    ssize_t n=read(fd,out,cap);close(fd);return (int)n;
}
static long pending_size(struct hostd_state *st){struct stat info;return fstat(st->fd,&info)?-1:(long)info.st_size;}
static unsigned entries(void){DIR *d=opendir(root);T(d);unsigned n=0;struct dirent *e;while((e=readdir(d)))if(strcmp(e->d_name,".")&&strcmp(e->d_name,".."))n++;closedir(d);return n;}

static void name_rules(void){
    unsigned char raw[32];char out[32];
    memset(raw,0,32);memcpy(raw,"hello.txt",9);T(hostd_valid_name(raw,out)&&strcmp(out,"hello.txt")==0);
    memset(raw,0,32);T(!hostd_valid_name(raw,out));                       /* empty */
    memset(raw,'a',32);T(!hostd_valid_name(raw,out));                     /* 32 bytes, no NUL */
    memset(raw,'a',31);raw[31]=0;T(hostd_valid_name(raw,out)&&strlen(out)==31);
    memset(raw,0,32);memcpy(raw,"a/b",3);T(!hostd_valid_name(raw,out));
    memset(raw,0,32);raw[0]='.';T(!hostd_valid_name(raw,out));
    memset(raw,0,32);raw[0]='.';raw[1]='.';T(!hostd_valid_name(raw,out));
    memset(raw,0,32);memcpy(raw,"...",3);T(hostd_valid_name(raw,out));
    memset(raw,0,32);memcpy(raw,"ab",2);raw[5]='x';T(!hostd_valid_name(raw,out)); /* byte after the NUL */
    memset(raw,0,32);memcpy(raw,".n2l-owned",10);T(!hostd_valid_name(raw,out));
    puts("PASS name rules: 1..31 bytes, NUL padding, no '/', not . or ..");
}

static void decode_layout(void){
    unsigned char head[80];struct hostd_desc d;
    for(unsigned i=0;i<80;i++)head[i]=(unsigned char)i;
    head[0]=0x78;head[1]=0x56;head[2]=0x34;head[3]=0x12;
    hostd_decode(head,&d);
    T(d.seq==0x12345678u&&d.size==0x07060504u&&d.offset==0x0b0a0908u&&d.capability==0x0f0e0d0cu);
    T(d.name[0]==16&&d.name[31]==47&&d.sha256[0]==48&&d.sha256[31]==79);
    puts("PASS record head: seq/size/offset/capability little endian, name at 16, sha256 at 48");
}

static void single_chunk(void){
    struct hostd_state st;T(hostd_init(&st,root,record_log)==0);
    static unsigned char data[1000];for(unsigned i=0;i<sizeof data;i++)data[i]=(unsigned char)(i*7);
    struct hostd_desc d=desc(1,"one.bin",data,sizeof data,sizeof data);
    T(hostd_apply(&st,&d,data)==HOSTD_COMPLETED);
    T(file_size("one.bin")==1000&&file_mode("one.bin")==0444&&file_size("one.bin.part")==-1);
    static unsigned char back[1000];T(read_file("one.bin",back,sizeof back)==1000&&memcmp(back,data,1000)==0);
    T(st.fd<0&&entries()==1);
    /* the empty file: size 0, digest of nothing */
    struct hostd_desc e=desc(2,"empty",data,0,0);
    T(hostd_apply(&st,&e,data)==HOSTD_COMPLETED&&file_size("empty")==0&&file_mode("empty")==0444);
    puts("PASS single chunk: digest match publishes NAME (0444), no .part remains; empty file");
}

static void multi_chunk_and_replace(void){
    struct hostd_state st;T(hostd_init(&st,root,record_log)==0);
    static unsigned char data[150000];for(unsigned i=0;i<sizeof data;i++)data[i]=(unsigned char)(i^(i>>8));
    uint32_t sizes[3]={65536,65536,150000-2*65536};size_t at=0;
    for(unsigned c=0;c<3;c++){
        struct hostd_desc d=desc(10+c,"big.bin",data,sizeof data,sizes[c]);
        enum hostd_result r=hostd_apply(&st,&d,data+at);at+=sizes[c];
        if(c<2){T(r==HOSTD_APPENDED&&pending_size(&st)==(long)at&&file_size("big.bin")==-1);}
        else T(r==HOSTD_COMPLETED);
    }
    T(file_size("big.bin")==150000&&file_size("big.bin.part")==-1&&file_mode("big.bin")==0444);
    static unsigned char back[150000];T(read_file("big.bin",back,sizeof back)==150000&&memcmp(back,data,150000)==0);
    /* a re-drop cannot replace a file published by either writer */
    struct hostd_desc d=desc(20,"big.bin",data,5,5);
    T(hostd_apply(&st,&d,data)==HOSTD_FAILED&&file_size("big.bin")==150000);
    T(read_file("big.bin",back,sizeof back)==150000&&memcmp(back,data,150000)==0);
    puts("PASS multi-chunk: 64 KiB + 64 KiB + tail accumulate into .part, publish on digest match, re-drop refuses without changing published bytes");
}

static void mismatch_keeps_part_and_new_name_truncates(void){
    struct hostd_state st;T(hostd_init(&st,root,record_log)==0);
    static unsigned char a[300],b[200];memset(a,'A',sizeof a);memset(b,'B',sizeof b);
    /* first chunk of a two-chunk file: digest does not match yet, .part stays */
    struct hostd_desc d1=desc(30,"first",a,sizeof a,100);
    T(hostd_apply(&st,&d1,a)==HOSTD_APPENDED&&pending_size(&st)==100&&file_size("first")==-1);
    /* a different NAME starts over: the old .part is discarded */
    struct hostd_desc d2=desc(31,"second",b,sizeof b,sizeof b);
    T(hostd_apply(&st,&d2,b)==HOSTD_COMPLETED&&file_size("first.part")==-1&&file_size("second")==200);
    /* same NAME but a different complete-file digest: starts from scratch, not appended */
    struct hostd_desc d3=desc(32,"first",a,sizeof a,100);
    T(hostd_apply(&st,&d3,a)==HOSTD_APPENDED&&pending_size(&st)==100);
    struct hostd_desc d4=desc(33,"first",a,150,100);
    T(hostd_apply(&st,&d4,a)==HOSTD_APPENDED&&pending_size(&st)==100);   /* truncated, then 100 */
    struct hostd_desc d5=desc(34,"first",a,150,50);
    T(hostd_apply(&st,&d5,a+100)==HOSTD_COMPLETED&&file_size("first")==150&&file_size("first.part")==-1);
    /* a chunk with wrong bytes never matches: the .part is kept for the host to continue */
    struct hostd_desc d6=desc(35,"wrong",a,sizeof b,sizeof b);   /* digest of 200 'A's, bytes are 'B's */
    T(hostd_apply(&st,&d6,b)==HOSTD_APPENDED&&pending_size(&st)==200&&file_size("wrong")==-1);
    hostd_discard(&st);
    puts("PASS mismatch keeps .part; a new NAME or a new digest truncates; digest match after continuation publishes");
}

static void rejected_chunks(void){
    struct hostd_state st;T(hostd_init(&st,root,record_log)==0);
    static unsigned char a[64];memset(a,'Z',sizeof a);
    struct hostd_desc d1=desc(40,"partial",a,sizeof a,32);
    T(hostd_apply(&st,&d1,a)==HOSTD_APPENDED&&pending_size(&st)==32);
    logs=0;
    struct hostd_desc bad=desc(41,"x/y",a,sizeof a,32);
    T(hostd_apply(&st,&bad,a)==HOSTD_REJECTED&&logs==1&&strstr(last_log,"illegal NAME"));
    T(file_size("partial.part")==-1&&st.fd<0);                       /* the .part was discarded */
    unsigned before=entries();
    struct hostd_desc dot=desc(42,"..",a,sizeof a,32);
    T(hostd_apply(&st,&dot,a)==HOSTD_REJECTED&&entries()==before);   /* nothing created outside a name */
    struct hostd_desc huge=desc(43,"huge",a,sizeof a,HOSTD_WINDOW_BYTES+1);
    T(hostd_apply(&st,&huge,a)==HOSTD_REJECTED&&file_size("huge.part")==-1);
    /* the daemon keeps working after a rejection */
    struct hostd_desc ok=desc(44,"after",a,sizeof a,sizeof a);
    T(hostd_apply(&st,&ok,a)==HOSTD_COMPLETED&&file_size("after")==64);
    puts("PASS rejected chunks: illegal NAME or oversize is logged, discards the .part, and the next drop works");
}

static void shared_writer_safety(void){
    struct hostd_state a,b;T(!hostd_init(&a,root,record_log)&&!hostd_init(&b,root,record_log));
    unsigned char data[8]="abcdefg",back[8];char path[HOSTD_ROOT_MAX+64];
    snprintf(path,sizeof path,"%s/.n2l-hostd-leftover",root);
    int fd=open(path,O_CREAT|O_EXCL|O_WRONLY,0600);T(fd>=0&&write(fd,"keep",4)==4);close(fd);
    struct hostd_desc reserved=desc(80,".n2l-hostd-leftover",data,7,7);
    T(hostd_apply(&a,&reserved,data)==HOSTD_REJECTED);
    T(read_file(".n2l-hostd-leftover",back,8)==4&&!memcmp(back,"keep",4));
    snprintf(path,sizeof path,"%s/link",root);T(!symlink("one.bin",path));
    struct hostd_desc sym=desc(81,"link",data,7,7);
    T(hostd_apply(&a,&sym,data)==HOSTD_FAILED&&file_size("one.bin")==1000);
    struct stat info;T(!lstat(path,&info)&&S_ISLNK(info.st_mode));
    /* Two publishers, disjoint temporaries, same visible name: exactly one wins. */
    struct hostd_desc d=desc(82,"race",data,7,3);
    T(hostd_apply(&a,&d,data)==HOSTD_APPENDED&&hostd_apply(&b,&d,data)==HOSTD_APPENDED);
    T(strcmp(a.temporary,b.temporary));
    d.size=4;T(hostd_apply(&a,&d,data+3)==HOSTD_COMPLETED);
    T(hostd_apply(&b,&d,data+3)==HOSTD_FAILED);
    T(read_file("race",back,8)==7&&!memcmp(back,data,7));
    /* NAME.part is an ordinary published file; old predictable temp paths are never touched. */
    d=desc(83,"safe.part",data,7,7);T(hostd_apply(&a,&d,data)==HOSTD_COMPLETED);
    d=desc(84,"safe",data,7,3);T(hostd_apply(&a,&d,data)==HOSTD_APPENDED);
    T(read_file("safe.part",back,8)==7&&!memcmp(back,data,7));hostd_discard(&a);
    /* A real ENOSPC write from /dev/full fails and removes only our temporary. */
    d=desc(85,"nospace",data,7,3);T(hostd_apply(&a,&d,data)==HOSTD_APPENDED);
    fd=open("/dev/full",O_WRONLY);T(fd>=0&&dup2(fd,a.fd)==a.fd);close(fd);
    d.size=4;T(hostd_apply(&a,&d,data+3)==HOSTD_FAILED&&file_size("nospace")==-1);
    static unsigned char chunk[HOSTD_WINDOW_BYTES];memset(chunk,42,sizeof chunk);
    d=desc(86,"too-large",data,7,sizeof chunk);
    for(int i=0;i<4;i++)T(hostd_apply(&a,&d,chunk)==HOSTD_APPENDED);
    T(hostd_apply(&a,&d,chunk)==HOSTD_REJECTED&&a.fd<0&&file_size("too-large")==-1);
    T(read_file(".n2l-hostd-leftover",back,8)==4&&!memcmp(back,"keep",4));
    puts("PASS shared writers: reserved leftovers, symlink refusal, concurrent no-replace, .part collision, ENOSPC, size cap");
}

int main(int argc,char **argv){
    T(argc==2&&strlen(argv[1])<HOSTD_ROOT_MAX);
    snprintf(root,sizeof root,"%s",argv[1]);
    struct stat st;T(stat(root,&st)==0&&S_ISDIR(st.st_mode)&&entries()==0);
    name_rules();decode_layout();single_chunk();multi_chunk_and_replace();mismatch_keeps_part_and_new_name_truncates();rejected_chunks();shared_writer_safety();
    puts("ALL HOSTD CASES PASS");return 0;
}

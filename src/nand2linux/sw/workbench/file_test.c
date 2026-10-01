/* Host-only file/syscall fixtures, all paths supplied by owned workdir runner. */
#include "worker_files.h"
#include <errno.h>
#include <fcntl.h>
#include <dirent.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>
#define T(x) do{if(!(x)){fprintf(stderr,"FILE FAIL %d: %s errno=%d\n",__LINE__,#x,errno);exit(1);}}while(0)
static uint32_t request;
static char base[4096];
static void pathname(char*out,const char*name){T(strlen(base)+strlen(name)+2<4096);strcpy(out,base);strcat(out,"/");strcat(out,name);}
static struct wb_packet step(struct wf*f,enum wb_request op,const void*data,unsigned length,uint32_t seq,uint64_t offset){
    struct wb_packet p={0};p.id=++request;p.request=op;p.length=length;p.sequence=seq;p.offset=offset;
    if(length)memcpy(p.data,data,length);
    wf_dispatch(f,&p);return p;
}
static void digest(const void*data,size_t n,unsigned char out[32]){struct wb_sha256 h;wb_sha_init(&h);wb_sha_update(&h,data,n);wb_sha_final(&h,out);}
static void sha_tests(void){
    static const char *expected[]={"e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855","ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"};
    for(unsigned j=0;j<2;j++){unsigned char out[32];digest(j?"abc":"",j?3:0,out);for(unsigned i=0;i<32;i++){unsigned byte;T(sscanf(expected[j]+2*i,"%2x",&byte)==1);T(out[i]==byte);}}
    struct wb_sha256 a,b;wb_sha_init(&a);wb_sha_init(&b);unsigned char data[256];for(unsigned i=0;i<256;i++)data[i]=(unsigned char)i;
    for(unsigned i=0;i<1024;i++)wb_sha_update(&a,data,256);
    for(unsigned i=0;i<WF_LIMIT;i++)wb_sha_update(&b,data+(i%256),1);
    unsigned char x[32],y[32];wb_sha_final(&a,x);wb_sha_final(&b,y);T(!memcmp(x,y,32));
    printf("SHA256-256K:");for(unsigned i=0;i<32;i++)printf("%02x",x[i]);puts("");
    puts("PASS SHA empty/abc vectors and fragmented256KiB digest");
}
static struct wb_packet begin(struct wf*f,enum wf_kind kind,const char*path,unsigned length,const unsigned char sha[32]){
    struct wf_begin b={.kind=kind,.path_bytes=(uint32_t)strlen(path)+1,.length=length};if(sha)memcpy(b.sha256,sha,32);
    struct wb_packet p=step(f,WB_FILE_BEGIN,&b,sizeof(b),0,0);T(p.outcome==WB_OK);
    size_t at=0;while(at<b.path_bytes){size_t n=b.path_bytes-at;if(n>WB_CHUNK)n=WB_CHUNK;p=step(f,WB_FILE_PATH,path+at,(unsigned)n,0,at);T(p.outcome==WB_OK);at+=n;}
    return step(f,WB_FILE_COMMIT,NULL,0,0,0);
}
static void seal_data(struct wf*f,const char*path,const unsigned char*data,unsigned n){
    unsigned char hash[32];digest(data,n,hash);T(begin(f,WF_UPLOAD,path,n,hash).outcome==WB_OK);
    for(unsigned at=0,seq=0;at<n;seq++){unsigned count=n-at;if(count>128)count=128;struct wb_packet p=step(f,WB_FILE_CHUNK,data+at,count,seq,at);T(p.outcome==WB_OK&&p.offset==at+count);at+=count;}
    T(step(f,WB_FILE_SEAL,NULL,0,0,0).state==WF_SEALED);
}
static void close_clean(struct wf*f){T(step(f,WB_FILE_CANCEL,NULL,0,0,0).cleanup==WB_CLEAN_COMPLETE);wf_dispose(f);}
static void roundtrip(void){
    unsigned char*data=malloc(WF_LIMIT);T(data);for(unsigned i=0;i<WF_LIMIT;i++)data[i]=(unsigned char)i;
    struct wf f;wf_init(&f);char path[4096];pathname(path,"large.bin");wf_test_write_limit=3;seal_data(&f,path,data,WF_LIMIT);wf_test_write_limit=0;
    uint32_t mode=0700;T(step(&f,WB_FILE_MODE,&mode,sizeof(mode),0,0).outcome==WB_OK);
    T(step(&f,WB_FILE_PUBLISH,NULL,0,0,0).state==WF_DONE);struct stat st;T(stat(path,&st)==0&&(st.st_mode&0777)==0700&&st.st_size==WF_LIMIT);
    T(begin(&f,WF_READ,path,WF_LIMIT,NULL).outcome==WB_OK);
    unsigned at=0,seq=0;struct wb_packet p;
    do{p=step(&f,WB_FILE_NEXT,NULL,0,seq++,at);T(p.outcome==WB_OK);if(p.count){T(p.offset==at&&p.length==(unsigned)p.count);T(!memcmp(data+at,p.data,p.length));at+=p.length;}}while(p.state!=WF_DONE);
    unsigned char hash[32];digest(data,WF_LIMIT,hash);T(at==WF_LIMIT&&p.length==32&&!memcmp(hash,p.data,32));wf_dispose(&f);
    pathname(path,"empty.bin");wf_init(&f);seal_data(&f,path,data,0);T(step(&f,WB_FILE_PUBLISH,NULL,0,0,0).state==WF_DONE);wf_dispose(&f);free(data);
    puts("PASS real256KiB short-write upload/seal0700/no-replace/read SHA roundtrip and empty file");
}
static void conflicts(void){
    struct wf f;wf_init(&f);char path[4096];pathname(path,"large.bin");unsigned char data[]={0,255,1,2};seal_data(&f,path,data,sizeof(data));
    struct wb_packet p=step(&f,WB_FILE_PUBLISH,NULL,0,0,0);T(p.state==WF_CONFLICT&&p.error==EEXIST);
    struct stat st;T(stat(path,&st)==0&&st.st_size==WF_LIMIT);
    char name[256];memset(name,'q',255);name[255]=0;
    T(step(&f,WB_FILE_RETARGET,name,128,0,0).state==WF_CONFLICT);
    T(step(&f,WB_FILE_RETARGET,name+128,128,0,128).state==WF_SEALED);
    T(step(&f,WB_FILE_PUBLISH,NULL,0,0,0).state==WF_DONE);wf_dispose(&f);
    pathname(path,"bad-hash");wf_init(&f);unsigned char hash[32]={0};T(begin(&f,WF_UPLOAD,path,0,hash).outcome==WB_OK);
    T(step(&f,WB_FILE_SEAL,NULL,0,0,0).error==EBADMSG);close_clean(&f);T(access(path,F_OK)<0);
    pathname(path,"bad-sequence");wf_init(&f);digest(data,sizeof(data),hash);T(begin(&f,WF_UPLOAD,path,sizeof(data),hash).outcome==WB_OK);
    T(step(&f,WB_FILE_CHUNK,data,sizeof(data),1,0).state==WF_FAILED);close_clean(&f);
    puts("PASS conflict preserves old file; explicit255-byte retarget, bad hash/sequence cancel");
}
static void ownership_faults(void){
    struct wf space;wf_init(&space);char space_path[4096];pathname(space_path,"no-space");unsigned char expected[32];digest("abc",3,expected);
    T(begin(&space,WF_UPLOAD,space_path,3,expected).outcome==WB_OK);
    wf_test_fail_phase=WF_WRITE_CALL;wf_test_fail_errno=ENOSPC;
    struct wb_packet failure=step(&space,WB_FILE_CHUNK,"abc",3,0,0);
    wf_test_fail_phase=wf_test_fail_errno=0;T(failure.error==ENOSPC&&failure.phase==WF_WRITE_CALL);close_clean(&space);

    for(int phase=WF_LINK;phase<=WF_SYNC_DIR;phase++){
        struct wf f;wf_init(&f);char name[64],path[4096];T(snprintf(name,sizeof(name),"fault-%d",phase)>0);pathname(path,name);seal_data(&f,path,(unsigned char*)"abc",3);
        wf_test_fail_phase=phase;struct wb_packet p=step(&f,WB_FILE_PUBLISH,NULL,0,0,0);wf_test_fail_phase=0;
        T(p.outcome==WB_UNKNOWN&&p.phase==(unsigned)phase);T(step(&f,WB_FILE_CANCEL,NULL,0,0,0).outcome==WB_UNKNOWN);
        if(phase!=WF_LINK)T(access(path,F_OK)==0);
        wf_dispose(&f); /* uncertain paths intentionally retained for fixture disposal */
    }
    struct wf f;wf_init(&f);char path[4096];pathname(path,"replaced");seal_data(&f,path,(unsigned char*)"abc",3);
    T(unlinkat(f.parent,f.temp,0)==0);int foreign=openat(f.parent,f.temp,O_WRONLY|O_CREAT|O_EXCL,0600);T(foreign>=0);T(write(foreign,"foreign",7)==7);close(foreign);
    T(step(&f,WB_FILE_CANCEL,NULL,0,0,0).outcome==WB_UNKNOWN);struct stat st;T(fstatat(f.parent,f.temp,&st,0)==0&&st.st_size==7);wf_dispose(&f);
    wf_init(&f);pathname(path,"mutated");seal_data(&f,path,(unsigned char*)"abc",3);T(pwrite(f.fd,"xyz",3,0)==3);
    T(step(&f,WB_FILE_CANCEL,NULL,0,0,0).outcome==WB_UNKNOWN);T(fstatat(f.parent,f.temp,&st,0)==0);wf_dispose(&f);
    puts("PASS possible-publication faults stay UNKNOWN; replaced/modified temp never deleted");
}
static void browse(void){
    char path[4096];pathname(path,"raw-\377-name");int fd=open(path,O_CREAT|O_EXCL|O_WRONLY,0600);T(fd>=0);close(fd);
    struct wf f;wf_init(&f);T(begin(&f,WF_LIST,base,0,NULL).outcome==WB_OK);
    int raw=0,longname=0;unsigned seq=0;uint64_t off=0;char name[256];
    for(unsigned i=0;i<200;i++){
        struct wb_packet p=step(&f,WB_FILE_NEXT,NULL,0,seq,off);T(p.outcome==WB_OK);
        if(p.state==WF_DONE)break;
        T(p.count>=0&&p.count<=255&&off+p.length<sizeof(name));memcpy(name+off,p.data,p.length);off+=p.length;
        if(off==(unsigned)p.count){name[off]=0;if(!strcmp(name,"raw-\377-name"))raw=1;if(off==255)longname=1;off=0;seq++;}
    }
    T(f.state==WF_DONE&&raw&&longname);wf_dispose(&f);
    wf_init(&f);T(begin(&f,WF_STAT,path,0,NULL).outcome==WB_OK);T(f.state==WF_DONE);wf_dispose(&f);
    puts("PASS directory pagination/255-byte fragments/non-UTF8 names and stat outside host convention");
}
static uint64_t fake_time;
static uint64_t fake_clock(void){return fake_time;}
static uint64_t now(void){struct timespec t;T(clock_gettime(CLOCK_MONOTONIC,&t)==0);return(uint64_t)t.tv_sec*1000+(uint64_t)t.tv_nsec/1000000;}
static const struct wb_packet *await_event(struct wb*s){uint64_t end=now()+1500;while(!wb_file_event(s)&&now()<end){wb_tick(s);usleep(1000);}T(wb_file_event(s));return wb_file_event(s);}
static void consume(struct wb*s){const struct wb_packet*p=wb_file_event(s);T(p);T(wb_file_event_consume(s,42,s->file_id,p->id)==0);}
static void cleanup(struct wb*s){wb_test_clock=NULL;wb_cleanup_start(s);uint64_t end=now()+1500;while(s->cleanup!=WB_CLEAN_COMPLETE&&now()<end){wb_tick(s);usleep(1000);}T(s->cleanup==WB_CLEAN_COMPLETE);}
static void ipc_upload_start(struct wb*s,const char*path){
    struct wf_begin b={.kind=WF_UPLOAD,.path_bytes=(uint32_t)strlen(path)+1};digest("",0,b.sha256);
    T(wb_file_request(s,42,1,WB_FILE_BEGIN,0,0,&b,sizeof(b))==0);T(await_event(s)->outcome==WB_OK);consume(s);
    for(unsigned at=0;at<b.path_bytes;){unsigned n=b.path_bytes-at;if(n>128)n=128;T(wb_file_request(s,42,1,WB_FILE_PATH,0,at,path+at,n)==0);T(await_event(s)->outcome==WB_OK);consume(s);at+=n;}
    T(wb_file_request(s,42,1,WB_FILE_COMMIT,0,0,NULL,0)==0);T(await_event(s)->outcome==WB_OK);consume(s);
    T(wb_file_request(s,42,1,WB_FILE_SEAL,0,0,NULL,0)==0);T(await_event(s)->outcome==WB_OK);consume(s);
}
static void actual_publication_death(void){
    for(int after=0;after<2;after++){
        struct wb s;struct wb_hooks h={0};char path[4096];pathname(path,after?"dead-after-link":"dead-before-link");
        T(wb_init(&s,42,WB_CONTRACT,100,h)==0);wf_test_stall_phase=after?WF_UNLINK:WF_LINK;
        T(wb_worker_start(&s,path)==0);wf_test_stall_phase=0;ipc_upload_start(&s,path);
        T(wb_file_request(&s,42,1,WB_FILE_PUBLISH,0,0,NULL,0)==0);
        T(await_event(&s)->outcome==WB_UNKNOWN);T(wb_file_event(&s)->cleanup==WB_CLEAN_INCOMPLETE);
        cleanup(&s);T((access(path,F_OK)==0)==after);T(s.operation==WB_UNKNOWN);
    }
    puts("PASS actual stalled worker death before/after link; publication UNKNOWN and independent cleanup");
}
static void descriptor_errors(void){
    struct wf f;wf_init(&f);struct wf_begin b={.kind=WF_UPLOAD,.path_bytes=4097};
    T(step(&f,WB_FILE_BEGIN,&b,sizeof(b),0,0).error==EINVAL);close_clean(&f);
    wf_init(&f);b.path_bytes=4;T(step(&f,WB_FILE_BEGIN,&b,sizeof(b),0,0).outcome==WB_OK);
    T(step(&f,WB_FILE_PATH,"/x",2,0,1).error==EINVAL);close_clean(&f);
    wf_init(&f);T(step(&f,WB_FILE_BEGIN,&b,sizeof(b),0,0).outcome==WB_OK);
    T(step(&f,WB_FILE_COMMIT,NULL,0,0,0).error==EINVAL);close_clean(&f);
    puts("PASS descriptor bound/order/incomplete commit rejection without filesystem action");
}
static unsigned temporary_count(const char*directory){
    DIR*d=opendir(directory);T(d);unsigned count=0;struct dirent*entry;
    while((entry=readdir(d)))if(!strncmp(entry->d_name,".n2l-",5))count++;
    T(closedir(d)==0);return count;
}
static void idle_worker_loss(void){
    /* Six actual death/cancel boundaries, plus published/cancelled controls. */
    for(unsigned terminal=0;terminal<5;terminal++)for(unsigned cancel=0;cancel<2;cancel++){
        char name[64],directory[4096],path[4096];T(snprintf(name,sizeof(name),"idle-%u-%u",terminal,cancel)>0);pathname(directory,name);T(mkdir(directory,0700)==0);
        T(strlen(directory)+6<sizeof(path));strcpy(path,directory);strcat(path,"/file");
        struct wb s;struct wb_hooks h={0};T(wb_init(&s,42,WB_CONTRACT,1000,h)==0);T(wb_worker_start(&s,path)==0);
        /* A separately owned real child proves worker loss sends no child signal. */
        pid_t child=fork();T(child>=0);if(!child){for(;;)pause();}s.child=child;s.child_state=WB_RUNNING;
        if(terminal==0){
            struct wf_begin b={.kind=WF_UPLOAD,.path_bytes=(uint32_t)strlen(path)+1};digest("",0,b.sha256);
            T(wb_file_request(&s,42,1,WB_FILE_BEGIN,0,0,&b,sizeof(b))==0);T(await_event(&s)->outcome==WB_OK);consume(&s);
            for(unsigned at=0;at<b.path_bytes;){unsigned n=b.path_bytes-at;if(n>128)n=128;T(wb_file_request(&s,42,1,WB_FILE_PATH,0,at,path+at,n)==0);T(await_event(&s)->outcome==WB_OK);consume(&s);at+=n;}
            T(wb_file_request(&s,42,1,WB_FILE_COMMIT,0,0,NULL,0)==0);T(await_event(&s)->state==WF_RECEIVING);consume(&s);
        }else ipc_upload_start(&s,path);
        if(terminal==2){int fd=open(path,O_CREAT|O_EXCL|O_WRONLY,0600);T(fd>=0);close(fd);}
        if(terminal==2||terminal==3){T(wb_file_request(&s,42,1,WB_FILE_PUBLISH,0,0,NULL,0)==0);T(await_event(&s)->state==(terminal==2?WF_CONFLICT:WF_DONE));consume(&s);}
        if(terminal==4){T(wb_file_request(&s,42,1,WB_FILE_CANCEL,0,0,NULL,0)==0);T(await_event(&s)->state==WF_CANCELLED);consume(&s);}
        T(!s.worker_busy&&!s.file_event&&s.file_active==(terminal<3));uint32_t last=s.file_request.id;
        T(temporary_count(directory)==(terminal<3?1u:0u));
        if(cancel)wb_worker_cancel(&s);else T(kill(s.worker,SIGKILL)==0);
        uint64_t end=now()+1000;while(s.worker&&now()<end){wb_tick(&s);usleep(1000);}T(!s.worker);
        T(kill(child,0)==0&&s.child_state==WB_RUNNING);
        if(terminal<3){const struct wb_packet*p=wb_file_event(&s);T(p&&p->id==last&&s.file_id==1&&p->outcome==WB_UNKNOWN&&p->cleanup==WB_CLEAN_INCOMPLETE);struct wb_packet saved=*p;wb_worker_cancel(&s);wb_tick(&s);T(!memcmp(&saved,wb_file_event(&s),sizeof(saved)));}
        else T(!wb_file_event(&s)&&s.operation==WB_OK);
        T(temporary_count(directory)==(terminal<3?1u:0u));cleanup(&s);
        if(terminal<3)T(wb_file_event(&s)->cleanup==WB_CLEAN_INCOMPLETE&&s.cleanup==WB_CLEAN_COMPLETE);
    }
    puts("PASS actual idle receiving/sealed/conflict worker death/cancel -> attributed UNKNOWN, temp retained, child untouched; terminal controls stable");
}
static void guardian(void){
    struct wb s;struct wb_hooks hooks={0};char path[4096];pathname(path,"ipc-file");T(wb_init(&s,42,WB_CONTRACT,1000,hooks)==0);T(wb_worker_start(&s,path)==0);
    struct wf_begin b={.kind=WF_UPLOAD,.path_bytes=(uint32_t)strlen(path)+1};digest("",0,b.sha256);
    T(wb_file_request(&s,41,1,WB_FILE_BEGIN,0,0,&b,sizeof(b))<0&&errno==ESTALE);
    T(wb_file_request(&s,42,1,WB_FILE_BEGIN,0,0,&b,sizeof(b))==0);T(await_event(&s)->state==WF_ASSEMBLY);
    T(wb_file_request(&s,42,1,WB_FILE_PATH,0,0,path,b.path_bytes)<0&&errno==EBUSY);consume(&s);
    for(unsigned at=0;at<b.path_bytes;){unsigned n=b.path_bytes-at;if(n>128)n=128;T(wb_file_request(&s,42,1,WB_FILE_PATH,0,at,path+at,n)==0);T(await_event(&s)->outcome==WB_OK);consume(&s);at+=n;}
    enum wb_request ops[]={WB_FILE_COMMIT,WB_FILE_SEAL,WB_FILE_PUBLISH};
    for(unsigned i=0;i<3;i++){T(wb_file_request(&s,42,1,ops[i],0,0,NULL,0)==0);T(await_event(&s)->outcome==WB_OK);consume(&s);}
    T(access(path,F_OK)==0);cleanup(&s);
    T(wb_init(&s,42,WB_CONTRACT,1000,hooks)==0);T(wb_worker_start(&s,path)==0);fake_time=100;wb_test_clock=fake_clock;
    T(wb_file_request(&s,42,2,WB_FILE_BEGIN,0,0,&b,sizeof(b))==0);T(await_event(&s)->state==WF_ASSEMBLY);consume(&s);
    T(s.descriptor_deadline==30100);fake_time=30099;
    T(wb_file_request(&s,42,2,WB_FILE_PATH,0,0,path,1)==0);T(await_event(&s)->outcome==WB_OK);consume(&s);T(s.descriptor_deadline==30100);
    fake_time=30100;wb_tick(&s);T(wb_file_event(&s)->outcome==WB_UNKNOWN);T(wb_file_request(&s,42,2,WB_FILE_COMMIT,0,0,NULL,0)<0);cleanup(&s);
    T(wb_init(&s,42,WB_CONTRACT,1000,hooks)==0);T(wb_worker_start(&s,path)==0);ipc_upload_start(&s,path);
    T(wb_file_request(&s,42,1,WB_FILE_PUBLISH,0,0,NULL,0)==0);T(await_event(&s)->state==WF_CONFLICT);consume(&s);
    fake_time=100;wb_test_clock=fake_clock;
    T(wb_file_request(&s,42,1,WB_FILE_RETARGET,0,0,"new",3)==0);T(await_event(&s)->state==WF_CONFLICT);consume(&s);
    T(s.descriptor_active&&s.descriptor_deadline==30100);fake_time=30100;wb_tick(&s);
    T(wb_file_event(&s)->outcome==WB_UNKNOWN);cleanup(&s);
    puts("PASS actual worker event backpressure/stale session/empty publish; immutable path/retarget deadlines");
}
static void deletes(void){
    struct wf f;char path[4096],other[4096],link[4096];unsigned char data[]={9,8,7};
    pathname(path,"del.bin");wf_init(&f);seal_data(&f,path,data,sizeof(data));T(step(&f,WB_FILE_PUBLISH,NULL,0,0,0).state==WF_DONE);wf_dispose(&f);
    pathname(other,"keep.bin");wf_init(&f);seal_data(&f,other,data,sizeof(data));T(step(&f,WB_FILE_PUBLISH,NULL,0,0,0).state==WF_DONE);wf_dispose(&f);
    pathname(link,"del.lnk");T(symlink(other,link)==0);
    struct wf_begin b={.kind=WF_DELETE,.path_bytes=(uint32_t)strlen(path)+1,.length=1};
    wf_init(&f);struct wb_packet p=step(&f,WB_FILE_BEGIN,&b,sizeof(b),0,0);T(p.outcome==WB_FAILED&&p.error==EINVAL);wf_dispose(&f);
    wf_init(&f);p=begin(&f,WF_DELETE,link,0,NULL);T(p.outcome==WB_FAILED&&p.error==EINVAL);T(access(other,F_OK)==0&&access(link,F_OK)==0);wf_dispose(&f);
    wf_init(&f);p=begin(&f,WF_DELETE,base,0,NULL);T(p.outcome==WB_FAILED&&p.error==EINVAL);wf_dispose(&f);
    wf_init(&f);p=begin(&f,WF_DELETE,path,0,NULL);T(p.outcome==WB_OK&&p.state==WF_DONE&&f.fd<0&&f.parent<0);T(access(path,F_OK)<0&&errno==ENOENT);T(access(other,F_OK)==0);wf_dispose(&f);
    wf_init(&f);p=begin(&f,WF_DELETE,path,0,NULL);T(p.outcome==WB_FAILED&&p.error==ENOENT&&p.state==WF_FAILED);wf_dispose(&f);
    wf_init(&f);wf_test_fail_phase=WF_SYNC_DIR;wf_test_fail_errno=EIO;p=begin(&f,WF_DELETE,other,0,NULL);wf_test_fail_phase=0;
    T(p.outcome==WB_UNKNOWN&&p.state==WF_UNCERTAIN&&access(other,F_OK)<0);wf_dispose(&f);
    T(unlink(link)==0);
    puts("PASS delete: regular file only, symlink/directory/length refused, missing ENOENT, post-unlink fsync failure UNKNOWN");
}
static void reads_do_not_follow_leaf_links(void){
    struct wf f;char file[4096],link[4096],dirlink[4096],through[4096];
    pathname(file,"large.bin");pathname(link,"read-link");pathname(dirlink,"dir-link");
    pathname(through,"dir-link/large.bin");
    T(symlink(file,link)==0);T(symlink(base,dirlink)==0);
    wf_init(&f);struct wb_packet p=begin(&f,WF_READ,link,1,NULL);
    T(p.outcome==WB_FAILED&&p.error==ELOOP);wf_dispose(&f);
    wf_init(&f);p=begin(&f,WF_STAT,link,0,NULL);
    T(p.outcome==WB_FAILED&&p.error==ELOOP);wf_dispose(&f);
    wf_init(&f);p=begin(&f,WF_LIST,dirlink,0,NULL);
    T(p.outcome==WB_FAILED);wf_dispose(&f);
    wf_init(&f);p=begin(&f,WF_READ,through,1,NULL);
    T(p.outcome==WB_FAILED&&p.error==ENOTDIR);wf_dispose(&f);
    T(unlink(link)==0&&unlink(dirlink)==0);
    puts("PASS file read/stat/list refuse symlink leaf");
}
static void directories_do_not_follow_links(void){
    struct wf f;char dir[4096],sub[4096],link[4096],outside[4096],escaped[4096];
    pathname(dir,"folder");pathname(sub,"folder/child");pathname(link,"folder/link");
    pathname(outside,"outside");pathname(escaped,"folder/link/escaped");
    T(mkdir(outside,0700)==0);
    wf_init(&f);struct wb_packet p=begin(&f,WF_MKDIR,dir,0,NULL);T(p.outcome==WB_OK&&p.state==WF_DONE);wf_dispose(&f);
    wf_init(&f);p=begin(&f,WF_MKDIR,dir,0,NULL);T(p.outcome==WB_OK&&p.state==WF_DONE);wf_dispose(&f);
    wf_init(&f);p=begin(&f,WF_MKDIR,sub,0,NULL);T(p.outcome==WB_OK&&p.state==WF_DONE);wf_dispose(&f);
    T(symlink(outside,link)==0);
    wf_init(&f);p=begin(&f,WF_MKDIR,escaped,0,NULL);T(p.outcome==WB_FAILED);wf_dispose(&f);
    T(access(escaped,F_OK)<0);
    wf_init(&f);p=begin(&f,WF_RMDIR,link,0,NULL);T(p.outcome==WB_FAILED);wf_dispose(&f);
    wf_init(&f);p=begin(&f,WF_RMDIR,dir,0,NULL);T(p.outcome==WB_FAILED&&p.error==ENOTEMPTY);wf_dispose(&f);
    wf_init(&f);p=begin(&f,WF_RMDIR,sub,0,NULL);T(p.outcome==WB_OK&&p.state==WF_DONE);wf_dispose(&f);
    T(unlink(link)==0);
    wf_init(&f);p=begin(&f,WF_RMDIR,dir,0,NULL);T(p.outcome==WB_OK&&p.state==WF_DONE);wf_dispose(&f);
    T(rmdir(outside)==0);
    puts("PASS mkdir/rmdir: no-follow parents, no symlink leaf, nonempty refusal and completion");
}
void file_tests(const char*root){T(strlen(root)<sizeof(base));strcpy(base,root);sha_tests();roundtrip();conflicts();ownership_faults();browse();guardian();actual_publication_death();descriptor_errors();idle_worker_loss();deletes();reads_do_not_follow_leaf_links();directories_do_not_follow_links();}

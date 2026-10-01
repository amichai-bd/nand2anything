/* Local streaming xxHash32 (seed 0) from the published XXH32 specification,
 * and the SHA-256/xxHash32 selection. No imported implementation. */
#include "digest.h"
#include <string.h>
#if __BYTE_ORDER__ != __ORDER_LITTLE_ENDIAN__
#error "aligned word loads assume a little-endian guest"
#endif
#define P1 0x9E3779B1u
#define P2 0x85EBCA77u
#define P3 0xC2B2AE3Du
#define P4 0x27D4EB2Fu
#define P5 0x165667B1u
static uint32_t rotl(uint32_t x,unsigned r){return x<<r|x>>(32-r);}
static uint32_t lane(uint32_t acc,uint32_t in){return rotl(acc+in*P2,13)*P1;}
static uint32_t le(const unsigned char*p){return (uint32_t)p[0]|(uint32_t)p[1]<<8|(uint32_t)p[2]<<16|(uint32_t)p[3]<<24;}
static uint32_t word(const unsigned char*p){uint32_t v;memcpy(&v,__builtin_assume_aligned(p,4),4);return v;}
/* Every whole 16-byte stripe of p[0..n); returns the first unconsumed byte.
 * Word-aligned input takes single loads: the 12.5 MHz guest has no fast
 * misaligned access. */
static const unsigned char*stripes(uint32_t v[4],const unsigned char*p,size_t n){
    if(!((uintptr_t)p&3))
        for(;n>=16;n-=16,p+=16){v[0]=lane(v[0],word(p));v[1]=lane(v[1],word(p+4));v[2]=lane(v[2],word(p+8));v[3]=lane(v[3],word(p+12));}
    else
        for(;n>=16;n-=16,p+=16){v[0]=lane(v[0],le(p));v[1]=lane(v[1],le(p+4));v[2]=lane(v[2],le(p+8));v[3]=lane(v[3],le(p+12));}
    return p;
}
void wb_xxh32_init(struct wb_xxh32*s){*s=(struct wb_xxh32){.v={P1+P2,P2,0,0u-P1}};}
void wb_xxh32_update(struct wb_xxh32*s,const void*data,size_t n){
    const unsigned char*p=data;s->bytes+=n;
    if(s->used){
        size_t take=16-s->used;if(take>n)take=n;
        memcpy(s->block+s->used,p,take);s->used+=(unsigned)take;p+=take;n-=take;
        if(s->used<16)return;
        stripes(s->v,s->block,16);s->used=0;
    }
    const unsigned char*rest=stripes(s->v,p,n);n-=(size_t)(rest-p);
    memcpy(s->block,rest,n);s->used=(unsigned)n;
}
uint32_t wb_xxh32_final(const struct wb_xxh32*s){
    uint32_t h=s->bytes>=16?rotl(s->v[0],1)+rotl(s->v[1],7)+rotl(s->v[2],12)+rotl(s->v[3],18):P5;
    h+=(uint32_t)s->bytes;
    const unsigned char*p=s->block,*end=p+s->used;
    for(;p+4<=end;p+=4)h=rotl(h+le(p)*P3,17)*P4;
    for(;p<end;p++)h=rotl(h+*p*P5,11)*P1;
    h^=h>>15;h*=P2;h^=h>>13;h*=P3;h^=h>>16;return h;
}
void wb_digest_init(struct wb_digest*d,enum wb_digest_kind kind){
    d->kind=kind;if(kind==WB_DIGEST_XXH32)wb_xxh32_init(&d->u.xxh);else wb_sha_init(&d->u.sha);
}
void wb_digest_update(struct wb_digest*d,const void*data,size_t n){
    if(d->kind==WB_DIGEST_XXH32)wb_xxh32_update(&d->u.xxh,data,n);else wb_sha_update(&d->u.sha,data,n);
}
void wb_digest_final(const struct wb_digest*d,unsigned char out[32]){
    if(d->kind!=WB_DIGEST_XXH32){wb_sha_final(&d->u.sha,out);return;}
    uint32_t h=wb_xxh32_final(&d->u.xxh);memset(out,0,32);
    for(unsigned i=0;i<4;i++)out[i]=(unsigned char)(h>>(8*i));
}

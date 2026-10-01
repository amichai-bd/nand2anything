#ifndef N2L_FRAME_CODEC_H
#define N2L_FRAME_CODEC_H
/* Shared N2LV envelope. No libc, native structs or transport side effects.
 * Callers supply uint8_t/uint32_t; payload max is the existing 192 bytes. */
static inline uint32_t nv_crc(const uint8_t *p,unsigned n)
{ uint32_t c=~0u; while(n--) { c^=*p++; for(int b=0;b<8;b++) c=(c>>1)^(0xedb88320u & (0u-(c&1))); } return ~c; }
/* Input raw includes header and CRC. Output includes terminal zero. */
static inline unsigned nv_pack(const uint8_t *raw,unsigned size,uint8_t *out)
{
    if(size>220)return 0;
    unsigned head=0,code=1,n=1;
    for(unsigned i=0;i<size;i++) {
        if(raw[i]) {out[n++]=raw[i];++code;}
        else {out[head]=(uint8_t)code;head=n++;code=1;}
    }
    out[head]=(uint8_t)code;out[n++]=0;return n;
}
/* Encoded input excludes terminal zero, as in relay packet(). */
static inline unsigned nv_unpack(const uint8_t *in,unsigned size,uint8_t *raw)
{
    unsigned i=0,r=0;
    if(size>221)return 0;
    while(i<size) {
        unsigned code=in[i++];
        if(!code || i+code-1>size || code-1>220-r)return 0;
        for(unsigned j=1;j<code;j++) {if(!in[i])return 0;raw[r++]=in[i++];}
        if(code<255 && i<size) {if(r==220)return 0;raw[r++]=0;}
    }
    return r;
}
#endif

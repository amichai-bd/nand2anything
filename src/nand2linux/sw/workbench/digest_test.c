/* Native digest.c check driver for test_n2l_digest.py: `digest_test FILE`
 * prints, for the file's bytes placed at each word misalignment 0..3 and each
 * update split, `xxh32 ALIGN SPLIT HEX8`, then `sha256 HEX64` through the same
 * wb_digest selection. The Python test compares every line with its reference. */
#include "digest.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static unsigned char storage[4+(1u<<20)+16] __attribute__((aligned(16)));

int main(int argc,char **argv){
    if(argc!=2)return 2;
    FILE *f=fopen(argv[1],"rb");if(!f)return 2;
    static unsigned char data[1u<<20];size_t n=fread(data,1,sizeof data,f);fclose(f);
    static const size_t splits[]={0,1,3,4,5,15,16,17,31,64,4093,65400};
    for(unsigned align=0;align<4;align++){
        unsigned char *p=storage+align;memcpy(p,data,n);
        for(size_t s=0;s<sizeof splits/sizeof splits[0];s++){
            struct wb_digest d;wb_digest_init(&d,WB_DIGEST_XXH32);
            size_t step=splits[s]?splits[s]:(n?n:1);
            for(size_t at=0;at<n;at+=step)wb_digest_update(&d,p+at,n-at<step?n-at:step);
            if(!n)wb_digest_update(&d,p,0);
            unsigned char out[32];wb_digest_final(&d,out);
            for(unsigned i=4;i<32;i++)if(out[i])return 3;
            printf("xxh32 %u %zu %02x%02x%02x%02x\n",align,splits[s],out[3],out[2],out[1],out[0]);
        }
    }
    struct wb_digest d;wb_digest_init(&d,WB_DIGEST_SHA256);wb_digest_update(&d,data,n);
    unsigned char out[32];wb_digest_final(&d,out);
    printf("sha256 ");for(unsigned i=0;i<32;i++)printf("%02x",out[i]);printf("\n");
    return 0;
}

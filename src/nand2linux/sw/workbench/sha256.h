#ifndef WB_SHA256_H
#define WB_SHA256_H
#include <stdint.h>
#include <stddef.h>
struct wb_sha256 { uint32_t h[8]; uint64_t bytes; unsigned used; unsigned char block[64]; };
void wb_sha_init(struct wb_sha256 *);
void wb_sha_update(struct wb_sha256 *,const void *,size_t);
void wb_sha_final(const struct wb_sha256 *,unsigned char out[32]);
#endif

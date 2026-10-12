/* Mailbox Files integrity digests (hostbridge/HAS.md "Version 4: xxHash32 digests"): SHA-256
 * for v2/v3 sessions, xxHash32 with seed 0 for v4. Both occupy one 32-byte
 * field; an xxHash32 value is little endian in bytes 0..3 and bytes 4..31 are
 * zero. They detect accidental corruption only, never authenticate. */
#ifndef WB_DIGEST_H
#define WB_DIGEST_H
#include "sha256.h"
enum wb_digest_kind { WB_DIGEST_SHA256, WB_DIGEST_XXH32 };
struct wb_xxh32 { uint32_t v[4]; uint64_t bytes; unsigned used; unsigned char block[16]; };
struct wb_digest { enum wb_digest_kind kind; union { struct wb_sha256 sha; struct wb_xxh32 xxh; } u; };
void wb_xxh32_init(struct wb_xxh32 *);
void wb_xxh32_update(struct wb_xxh32 *,const void *,size_t);
uint32_t wb_xxh32_final(const struct wb_xxh32 *);
void wb_digest_init(struct wb_digest *,enum wb_digest_kind);
void wb_digest_update(struct wb_digest *,const void *,size_t);
void wb_digest_final(const struct wb_digest *,unsigned char out[32]);
#endif

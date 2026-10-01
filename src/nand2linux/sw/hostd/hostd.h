/* n2l-hostd: assembles the UART host bridge's file drops into /host (issue #162).
 * Contract: wiki/src/nand2linux/hostbridge/LINUX.md. The pure assembly logic is
 * separated from /dev/n2l_hostwin so hostd_test.c drives it with injected records. */
#ifndef N2L_HOSTD_H
#define N2L_HOSTD_H
#include <stdint.h>
#include <stddef.h>
#include "sha256.h"

#define HOSTD_WINDOW_BYTES 65536u
#define HOSTD_NAME_BYTES 32u
#define HOSTD_DIGEST_BYTES 32u
#define HOSTD_DESC_BYTES 80u
#define HOSTD_RECORD_MAX (HOSTD_DESC_BYTES + HOSTD_WINDOW_BYTES)
#define HOSTD_ROOT_MAX 256u

/* The 80-byte little-endian record head /dev/n2l_hostwin returns before the chunk bytes. */
struct hostd_desc {
    uint32_t seq, size, offset, capability;
    unsigned char name[HOSTD_NAME_BYTES];
    unsigned char sha256[HOSTD_DIGEST_BYTES];
};

struct hostd_state {
    char root[HOSTD_ROOT_MAX];            /* "/.host-rw" */
    char temporary[HOSTD_ROOT_MAX+32]; /* exclusive reserved temporary path */
    int fd;                               /* the open .part, or -1 */
    char name[HOSTD_NAME_BYTES];          /* NUL-terminated NAME of the file being assembled */
    unsigned char digest[HOSTD_DIGEST_BYTES]; /* its expected complete-file digest */
    struct wb_sha256 sha;                 /* running digest of the assembled bytes */
    uint64_t assembled;
    int (*log)(const char *line);         /* one line per event, no trailing newline */
};

enum hostd_result { HOSTD_APPENDED, HOSTD_COMPLETED, HOSTD_REJECTED, HOSTD_FAILED };

/* Decode 80 bytes into *out (fields little endian). */
void hostd_decode(const unsigned char head[HOSTD_DESC_BYTES], struct hostd_desc *out);
/* NAME rule: 1..31 bytes before the first NUL, no '/', not "." or ".."; the tail NUL-padded.
 * Returns 1 and the C string in out, or 0. */
int hostd_valid_name(const unsigned char name[HOSTD_NAME_BYTES], char out[HOSTD_NAME_BYTES]);
/* Initialize for the directory root (must be shorter than HOSTD_ROOT_MAX). Returns 0 or -1. */
int hostd_init(struct hostd_state *st, const char *root, int (*log)(const char *line));
/* Apply one committed chunk; data holds desc->size bytes. Never blocks on the device. */
enum hostd_result hostd_apply(struct hostd_state *st, const struct hostd_desc *desc, const unsigned char *data);
/* Drop the file being assembled (close and unlink its .part). */
void hostd_discard(struct hostd_state *st);

#endif

#ifndef WB_WORKER_FILES_H
#define WB_WORKER_FILES_H
#include "service.h"
#include "sha256.h"
#include <sys/stat.h>
#ifdef N2L_MAILBOX_BLOCK
#include "digest.h"
#define WF_LIMIT (1024u*1024u)
/* The job digest follows the session: wf_begin.reserved carries its
 * enum wb_digest_kind (the wire field itself must be zero). */
typedef struct wb_digest wf_hash;
#define WF_HASH_INIT(h,f) wb_digest_init(h,(enum wb_digest_kind)(f)->begin.reserved)
#define WF_HASH_UPDATE wb_digest_update
#define WF_HASH_FINAL wb_digest_final
#define WF_DIGEST_MAX WB_DIGEST_XXH32
#else
#define WF_LIMIT (256u*1024u)
typedef struct wb_sha256 wf_hash;
#define WF_HASH_INIT(h,f) wb_sha_init(h)
#define WF_HASH_UPDATE wb_sha_update
#define WF_HASH_FINAL wb_sha_final
#define WF_DIGEST_MAX 0u
#endif
#define WF_DESCRIPTOR 8192u
#define WF_PATH 4096u
/* Internal typed records, NOT serialized UART structs. */
enum wf_kind { WF_UPLOAD=1, WF_READ, WF_LIST, WF_STAT, WF_DELETE, WF_MKDIR, WF_RMDIR };
enum wf_state { WF_IDLE, WF_ASSEMBLY, WF_RECEIVING, WF_SEALED, WF_CONFLICT,
    WF_READING, WF_LISTING, WF_DONE, WF_CANCELLED, WF_FAILED, WF_UNCERTAIN };
enum wf_phase { WF_NONE, WF_OPEN, WF_STAT_CALL, WF_WRITE_CALL, WF_READ_CALL,
    WF_HASH, WF_SYNC_FILE, WF_MODE_CALL, WF_LINK, WF_UNLINK, WF_SYNC_DIR,
    WF_CLOSE_CALL, WF_GETDENTS, WF_SEEK, WF_IDENTITY };
struct wf_begin { uint32_t kind,path_bytes,length,reserved; uint64_t offset; unsigned char sha256[32]; };
struct wf_stat { uint64_t size,device,inode; uint32_t mode,reserved; };
struct wf {
    enum wf_state state; struct wf_begin begin;
    char path[WF_DESCRIPTOR], name[256], temp[80]; size_t assembled;
    int fd,parent; struct stat identity; int owned,published;
    uint64_t offset; uint32_t sequence; wf_hash hash;
    unsigned char directory[4096];size_t dir_used,dir_at,name_at,name_size;
};
void wf_init(struct wf *);
void wf_dispatch(struct wf *,struct wb_packet *);
void wf_dispose(struct wf *); /* closes only; never guesses cleanup after IPC loss */
#ifdef N2L_WORKBENCH_HOST_TEST
extern int wf_test_fail_phase, wf_test_stall_phase, wf_test_fail_errno;
extern size_t wf_test_write_limit;
extern unsigned long wf_test_hash_ns_per_byte; /* identity rehash delay per byte */
extern unsigned long wf_test_block_ns_per_byte; /* CHUNK/NEXT CPU time per byte */
#endif
#endif

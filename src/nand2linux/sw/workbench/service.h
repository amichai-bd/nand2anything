#ifndef N2L_WORKBENCH_SERVICE_H
#define N2L_WORKBENCH_SERVICE_H
#include <stdint.h>
#include <sys/types.h>
#ifdef N2L_MAILBOX_BLOCK
#define WB_CHUNK 65400
/* Slot capacity. Each mailbox session selects its credit (v2: 1; v3: streaming
 * 2 and ordered chains up to this capacity); see hostbridge/HAS.md "Mailbox Files service". */
#define WA_WINDOW 3
#else
#define WB_CHUNK 128
#define WA_WINDOW 4
#endif
#define WB_CONTRACT "file-v1;idle-child-v1;no-replace-publish-v1"
/* READY-advertised capability: WB_CONTRACT plus bounded streaming slots. The
 * worker stays one-credit; wire_adapter.c owns the WA_WINDOW request/event slots. */
#define WB_BURST_CONTRACT WB_CONTRACT ";file-burst-v1/4"
#define WB_HASH_CONTRACT WB_BURST_CONTRACT ";file-hash-v1/55/60"
#define WB_DELETE_CONTRACT WB_HASH_CONTRACT ";file-delete-v1"
#define WB_HASH_MS 55000u
#ifdef N2L_MAILBOX_BLOCK
/* Mailbox builds add this per BEGIN-length byte and identity rehash to a hash
 * request's deadline (hostbridge/HAS.md "Limits"); a full chain stays <600 s. */
#define WB_HASH_US_PER_BYTE 100u
/* ... this per CHUNK length byte to a CHUNK's deadline, and this per block byte to a
 * NEXT's: the guest CPU is shared with the daemon's own records, and a NEXT runs
 * while the daemon digests and caches the previous full event response. */
#define WB_STREAM_US_PER_BYTE 100u
#define WB_NEXT_US_PER_BYTE 200u
/* A v4 session's rehash computes xxHash32 instead of SHA-256 and gets this
 * per BEGIN-length byte and pass instead of WB_HASH_US_PER_BYTE: about twice
 * the board-derived 19 us/B (hostbridge/HAS.md "Version 4: xxHash32 digests"). */
#define WB_XXH_US_PER_BYTE 40u
#endif
enum wb_child { WB_IDLE, WB_RESERVED, WB_RUNNING, WB_EXITED, WB_CHILD_UNKNOWN };
enum wb_operation { WB_OP_IDLE, WB_OK, WB_FAILED, WB_UNKNOWN };
enum wb_cleanup { WB_CLEAN_NONE, WB_CLEAN_PENDING, WB_CLEAN_COMPLETE, WB_CLEAN_INCOMPLETE };
/* Internal process IPC only, never UART kind numbers. */
enum wb_request { WB_WRITE, WB_PROBE, WB_STALL,
    WB_FILE_BEGIN=16, WB_FILE_PATH, WB_FILE_COMMIT, WB_FILE_CHUNK, WB_FILE_SEAL,
    WB_FILE_MODE, WB_FILE_PUBLISH, WB_FILE_RETARGET, WB_FILE_NEXT, WB_FILE_CLOSE, WB_FILE_CANCEL };
struct wb_packet { uint32_t id, request, length; int32_t error, count; uint32_t outcome, state, sequence, phase, cleanup; uint64_t offset; unsigned char data[WB_CHUNK]; };
_Static_assert(sizeof(struct wb_packet)==48+WB_CHUNK, "fixed internal IPC record");
struct wb_hooks { void (*lease)(void *); void (*input)(void *); void (*video)(void *); void *opaque; };
struct wb {
    uint64_t session, worker_deadline, cleanup_deadline, descriptor_deadline;
    uint32_t file_id, file_last_id, file_bytes; /* file_bytes: current job's BEGIN length */
    int file_event, descriptor_active, file_active;
    uint32_t reservation, request_id, pending_request, pending_length;
    unsigned timeout_ms, hash_timeout_ms; /* Selected once by wb_init contract. */
    enum wb_child child_state;
    enum wb_operation operation;
    enum wb_cleanup cleanup;
    int operation_error, exit_code, exit_signal, exec_error;
    pid_t child, worker;
    int channel, request_pipe, input, output, exec_pipe, reaper_pipe;
    int family_proven, reaper_exited, reaper_ok;
    unsigned char reaper_record[16]; size_t reaper_received;
    int worker_busy, worker_stopping, output_eof, pty;
    struct wb_packet reply, outgoing, incoming, file_request;
    size_t sent, received;
    char arguments[4096], cwd[4096], *argv[33];
    char captured[4096]; size_t captured_size;
    struct wb_hooks hooks;
#ifdef N2L_MAILBOX_BLOCK
    unsigned digest; /* enum wb_digest_kind of the session's file jobs; set after wb_init */
#endif
};
/* Caller is a dedicated guardian, not a general application's process reaper. */
int wb_init(struct wb *, uint64_t session, const char *contract, unsigned timeout_ms, struct wb_hooks);
int wb_hash_request(enum wb_request);
int wb_reserve(struct wb *, uint32_t reservation, const char *const argv[], const char *cwd);
int wb_reservation_cancel(struct wb *,uint64_t session,uint32_t reservation);
int wb_launch(struct wb *); /* ordinary pipe fixture/consumer */
int wb_launch_pty(struct wb *); /* explicit reserved child, cooked 80x30 PTY */
ssize_t wb_input_write(struct wb *,uint64_t session,uint32_t reservation,const void *,size_t);
int wb_exit_ready(const struct wb *);
int wb_child_exit_ack(struct wb *,uint64_t session,uint32_t reservation);
int wb_child_cleanup_request(struct wb *,uint64_t session,uint32_t reservation);
int wb_output_peek(const struct wb *,uint64_t session,uint32_t reservation,const char **,size_t *);
int wb_output_consume(struct wb *,uint64_t session,uint32_t reservation,size_t);
/* Internal guardian helpers, not transport entry points. */
void wb_child_poll(struct wb *);
void wb_child_reaped(struct wb *,int status);
int wb_worker_start(struct wb *, const char *exclusive_file);
int wb_worker_request(struct wb *, enum wb_request, const void *, unsigned length);
/* File requests use typed payloads from worker_files.h; no wire codec. */
int wb_file_request(struct wb *,uint64_t session,uint32_t job,enum wb_request,
                    uint32_t sequence,uint64_t offset,const void *,unsigned length);
const struct wb_packet *wb_file_event(const struct wb *);
int wb_file_event_consume(struct wb *,uint64_t session,uint32_t job,uint32_t request);
void wb_worker_cancel(struct wb *);
void wb_tick(struct wb *);
void wb_cleanup_start(struct wb *);
#ifdef N2L_WORKBENCH_HOST_TEST
/* Deterministic fault seams; absent from production builds. */
extern uint64_t (*wb_test_clock)(void);
extern void (*wb_test_after_read)(void);
extern size_t wb_test_io_limit;
extern void (*wb_test_before_reap)(struct wb *);
void wb_test_cpu(uint64_t ns); /* spends ns of the calling thread's CPU time */
/* Worst elapsed/deadline reply of CHUNK [0] and NEXT [1], on the worker clock. */
struct wb_test_stream { uint64_t elapsed_ms; unsigned timeout_ms, replies; };
extern struct wb_test_stream wb_test_stream[2];
#endif
/* No STOP/END, UART, VGA writes, shell handoff or automatic restart. */
#endif

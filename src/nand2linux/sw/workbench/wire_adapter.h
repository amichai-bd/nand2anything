#ifndef WB_WIRE_ADAPTER_H
#define WB_WIRE_ADAPTER_H
#include "worker_files.h"
/* Typed application payload conversion only. Outer framing/CRC/COBS remains
 * the existing codec's responsibility. No native structure crosses UART. */
struct wa_payload { unsigned length; unsigned char bytes[WB_CHUNK]; };
int wa_decode_payload(enum wb_request operation,const unsigned char *wire,size_t length,
                      struct wa_payload *native);
int wa_encode_payload(enum wf_kind job_kind,const struct wb_packet *event,
                      unsigned char wire[WB_CHUNK],size_t *length);
/* Header is decoded by the one existing framing implementation; adapter checks
 * revision/kind/identity/offset/total, never parses a second COBS/CRC stream. */
struct wa_header { uint64_t session; uint32_t job,request; uint16_t offset,total; unsigned version,kind; };
struct wa_tuple { uint64_t session; uint32_t job,request,generation; };
struct wa_mapping { uint32_t job,external,internal; enum wb_request operation; enum wf_kind kind; int valid; };
/* One bounded slot per admitted request: queued until the one-credit worker is
 * free, then answered by exactly one encoded event that waits for the host's
 * cumulative receipt. Slots are ordered; nothing is reordered or replayed. */
struct wa_slot {
    uint32_t external,internal,sequence; uint64_t offset;
    enum wb_request operation;
    int submitted,event_valid,transmitted;
    struct wa_tuple tuple; size_t event_length;
    /* The payload is dead once submitted; the event is captured only after. */
    union { struct wa_payload payload; unsigned char event[WB_CHUNK+29]; };
};
struct wa_adapter {
    struct wb *service; uint64_t session;
    uint32_t next_request,next_generation;
    int fault,last_ack_valid,halted;
    /* window: streaming CHUNK/NEXT credit. chain: also queue the ordered
     * successors BEGIN>PATH>COMMIT and SEAL>MODE>PUBLISH (RETARGET>PUBLISH)
     * up to WA_WINDOW slots; every queued request still gets its own event. */
    unsigned window,chain,used,consumed,unknown_consumed;
    struct wa_mapping mapping;
    struct wa_tuple last_ack;
    struct wa_slot slots[WA_WINDOW];
};
int wa_init(struct wa_adapter *,struct wb *);
/* Any -1 faults the adapter permanently; no implicit sequence repair/retry.
 * Streaming CHUNK/NEXT requests may occupy up to `window` slots; every other
 * operation requires an empty adapter. */
int wa_validate_request(const unsigned char *,size_t);
int wa_request(struct wa_adapter *,const struct wa_header *,const unsigned char *,size_t);
/* Nonblocking progress: capture the worker's reply into its slot (assigning the
 * next generation) and submit the next queued slot. -1 faults. */
int wa_pump(struct wa_adapter *);
/* 1: oldest retained encoded event not yet transmitted, 0: none, -1: fault.
 * Encoding is not a send; the caller reports completion with wa_transmitted. */
int wa_event(struct wa_adapter *,struct wa_header *,const unsigned char **,size_t *);
void wa_transmitted(struct wa_adapter *);
/* 0: receipt consumed that event and every older one (count in ->consumed),
 * 1: exact previously consumed receipt (inert). -1: stale/guessed receipt. */
int wa_ack(struct wa_adapter *,const struct wa_header *,const unsigned char *,size_t);
/* Read-only previews for refusing a whole batch before any side effect.
 * wa_releasable: slots this receipt would release now (0 for the inert exact
 * repeat), or -1. wa_admits: 0 when, after releasing `released` oldest slots,
 * requests with these wire op bytes are admissible in order by credit/chain
 * rules, else -1. wa_request/wa_ack remain the authority. */
int wa_releasable(const struct wa_adapter *,const struct wa_header *,const unsigned char *,size_t);
int wa_admits(const struct wa_adapter *,unsigned released,const unsigned char *ops,unsigned count);
#endif

#ifndef N2L_MAILBOX_H
#define N2L_MAILBOX_H
#include "child_adapter.h"
#define MQ_MAX 65536
/* v3 limits (hostbridge/HAS.md "Mailbox Files service"): frames per EXCHANGE batch, streaming
 * credit, chain slots and the bound on holding a reply for requested events. */
#define MQ_FRAMES 4
#define MQ_CREDIT 2
#define MQ_CHAIN 3
#define MQ_HOLD_MS 1000
_Static_assert(WB_CHUNK==65400 && WA_WINDOW==MQ_CHAIN && MQ_CREDIT<=MQ_CHAIN && MQ_CHAIN<MQ_FRAMES,"mailbox requires matched block worker build");
struct mq_service {
    uint64_t epoch, nonce, last_nonce;
    uint32_t last_tx;
    struct {uint64_t nonce; uint32_t tx;} seen[256];
    unsigned seen_count;
    unsigned active, initialized, closing, uncertain, cached, version;
    unsigned char request[MQ_MAX], response[MQ_MAX];
    size_t request_size, response_size;
    struct wb worker;
    struct wa_adapter files;
    struct ca_adapter child;
    uint64_t file_deadlines[WA_WINDOW], child_deadline;
    unsigned file_count;
    uint32_t child_generation;
    unsigned char diagnostic[256]; size_t diagnostic_size;
};
void mq_init(struct mq_service *, uint64_t epoch);
void mq_tick(struct mq_service *);
/* Complete N2MQ records. Invalid unidentifiable/short headers return -1 and
 * leave mailbox pending; identifiable invalid records receive error replies.
 * A v3 EXCHANGE may hold its reply for at most MQ_HOLD_MS while ticking. */
int mq_record(struct mq_service *, uint32_t seq, const unsigned char *, size_t,
              unsigned char response[MQ_MAX], size_t *response_size);
void mq_cleanup(struct mq_service *);
/* The descriptor digest the host commits for a request record of n bytes:
 * xxHash32 for v4 records other than HELLO, else SHA-256 (hostbridge/HAS.md "Mailbox Files service"). */
void mq_descriptor_digest(const unsigned char *, size_t, unsigned char out[32]);
#ifdef N2L_WORKBENCH_HOST_TEST
/* Single-CPU guest emulation seams; absent from production builds. */
extern uint64_t (*mq_test_clock)(void);
extern int mq_test_busy_hold; /* the hold keeps its CPU share instead of sleeping */
#endif
#endif

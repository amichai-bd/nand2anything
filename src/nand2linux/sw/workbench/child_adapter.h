#ifndef WB_CHILD_ADAPTER_H
#define WB_CHILD_ADAPTER_H
#include "wire_adapter.h"
/* Transport-free: caller owns single codec, lease, 7s request-through-ACK
 * authority and actual sends. 30s immutable assembly clock is enforced here.
 * No running-lifetime timeout. One child channel, independent file IDs/gens. */
enum ca_operation { CA_BEGIN,CA_DATA,CA_COMMIT,CA_RUN,CA_CANCEL,CA_CLEANUP };
enum ca_state { CA_IDLE,CA_PREPARING,CA_RESERVED,CA_RUNNING,CA_EXITED,CA_LAUNCH_ERROR,CA_CANCELLED,CA_UNKNOWN };
struct ca_adapter {
    struct wb *service;uint64_t session,deadline;
    uint32_t reservation,last_reservation,request,next_request,next_generation,sequence;
    size_t expected,used;unsigned char descriptor[8227],event[18];
    enum ca_operation operation;enum ca_state state;
    int error,code,signal,pending,exposed,fault,last_ack_valid,launched;
    struct wa_tuple current,last_ack;
};
int ca_init(struct ca_adapter *,struct wb *);
int ca_validate_request(const unsigned char *,size_t);
int ca_request(struct ca_adapter *,const struct wa_header *,const unsigned char *,size_t);
int ca_event(struct ca_adapter *,struct wa_header *,const unsigned char **,size_t *);
int ca_ack(struct ca_adapter *,const struct wa_header *,const unsigned char *,size_t);
#ifdef N2L_WORKBENCH_HOST_TEST
extern uint64_t (*ca_test_clock)(void);
#endif
#endif

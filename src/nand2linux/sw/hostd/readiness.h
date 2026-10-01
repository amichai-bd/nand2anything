#ifndef N2L_HOSTD_READINESS_H
#define N2L_HOSTD_READINESS_H
#include <stdint.h>
#include <stddef.h>
#include <sys/types.h>
/* Startup only: strong blocking getrandom enters Linux entropy generation. No
 * mailbox read/write/ACK or readiness publication until a fresh epoch exists. */
struct hostd_entropy_ops {
    ssize_t (*random)(void *,size_t,unsigned);
    int (*wait)(unsigned);
    void (*waiting)(void);
};
int hostd_wait_epoch(uint64_t *,const struct hostd_entropy_ops *);
int hostd_prepare_inbox(const char *path,uid_t owner);
int hostd_publish_ready(const char *path,uint64_t epoch,uid_t owner);
#endif

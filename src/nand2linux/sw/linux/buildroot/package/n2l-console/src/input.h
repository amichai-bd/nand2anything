/* Local #74 VT-byte handoff, not the UART wire protocol. Linux same-host ABI. */
#ifndef N2L_CONSOLE_INPUT_H
#define N2L_CONSOLE_INPUT_H
#include <stdint.h>
#include <stddef.h>
#define CI_MAGIC 0x74315456u
#define CI_VERSION 1u
#define CI_CHUNK 32u /* n2l_live.INPUT_CHUNK; checked by the host source test */
#define CI_CONTROL_MS 7000u
#define CI_SOCKET "/run/n2l-console/input.sock"
enum ci_op { CI_CLAIM=1, CI_CLAIMED, CI_ENABLE, CI_ENABLED,
             CI_PAUSE, CI_PAUSED, CI_RELEASE, CI_RELEASED, CI_DATA };
struct ci_packet {
    uint32_t magic, version, op, epoch, reservation, size;
    unsigned char data[CI_CHUNK];
};
_Static_assert(sizeof(struct ci_packet)==56,"bounded local record");
struct ci_client {
    int fd, waiting, failed, released;
    uint32_t epoch, reservation, wanted, pending_op;
    uint64_t deadline;
    struct ci_packet outgoing;
    int to_send;
    unsigned char data[CI_CHUNK];
    unsigned used, offset;
};
uint64_t ci_now(void);
int ci_send(int fd, const struct ci_packet *p);
int ci_recv(int fd, struct ci_packet *p);
int ci_open(struct ci_client *, const char *path);
int ci_step(struct ci_client *);
int ci_select(struct ci_client *, uint32_t reservation);
int ci_release(struct ci_client *);
void ci_close(struct ci_client *);
#endif

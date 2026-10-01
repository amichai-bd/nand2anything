/* `n2l-hostd --check NAME SIZE`: the console's already-present check
 * (wiki/tools/n2l-console/SPEC.md "Copy to FPGA Inbox"). Prints exactly one line
 * and never touches the mailbox device:
 *   N2LCHECK:xxh32=HEX8 INODE MODE NLINK SIZE PATH   the file's xxHash32 and identity
 *   N2LCHECK:absent                                  not a non-symlink regular file of SIZE bytes
 *   N2LCHECK:usage n2l-hostd-check-v1                bad arguments; nothing opened
 * The usage line's marker lets the host tell this binary from an older daemon
 * that would ignore its arguments. */
#ifndef N2L_HOSTD_INBOX_CHECK_H
#define N2L_HOSTD_INBOX_CHECK_H
#include <stdio.h>
#define HOSTD_CHECK_MARKER "n2l-hostd-check-v1"
#define HOSTD_CHECK_MAX (1024u*1024u)
/* argv[1] is "--check"; inbox is the directory NAME must be directly inside. Returns 0. */
int hostd_check(const char *inbox, int argc, char **argv, FILE *out);
#endif

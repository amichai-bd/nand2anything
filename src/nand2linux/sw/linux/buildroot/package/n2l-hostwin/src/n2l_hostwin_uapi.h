/* SPDX-License-Identifier: GPL-2.0 WITH Linux-syscall-note */
#ifndef N2L_HOSTWIN_UAPI_H
#define N2L_HOSTWIN_UAPI_H
#include <linux/types.h>
#include <linux/ioctl.h>
#define N2L_HOSTWIN_GET_ABI _IOR('N', 0x40, __u32)
#define N2L_HOSTWIN_ABI 2u
#define N2L_RPC_MAX 65536u
#define N2L_RPC_MARKER ".n2l-rpc-v2"
/* read: 80 byte LE descriptor + payload. Reply write: N2LR, LE32 seq,
 * LE32 record length, record. Legacy write: LE32 seq. Never native structs. */
#endif

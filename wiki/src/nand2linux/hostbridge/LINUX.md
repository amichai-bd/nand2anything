# UART host bridge Linux driver and daemon

The Linux side of the [host bridge](HAS.md): the `n2l_hostwin` driver,
`/dev/n2l_hostwin` ABI, the `n2l-hostd` daemon and its check mode, the `/host`
view and the image rebuild. Window, mailbox and drop protocol are in the
[HAS](HAS.md#shared-window); the Files records the daemon serves are in
[Mailbox Files](HAS.md#mailbox-files-service); tests are in [DV](DV.md).
Sources: [`n2l_hostwin.c`](../../../../src/nand2linux/sw/linux/buildroot/package/n2l-hostwin/src/n2l_hostwin.c),
[`hostd.c`](../../../../src/nand2linux/sw/hostd/hostd.c),
[`hostd.h`](../../../../src/nand2linux/sw/hostd/hostd.h),
[`inbox_check.h`](../../../../src/nand2linux/sw/hostd/inbox_check.h).

## Linux driver `n2l_hostwin`

Package `n2l-hostwin` (GPL-2.0), kernel extension
`BR2_LINUX_KERNEL_EXT_N2L_HOSTWIN`, `CONFIG_N2L_HOSTWIN=y`. Its idempotent
`prepare-kernel-tree.sh` copies `drivers/misc/n2l_hostwin.c`,
`n2l_hostwin_uapi.h`, `Kconfig.n2l` (sourced before the misc menu's `endmenu`)
and `Documentation/devicetree/bindings/misc/nand2linux,{host-mailbox,hostwin}.yaml`
into the kernel tree before Buildroot patches it. Device tree
([`nand2linux.dts`](../../../../src/nand2linux/sw/platform/nand2linux.dts)):
`hostwin@20010000` (`nand2linux,hostwin`, `reg 0x20010000 0x10000`) and
`mailbox@20000200` (`nand2linux,host-mailbox`, `reg 0x20000200 0x100`,
`nand2linux,window = <&hostwin>`, `interrupts = <3>`).

Probe maps the mailbox, requires CAPABILITY `0x4d420100` (else `-ENODEV`),
maps the phandle's window (exactly 64 KiB, else `-EINVAL`), requests the IRQ
and registers misc `/dev/n2l_hostwin` (dynamic minor), logging resources and
IRQ. All accesses are naturally aligned `readl`/`writel`; the device mapping
needs no cache maintenance. The driver writes only ACK and, for
[RPC replies](#driver-abi), the window while Linux owns it. The level IRQ
handler reads STATUS, masks with `disable_irq_nosync()`, wakes the reader and
returns `IRQ_HANDLED` (`IRQ_NONE` if clear); the ACK write re-enables with
`enable_irq()`, a spinlocked `masked` flag keeping them balanced. Nothing
spins on the level.

| Call | Behaviour |
| --- | --- |
| `read()` | Blocks interruptibly until pending, then returns one record: the 80-byte descriptor plus SIZE bytes copied from OFFSET (whole-word reads, head/tail bytes cut). `O_NONBLOCK` → `-EAGAIN`. Buffer < 80 + SIZE → `-EINVAL` (daemon offers 80 + 65536). Delivered once per owning open until reply or close. OFFSET + SIZE past 64 KiB is logged, self-ACKed (line re-enabled) and returned `-EIO`. |
| `write()` | Legacy 4-byte ACK only for the exact delivered legacy SEQ; RPC records need the [response write](#driver-abi). |
| `poll()` | `EPOLLIN \| EPOLLRDNORM` for an undelivered pending record. |
| `open()`/`close()` | One owning open file description (second independent open `EBUSY`; dup'd fds share it); close never fabricates an ACK. |

Descriptor (little-endian words): `0` `u32 seq`, `4` `u32 size` (≤ 65536),
`8` `u32 offset`, `12` `u32 capability`, `16` `u8 name[32]`, `48`
`u8 sha256[32]` (byte 0 from the low byte of the first word).

### Driver ABI

Query `N2L_HOSTWIN_GET_ABI` = `_IOR('N', 0x40, __u32)` (`0x80044e40` on RV32),
returning 2, before using replies; the daemon and kernel stage the same header.
An RPC reply write is magic `N2LR`, u32 SEQ, u32 response_bytes, then the
bytes: count = 12 + response_bytes, 64 ≤ response_bytes ≤ 65536, matching read
owner, RPC marker and still-pending SEQ. All user bytes are copied and checked
before the first window write; stale or malformed writes change neither window
nor ACK. Read/reply/close ownership is serialized and IRQ masking stays
balanced. The driver never interprets filesystem operations.

## Daemon `n2l-hostd`

`/usr/bin/n2l-hostd` is built statically for RV32 with `-Wall -Wextra -Werror`
from `FLAGS`/`SOURCES`/`HEADERS` in
[`n2l_hostd_build.py`](../../../../src/nand2linux/tools/n2l_hostd_build.py)
(`linux_software.stage_hostd_sources` stages them and the generated N2LV
headers into `<output>/hostd-source/`, passed as `N2L_HOSTD_SOURCE`; a unit
test holds the `.mk` to them). Buildroot strips it normally. Every linked unit
uses `N2L_MAILBOX_BLOCK`.

Startup, in order:

1. Require the fresh-boot tmpfs `/.host-rw` on a different device from `/`
   and `/host` a readonly,noexec bind of it (same device and inode, `statvfs`
   writable/readonly,noexec); otherwise exit before opening the mailbox.
   Diagnostics go to `/run/n2l-hostd.log` (overwritten on restart), never UART.
2. Open `/dev/n2l_hostwin` read-write (exclusive), verify ABI 2, then remove
   any stale readiness record (a rejected second open cannot erase it).
3. Wait alive in blocking `getrandom(flags=0)` (Linux 6.12 entropy-generation
   path) for a fresh nonzero 64-bit epoch; no mailbox record is read and no
   deadline runs meanwhile; SIGTERM/SIGINT interrupt; no weak fallback.
4. Create `/tmp/n2l-inbox` only if missing and verify a real root-owned 0700
   directory, refusing anything else without repair.
5. Atomically publish [readiness](HAS.md#readiness-before-mailbox-ownership).

Shutdown removes readiness before closing the device; SIGKILL leftovers are
rejected by host PID/start-ticks checks. A device error ends the process; an
`-EIO` read is logged and skipped. The reserved RPC marker dispatches to the
[Files service](HAS.md#mailbox-files-service); legacy records cannot interleave with
an active RPC session.

Legacy drop (`hostd_apply`):

1. NAME 1..31 bytes then NULs, no `/`, not `.`/`..`, no `.n2l-` prefix (both
   host publishers reserve it). Illegal names, chunks above 64 KiB and
   assembly above 256 KiB are refused.
2. Matching NAME and SHA256 continue; a change discards only this daemon's
   temporary and opens a new exclusive `/.host-rw/.n2l-hostd-XXXXXX`
   (`mkostemp`, 0600). `NAME.part` and interrupted reserved leftovers are never
   touched. OFFSET addresses the window, not the file.
3. On digest match: chmod 0444, sync, no-replace hard link to `/.host-rw/NAME`.
   An existing file or symlink (including a re-drop) is a conflict left
   unchanged. Success removes only the daemon's temporary.
4. Every consumed record is ACKed. **ACK proves consumption, not publication.**

Daemon and relay publish into the same 4 MiB tmpfs with distinct reserved
temporaries and no-replace links, so one publisher wins a name. ENOSPC fails
the operation and cleans only the owned temporary. This is cooperation between
trusted root services, and RAM files do not survive reboot.

### Inbox check mode

`n2l-hostd` with any argument is only the console's already-present check
([console SPEC](../../../tools/n2l-console/SPEC.md#textual-console-app-dashboard-styling));
it never opens the device, checks mounts, publishes readiness or waits for
entropy. Contract: [`inbox_check.h`](../../../../src/nand2linux/sw/hostd/inbox_check.h).

| Item | Rule |
| --- | --- |
| Arguments | `n2l-hostd --check NAME SIZE`; NAME one component 1..255 bytes, no `/`, not `.`/`..`, no `.n2l-` prefix; SIZE decimal ≤ 1048576, no leading zeros. |
| Checks | Open `/tmp/n2l-inbox` as a non-symlink directory and NAME with `O_NOFOLLOW`; a regular file of exactly SIZE bytes with identity and size unchanged after the read. |
| Output (exit 0 always) | `N2LCHECK:xxh32=HEX8 INODE MODE NLINK SIZE PATH` (MODE in `ls` form); `N2LCHECK:absent`; `N2LCHECK:usage n2l-hostd-check-v1` for bad arguments, nothing opened. |
| Caller | Only with Session proof of a Files v4 guest (an older daemon would start as a second daemon); stdin from `/dev/null`; never by grepping the binary (BusyBox `grep` splits on NUL and allocates per line). |

## `/host`

The fresh-boot [inittab](../../../../src/nand2linux/sw/linux/buildroot/rootfs_overlay/etc/inittab)
mounts `size=4m,mode=0755` tmpfs at `/.host-rw`, binds and remounts `/host`
readonly,noexec, then starts the daemon with stdio on `/dev/null` and
`/run/n2l-hostd.log`. No live mount migration is allowed. Consumers copy out
before editing or executing; root can remount, so this protects ordinary use
only. The explicitly selected relay checks both mounts before work and admits
only `/dev/ttyS0` termios `B115200`, `B500000` or `B2000000` without changing
the rate; a changed check needs a rebuilt relay. Neither path writes
filesystem RAM from the host.

## Rebuilding the image

The Buildroot tree `src/nand2linux/sw/linux/buildroot` carries the
`n2l-hostwin` and `n2l-hostd` packages, `linux/linux-ext-n2l-hostwin.mk`, the
`Config.ext.in` entry, defconfig `BR2_PACKAGE_N2L_HOSTWIN=y`,
`BR2_LINUX_KERNEL_EXT_N2L_HOSTWIN=y`, `BR2_PACKAGE_N2L_HOSTD=y`, `linux.config`
`CONFIG_N2L_HOSTWIN=y` and the inittab contract; its digest is pinned in
`src/nand2linux/cfg/software.json` (`buildroot.inputs_sha256`). Build per the
[Linux software spec](../../../tools/n2l-linux/SPEC.md): `prepare-inputs` from a
clean pinned checkout and cache, then `build --kind buildroot --offline
--jobs 2 --timeout-seconds 7200 --output <out>` under `env -i` with a
Linux-only `PATH` (local `cpio` first). The manifest records `hostd` and
`hostd_sources` beside the relay; the cache contract requires both binaries.

A kernel-only rebuild may reuse manifest-verified userspace and SDK; it records
the upstream archive, kernel extension sources, resolved configuration,
compiler, rootfs replacements, pins, commands and hashes, and proves the new
Image embeds the exact rootfs bytes. An exact source commit and independent
artifact approval precede any board load. Source qualification without an
Image:

```sh
python3 -B -m src.nand2linux.tools.n2l_mailbox_qualify \
  --output workdir/mailbox/cross \
  --sdk-manifest /absolute/path/to/adapter-manifest.json \
  --kernel-cache /absolute/path/to/retained/linux-source-and-build
```

It verifies the SDK, builds daemon and relay with their static RV32 flags,
copies the kernel cache into the output, compiles the current driver object and
writes `provenance.json` (commands, compiler/SDK, source/header and generated
wire-header hashes, kernel configuration and artifact hashes). A changed relay
must also replace the rootfs relay.

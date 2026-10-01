# UART host bridge — Linux driver and daemon

This page owns the Linux side of the [host bridge](HAS.md) file drop (#162):
the `n2l_hostwin` kernel driver, the `/dev/n2l_hostwin` record format, the
`n2l-hostd` daemon, the `/host` view and how the image is rebuilt. The
hardware facts (shared window, mailbox registers, PLIC source 3) and the drop
protocol are owned by the HAS ("Shared window", "Mailbox", "Drop protocol");
the host side is [`n2l_hostdrop.py`](../../../../src/nand2linux/tools/n2l_hostdrop.py).
Sources: [`n2l_hostwin.c`](../../../../src/nand2linux/sw/linux/buildroot/package/n2l-hostwin/src/n2l_hostwin.c),
[`hostd.c`](../../../../src/nand2linux/sw/hostd/hostd.c),
[`hostd.h`](../../../../src/nand2linux/sw/hostd/hostd.h). Device tree: nodes
`hostwin@20010000` (`nand2linux,hostwin`, `reg 0x20010000 0x10000`) and
`mailbox@20000200` (`nand2linux,host-mailbox`, `reg 0x20000200 0x100`,
`nand2linux,window = <&hostwin>`, `interrupts = <3>` on the PLIC) in
[`nand2linux.dts`](../../../../src/nand2linux/sw/platform/nand2linux.dts);
bindings beside the driver source.

An explicit 2,000,000-baud Linux session can use the same driver, daemon and
mailbox ABI. The TUI must first verify the Linux prompt at the selected rate;
bridge and Files ownership remain exclusive. The normal profile still selects
500,000 baud until the separate qualification and default-rate change.

## Driver `n2l_hostwin`

Package `n2l-hostwin` (`GPL-2.0`), kernel extension
`BR2_LINUX_KERNEL_EXT_N2L_HOSTWIN`, `CONFIG_N2L_HOSTWIN=y`: the package's
`prepare-kernel-tree.sh` copies `drivers/misc/n2l_hostwin.c`, shared
`n2l_hostwin_uapi.h`, its
`Kconfig.n2l` (sourced before the misc menu's `endmenu`) and the two bindings
`Documentation/devicetree/bindings/misc/nand2linux,{host-mailbox,hostwin}.yaml`
into the kernel tree before Buildroot patches and configures it (idempotent).

A platform driver for compatible `nand2linux,host-mailbox`. Probe maps the
mailbox `reg`, checks CAPABILITY is `0x4d420100` (else `-ENODEV`), resolves
the `nand2linux,window` phandle, maps that node's `reg` (exactly 64 KiB, else
`-EINVAL`), requests the interrupt and registers the misc device
`/dev/n2l_hostwin` (dynamic minor). Every register and window access is a
naturally aligned `readl`/`writel`; the window is a device mapping, so no cache
maintenance exists. `dev_info` at probe names the mailbox and window
resources and the irq. The only mailbox register the driver writes is ACK;
the [Files response ABI](FILES.md#driver-abi) additionally writes the shared
window while Linux owns it.

Interrupt pattern: the mailbox level stays asserted while `pending` is set,
so the hard handler reads STATUS, masks the line with `disable_irq_nosync()`,
wakes the reader and returns `IRQ_HANDLED` (or `IRQ_NONE` when STATUS is
clear). The ACK write re-enables the line with `enable_irq()`; a `masked`
flag under a spinlock keeps disable/enable balanced. Replies require the
exact delivered pending record; duplicate or stale ACKs are refused. Nothing
spins on the level.

### `/dev/n2l_hostwin`

- `read()` blocks (interruptibly) until STATUS.pending, then returns exactly
  one record: the 80-byte little-endian descriptor followed by SIZE bytes
  copied from the window at OFFSET (whole-word reads, the head and tail
  bytes of a chunk that starts or ends inside a word are cut out). With
  `O_NONBLOCK` it returns `-EAGAIN` when nothing is pending. A buffer shorter
  than 80 + SIZE bytes is `-EINVAL` (the daemon always offers 80 + 65536).
  A read is delivered once per owning open file description, until reply or
  close. A second independent open is refused. A commit whose OFFSET + SIZE runs past the 64 KiB window is logged with
  `dev_err`, acknowledged by the driver itself (the SEQ goes to ACK, the line
  is re-enabled) and returned as `-EIO`: a misbehaving host cannot wedge the
  interrupt, and the daemon never sees a chunk it could not have copied.
- Legacy `write()` of four bytes acknowledges only the exact delivered legacy
  SEQ. RPC records require the versioned response write, which fills the
  window before ACK; see [the ABI owner](FILES.md#driver-abi).
- `poll()` reports `EPOLLIN | EPOLLRDNORM` for an undelivered pending record.
  Closing an unanswered record does not manufacture an ACK.

Descriptor (80 bytes, offsets in bytes; every word little endian):

| Offset | Field | Source |
| --- | --- | --- |
| 0 | `u32 seq` | SEQ |
| 4 | `u32 size` | SIZE (chunk bytes, ≤ 65536) |
| 8 | `u32 offset` | OFFSET (inside the window) |
| 12 | `u32 capability` | CAPABILITY (`0x4d420100`) |
| 16 | `u8 name[32]` | NAME, NUL-padded, byte 0 from the low byte of the first word |
| 48 | `u8 sha256[32]` | SHA256 of the complete file, same byte order |

## Daemon `n2l-hostd`

Package `n2l-hostd`: `/usr/bin/n2l-hostd`, compiled statically for RV32 from the
source set and argv
in [`n2l_hostd_build.py`](../../../../src/nand2linux/tools/n2l_hostd_build.py)
(`FLAGS`, `SOURCES`, `HEADERS`; `linux_software.stage_hostd_sources` copies
them and the canonical generated N2LV headers into `<output>/hostd-source/`
and passes `N2L_HOSTD_SOURCE` to make; a
unit test holds the `.mk` to them). `-Wall -Wextra -Werror`. The mailbox guardian reuses the workbench service,
wire/child adapters and isolated filesystem worker; see [Files RPC](FILES.md)
for its bounded buffers and request lifecycle. Unlike the relay there is
no host-side build whose bytes it must match, so Buildroot strips it normally.

Startup requires the fresh-boot writable tmpfs at `/.host-rw`, with a
readonly,noexec bind at `/host`. The daemon checks that the backing directory
is on a different device from `/`, that both views have the same device and
inode, and that `statvfs` reports writable backing and readonly,noexec public
view. Failure exits before opening the mailbox; init may retry but diagnostics
go to `/run/n2l-hostd.log`, never the framed UART. The log is overwritten on
restart. It opens `/dev/n2l_hostwin` read-write only after those checks.
Before reading any mailbox record, startup verifies ABI2 and removes stale
readiness only after acquiring that exclusive open. It waits alive for a fresh
strong random epoch using blocking `getrandom(flags=0)`, which enters the
Linux6.12 entropy-generation wait path. This avoids rapid init respawns on an
early boot with an uninitialized CRNG. No mailbox deadline is active during
that wait. SIGTERM/SIGINT interrupt it; no weak or deterministic epoch fallback
exists.

Startup then creates only a missing `/tmp/n2l-inbox`, verifies real directory,
root ownership and mode0700 without repairing unexpected existing objects,
and atomically publishes the private readiness record. The exact schema and
required bounded host preflight live in [Files readiness](FILES.md#readiness-before-mailbox-ownership).
The readiness file binds PID, process start ticks and epoch; fatal/runtime
shutdown removes it before closing the device. SIGKILL leftovers require host
PID/start-ticks rejection. Host preflight must also recheck current Inbox
identity/mode, so readiness cannot hide later path substitution.

A device error ends the process; an `-EIO` read from a discarded out-of-window
chunk is logged and skipped.

The reserved RPC marker dispatches to the [Files service](FILES.md), with a
new daemon epoch and exclusive worker session. Legacy records cannot interleave
with an active RPC session. The guardian keeps polling and supervising workers
without running filesystem operations in its response path.

### Inbox check mode

`n2l-hostd` started with any argument is only the console's already-present
check ([console SPEC](../../../tools/n2l-console/SPEC.md#textual-console-app-dashboard-styling)).
It never opens the device, checks mounts, publishes readiness or waits for
entropy; only the argument-free inittab invocation becomes the daemon. The
contract is [`inbox_check.h`](../../../../src/nand2linux/sw/hostd/inbox_check.h):

- **Arguments.** `n2l-hostd --check NAME SIZE`. NAME is one component, 1..255
  bytes, with no `/`, not `.` or `..`, and no `.n2l-` prefix. SIZE is decimal,
  at most 1048576, without leading zeros.
- **Checks.** It opens `/tmp/n2l-inbox` as a non-symlink directory and NAME
  inside it with `O_NOFOLLOW`. The entry must be a regular file of exactly
  SIZE bytes, whose identity and size are unchanged after the read.
- **Output.** It prints exactly one line and always exits 0:
  - `N2LCHECK:xxh32=HEX8 INODE MODE NLINK SIZE PATH` when the checks pass, with
    MODE in `ls` form;
  - `N2LCHECK:absent` otherwise;
  - `N2LCHECK:usage n2l-hostd-check-v1` for bad arguments, with nothing opened.

The usage line's literal `n2l-hostd-check-v1` names the mode.

- **Who may run it.** An older daemon ignores its arguments and would start as
  a second daemon. So the console types `n2l-hostd --check` only with Session
  proof of a Files v4 guest; every v4 daemon has this mode. It never scans the
  binary for the literal: BusyBox `grep` treats every NUL as a line end and
  allocates per line.
- **Stdin.** The check runs with stdin from `/dev/null`. See the
  [console SPEC](../../../tools/n2l-console/SPEC.md#textual-console-app-dashboard-styling).

Legacy protocol (`hostd_apply`, the HAS "Drop protocol"):

1. NAME is 1..31 bytes before the first NUL, the rest NUL, no `/`, not `.` or
   `..`, and must not begin `.n2l-`. Both host publishers reserve that prefix.
   Illegal names, chunks above 64 KiB and assembly above 256 KiB are refused.
2. Matching NAME and SHA256 continue an open assembly. A changed name/digest
   discards only this daemon's temporary and starts a new exclusive
   `/.host-rw/.n2l-hostd-XXXXXX` created by `mkostemp` (0600). Ordinary
   `NAME.part` files and interrupted reserved leftovers are never opened,
   truncated or removed. OFFSET addresses the window, not a filesystem offset.
3. When the running digest matches the complete-file SHA256, the daemon sets
   0444, syncs the file, and publishes by no-replace hard link to
   `/.host-rw/NAME`, visible as `/host/NAME`. An existing file or symlink is a
   conflict, including a re-drop of the same name; its bytes remain unchanged.
   This intentionally replaces the former rename-over-existing behavior.
   Successful publication removes only the daemon's exclusive temporary.
4. Every consumed record is ACKed, including rejected chunks, conflicts and
   write failures. **ACK proves consumption, not publication.** A host must
   obtain separate destination-content evidence before claiming success.

Both daemon and relay publish into the same 4-MiB tmpfs with distinct reserved
exclusive temporaries and no-replace links. At most one concurrent publisher
wins a name. The daemon's maximum assembly is 256 KiB, matching the Files
upload bound. ENOSPC fails the operation and cleans only its owned temporary;
published names, other writers' files and interrupted leftovers are retained.
This is cooperation between trusted root services, not isolation from hostile
root processes. RAM files are not reboot-persistent.

## `/host`

The [boot recipe](../../../../src/nand2linux/sw/linux/buildroot/rootfs_overlay/etc/inittab)
creates both paths only at fresh boot, mounts `size=4m,mode=0755` tmpfs at
`/.host-rw`, then binds and remounts `/host` readonly,noexec before starting the
daemon. The daemon uses the hidden writer root; the Files relay checks both
mounts and real write/read-only behavior before accepting work. No live mount
migration or binding over an existing live drop directory is permitted.
Linux consumers copy out before editing or executing; root can deliberately
remount, so this protects ordinary usage rather than a hostile root.

The daemon's diagnostics are redirected from stdin/stdout/stderr to `/dev/null`
and `/run/n2l-hostd.log` by its init entry. Daemon respawn cannot inject log
lines into the UART protocol. [Files RPC](FILES.md) extends the driver ABI
with checked responses and provides browse, preview, copy and delete in both
directions. The explicitly selected [console Files relay](../../../tools/n2l-console/SPEC.md)
remains compatible with older images. Neither path writes filesystem RAM
directly from the host.

The relay checks the Linux `/dev/ttyS0` termios baud before taking over. It
admits only `B115200`, `B500000`, or `B2000000`, matching the console's explicit
rate choices, and does not change the device rate itself. The host session and
Linux console must already agree on the rate. The deployed relay binary must
be rebuilt when this check changes; host-side rate admission alone cannot make
an older guest relay accept `B2000000`.

## Native verification

[`hostd_test.c`](../../../../src/nand2linux/sw/hostd/hostd_test.c), run by
`python3 -B -W error -m unittest src.nand2linux.tools.tests.test_n2l_hostd`,
covers names, descriptor layout, empty/single/multi-chunk files, mismatch and
restart, rejection, no-replace re-drop, symlink conflicts, reserved leftovers,
concurrent publishers, ordinary `.part` preservation, ENOSPC and size cap.
Recipe tests check mount order, daemon startup refusal and non-UART logging.
These are native/model checks; physical publication and readonly mount
acceptance require the separate final-image campaign.

The mailbox tests run through the real C service, codecs, adapters and worker:

```sh
python3 -B -W error -m unittest src.nand2linux.tools.tests.test_n2l_mailbox
python3 -B -m src.nand2linux.tools.n2l_mailbox_native --output workdir/mailbox/native
```

The second command builds `workdir/mailbox/native/mailbox-native`. Its single
argument is a nonzero test epoch. Standard input/output carry LE32 length then
one exact request/response record. With `N2L_MAILBOX_TEST_DESCRIPTOR=1`, the 32-byte
descriptor digest follows the length. The harness checks it with the daemon's
`mq_descriptor_digest` and, like `hostd.c`, stops unanswered (exit 9) on a
mismatch. The [v4 DV](DV.md#mailbox-v4-verification) covers it. It ticks nonblocking supervision every 10ms
between requests; EOF initiates bounded child/worker cleanup. Only this native
harness supports SIGUSR1 to kill its owned file worker for fault testing. Tests
use absolute temporary paths under `workdir/`; they never open board devices.

The driver native test compiles its exact open/read/write/release/ioctl paths
against explicit MMIO and user-copy fixtures. It checks ordered naturally
aligned response writes, user-copy failures, ownership, pending delivery,
stale replies, legacy restrictions and balanced IRQ masking. It does not prove
kernel concurrency or physical interrupt behavior. The C framing helper
`sw/live/frame_codec.h` is shared with the existing relay; changing it requires
both relay regressions and a newly built relay artifact.

## Rebuilding the image

The recipe tree `src/nand2linux/sw/linux/buildroot` gained the `n2l-hostwin`
and `n2l-hostd` packages, `linux/linux-ext-n2l-hostwin.mk`, the
`Config.ext.in` entry, `configs/nand2linux_defconfig` lines
`BR2_PACKAGE_N2L_HOSTWIN=y`, `BR2_LINUX_KERNEL_EXT_N2L_HOSTWIN=y`,
`BR2_PACKAGE_N2L_HOSTD=y`, `linux.config` `CONFIG_N2L_HOSTWIN=y` and the
inittab mount/log contract above; its generic tree digest is pinned in
`src/nand2linux/cfg/software.json` (`buildroot.inputs_sha256`). Build it as
the [Linux software spec](../../../tools/n2l-linux/SPEC.md) describes:
`prepare-inputs` from a clean pinned Buildroot checkout and download cache
into a fresh output, then `build --kind buildroot --offline --jobs 2
--timeout-seconds 7200 --output <that output>` with an explicit Linux-only
`PATH` (local `cpio` first) and `env -i`. The manifest records the `hostd`
artifact (`n2l-hostd`) and `hostd_sources` next to the relay's; the cache
contract requires both binaries. Board evidence (the driver probing, a drop
landing in `/host`) is a separate physical step, not implied by this page.

A bounded kernel-only rebuild may reuse manifest-verified userspace and SDK
when no matching object cache survives. It must record upstream archive,
all kernel extension sources, exact resolved configuration, compiler identity,
rootfs entry replacements and preserved metadata, source/recipe pins, commands
and output hashes. Prove the new Image embeds the exact rootfs bytes; publishing
an external rootfs beside an unchanged Image is insufficient. An exact source
commit and independent artifact/profile approval precede any board load.

For a bounded source qualification without building or loading an Image:

```sh
python3 -B -m src.nand2linux.tools.n2l_mailbox_qualify \
  --output workdir/mailbox/cross \
  --sdk-manifest /absolute/path/to/adapter-manifest.json \
  --kernel-cache /absolute/path/to/retained/linux-source-and-build
```

This verifies the SDK, builds daemon and relay with their canonical static
RV32 flags, copies the retained kernel cache into the fresh output, stages the
current driver/header and compiles its object. The old cache remains untouched.
`provenance.json` records commands, compiler/SDK identity, source/header hashes,
generated wire headers, kernel configuration/dependency hashes and artifact
hashes. Logs and generated files remain in that output. A changed relay must
replace the rootfs relay too; an old binary cannot inherit a new source hash.
The final Image build must additionally verify its upstream source archive,
all preserved/replaced rootfs entries and exact embedded rootfs bytes.

The mailbox block build selects `N2L_MAILBOX_BLOCK` consistently for every linked
translation unit. Its driver response cap is65536 bytes plus12-byte userspace
envelope; daemon request storage includes the separate80-byte descriptor.
The [Files contract](FILES.md#scheduling-and-limits) owns block sizing, IPC and
receipt deadlines. Rebuild both driver and daemon; old ABI1 images do not
advertise the matching readiness/capability and are refused before Files writes.

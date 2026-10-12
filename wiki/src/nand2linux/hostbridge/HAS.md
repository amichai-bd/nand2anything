# UART host bridge architecture

The host bridge multiplexes a packet protocol onto the `n2l_` console UART,
reads VGA text memory while Linux runs, and owns the 64 KiB shared window,
the mailbox interrupt and the Files service that use them; the
[Linux driver and daemon](LINUX.md) are the guest side. It sits in `n2l_soc` on the 25 MHz DE2-115 SoC clock and shares the
16550's functional reset. The [console](../../../tools/n2l-console/SPEC.md) is
its consumer; the [console Files contract](../../../tools/n2l-console/FILES.md)
owns user-visible paths, confirmations and receipts.

<!-- wiki-budget: one owner for the bridge RTL, the shared window and the Files v2/v3/v4 wire protocol, all normative -->

## Requirements

| ID | Requirement |
| --- | --- |
| HB-R1 | Bridge packets never reach the 16550; a legacy console stream, including bytes `0xA5`, reaches it unchanged, delayed by at most 16 bytes. |
| HB-R2 | Every operation but PING needs the claimed token; a token lapses after 2 s without owner traffic. |
| HB-R3 | The host may read only the VGA text window, shared window and mailbox and write only the last two; nothing writes SDRAM or touches the CPU. |
| HB-R4 | A FRAME stream is bounded, CRC-protected per chunk and never presented partially. |
| HB-R5 | Negotiated bulk writes are admitted before payload; a bad payload quarantines RX until reset. |
| HB-R6 | Mailbox ACK proves consumption only; publication is no-replace and verified separately. |
| HB-R7 | Files requests are never replayed; any unresolved transaction keeps a durable host guard. |

## Placement and path rule

The bridge lives inside `n2l_soc` between the 16550's byte side and the
`console_*` ports the board PHY (`n2l_uart_phy`) serialises. It drives the
SoC host memory port (`t_host_mem_req`/`t_host_mem_resp`, one-cycle
DONE/ERROR for the VGA window) whenever it has a request; the external
`host_mem_req` input keeps the port otherwise. Linux is unaware of the bridge:
the 16550, PLIC and PS/2 windows are unchanged. Owner path rule: *bridge for
raw memory (screen mirror, file drop); Linux protocol for filesystem semantics
(browse, download, run, publish into `/host`); bridge by default when `PING`
answers, relay as the fallback* ([console PRD](../../../tools/n2l-console/PRD.md)).

## Wire

One UART carries two streams at 8N1 and the divisor Linux programs. At the
25 MHz clock the N2DMA divisor-6 policy gives 12.5 clocks per bit and
125-clock characters (12.5 MHz simulation profile: 6.25 clocks per bit,
alternating 62/63-clock characters); the mux TX pacing uses those periods.
The selected DMA image is 2 Mbaud-only (loader identifies and hands off at
2 Mbaud); the N2L1 UART-loader/PMON 500 kbaud profiles are independent
recovery choices. A 2 Mbaud session may claim the bridge only when the TUI's
serial owner and status agree on that rate. PING, frame and lease deadlines
stay finite; physical qualification of the profile is separate.

| Direction | Rule |
| --- | --- |
| Host → board | Every byte enters a 64-entry console queue draining to the 16550 at 8/7 of the character rate, so a host up to 12.5 % fast never builds backlog; the gate is a byte count, so drainable bytes keep draining. `0xA5` opens a 16-byte candidate held behind the gate. A complete CRC-valid candidate goes to the bridge and the write pointer rewinds (the console never sees it). A CRC failure or 64-character timeout opens the gate (`pkt_rx_flush`) and the held bytes drain in order. `con_rx_dropped` counts full-queue loss (never expected). |
| Board → host | A response is one contiguous block (`0x5A` header, then any READ_BURST payload); console bytes wait in a 1024-entry FIFO and follow (`con_tx_dropped` counts overflow; longest indivisible block 274 bytes). While owned, console `0xA5`/`0x5A` leave as `0xA5 <byte>`; a response waits for the literal so the escape is never split. An unclaimed bridge sends the plain 16550 stream. |
| Pacing | At most one PHY byte per character time (ten periods of `console_bit_clks`), so the PHY's 16-entry FIFO cannot overflow; `UART16550_SIM_FAST_TX` emits one byte per clock. Queued frames start right after the stop bit ([platform TX contract](../platform/MAS.md#uart-pin-transmitter)). `char_clks` exposes clocks per character for DV. |

## Packet layout

Requests and responses share one 16-byte layout; CRC-16/CCITT-FALSE (poly
`0x1021`, init `0xFFFF`, MSB first, no xorout) over bytes 0..13 sits in bytes
14..15, MSB first.

| Byte | Request | Response |
| --- | --- | --- |
| 0 | `0xA5` | `0x5A` |
| 1 | version `0x01` | version |
| 2 | opcode | status |
| 3 | seq (echoed) | seq |
| 4..7 | address, little endian | address (echoed) |
| 8..11 | data | data (READ word, PING facts) |
| 12 | byte_en | echoed |
| 13 | burst_len | burst_len when a payload follows, else 0 |
| 14..15 | CRC16 | CRC16 |

Opcodes (donor uart_ctrl values): `READ 0x00`, `WRITE 0x01`, `READ_BURST 0x02`,
`WRITE_BURST 0x03`, `FRAME 0x04`, `FRAME_CANCEL 0x05`, `HALT 0x10`,
`RESET_PC 0x11`, `RESUME 0x12`, `LOAD_IMAGE 0x13`, `PING 0x7F`. Statuses:
`OK 00`, `MALFORMED 01`, `UNSUPPORTED_VERSION 02`, `UNKNOWN_OPCODE 03`,
`MISALIGNED_ADDR 04`, `DECODE_MISS 05`, `READ_ONLY_WRITE 06`,
`ILLEGAL_BYTE_EN 07`, `CRC_ERROR 08`, `BUSY 09`, `HALT_REQUIRED 0A`,
`MEMORY_ERROR 0B`, `BULK_READY 0C`, `FRAME_DONE 0D`, `FRAME_CANCELLED 0E`.
An OK READ_BURST or FRAME chunk carries `burst_len` little-endian words then
a CRC16 (same parameters) over the payload; every other response is the
header alone.

## Operations (run mode)

| Op | Contract |
| --- | --- |
| PING | `data != 0` claims the token when free or already that token (refresh); `data == 0` with `address == token` releases. Data: `[7:0]` version, `[15:8]` mode (0 run), `[16]` owned by caller, `[17]` owned by another (status `BUSY`), `[18]` bulk, `[19]` frame streaming. Needs no ownership. |
| READ | `byte_en 0xF`, word-aligned, inside a readable window (`hb_run_readable`: VGA text `n2l_vga_text` `0x3000_1000`, 4 KiB, 2400 cells; `n2l_hostwin`; `n2l_mailbox`), else `DECODE_MISS`. |
| READ_BURST | v1 1..16 words, v2 1..64 (`MALFORMED` otherwise), inside one readable window (`DECODE_MISS`). An 80×30 frame is 600 words: 38 v1 or 10 v2 bursts. Words are read one at a time; a host-port ERROR or 64-cycle silence answers `MEMORY_ERROR` without payload. Each request is held until `host_req_ready`, admission bounded by the same 64-cycle counter; a core VGA access or stalled response defers admission; no read completes from a word retained for another address. |
| WRITE | One word into `hb_run_writable` (shared window, mailbox; else `READ_ONLY_WRITE`). `byte_en[3:0]` lanes (`ILLEGAL_BYTE_EN` when zero or `[7:4]` set); word-aligned (`MISALIGNED_ADDR`); echoes address and data. The bus forwards it to `n2l_hostwin` in one cycle. |
| `0x20` (APPLICATION_INPUT) | Unsupported: v1 returns `UNKNOWN_OPCODE`, zero data, no payload, regardless of ownership, byte enables or frame scheduling. No executor state or PS/2 injection port exists and no PING bit advertises injection; keyboard input uses the [JTAG endpoint](../input/HAS.md#jtag-keyboard-wire-contract). |
| HALT, RESET_PC, RESUME, LOAD_IMAGE | Reserved, `DECODE_MISS`. No SDRAM write path, DMA or loader op: the UART is the bandwidth ceiling, so the boot ROM loader stays the only image loader. |
| other | `UNKNOWN_OPCODE`; unsupported versions `UNSUPPORTED_VERSION`. |

## Bounded VGA text frame streaming

PING bit 19 (`0x80000`) advertises this independently of bit 18; the host
falls back to READ_BURST without it. Files uses the bulk contract; the host
finishes or cancels a frame before Files handoff.

### Request, chunks and completion

`FRAME`: version 2, opcode `0x04`, address `0x30001000`, nonzero host-chosen
frame identity in data, byte_en `0x0f`, burst 0; the host-chosen sequence is
constant for the frame. Version 1 → `UNSUPPORTED_VERSION`; another address →
`DECODE_MISS`; zero identity, wrong byte_en or nonzero burst → `MALFORMED`.
Admission requires ownership; a rejection is one header, no memory access. The
host uses a fresh identity and never has two frames outstanding.

An accepted request emits ten chunks without acknowledgments: each a
**version-1 header**, OK, request sequence, address `base + byte offset`,
identity in data, byte_en `0x0f`, burst 64 (chunks 1..9, 256 bytes) or 24
(last, 96 bytes), then the payload CRC (independently initialized `0xffff`).
After 2400 bytes one `FRAME_DONE 0x0d` header ends the stream (same sequence
and identity, address `base + 2400`, byte_en `0x0f`, burst 0). A memory ERROR
or timeout ends it with `MEMORY_ERROR` at the failed chunk's first byte, no
payload and no later DONE. The host publishes only ten ordered,
nonoverlapping chunks with exact fields and both CRCs, then a matching DONE;
any missing, duplicate, stale, malformed or corrupt part invalidates the frame.
Auxiliary responses are demultiplexed without discarding prior chunks.

Owner decision: the readout needs no integrity beyond never presenting a
corrupt frame. A lossy board-to-host link (observed losses of 63–357
contiguous bytes) drops that frame rather than the session; the host
resynchronizes on the next CRC-valid header and proves the terminal by `DONE`,
`FRAME_CANCELLED` or an owned idle `MALFORMED` cancel probe. Bounds and
fail-closed paths are owned by the [console SPEC](../../../tools/n2l-console/SPEC.md)
stream client.

### Capture and bounded scheduling

The 64-word read buffer stages one chunk; there is no full-frame memory. The
600 words are read through the filtered host port in ascending order, the next
chunk after the previous one transmitted, while guest writes continue: a
progressive capture, **not an atomic snapshot** or raster. Hardware never
reads past the 2400-byte frame.

One 16-byte pending register admits one auxiliary CRC-valid command during a
frame, serviced at the next chunk boundary. PING keeps claim/query/refresh;
unsupported versions `UNSUPPORTED_VERSION`; `0x20` `UNKNOWN_OPCODE`; every other
supported operation (second FRAME, READ/WRITE/BURST) `BUSY` without side
effect; a v2 WRITE_BURST never gets BULK_READY and its admission is cancelled
before payload. Further commands beyond the register are consumed silently
without console leakage; an overflowing WRITE_BURST header is rejected at CRC
completion so it cannot strand admission. A command during the final chunk may
be answered after the terminal; the host keeps both. A 256-byte chunk is 274
wire bytes (1.37 ms at 2 Mbaud; 5.48 ms at 500 kbaud). JTAG keyboard input and
console RX are independent of chunk scheduling; console TX drains between
blocks into the finite 1024-byte FIFO, so sustained overproduction can still
drop.

### Cancel, release, lease and reset

`FRAME_CANCEL`: version 2, opcode `0x05`, address = frame base, data = identity,
byte_en 0, burst 0; needs ownership and a matching active frame (else
MALFORMED, no cancellation). Every cancel response is a version-1 header
echoing the cancel's sequence, address, identity and byte_en with burst 0. A
match is acknowledged OK at a chunk boundary, then `FRAME_CANCELLED 0x0e`
with the frame's sequence/identity, byte_en `0x0f`, burst 0 and the next
unsent chunk address. An owner release PING likewise gets OK then CANCELLED;
ownership and escaping hold until the terminal is sent, and release clears the
token there. Cancel alone keeps ownership.

| Late or idle cancel | Response |
| --- | --- |
| After DONE (including one queued in the final chunk) | MALFORMED; the host accepts the race only after validating the full frame and DONE, or, unpublished, after readout loss of that frame. |
| Idle, still owned | MALFORMED with echo fields, no extra terminal; proves no frame is active. |
| Unowned (including after lease expiry) | BUSY with echo fields; does not prove a DONE race. |

The host drains the cancel response before release and never waits forever for
CANCELLED after a validated DONE. Accepted frame TX bytes refresh the lease; a
stalled TX expires it. Expiry is sticky: no new memory requests, the started
chunk's framing finishes, then a BUSY terminal at the next unsent chunk address
clears the token. Expiry during capture before a header discards the partial
chunk and names it. A started terminal header is emitted exactly once. Reset
discards all state. The host uses bounded deadlines and treats a missing
terminal as uncertain, never publishing or replaying.

## Negotiated hardware bulk transport

PING bit 18 advertises v2 bulk (READ_BURST, WRITE_BURST); v1 stays compatible
and v1 WRITE_BURST stays reserved. Responses keep v1 headers; `BULK_READY 0C`
is the admission receipt. WRITE_BURST is two-phase with one burst outstanding:

1. 16-byte v2 header: aligned host-window address, byte_en 15, burst_len 1..64;
   the padded range must fit the 64 KiB window (mailbox, VGA, SDRAM excluded).
   The header is frozen while busy. A refusal is an ordinary error and
   restores RX framing; the host sends no payload without the receipt.
2. After the exact BULK_READY (same seq/address, burst 0, byte_en 15): burst_len×4
   payload bytes plus CRC16/CCITT-FALSE MSB-first. Each payload byte refreshes
   the lease; the mux reserves them from the console.
3. Hardware stages ≤ 256 bytes, checks CRC and ownership, writes the words, and
   returns OK (same identity, burst 0) only after every word. CRC failure writes
   nothing; a memory failure may leave a partial write and is unresolved — the
   host never replays or commits it.

Corrupt or incomplete ordinary candidates keep legacy console behaviour.
Unexpected bytes while admission is pending, an admitted-payload timeout
(`BULK_TIMEOUT_CYCLES` = 25,000,000 cycles, 1 s at 25 MHz), CRC failure or expired ownership enter **reset-only RX
quarantine**: late payload, PING and release cannot clear it or reach the
shell. The host keeps the console idle during bulk Files work. The Windows
native helper sends a header or payload in one bounded write and reads up to
512 bytes per IPC; short or late writes are uncertain.

## Shared window

`n2l_hostwin` (`src/nand2linux/rtl/other/n2l_hostwin.sv`) owns 64 KiB of on-chip
RAM at `n2l_hostwin` (`0x2001_0000`) and the mailbox. It follows the VGA RAM
device contract: window-local word index, positioned byte lanes, one Q104H
answer for the core held while `ready_Q103H` is low, a host word the next
cycle. Four 8-bit planes each use a common
[`n2a_tdp_ram`](../../common/memory/SHARED_CONTRACTS.md#true-dual-port-same-clock-ram)
(port A host, port B core). A same-word write from both sides in one cycle has
no defined winner; software prevents it (legacy drop has one writer; Files
alternates ownership). As a device window it is never cached: writes are
visible to the other side's next read and the CPU copies with plain word
accesses. There is still no host RAM writer; caches, memory controller and
reservation logic are untouched.

Outside a mailbox transaction the host owns the window; Linux writes it only
between a SEQ commit and its ACK. The window is idle when no Files, drop or
other guarded session is open and STATUS.pending is clear. A raw diagnostic may
then write any word-aligned range but must restore and verify the prior bytes
and leave SEQ unchanged before release; the console
[shared-window probe](../../../tools/n2l-console/SPEC.md#shared-window-probe)
is the one such diagnostic, bounded to 4 KiB per run.

## Mailbox

Registers at `n2l_mailbox` (`0x2000_0200`, 256 B):

| Offset | Name | Host | Core | Meaning |
| --- | --- | --- | --- | --- |
| `+0x00` | CAPABILITY | ro | ro | `0x4d42_0100` ("MB", version 1.0) |
| `+0x04` | STATUS | ro | ro | bit 0 `pending`: a commit the core has not acknowledged |
| `+0x08` | SEQ | rw | ro | a host write is the **commit** and sets `pending` |
| `+0x0c` | ACK | – | wo | core writes the consumed SEQ; equal to SEQ clears `pending` |
| `+0x10` | SIZE | rw | ro | bytes of the drop |
| `+0x14` | OFFSET | rw | ro | byte offset inside the window |
| `+0x20..+0x3c` | NAME | rw | ro | 32 bytes, NUL-padded |
| `+0x40..+0x5c` | SHA256 | rw | ro | 8 little-endian words, opaque to hardware (a [v4](#version-4-xxhash32-digests) record other than HELLO carries xxHash32 in word 0, zero words 1..7) |

Other words read zero and ignore writes; core writes other than ACK are
ignored. `pending` drives PLIC source 3. A commit in the same cycle as a stale
ACK stays pending; partial-lane host writes merge.

Every operation but PING requires the token (`BUSY` otherwise, including before
any claim). The token lapses after `TOKEN_TIMEOUT_CYCLES = 2 × SOC_CLK_HZ`
(50,000,000 cycles, 2 s) without accepted owner traffic: v1 commands, supported v2 commands,
admitted bulk payload, frame TX progress, or a PING with the owner's token. A
foreign-token PING, a non-owner `data == 0` PING (answered OK with `[17]`,
releasing nothing) or an unsupported version never refreshes it. CRC and
version errors never act: a CRC failure is silence (the bytes were console
text), a version failure `UNSUPPORTED_VERSION`.

## Drop protocol and the Linux side

A file travels host → Linux as one or more chunks
(`src/nand2linux/tools/n2l_hostdrop.py`; no publication proof or reverse
channel):

1. The host writes chunk bytes at OFFSET (bridge WRITE), then SIZE, OFFSET,
   NAME (1..31 bytes, no `/`, not `.`/`..`, no `.n2l-` prefix, NUL-padded to
   32), SHA256 of the **complete** file (byte 0 in the low byte of word 0),
   and finally a SEQ different from the previous commit.
2. Linux (driver → `/dev/n2l_hostwin` → `n2l-hostd`) appends to an exclusive
   temporary under `/.host-rw` (see [daemon](LINUX.md#daemon-n2l-hostd)); when the
   running digest matches, it publishes `/host/NAME` 0444 by no-replace link.
3. The host polls STATUS until pending clears before reusing the window.
   Rejected records and failures are ACKed too; destination bytes and digest
   are verified separately.

## Mailbox Files service

The shared TUI/CLI Files backend (browse/stat, bounded preview, Copy both ways,
recursive folders, confirmed delete, no-replace/rename/checked replace, Build
receipt) runs over the window and mailbox as request/response records. v3 adds
pipelining and v4 xxHash32 digests on the same hardware; v2 and v3 stay
supported. Run stays a separately confirmed keyboard command.

Use one Session, one UART owner and one claimed bridge; VGA pauses visibly
while Files owns the bridge and resumes only after a checked close. Admission
accepts an explicit 115200, 500000 or 2000000 baud only when the checked Linux
session and native UART owner agree, and requires the versioned daemon
handshake; a missing capability fails before any mutation with no silent
fallback. `files_backend` is `mailbox` (new default) or `relay` (kept for
imported settings and older images). The service reuses `workbench/service`,
`worker_files`, `wire_adapter`, `child_adapter` and the N2LV/2 codecs; the
daemon owns a worker session independent of UART input; interactive
reserved-child commands stay relay-only.

### Readiness before mailbox ownership

Before any window or SEQ write the host runs a bounded checked-shell preflight
on the idle console, with no long wait, fallback or replay. The guest record
`/run/n2l-hostd.ready` is an atomic root-owned regular file, mode 0600, never a
symlink, containing exactly one line:

```text
n2l-mailbox-files-v2 PID START_TICKS EPOCH_HEX16
```

`v2` names the record format for every protocol version (HELLO negotiates the
version). Single spaces, one trailing newline, positive decimal PID, decimal
`/proc/PID/stat` field 22 (parsed after the final `)`), 16 lowercase hex digits
of the nonzero epoch. The host checks type/owner/mode/shape, the live PID's
start ticks, binds HELLO to that epoch, and rechecks Inbox identity, owner and
mode at every admission. A missing or stale record leaves the mailbox
untouched; a later daemon death is an ordinary unresolved transaction.

### Single-window ownership

The host needs STATUS.pending clear and no unresolved prior transaction, fills
bytes at offset 0, writes SIZE/OFFSET/NAME/SHA256 and then a new nonzero SEQ
once. NAME is `.n2l-rpc-v2` zero-padded to 32; SHA256 hashes the whole record
(xxHash32 for v4 non-HELLO); SEQ equals the transaction ID and differs from
the previous commit. No mutating WRITE is retried. From commit until ACK only
Linux writes the window: it snapshots the request first and writes the bounded
response before ACK with ordered aligned MMIO. Pending clear alone is not
success: the host validates the full response identity, length and digest
before the next write. Legacy hostdrop cannot interleave with an open session.

A timeout, lost WRITE response, short I/O or mismatched reply makes the
transaction unresolved: the host never reuses the window, replays or switches
transport. The port-keyed persistent Session guard covers the whole session,
from before the first window write until checked CLOSE and bridge release,
records epoch, nonce, transaction, request digest and phase, survives TUI/CLI
restarts, lives in the ownership directory and blocks legacy writers. Token
expiry is not recovery; recovery may inspect a completed response but must
prove exact outcome first. Linux restart proves nothing; cold boot resets
window and guest RAM together.

### Record format

Outer fields are little endian; a record is ≤ 65536 bytes including the 64-byte
header. OPEN keeps the small COBS/CRC READY frame; EXCHANGE carries raw N2LV/2
headers and typed bodies (never native C structs).

| Offset | Bytes | Meaning |
| --- | --- | --- |
| 0 | 4 | `N2MQ` request, `N2MS` response |
| 4 | 2 | Version 2, or negotiated 3 or 4 |
| 6 | 2 | Opcode, echoed |
| 8 | 4 | Nonzero transaction = descriptor SEQ |
| 12 | 4 | Body bytes, ≤ 65472 |
| 16 | 8 | Daemon epoch; zero only in a HELLO request |
| 24 | 8 | Nonzero client session nonce, echoed |
| 32 | 32 | Digest of bytes 0..31 then body: SHA256, or xxHash32 in v4 non-HELLO |
| 64 | var | Body |

Every response body starts with u32 status: OK 0, MALFORMED 1, UNSUPPORTED 2,
STALE_EPOCH 3, BUSY 4, NO_SESSION 5, PROTOCOL 6, UNCERTAIN 7; errors carry no
more body (except v3 `applied`). Length, digest, transaction, opcode and nonce
are validated before status. HELLO supplies the epoch; every other response
matches the request epoch unless STALE_EPOCH (never success).

| Opcode | Request body | OK response after status |
| --- | --- | --- |
| HELLO 1 | empty | `n2l-mailbox-files-v2;block=65400;credit=1;receipt=600s` (no NUL) |
| OPEN 2 | empty | N2LV/2 READY frame for the nonce, advertising the workbench file/delete/child contract |
| EXCHANGE 3 | frame batch | frame batch of available events |
| CLOSE 4 | empty | empty, only after clean worker/child cleanup |

A v2 batch is u16 count 0..1 then per frame u16 length, a 24-byte N2LV/2
header (big-endian `NV`, version 2, kind, session u64, request u32, job u32,
offset u16 = 0, body length u16) and the typed body; no inner COBS/CRC, no
trailing bytes. Requests admit only FILE_REQUEST, FILE_EVENT_ACK,
CHILD_REQUEST, CHILD_EVENT_ACK; responses only FILE_EVENT and CHILD_EVENT;
each inner session equals the nonce. The whole batch is validated before the
first dispatch; count 0 polls. The guardian drains helper output through the
workbench interface and never writes it to UART or VGA. Request IDs,
generations, credits and receipts keep their workbench meaning; an outer OK is
transport acceptance only.

| Session rule | Contract |
| --- | --- |
| HELLO | Read-only; never claims a session or allocates a ledger entry. |
| OPEN | Current epoch, no other active session; initializes one workbench service (no shell). A second OPEN while active is BUSY unless exact cached redelivery. |
| EXCHANGE/CLOSE | Need the active epoch and nonce; otherwise NO_SESSION with no effect. CLOSE after closure is NO_SESSION unless exact redelivery. CLOSE BUSY = still closing (only further CLOSE polls with fresh IDs and HELLO allowed); OK = closure proved; UNCERTAIN keeps the session and refuses mutations. |
| Redelivery | The last transaction ID, request digest and response are cached; exact redelivery returns them without side effects; same ID with different bytes is PROTOCOL. |
| IDs | Strictly increasing per nonce, no wrap; an earlier ID is refused; another nonce's HELLO never resets the high-water mark. |
| Ledger | At most 256 admitted OPEN nonces per epoch, without eviction; at capacity a new nonce's OPEN is BUSY before worker creation. The host uses a fresh nonce per Files interval. |
| Restart | A new random epoch precedes reading records; old-epoch OPEN/EXCHANGE/CLOSE refuse without effect. A deliberate restart after checked closure is never recovery of an uncertain operation. |

### Version 3: pipelined requests

v3 lets one record carry a receipt plus next requests, chains ordered file
operations, keeps two CHUNK/NEXT requests outstanding and holds the reply until
events exist. Everything above applies otherwise. Implementation:
[`mailbox.c`](../../../../src/nand2linux/sw/hostd/mailbox.c),
[`wire_adapter.c`](../../../../src/nand2linux/sw/workbench/wire_adapter.c).

#### Negotiation and v2 compatibility

A v3 host sends a version-3 HELLO (empty, epoch 0); a v3 daemon answers:

```text
n2l-mailbox-files-v3;block=65400;credit=2;frames=4;chain=3;limit=1048576;hold=1000ms;receipt=600s
```

The host compares exactly. A v2-only daemon (and a v3 daemon for any unknown
version) answers with a bare version-2 MALFORMED, read-only. Only that verified
reply, with pending clear and the committed SEQ, permits one v2 HELLO with a
fresh transaction; every other outcome fails closed without retry. A v2 host
still gets the exact v2 capability, credit 1, count 0..1 and one-event
responses. OPEN's version fixes the session; EXCHANGE/CLOSE of the other version
are MALFORMED before any effect.

#### Limits

| Field | Value | Meaning |
| --- | --- | --- |
| `block` | 65400 | CHUNK/NEXT data bytes per request |
| `credit` | 2 | Outstanding streaming CHUNK or NEXT of one job, counting unreceipted events |
| `frames` | 4 | Frames per EXCHANGE batch, either direction |
| `chain` | 3 | Queued non-streaming chain slots, counting unreceipted events |
| `limit` | 1048576 | File bytes per upload BEGIN and per read range |
| `hold` | 1000 ms | Longest reply hold |
| `receipt` | 600 s | Immutable per-request event/receipt budget |

A receipt plus one full CHUNK is 65535 bytes; two full-block requests or
events never share a record. Worker deadlines (`request_timeout` in
[`service.c`](../../../../src/nand2linux/sw/workbench/service.c)), immutable
from submission, fail closed as UNKNOWN:

| Request | Mailbox-build deadline |
| --- | --- |
| Other operations | 5 s |
| CHUNK | 5 s + 100 µs/data byte (`WB_STREAM_US_PER_BYTE`): 11.54 s full |
| NEXT | 5 s + 200 µs/block byte (`WB_NEXT_US_PER_BYTE`): 18.08 s |
| SEAL, MODE, CANCEL (one rehash), PUBLISH (two) | `file-hash-v1` 55 s + 100 µs per BEGIN byte per rehash: 159.9 s each, PUBLISH 264.7 s at `limit` |

The 12.5 MHz guest rehashes at about 56 µs/byte (58.7 s per MiB). A worst
chain, 584.4 s, fits the 600 s budget. Mailbox builds apply these to v2
sessions too; the relay build keeps 256 KiB, fixed 5 s and 55 s.

#### Batches

A v3 request batch is u8 count 0..4, u8 wait, then v2 frame repetitions.
Additionally: receipts precede requests (at most one of each kind), at most
one CHILD_REQUEST, and FILE_REQUESTs share one job with consecutive IDs;
violations are MALFORMED without effect. Every non-OK v3 EXCHANGE carries u32
`applied` after the status: 0 for any refusal before dispatch; if frame k fails
at dispatch the status is PROTOCOL with `applied` = k, frames 0..k-1 took
effect once, the rest never ran, and the session latches UNCERTAIN.

`wait` 0 answers at once; 1 when the oldest unsent file event is ready; 2 when
every admitted file request has its event. A hold also ends with no file
request outstanding, on UNKNOWN, on uncertainty or at 1000 ms; it covers file
requests only; other values are MALFORMED. The host response wait bounds the
hold, which never extends a deadline. A v3 response batch is u8 count 0..4, u8
flags (bit 0 `more`: events did not fit; others zero), the child event first,
then file events oldest first. A NEXT event (≤ 65400 bytes) normally fills its
own response.

#### Request identity, credit and chains

Each request keeps its v2 identity (job, request ID) and gets exactly one
event with the next generation, in order; receipts stay cumulative. The daemon
checks the batch as a unit: each receipt names a transmitted unreceipted event
(or repeats the last exactly), the first request carries the next expected ID
and (unless BEGIN) the active job, and the requests are admissible after the
receipt. Otherwise PROTOCOL, nothing dispatched, session UNCERTAIN.

Admission after the receipt: with no retained slot, any operation valid for
the job; streaming, another CHUNK (or NEXT) of the same operation while fewer
than `credit` slots are retained; chains BEGIN>PATH, PATH>PATH, PATH>COMMIT,
SEAL>MODE, SEAL>PUBLISH, MODE>PUBLISH, RETARGET>RETARGET, RETARGET>PUBLISH
while fewer than `chain` slots are retained. Streaming and chain slots never
mix.

The single worker runs one request at a time in order. A FAILED member does not
cancel the chain; later members fail EINVAL without effect. An UNKNOWN event
halts the adapter: unsubmitted members are dropped without events and the
session is uncertain. PUBLISH runs only in SEALED, reached only by a SEAL of
the same job whose digest matched BEGIN (with an identity rehash); RETARGET
after CONFLICT returns to SEALED and its PUBLISH rehashes again. Setup is
BEGIN>PATH>COMMIT and publish is SEAL>MODE>PUBLISH with wait 2 (DONE, or
CONFLICT then RETARGET>PUBLISH). The wire minimum for a small upload is four
records; the production client sends each step's final receipt alone, so a
single-block upload is six records (v2: 24).

#### Failure and uncertainty outcomes

| Condition | Status | Effect |
| --- | --- | --- |
| Bad batch shape, order, count or wait; invalid typed body (e.g. BEGIN above `limit`) | MALFORMED | Nothing dispatched; session unchanged. |
| Wrong session version | MALFORMED | Nothing dispatched; no high-water change. |
| Out of credit/chain capacity; receipt for an untransmitted, unknown or released event; skipped, repeated or earlier ID; wrong job | PROTOCOL | Nothing dispatched; session UNCERTAIN. |
| Frame k refused at dispatch | PROTOCOL, `applied` = k | Prefix applied once; rest never; UNCERTAIN; no replay. |
| Worker loss, deadline expiry or UNKNOWN event | UNCERTAIN or UNKNOWN event | Dropped chain members never execute. |
| Exact redelivery of the last transaction | cached response | No repeated effect. |

A lost or late response, another transaction's response or a changed duplicate
leaves the host unresolved. A new transaction repeating an admitted ID is
PROTOCOL. A v3 event not matching the oldest outstanding request is a host
protocol failure: guard retained, no window reuse.

### Version 4: xxHash32 digests

v4 is v3 with every guest SHA-256 replaced by
[xxHash32](https://github.com/Cyan4973/xxHash/blob/dev/doc/xxhash_spec.md),
seed 0, against accidental corruption only (nothing authenticates). Guest
[`digest.c`](../../../../src/nand2linux/sw/workbench/digest.c), host
[`n2l_digest.py`](../../../../src/nand2linux/tools/n2l_digest.py). A digest
keeps its 32-byte field: xxHash32 little endian in bytes 0..3, bytes 4..31
zero (a nonzero byte is a mismatch). Board benchmark over 1 MiB (shared CPU,
wall ≈ 2.2 × CPU):

| Digest | Wall | Wall/byte | CPU/byte |
| --- | --- | --- | --- |
| xxHash32 | 649 KB/s | 1.54 µs | 0.69 µs |
| SHA-256 | 26.2 KB/s | 38.2 µs | 17.3 µs |

**Negotiation.** A v4 host sends a version-4 HELLO; a v4 daemon answers
`n2l-mailbox-files-v4;block=65400;credit=2;frames=4;chain=3;limit=1048576;hold=1000ms;receipt=600s;digest=xxh32`.
HELLO of every version keeps SHA-256 record and descriptor digests (older
daemons check the descriptor first). A v2/v3 daemon's bare v2 MALFORMED permits
one v3 HELLO, then the v3 rules, so a v4 host sends at most three HELLOs; any
other outcome (another status, v4 or v3 MALFORMED, other capability) fails
closed. A v4 daemon answers v3/v2 HELLOs exactly and those sessions keep
SHA-256; the digest is chosen at OPEN from the record version.

| Digest | v2, v3 | v4 |
| --- | --- | --- |
| Record digest of OPEN, EXCHANGE, CLOSE, both directions | SHA-256 | xxHash32 |
| Descriptor digest of those requests | SHA-256 | xxHash32 |
| Upload BEGIN (complete file), worker running digest at SEAL, identity rehashes, download terminal NEXT | SHA-256 | xxHash32 |

The BEGIN wire layout is unchanged (`reserved` stays 0). A v4 BEGIN with a
nonzero byte 4..31 makes its batch MALFORMED; a record digest mismatch is
MALFORMED; a descriptor mismatch leaves the record unanswered and ends the
daemon. The host computes xxHash32 for the wire and SHA-256 for its identity
and receipts; the guard's `mailbox_request_sha256` stays SHA-256.

#### Deadlines

Board-derived v4 costs: rehash ≈ 19.3 µs/byte wall (56 − 38.2 + 1.54);
CHUNK/NEXT block ≈ 39.4 µs/byte worker CPU (56 − 17.3 + 0.69); record ≈ 46.8 µs
daemon CPU per request and response byte (80 − 2 × (17.3 − 0.69)). The v4 hash
size term is 40 µs per BEGIN byte per rehash (`WB_XXH_US_PER_BYTE`); the fixed
55 s stays (READY's `file-hash-v1/55/60`). At `limit` SEAL, MODE and CANCEL get
96.9 s, PUBLISH 138.9 s and the publish chain 332.8 s. CHUNK/NEXT terms and the
host response wait are unchanged and only gain margin. Margins come from the
one-CPU native model; physical 1 MiB copies are the acceptance.

### Scheduling and limits

The guardian polls the device and supervises the nonblocking worker; no
unbounded syscall runs in the response path. The host polls status every
50 ms for at most 5 s + 200 µs per request byte and per possible response byte
(EXCHANGE counts a full 65,536-byte response; HELLO/OPEN/CLOSE none): about
31.2 s for a full CHUNK, 18.1 s for an empty poll. The 5 s covers fixed guest
overhead including the hold; the per-byte term is 2.5 × the board's measured
80 µs/byte (window copy, two SHA-256 passes, response caching).

The worker deadline is separate (see [limits](#limits)). The board estimate is
3.7–4.0 s of worker CPU per full block. The last upload block shares the CPU
with the final short record and its polls, and a download block with the
daemon's digest of the previous event, so NEXT gets twice CHUNK's per-byte
term. On the board a fixed 5 s deadline was missed by the last 1 MiB upload
block (about 5.0 s) in one of two runs. The one-CPU native model's worst CHUNK
used 52 % of 11.54 s and worst NEXT 65 % of 18.08 s; a 100 µs NEXT term failed
most 1 MiB downloads. A 1 MiB board copy up and back is the full-block
acceptance.

| Budget | Value |
| --- | --- |
| Bridge phase (each header transaction and admitted payload phase) | One immutable 1 s deadline including native write and reply; no retries; failure ends the session. |
| Lease | Accepted traffic keeps the 2 s claim alive. |
| File request/event receipt | Immutable 600 s from admission, not extended by polls: bounds 256 bursts × 2 phases + ≤ 32 control transactions + 5 s guest response for uploads, 257 reads for downloads, at either baud. A timeout allowance, never a throughput target. |
| Worker | 5 s + CHUNK/NEXT per-byte terms; hashing 55 s + size term; legacy relay keeps 7/60 s. |
| Record sizes | 65400 data bytes per CHUNK/NEXT. Upload overhead 105 bytes (64 header + 2 count + 2 length + 24 raw header + 13 metadata): 65505. Download adds 4 status + 29 event metadata: 65525. Padded to words ≤ 65536. The NEXT terminal digest is a separate event. |

One block is one adapter admission and one supervised work item although
hardware stages 256-byte bursts. Worker buffers hold 65400 bytes, the file
adapter has one slot, large scratch is process-owned (not stack), and internal
pipes carry 48-byte metadata plus actual payload; relay units keep 128-byte
packets and four slots. Driver replies are capped at 65536 + 12 bytes; daemon
request storage adds the 80-byte descriptor. Old ABI-1 images lack the
readiness and capability and are refused before Files writes.

Window send throughput is about 8 KB/s in v2 and v3, set by latency: native
items run in order; a WRITE_BURST needs two round trips of about 16 ms each, so
a 256-byte burst costs about 32 ms against 1.53 ms of wire; v3 reduces records,
not bursts, so a 64 KiB record still needs 256 bursts (about 8.6 s).

One mailbox request sends the same packets in the same order on either
transport: three checks (capability, status clear, previous SEQ), window
bursts, SIZE, OFFSET, marker and digest words, SEQ, then status and the 64-byte
response header, then the body. A pending status ends the commit run; later
polls read status, then the header only when clear. The response deadline
starts no later than SEQ. Through the owned Windows adapter
([`P`](../../../tools/n2l-console/SPEC.md#private-windows-serial-adapter)) the
host groups packets into bounded native sequences (checks; window, commit and
first poll; one per later poll; body); the guard update precedes the first
window write; direct serial sends one packet per exchange. Neither retries;
after a failure nothing more is sent in that sequence, unsent bytes are not
logged and their sequence numbers are reused.

Cancellation stops future blocks and sends the acknowledged CANCEL at the next
receipted boundary; before the first block it sends no CHUNK but still a real
CANCEL. Interruption during fill, commit or read stays unresolved. Outer
transaction counts never wrap within a session. Legacy hostdrop records keep
their semantics; an old daemon ACKs the marker and its stale bytes lack
response magic and digest, so they never become success.

### Throughput boundaries

Descriptor words remain separate acknowledged writes; native sequences remove
the WSL-to-Windows round trip per packet, not the bridge request/reply.
Control requests, receipts, collision checks and publication remain in every
copy, so tiny files keep fixed overhead. Baud is wire capacity, not file rate;
USB receive latency (FTDI's
[latency timer](https://ftdichip.com/Support/Knowledgebase/settingacustomdefaultlaten.htm))
can dominate and its value must be recorded; the TUI never changes OS driver
settings, keeps one UART owner and closes the port before an authorized
adapter restart.

Measure user operations, setup/control and acknowledged data phases separately.
Each `mailbox-request` event carries the label (`hello`, `open`, `poll`,
`file-<operation>`, `file-ack`, `child-request`, `child-ack`, `close`), check,
commit, poll and read milliseconds, poll count and bridge packet, native
sequence and adapter exchange deltas; `mailbox-files-phase` records preflight,
claim, HELLO/OPEN, service, CLOSE and release; `mailbox-files-timing`
summarizes by phase and label. Comparisons identify file size/hash, directory
contents, admission/restore boundaries, baud and adapter settings, and keep the
full job duration beside any active-operation duration.

## Runtime rate, timeout and credit budget at 2 Mbaud

2,000,000 baud 8N1 is 200,000 bytes/s each way, 5 µs per byte (125 clocks at
25 MHz). Wire time is the serialized minimum when each step waits for the
previous reply.

| Protocol | Bytes per operation | Wire time | Bound or timeout | Credit or lease |
| --- | --- | --- | --- | --- |
| PING | 16 out, 16 back | 160 µs | Host `RESPONSE_DEADLINE_S` 1 s ([session](../../../../src/nand2linux/tools/n2l_bridge_session.py)); during a frame at most one chunk boundary (1.37 ms); board candidate timeout 64 characters (320 µs). | Lease 2 s; idle refresh every 0.8 s (`IDLE_PING_S`), 1.2 s margin; one request outstanding. |
| READ_BURST | v1 16 words: 16 out, 82 back; v2 64 words: 16 out, 274 back | 490 µs (v1); 1.45 ms (v2, 176.6 kB/s useful) | 64-cycle memory silence or admission wait → `MEMORY_ERROR`; host 1 s per exchange. | One burst; 64-word buffer. |
| FRAME | 16 out; 9 × 274 + 114 + DONE 16 = 2,596 back | 12.98 ms: ≤ 77.0 frames/s, 184.9 kB/s | Host 1 s per frame ([stream](../../../../src/nand2linux/tools/n2l_bridge_stream.py)); 64-cycle bound per word; lease expiry ends with BUSY. | One frame plus one auxiliary command. |
| WRITE_BURST v2 | 16 out, 16 BULK_READY, 258 payload, 16 OK | 1.53 ms: ≤ 167 kB/s | Board payload timeout 25,000,000 cycles (`BULK_TIMEOUT_CYCLES`, 1 s at 25 MHz) then quarantine; host 1 s per phase. | One burst; 256-byte staging. |
| Mailbox SEQ/ACK | Descriptor 18 v1 WRITEs (576 B); commit 1 WRITE; each poll 1 READ (32 B) | 2.88 ms; 160 µs; 160 µs | Host ACK deadline 5 s (`ACK_DEADLINE_S` in `n2l_hostdrop.py`; Files polls every 50 ms). | One commit pending. |
| Files 65,400-byte block | Upload ≤ 65,505 B = 256 WRITE_BURSTs + ≤ 32 control; download ≤ 65,525 B = 257 READ_BURSTs | ≈ 0.39 s up, ≈ 0.37 s down | 600 s receipt; 1 s per phase; guest response 5 s + 200 µs/byte; worker [limits](#limits). | `credit=1` (v2) |

Measured service latency (partial 2 Mbaud TUI campaign on an earlier fit, not
re-measured): VGA mirror 20.67 frames/s (48.4 ms against 12.98 ms, about 35 ms
host/USB turnaround); upload 262,144 bytes in 154.96 s over 1,177 WRITE_BURST
headers (about 132 ms per burst, about 34 s per 256-burst block); download
1,152 READ_BURSTs in 78.24 s (about 68 ms each, about 17 s per block); mailbox
HELLO/SEQ/ACK 0.60 s. Every bound exceeds these; the lease exceeds the longest
single-exchange gap more than tenfold. The bottleneck is per-transaction host
latency (about 4× wire floor for frames, 47–200× for Files and mailbox), not
queue capacity, so **no FIFO growth or batching is required**:

| Buffer | Sizing |
| --- | --- |
| Mux RX queue (64) | Packets never enter the 16550; one candidate plus drainable backlog; simulated peak 15/64. |
| Mux TX FIFO (1024) | One 274-byte block plus backlog; peak 254/1024. |
| 16550 RX FIFO (16) | 80 µs of guest latency at wire rate; peak 9/16 with an eight-character delay. |
| PHY TX FIFO (16) | Paced one byte per character; cannot overflow. |

Peaks are from `n2l_hostbridge_occupancy_2m` ([DV](DV.md#exact-rate-runtime-queue-occupancy));
the same campaign recorded zero UART frame-error and RX-drop counts. Injected
faults are rejected without side effects ([DV](DV.md#injected-rx-faults-during-a-frame-stream)).

## Consumers and preserved interfaces

The bridge and `n2l_hostwin` are internal to `n2l_soc`: the external host
port also reaches the two device windows and the console ports carry the muxed
stream. `n2l_bus` has the two device arms; PLIC source 3 is the mailbox level
(the external bit 3 does not reach the PLIC). The `n2l_ps2` injection sink
belongs only to the JTAG endpoint. Every target compiling `n2l_soc.sv` lists
its closure (`src/nand2linux/cfg/targets.json`), as does the QSF. The host
codec `n2l_hostbridge_client.py` serves the [DV](DV.md), the console and the
[VGA readout recorder](../../../tools/n2l-capture/SPEC.md#live-readout-recording).
The bridge needs no guest: it answers whenever the divisor gives the host's
rate (the DMA loader leaves 2 Mbaud). On the DE2-115 a claim succeeded about
1.0 s after CPU release, in early kernel boot; a PING during OpenSBI was not
answered, so no answer there is claimed. When to claim is console policy
([headless board actions](../../../tools/n2l-console/SPEC.md#headless-board-actions)).

## Files

| Path | Role |
| --- | --- |
| `src/nand2linux/rtl/other/n2l_hostbridge_pkg.sv`, `n2l_uart_mux.sv`, `n2l_hostbridge.sv`, `n2l_hostwin.sv` | Protocol package, mux, executor, window and mailbox |
| `src/nand2linux/rtl/other/n2l_soc.sv` | Composition |
| `src/nand2linux/tools/n2l_hostbridge_client.py`, `n2l_hostdrop.py`, `n2l_digest.py` | Host codec, legacy drop, digests |
| `src/nand2linux/sw/linux/buildroot/package/n2l-hostwin/src/n2l_hostwin.c` | Linux driver |
| `src/nand2linux/sw/hostd/{hostd,mailbox,inbox_check}.{c,h}` | Daemon, Files service, check mode |
| `src/nand2linux/sw/workbench/` | Shared worker, adapters and digests |

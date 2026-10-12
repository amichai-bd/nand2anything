# UART host bridge (core)

This page owns the hardware host bridge of the canonical `n2l_` platform:
the framed multiplex on the console UART, the packet executor
that reads VGA text memory while Linux keeps
running, the ownership token, the shared window and the mailbox interrupt. Sources:
`src/nand2linux/rtl/other/n2l_hostbridge_pkg.sv`, `n2l_uart_mux.sv`,
`n2l_hostbridge.sv` and the composition in
`n2l_soc.sv`. Host codec: `src/nand2linux/tools/n2l_hostbridge_client.py`.

## Placement and path rule

The bridge lives inside `n2l_soc` between the 16550's byte side and the
`console_*` byte ports the board PHY (`n2l_uart_phy`) serialises, and it drives
the SoC's existing host memory port (`t_host_mem_req` / `t_host_mem_resp`,
one-cycle DONE/ERROR for the VGA window) whenever it has a request; the
external `host_mem_req` input keeps the port otherwise. Linux is unaware of
the bridge: the 16550, PLIC and PS/2 windows are unchanged. The owner's path
rule for the host tools: *bridge for raw memory (screen mirror, file drop); Linux protocol for filesystem semantics (browse, download,
run, publish into `/host`); bridge by default when `PING` answers, relay as the
fallback* ([console PRD](../../../tools/n2l-console/SPEC.md)).

## Wire

One UART carries two streams at 8N1 and the divisor Linux programs.

At the DE2-115's 25 MHz clock, the selected N2DMA runtime profile's
exact-rate divisor-6 policy gives
12.5 clocks per bit and 125-clock 8N1 characters (the 12.5 MHz simulation
profile: 6.25 clocks per bit, alternating 62/63-clock characters). The mux's
TX pacing uses those alternating periods; its bounded RX queue still drains
faster than the wire. The selected DMA image is 2 Mbaud-only: its loader
identifies at 2 Mbaud and hands off to a 2 Mbaud Linux console; the N2L1
UART-loader/PMON 500 kbaud profiles
are independent recovery choices. A 2 Mbaud Linux session may claim the
bridge only when
the TUI's current serial owner and status agree on that rate. PING, frame,
and lease deadlines keep their finite bounds. Physical qualification of the
selected profile is separate from this contract.

The two directions are:

- **Host → board.** Every received byte enters a 64-entry console queue
  that drains to the 16550 receiver at 8/7 of the wire's character rate
  (one byte per 7/8 character time), so a host clock up to 12.5 % fast never
  grows a backlog and a polled 16550 still gets most of a character time per
  byte. The gate is a byte count, so a queue full of drainable bytes keeps
  draining. A `0xA5`
  byte opens a 16-byte candidate: the queue's gate stops at it, so the bytes
  before it keep draining while the candidate's bytes are held behind the
  gate. When all 16 bytes arrive with a valid CRC16 the packet goes to the
  bridge and the write pointer rewinds to the candidate start — the console
  never sees it. When the CRC fails, or the candidate does not complete within
  64 character times, the gate opens (`pkt_rx_flush`) and the held bytes drain
  to the console in order. A legacy host stream — including the relay
  frames, which may contain `0xA5` — therefore reaches the console unchanged,
  delayed by at most 16 bytes; a corrupt packet gets no answer and the host
  retries. `con_rx_dropped` counts bytes lost to a full queue (never expected:
  the host writes at most one character per character time).
- **Board → host.** A response is one contiguous block (`0x5A` header, then a
  READ_BURST payload when the header says so); console bytes wait in a
  1024-entry FIFO meanwhile and follow in order (`con_tx_dropped` counts a
  full FIFO; the longest indivisible block is 274 bytes). While a host owns
  the bridge a console `0xA5` or `0x5A` leaves as `0xA5 <byte>` so the host
  splitter never mistakes console text for a response header; a response block
  waits for the literal, so the two-byte escape is never split; a legacy host
  that never claims the bridge sees the plain 16550 stream.
- **Pacing.** The mux emits at most one PHY byte per character time (ten bit
  periods of `console_bit_clks`), so the PHY's 16-entry FIFO cannot overflow;
  the simulation console (`UART16550_SIM_FAST_TX`) emits one byte per clock.
  Queued PHY frames start immediately after the complete stop bit, as defined
  by the [platform TX contract](../platform/MAS.md#uart-pin-transmitter).
  `char_clks` exposes the clocks per character so DV scales its waits.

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

Opcodes: `READ 0x00`, `WRITE 0x01`, `READ_BURST 0x02`, `WRITE_BURST 0x03`,
`FRAME 0x04`, `FRAME_CANCEL 0x05`, `HALT 0x10`, `RESET_PC 0x11`, `RESUME 0x12`, `LOAD_IMAGE 0x13`,
`PING 0x7F` (the donor
uart_ctrl package values). Statuses: `OK 00`, `MALFORMED 01`,
`UNSUPPORTED_VERSION 02`, `UNKNOWN_OPCODE 03`, `MISALIGNED_ADDR 04`,
`DECODE_MISS 05`, `READ_ONLY_WRITE 06`, `ILLEGAL_BYTE_EN 07`, `CRC_ERROR 08`,
`BUSY 09`, `HALT_REQUIRED 0A`, `MEMORY_ERROR 0B`, `BULK_READY 0C`,
`FRAME_DONE 0D`, `FRAME_CANCELLED 0E`.

A `READ_BURST` or `FRAME` chunk response with status OK carries `burst_len` words (little
endian) after the header, then a CRC16 (same parameters, init `0xFFFF`) over
those payload bytes. Every other response is the header alone.

## Operations (run mode)

- **PING.** `data != 0` claims the ownership token when the bridge is free or
  already holds that token (refresh); `data == 0` with `address == token`
  releases it. Response data: `[7:0]` version, `[15:8]` mode (`0` run),
  `[16]` owned by the caller's token, `[17]` owned by another host (status
  `BUSY`), `[18]` negotiated bulk support, `[19]` bounded frame streaming.
  PING never needs ownership.
- **READ.** `byte_en` must be `0xF`, the address word-aligned and inside a
  run-mode readable window (`DECODE_MISS` otherwise); the data field returns
  the word. Readable windows (`hb_run_readable`): the VGA text memory
  `n2l_vga_text` (`0x3000_1000`, 4 KiB, 2400 cells), the shared host window
  `n2l_hostwin` and the mailbox `n2l_mailbox` (below).
- **READ_BURST.** Version1 accepts1..16 words; negotiated version2 accepts1..64 words (`MALFORMED` otherwise) entirely inside one
  readable window (`DECODE_MISS` otherwise); a full 80×30 frame is 600 words,
  requiring 38 version-1 or ten version-2 burst requests. Words are
  read one at a time through the host port; a host-port ERROR or a 64-cycle
  silence answers `MEMORY_ERROR` with no payload. The bridge holds each exact
  request until `host_req_ready`; an admission wait is separately bounded by
  the same 64-cycle counter. A core VGA access, or its stalled response,
  defers admission. No read completes from a word retained for another address.
- **WRITE.** One word into a run-mode writable window (`hb_run_writable`: the
  shared host window and the mailbox; anything else, including VGA text and
  RAM, answers `READ_ONLY_WRITE`). `byte_en[3:0]` selects the lanes
  (`ILLEGAL_BYTE_EN` when zero or when `[7:4]` is set), the address must be
  word-aligned (`MISALIGNED_ADDR`); the response echoes the address and data.
  The write goes through the host port exactly like a read (`WRITE` with the
  lanes); the bus forwards it to `n2l_hostwin` in one cycle.
- **Unsupported APPLICATION_INPUT (0x20).** Version-1 packets return
  `UNKNOWN_OPCODE` with zero data and no payload, independent of ownership,
  byte enables or frame scheduling. Unsupported versions still return
  `UNSUPPORTED_VERSION`. There is no executor state, byte counter or PS/2
  injection port in the UART bridge. No PING capability bit advertises keyboard
  injection. Host keyboard input uses the independent
  [JTAG endpoint](../input/HAS.md#jtag-keyboard-wire-contract); real PS/2 remains.
- **HALT, RESET_PC, RESUME, LOAD_IMAGE** stay reserved and
  answer `DECODE_MISS`. The bridge has no SDRAM write path, no DMA loader and
  no loader ops — the UART is the
  bandwidth ceiling, so host SDRAM access would buy nothing over the CPU boot
  ROM loader, which remains the only image loader. Unknown opcodes answer
  `UNKNOWN_OPCODE`.

## Bounded VGA text frame streaming

PING capability bit 19 (`0x80000`) advertises this contract independently of
bit 18 (negotiated bulk). The platform uses the DE2-115's 25 MHz SoC clock,
25 MHz VGA and 2000000 baud (N2L1 UART-loader/PMON images: 500000).
The host falls back to negotiated
READ_BURST when frame support is absent. Files continues using the bulk contract
below; the host finishes or cancels an outstanding frame before Files handoff.

### Request, chunks and completion

A `FRAME` request is one CRC-valid 16-byte packet with version 2, opcode `0x04`,
address `0x30001000`, nonzero 32-bit host-selected frame identity in data,
byte_en `0x0f` and burst 0. The sequence is selected by the host and remains
constant for this frame. Version 1 returns `UNSUPPORTED_VERSION`; a different
address returns `DECODE_MISS`; zero identity, wrong byte_en or nonzero burst
returns `MALFORMED`. Admission requires ownership; invalid admission produces
one header and no memory access. The host uses a fresh frame identity and never
has two frames outstanding.

An accepted request emits ten chunks without host acknowledgments or new read
requests. Each chunk has the existing **version-1 response header**, status OK,
request sequence, address `base + byte offset`, request frame identity in data,
byte_en `0x0f`, and burst 64 for the first nine chunks or 24 for the last.
The payload is respectively 256 or 96 bytes, little-endian words, followed by
the existing CRC16. Each header CRC covers bytes 0..13; the payload CRC covers
only that chunk's payload, initialized independently to `0xffff`.

After all 2400 bytes, one header with `FRAME_DONE 0x0d` terminates the stream:
same sequence and identity, address `base + 2400`, byte_en `0x0f`, burst 0.
A memory ERROR or timeout instead terminates with `MEMORY_ERROR`, same identity
and sequence, address of the first byte of the failed chunk, and no payload.
There is no successful completion header after an error. Host publication
requires all ten ordered, nonoverlapping chunks with exact expected
sequence/identity/address/byte_en/count and both CRCs, followed by matching DONE.
Any missing, duplicate, stale, malformed or corrupt component invalidates the
whole frame; no partial frame is fresh output. Auxiliary responses are retained
and demultiplexed without discarding preceding frame chunks.

Owner decision:
the readout has no integrity requirement beyond never presenting a corrupt
frame. A board-to-host link that loses bytes (the owner's COM sessions lost
contiguous runs of 63–357 bytes mid-chunk) therefore drops that frame
instead of ending the session. The host resynchronizes on the next CRC-valid
header and proves the terminal by `DONE`, `FRAME_CANCELLED` or an owned idle
`MALFORMED` cancel probe. The bounds and the paths that stay fail-closed are
owned by the [console SPEC](../../../tools/n2l-console/SPEC.md) stream-client
section. The hardware contract is unchanged.

### Capture and bounded scheduling

The existing 64-word read buffer stages one chunk at a time. There is no new
full-frame memory. Each of 600 words is read through the existing filtered host
memory port in increasing address order; the next chunk is sampled after the
previous chunk has transmitted. Guest writes continue. This is a progressive
memory capture across cycles and chunks, **not an atomic snapshot** or a
raster capture. The hardware never reads beyond the 2400-byte text frame.

One 16-byte pending register admits one auxiliary CRC-valid command during a
frame. At each chunk boundary the executor services at most one pending command
then resumes frame progress. Unsupported APPLICATION_INPUT returns UNKNOWN_OPCODE
without affecting keyboard input. PING retains claim/query/refresh
semantics. Unsupported versions return `UNSUPPORTED_VERSION`; other supported
operations, including a second FRAME and READ/WRITE/BURST, return `BUSY` with
no memory side effect. In particular, a version-2 WRITE_BURST never gets
BULK_READY and its admission wait is cancelled before accepting payload.

The host permits at most one auxiliary command outstanding and uses a sequence
distinct from the frame. Additional commands beyond the pending register are
consumed without effects, reply or console leakage. An overflowing WRITE_BURST
header is rejected at CRC completion, so it cannot strand the mux's admission
state or quarantine a subsequent valid command. Unsolicited payload after a
refused header violates the transport contract; existing admitted-payload
quarantine is unchanged. A command arriving during the final chunk may be
answered after the terminal header; the host retains both responses.

A 256-byte chunk costs 274 wire bytes including header and CRC (1.37 ms at
2000000 baud; 5.48 ms on a 500000 baud UART-loader image). JTAG keyboard input progresses independently of chunk scheduling
and UART ownership. Console RX continues independently. Console TX can drain
between blocks while reads execute; the existing
1024-byte FIFO and drop counter remain finite, so sustained console production
above available wire bandwidth can overflow. Frame streaming guarantees no
unbounded console queue or unlimited frame backlog.

### Cancel, release, lease and reset

`FRAME_CANCEL` is version 2, opcode `0x05`, address equal to frame base, data
equal to frame identity, byte_en 0, burst 0. It needs ownership and a matching
active frame; invalid fields or identity produce MALFORMED without cancellation.
Every cancel response is a version-1 header echoing the cancel request's
sequence, address, data identity and byte_en, with burst 0, including error
responses. A matching cancel is acknowledged OK at a chunk boundary, followed by
`FRAME_CANCELLED 0x0e` with the original frame sequence/identity, byte_en `0x0f`,
burst 0 and address of the next unsent chunk. An owner release PING likewise
gets OK then CANCELLED. Ownership and console escaping remain held until the
terminal header has transmitted; release clears the token at that boundary.
Cancel alone preserves ownership. A cancel arriving too late, after DONE, gets
MALFORMED (including a request queued during the final chunk and executed after
DONE). The host may accept this as a benign race only after validating the
complete 2400-byte frame and matching DONE, or, without publishing, after
readout loss of that same frame. There, an owned MALFORMED for the active
identity proves no frame is active. The host must drain the matching cancel
response before release. An idle cancel while still owned returns MALFORMED
with the same echo fields and creates no additional terminal. An unowned cancel,
including after lease expiry, returns BUSY with those echo fields; it does not
prove a successful DONE race. The host never waits indefinitely for CANCELLED
following an already validated DONE, and handoff still requires terminal proof
and release acknowledgment.

Accepted frame TX bytes refresh the lease while the stream is healthy. A
stalled TX expires it. Expiry is sticky: it blocks new
memory requests, finishes an already-started chunk's wire
framing, then emits a BUSY terminal at the next unsent chunk address and clears
the token. If expiry happens during capture before a header starts, the partial
chunk is discarded and the terminal names that chunk. The token is retained
only to preserve framing through termination, not to permit further side
effects. A stalled transmitter must resume before termination can reach the
wire; normal UART pacing is bounded. An already-started terminal header is
immutable and emitted exactly once, even if the lease expires during its
serialization; expiry still clears ownership at its completion. Reset discards all state and partial
captures under the existing functional reset contract. The host uses bounded
read/cancel deadlines and treats missing terminal completion as uncertain,
without publishing a frame or replaying input.

## Negotiated hardware bulk transport

PING response bit18 advertises version2 bulk support. Existing version1 requests,
responses and token semantics remain compatible; WRITE_BURST version1 stays
reserved. The version2 bulk operations are READ_BURST and WRITE_BURST;
version2 FRAME and FRAME_CANCEL have the separate
[bounded frame streaming contract](#bounded-vga-text-frame-streaming) above.
Responses retain version1 headers; status `BULK_READY 0C` is the bulk-write
admission receipt.

WRITE_BURST is a two-phase exchange with one outstanding burst:

1. Send the16-byte version2 header: aligned host-window address, byte_en15,
   burst_len1..64. The entire padded range must fit the existing64KiB window;
   mailbox registers, VGA and SDRAM are excluded. The executor freezes the
   accepted header while busy. A refusal sends an ordinary error and restores
   normal RX framing; the host sends no payload on refusal or missing receipt.
2. After the exact BULK_READY response (same seq/address, burst0, byte_en15),
   send burst_len*4 payload bytes plus CRC16/CCITT-FALSE, MSB-first. Each byte
   of an admitted payload refreshes the existing ownership lease. The mux
   reserves these bytes from the console; embedded header bytes are data.
3. Hardware stages at most256 bytes, checks the entire payload CRC and current
   ownership, then writes words through the existing host port. Only completion
   of every word returns OK (same identity, burst0, no response payload).
   CRC failure performs no write. A memory failure can leave a partial window
   write and is unresolved; the host never replays or commits that record.

There is no payload before admission. Corrupt or incomplete ordinary header
candidates retain legacy console behavior. Unexpected bytes while admission is
pending, admitted payload timeout (25,000,000 cycles,2s at the unchanged12.5MHz
SoC clock), CRC failure or expired ownership enter reset-only RX quarantine.
Late payload, PING and release cannot clear it or reach the shell. A valid
payload with an exact boundary returns normal framing after completion.

The1024-byte console FIFO covers one274-byte response plus preexisting backlog
and framing escapes. It is finite: sustained console production above remaining
wire capacity can still overflow; dropped counters remain authoritative.
The host must keep the console idle during bulk Files work and service console
text between bursts. No clock, SDRAM writer, CPU halt or second window is added.
The Windows native helper transports a header or admitted payload in one bounded
write and reads up to512 bytes per IPC; short/late writes are uncertain.

## Shared window

`n2l_hostwin` (`src/nand2linux/rtl/other/n2l_hostwin.sv`) owns 64 KiB of
on-chip RAM on the bus device window `n2l_hostwin` (`0x2001_0000`, map region
of the same name) and the mailbox block below. It follows the same device
contract as the VGA RAM: window-local word index, positioned byte lanes, one
Q104H answer for the core, a host word answered the next cycle. The host port
and the core both read and write it word by word with byte lanes (four
8-bit byte planes, each one common
[`n2a_tdp_ram`](../../common/memory/SHARED_CONTRACTS.md#true-dual-port-same-clock-ram),
port A the host and port B the core; a same-word write from both sides in one
cycle has no defined winner, and software must prevent one: the legacy drop has a single
writer; the [Files RPC protocol](FILES.md) alternates ownership of the window). The core's Q104H word holds while
`ready_Q103H` is low, as the VGA RAM's does. Being a device window it is never RAM to the
caches, so a write from either side is visible to the other's next read with
no cache maintenance, and the CPU copies it with plain word loads and stores
(one bus access each, no stall beyond the bus pipeline). Files larger
than the window travel as chunks sequenced through the mailbox. Negotiated bulk writes fill the window in256-byte bursts before one guest commit. The legacy drop protocol is
host→Linux only. [Files RPC](FILES.md) supports both directions on this same
SEQ/ACK pair by returning response bytes before ACK and requiring the host to
read them before its next request. Unsolicited concurrent reverse publication
would require a separate ownership protocol; it is not part of Files RPC.
The SDRAM rule is unchanged: there is still no host RAM writer, and the
caches, memory controller and reservation logic are untouched by this block.

Outside a mailbox transaction the host owns the whole window. Linux writes it
only between a SEQ commit and its ACK. The window is idle when no Files, drop
or other guarded host session is open and mailbox STATUS.pending is clear. A
raw host diagnostic may then write any word-aligned range inside the 64 KiB. It
must restore and verify the prior bytes before release, and SEQ must be
unchanged at the end. The console [shared-window probe](../../../tools/n2l-console/SPEC.md#shared-window-probe)
is the one such diagnostic. It is bounded to 4 KiB per run.

## Mailbox

Registers at `n2l_mailbox` (`0x2000_0200`, 256 B, `registers.n2l_mailbox`):

| Offset | Name | Host | Core | Meaning |
| --- | --- | --- | --- | --- |
| `+0x00` | CAPABILITY | ro | ro | `0x4d42_0100` ("MB", version 1.0) |
| `+0x04` | STATUS | ro | ro | bit 0 `pending`: a commit the core has not acknowledged |
| `+0x08` | SEQ | rw | ro | the drop's sequence number; a host write is the **commit** and sets `pending` |
| `+0x0c` | ACK | – | wo | the core writes the SEQ it consumed (full word); equal to SEQ → `pending` clears |
| `+0x10` | SIZE | rw | ro | bytes of the drop |
| `+0x14` | OFFSET | rw | ro | byte offset of the drop inside the window |
| `+0x20..+0x3c` | NAME | rw | ro | 32 bytes, NUL-padded |
| `+0x40..+0x5c` | SHA256 | rw | ro | the drop's digest, 8 little-endian words (opaque to the hardware; a [Files v4](FILES.md#version-4-xxhash32-digests) record other than HELLO carries xxHash32 in word 0 and zero words 1..7) |

Every other word reads zero and ignores writes; core writes to anything but
ACK are ignored. `pending` is the level on PLIC source 3
(`registers.n2l_mailbox.plic_source`). The protocol for one drop: the host
writes the window (`WRITE`), describes it (SIZE/OFFSET/NAME/SHA256), commits
(SEQ = n), then polls STATUS through `READ` until the core acknowledged
(pending 0) before reusing the window. A commit that lands in the same cycle
as a stale ACK stays pending. Host writes with partial lanes merge into the
registers like any device word. The Linux side (driver, `/host` view) is
owned by [Linux driver and daemon](LINUX.md).

Every operation but PING requires the claimed token (`BUSY` otherwise,
including "nobody claimed yet"). The token lapses after 2 s (
`TOKEN_TIMEOUT_CYCLES = 2 × SOC_CLK_HZ`) without accepted owner traffic
(version-1 commands, supported version-2 commands, admitted bulk payload or
frame transmit progress) — any operation while owned (operations carry no token; only the
owner can be issuing them), or a PING carrying the owner's token. A PING with
another token, a `data == 0` PING from a non-owner, or an unsupported version
does not refresh it, so a dead host never blocks the next one. A
non-owner's `data == 0` PING is answered OK with `[17]` set and releases
nothing. CRC and version errors are reported and never
acted on (no ownership change, no memory access, no injection): a CRC
failure is silence on the bridge (the bytes were console text), a version
failure is answered `UNSUPPORTED_VERSION`.

## Drop protocol and the Linux side

A file travels host → Linux as one or more **chunks** through the window and
the mailbox ([Linux driver and daemon](LINUX.md)):

1. The host writes the chunk's bytes into the window at `OFFSET` (bridge
   `WRITE`, one word per packet), then `SIZE` (chunk bytes), `OFFSET`,
   `NAME` (1..31 bytes, no `/`, not `.` or `..`, no `.n2l-` prefix, NUL-padded to 32) and
   `SHA256` (the digest of the **complete** file, byte 0 in the low byte of
   the first word), and finally `SEQ` (any value different from the previous
   commit) — the commit that raises `pending`.
2. Linux (`n2l_hostwin` driver → `/dev/n2l_hostwin` → `n2l-hostd`) appends
   the chunk to an exclusive reserved temporary beneath `/.host-rw`. A changed
   NAME or SHA256 discards only its current temporary and starts another.
   Assembly is bounded to 256 KiB. When the running digest matches SHA256,
   the daemon publishes 0444 by atomic no-replace hard link, visible at
   `/host/NAME`. Existing files and symlinks, including re-drops, are refused
   without modification. No chunk count travels.
3. The host polls STATUS until pending clears before reusing the window.
   Rejected records and publication failures are ACKed too: ACK proves only
   consumption. Destination bytes/digest must be verified separately.

The readonly,noexec `/host` view and writable backing mount, shared-writer
rules, reserved namespace, capacity and failure cleanup are owned by
[Linux driver and daemon](LINUX.md). The host upload primitive is
`src/nand2linux/tools/n2l_hostdrop.py`; it provides no publication proof or
reverse channel. [Files RPC](FILES.md) uses the shared window as a bounded
request/response transport for the Linux file worker, with VGA polling paused.
The console also retains an explicitly selected legacy relay backend. Neither
transport writes arbitrary filesystem RAM through bridge memory packets.

## Runtime rate, timeout and credit budget at 2 Mbaud

Exact 2,000,000 baud 8N1 carries ten bits per character: 200,000 bytes/s
in each direction, 5 µs per byte, 62.5 SoC clocks at 12.5 MHz (125 at 25 MHz). The wire is
full duplex, so request and response bytes are counted separately. The
wire-time column is the serialized minimum for one operation when every
dependent step waits for the previous reply. The service column separates
that floor from host, USB and guest latency.

| Protocol | Bytes per operation | Wire time | Bound or timeout (derivation) | Credit or lease |
| --- | --- | --- | --- | --- |
| PING claim/refresh/release | 16 out, 16 back | 160 µs | Host `RESPONSE_DEADLINE_S` 1 s ([session](../../../../src/nand2linux/tools/n2l_bridge_session.py)). During a frame, the reply waits for at most one 274-byte chunk boundary (1.37 ms). Board candidate timeout: 64 characters (320 µs). | Lease `TOKEN_TIMEOUT_CYCLES` = 25,000,000 cycles (2 s). Idle refresh every 0.8 s (`IDLE_PING_S`) gives 1.2 s of margin. One request outstanding. |
| READ_BURST | v1, 16 words: 16 out, 82 back (98 B, 64 useful). v2, 64 words: 16 out, 274 back (290 B, 256 useful). | 490 µs (v1); 1.45 ms (v2), 176.6 kB/s useful with one burst outstanding | A 64-cycle memory silence or admission wait (5.12 µs) answers `MEMORY_ERROR`. Host deadline 1 s per exchange. | One burst outstanding; the 64-word read buffer. Owner traffic refreshes the lease. |
| FRAME (2400-byte VGA text) | 16 out. Back: 9 × 274 + 114 + DONE 16 = 2,596 B. | 12.98 ms: at most 77.0 frames/s and 184.9 kB/s useful | Host frame deadline 1 s ([stream](../../../../src/nand2linux/tools/n2l_bridge_stream.py)), 77 times the wire time. Board: 64-cycle memory bound per word; lease expiry ends with a `BUSY` terminal. | One frame and one auxiliary command outstanding (the pending register). Frame TX progress refreshes the lease. |
| WRITE_BURST v2 (64 words) | 16 header out, 16 `BULK_READY` back, 258 payload out, 16 OK back | 306 B serialized = 1.53 ms: at most 167 kB/s useful | Board admitted-payload timeout 25,000,000 cycles (2 s), then reset-only quarantine. Host: one immutable 1 s deadline per header and per payload phase ([Files limits](FILES.md#scheduling-and-limits)). | One burst outstanding; 256-byte staging. Payload bytes refresh the lease. |
| Mailbox SEQ/ACK (drop or RPC commit) | Descriptor: 18 v1 WRITEs (SIZE, OFFSET, 8 NAME and 8 SHA256 words), 576 B. Commit: 1 WRITE (32 B). Each STATUS poll: 1 READ (32 B). | 2.88 ms descriptor; 160 µs commit; 160 µs per poll | Host ACK deadline 5 s (`ACK_DEADLINE_S` in `n2l_hostdrop.py`; Files polls every 50 ms up to 5 s). | One commit pending (`STATUS.pending`). ACK proves consumption only. |
| Files request/response (65,400-byte block) | Upload record ≤ 65,505 B = 256 WRITE_BURSTs plus ≤ 32 control transactions. Download response ≤ 65,525 B = 257 v2 READ_BURSTs. | Upload about 0.39 s (256 × 1.53 ms) plus about 5 ms of control. Download about 0.37 s (257 × 1.45 ms). | Immutable 600 s receipt budget from admission; 1 s per bridge phase; guest response 5 s plus 200 µs per request and possible response byte ([Files limits](FILES.md#scheduling-and-limits)). Worker limits: 5 s per syscall plus, for CHUNK and NEXT, a per-block-byte term; 55 s plus a per-byte rehash term for hashing ([Files limits](FILES.md#limits)). | `credit=1`: exactly one request or event outstanding ([FILES](FILES.md)). |

Measured service latency comes from a partial 2 Mbaud TUI campaign on an
earlier fit; it is not re-measured on the current fit.

- **VGA mirror:** 20.67 frames/s, or 48.4 ms per frame against the 12.98 ms
  wire floor. That leaves about 35 ms of host and USB turnaround per frame.
- **Files upload:** 262,144 bytes took 154.96 s with 1,177 attempted
  WRITE_BURST headers, about 132 ms per burst exchange. A full 256-burst
  block therefore takes about 34 s, 18 times inside the 600 s receipt budget.
- **Files download:** 1,152 READ_BURSTs took 78.24 s, about 68 ms each, or
  about 17 s per 257-read block.
- **Mailbox:** a HELLO/SEQ/ACK exchange took 0.60 s, against a 5 s ACK
  deadline and a wire floor of a few milliseconds.

Every bound therefore exceeds the measured whole-operation time. The token
lease exceeds the longest measured single-exchange gap by more than ten times.

**Buffering is sufficient; no FIFO growth or request batching is required.**
- **Bridge packets never enter the 16550.** The mux RX queue extracts them.
  That queue drains at 8/7 of the wire rate and holds at most one
  16-byte candidate plus drainable backlog. Its measured peak was 15/64.
- **The mux TX FIFO covers the largest indivisible block.** It must hold one
  274-byte block plus console backlog; its measured peak was 254/1024.
- **The 16550 RX FIFO absorbs 80 µs of guest service latency.** At
  sustained wire rate, 16 characters take 80 µs to arrive. The measured peak
  was 9/16 with an eight-character guest delay. The host side keeps bulk
  Files work console-idle, and echo-credit transfers stay below the FIFO depth.
- **The PHY TX FIFO cannot overflow.** The mux paces it at one byte per
  character time.

Occupancy figures are the simulation peaks of `n2l_hostbridge_occupancy_2m`
([DV](DV.md#exact-rate-runtime-queue-occupancy)).
The same campaign supplies the physical zero-drop evidence: final UART
frame-error and RX-drop counters were zero, and the diagnostic words read
zero before and after the standalone mailbox exchange.

The measured bottleneck is per-transaction host latency, not queue
capacity: about 4 times the wire floor for a frame, and 47 to 200 times for
Files bursts and the mailbox exchange. A larger FIFO would not shorten any
measured operation. Injected framing and overrun faults are rejected
without bridge side effects; see
[DV](DV.md#injected-rx-faults-during-a-frame-stream).

## Safety boundary

The hardware address filter admits reads of the VGA text window, the shared
window and the mailbox, and writes of the latter two only; the host port's own
decode still answers ERROR to anything else, and RAM keeps refusing every host
write. Nothing here writes SDRAM or touches the CPU (the `debug_halt_req`
slots stay tied off; there are no loader ops). The
bridge shares the 16550's functional reset (`rst_func`): a warm reset drops
the token and any partial packet.

## Consumers and preserved interfaces

The bridge and `n2l_hostwin` are internal to `n2l_soc`; the
external host port and console byte ports keep their meaning (the console
ports carry the muxed wire stream; the host port also reaches the two
device windows, read and write). `n2l_bus` has the two device arms;
PLIC source 3 is the mailbox level (the external bit 3 does not reach the
PLIC). The `n2l_ps2` injection sink belongs exclusively to the
JTAG endpoint; the UART executor has no injection ports or state.
Every registry target that compiles `n2l_soc.sv` lists its source closure
(`src/nand2linux/cfg/targets.json`), as does the board QSF. The host-side
codec is `n2l_hostbridge_client.py` (used by the [DV](DV.md), by the
console and by the [VGA readout recorder](../../../tools/n2l-capture/SPEC.md#live-readout-recording)).
The bridge needs no guest: it answers whenever the 16550 divisor gives the
host's rate, which the DMA loader leaves at 2 Mbaud. On the DE2-115 the
recorder's claim has been observed to succeed about 1.0 s after CPU release, in
the early kernel boot; a PING sent at release, during OpenSBI, was not answered
(not investigated), so no answer during OpenSBI is claimed. When the host claims
the bridge is a host policy, owned by the
[console](../../../tools/n2l-console/SPEC.md#headless-board-actions).
Board clock facts stay with the [platform](../platform/HAS.md)
(DE2-115 25 MHz SoC clock).

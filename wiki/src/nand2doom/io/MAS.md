# nand2doom I/O microarchitecture

## Scope and clocks

`src/nand2doom/rtl/other/n2d_uart_debug.sv` is the nand2doom-owned packet, execution-
control, and host-memory bridge. It instantiates the common `n2a_uart_rx` and
`n2a_uart_tx` byte PHYs at the configured [link rate](#link-rate), 8-N-1, LSB
first; the default is 1 Mbaud, 25 clocks per bit from the 25 MHz system clock.
Three byte-level routers share the PHY in a fixed order: the
[stream session](#streaming-load-session), the [bulk framer](#bulk-wire-extension)
and the version-1 engine. It does not implement a software UART, GDB protocol,
or physical-board policy.

Reset is asynchronous active-high, matching the common byte PHY contract. It
clears the packet and transaction state and asserts `halt_req`. All command,
memory, and response state advances on `clk_i`.

### Port groups

Besides `clk_i`, `reset_i`, `uart_rx_i` and `uart_tx_o`, the bridge and its
engine expose packed port groups defined in `n2d_pkg`
(`src/nand2doom/rtl/other/n2d_pkg.sv`). Each group carries one direction; the
only opposite-direction scalar, `input_event_ready_i`, stays a plain input.
Field widths and meanings equal the flat scalar pins of the simulation view.

| Port | Type | Fields |
| --- | --- | --- |
| `debug_control_o` | `n2d_debug_control_t` | `halt_req`, `cache_invalidate`, `reset_pc_valid`, `reset_pc[31:0]` |
| `debug_status_i` | `n2d_debug_status_t` | `halt_ack`, `cache_maint_done` |
| `input_event_o` | `n2d_input_event_t` | `valid`, `code[9:0]` |
| `txn_req_o` | `n2d_debug_txn_req_t` | `arb_req`, `txn_begin`, `txn_commit`, `txn_abort` |
| `txn_status_i` | `n2d_debug_txn_status_t` | `arb_grant`, `txn_done`, `txn_error` |
| `mem_req_o` | `n2d_debug_mem_req_t` | `valid`, `write`, `addr[31:0]`, `wdata[31:0]`, `wstrb[3:0]` |
| `mem_rsp_i` | `n2d_debug_mem_rsp_t` | `ready`, `rsp_valid`, `rdata[31:0]`, `rsp_error` |

`n2d_pkg` also owns the version-1 command and status codes, the request and
response start bytes, the MMIO input-inject address, and the pure CRC-8,
CRC-32, range and command-classification helpers used by the engine and the
bulk framer. The engine-only start, version, input-address and status constants
are exempt from Verilator's unused-parameter rule inside the package, because a
composition that elaborates the bulk framer without the engine (the bulk-router
fixture) legitimately uses none of them. The engine's request parser, discard-only parser and executor
each keep their registers in one packed struct of the type-only
`n2d_types_pkg` with asynchronous reset. Fields whose widths follow the
engine parameters are asynchronously reset registers of their own beside
those structs: the request and response payload images (packed byte vectors
sized by `MAX_WORDS`), the payload and response indices, the word index and
the inter-byte, operation and halt timeout counters. The bulk framer's gap
and frame timers, the stream session's gap, idle and operation timers and
the PS/2 receiver's frame timeout counter are split the same way. The
response start bundle is applied last in the executor's
next-state block, giving it last-assignment priority over the
serializer's index/CRC advance.

The cocotb serial targets drive the simulation-only
`src/nand2doom/dv/io/n2d_uart_debug_pins.sv`, which exposes flat scalar
pin names and packs/unpacks the groups; it holds no state.

## Version-1 wire protocol

Multi-byte integers and word payloads are little-endian. CRC is CRC-8/ATM:
polynomial `0x07`, initial value zero, no reflection, and no final XOR.

The request is:

| Byte | Field |
| ---: | --- |
| 0 | Request delimiter `0xa5`; excluded from CRC |
| 1 | Version `0x01` |
| 2 | Command |
| 3 | Sequence |
| 4-7 | 32-bit byte address |
| 8 | Word count, `0..8` |
| 9 | Byte enables in bits `[3:0]`; upper bits ignored |
| 10... | Four bytes per word for Load or Poke only |
| last | CRC over bytes 1 through the final payload byte |

The response is:

| Byte | Field |
| ---: | --- |
| 0 | Response delimiter `0x5a`; excluded from CRC |
| 1 | Version `0x01` |
| 2 | Request command OR `0x80` |
| 3 | Matching sequence |
| 4 | Status |
| 5 | Returned word count; zero on errors and non-data commands |
| 6... | Four little-endian bytes per returned word |
| last | CRC over bytes 1 through the final payload byte |

Commands are Ping `0x01`, Halt `0x02`, Resume `0x03`, Reset-PC `0x04`, Peek
`0x10`, Poke `0x11`, Load `0x12`, and Input `0x20`. Ping returns two words: identity
`0x3144_324e` (ASCII `N2D1` on the wire) and halt-acknowledged bit 0. Load
requires byte enables `0xf`; Poke requires at least one enable and applies the
same enables to each word. Peek ignores byte enables. Reset-PC uses the address
field and has no payload.

Input carries one four-byte payload word. Its address is exactly
`0x2000_200c`, count is one, byte enables are `0xf`, bits 31:10 are zero, and
bits 9:0 are `{extended, break, scan_code}`. Misalignment returns alignment,
another address returns range, and another length/strobe/data shape returns
length. A valid command enters a ready/valid wait against the unified FIFO;
acceptance returns OK and `OP_TIMEOUT_CYCLES` without readiness returns BUSY
(1,024 cycles by default and 4,096 in the integrated platform). It does not
change halt state, start cache maintenance, request the SDRAM arbiter, or issue
a debug-memory request.

Statuses are OK `0x00`, version `0x01`, unsupported command `0x02`, checksum
`0x03`, alignment `0x04`, range `0x05`, length/byte-enable `0x06`, not halted
`0x07`, timeout `0x08`, memory `0x09`, UART framing `0x0a`, and arbitration
grant `0x0b`, and busy `0x0c`.

## Bulk wire extension

`n2d_uart_debug` owns the shared PHY, `n2d_uart_debug_engine` retains the
version-1 parser/executor and atomic transactions, and `n2d_uart_bulk` owns
version-2 framing and bounded sequencing. The new adapter reuses
`src/common/rtl/n2a_sync_ram.sv` as one 4096x8 single-port staging RAM,
with synchronous read and no array/read-register reset. RX, internal read
response writes, and TX/internal-write reads occur in disjoint phases. A
three-cycle per-byte scheduler accommodates the synchronous read before a
byte is presented; UART ready stalls hold its address/data stable. No unrolled
4096-byte reset or combinational array read is permitted.

At a legacy frame boundary, bulk SOF claims routing even when the old executor
is busy. The old response drains unchanged while the entire bulk frame is
consumed; it then receives BUSY without publication. A delimiter inside a
legacy frame is still legacy data. During bulk framing/execution/response,
external bytes never enter either legacy parser. Errors and unexpected overlap
latch quarantine until hardware reset, including bytes arriving during the
final response stop bit. Reset is an explicit operator action, never host retry.

Legacy command `0x05` (Capabilities), with zero address/count/enables, returns
three u32 words: `0x3242324e` (N2B2), maximum payload 4096, flags 3 (bit0
write, bit1 read). It is non-mutating and available while running. Legacy Ping
and every existing command retain their encoding. An old endpoint returns its
normal unsupported-command error; clients must not send bulk frames without
successful capability discovery. No automatic fallback/retry follows a failed
or uncertain transaction.

All bulk integers are little-endian; CRC32 is IEEE reflected polynomial
0xedb88320, initial/final XOR 0xffffffff (Python zlib.crc32). Delimiter is
excluded; every remaining header/payload byte is included. CRC bytes are LE.

| Request byte | Meaning |
| --- | --- |
| 0 | delimiter 0xa6 |
| 1 | version 2 |
| 2 | command 0x31 write or 0x32 read |
| 3 | sequence u8 |
| 4..7 | address u32 |
| 8..9 | byte length u16, 4..4096, multiple of four |
| 10.. | write payload only; read has none |
| final four | CRC32 |

| Response byte | Meaning |
| --- | --- |
| 0 | delimiter 0x6a |
| 1 | version 2 |
| 2 | request command OR 0x80 |
| 3 | matching sequence |
| 4 | existing status values; 0x0d additionally means internal protocol failure |
| 5..8 | echoed address |
| 9..10 | payload length (request length for successful read, otherwise zero) |
| 11..12 | successfully completed memory bytes |
| 13.. | read payload only |
| final four | CRC32 |

Address must be word-aligned. End arithmetic is 33-bit, with no wrapping or
cross-window access: writes remain within 64 MiB SDRAM; reads additionally
allow the 64 KiB framebuffer aperture. Zero/misaligned/oversized lengths are
errors; byte-tail manifest loading uses existing masked Poke and exact readback.
No bulk access to palette MMIO, side-effecting peripherals or unmapped memory.

The PHY is shared. A bulk adapter stages 4096 bytes in one non-reset synchronous
byte RAM, then issues internal legacy eight-word requests to the unchanged
transaction engine. Only one serial request is allowed outstanding. Legacy
traffic retains its BUSY rejection slot; unsolicited bytes during bulk execution
are discarded, never interpreted as debug commands. The host sends no new
packet until the full response finishes. Framing/CRC/length errors before
publication have zero memory effects. Oversized write bodies are discarded
according to their bounded u16 wire length before reporting error; receive
silence is bounded by a distinct bulk interbyte deadline, not the legacy gap.

Any failed bulk response, receive framing/timeout error or unsolicited RX during
bulk service latches a quarantine until hardware reset. The error response can
finish but no subsequent RX byte reaches the legacy engine. This fail-closed
boundary prevents partial/overlong packet residue (including embedded valid
legacy commands) from becoming control or memory writes after parser failure.
There is no automatic reset or recovery command. Successful stop-and-wait
traffic returns to legacy/bulk discovery normally after the final stop bit.

After each successful internal write response the completed count advances;
on failure it excludes the rolled-back current transaction. Read failure has
zero payload and reports how many bytes were fetched, not a usable partial
snapshot. The adapter waits for the legacy engine's commit/rollback response;
it never times out by relinquishing memory ownership mid-rollback. Internal
request/read/response sequencing is bounded by legacy watchdogs and eventual
rollback completion, with the same memory-service assumption as version 1.
Host whole-operation deadlines bound waiting even if hardware cannot restore
an unavailable memory service. No automatic Resume/reset follows such a failure.

Byte staging adds a read pipeline but not a per-byte host handshake. Default
system/baud remain 25 MHz/1 Mbaud. The host budget includes the 41 ms maximum
request/response wire time per direction, all internal transactions and USB
latency; 1024/4096-clock short-command watchdogs apply to each internal memory
operation, not the entire bulk wire transfer.

A maximum malformed write declares 65535 payload bytes (65549 total wire
bytes), requiring 655.49 ms at continuous 1 Mbaud. Bulk allows up to 1,000,000
cycles (40 ms) between bytes to tolerate bounded long-submission gaps; the
legacy 512-cycle gap is unchanged. Independently, 50,000,000 cycles (2 seconds)
bound the entire bulk receive phase, even if continued drip input prevents an
interbyte timeout. This total timer stops before memory execution and cannot
release a commit/rollback. Raw maximum-discard diagnostics reserve more than
2 seconds plus response/drain, not the normal 41 ms block estimate. The
supported host cannot construct an oversized request. Normal per-command
timeout defaults to one second; it may poison before a malformed slow frame's
hardware bound expires and must not retry. The
whole CLI load/dump defaults to 1800 seconds and reserves every full command
timeout before sending. No receive deadline applies while the memory engine
owns an accepted commit/rollback: failure may poison the host at its deadline,
but hardware retains ownership until restoration actually completes.

## Link rate

`n2d_uart_debug` derives its bit period from parameters `CLOCK_HZ` (default
`N2D_SYSTEM_CLOCK_HZ`, 25 MHz) and `BAUD` (default `N2D_UART_BAUD`, 1 Mbaud):
`CLOCK_HZ / BAUD` whole clocks plus the remainder fraction, passed to the
common PHYs' fractional accumulator. `n2d_system` exposes `UART_BAUD`
(default 1 Mbaud, which the DE10-Lite top and the simulation fixtures keep).
The DE2-115 top selects `N2D_UART_LOAD_BAUD`, **3 Mbaud**, which is 8 1/3
clocks per bit at 25 MHz; the whole link (version 1, bulk and stream) then runs
at that rate. `src/nand2doom/cfg/uart.json` records each board's rate under
`board_baudrates`, and every host tool's `--baud` accepts the board name.

3 Mbaud is the maximum rate of the FTDI FT232R in the TTL-232R cable and one
of the rates it generates exactly (its divisor is 3 MHz / (n + k/8) for n >= 2,
plus the special 3 Mbaud and 2 Mbaud). No rate above 1 Mbaud is both an
integer divisor of 25 MHz and exactly generated by the FT232R: 3.125 Mbaud
(8 clocks) and 2.083 Mbaud (12 clocks) both sit 4.2% from the nearest FT232R
rate (3 and 2 Mbaud). Across a ten-bit frame that drift leaves the FT232R's
sample of the last data bit within tens of nanoseconds of the device's bit
edge, so neither integer rate is used. The fractional period stretches
individual bits by one clock from a per-frame remainder (see the
[common PHY](../../common/uart/MAS.md#fractional-period)), so the average rate
is exact and no error accumulates across a frame.

### Bit-timing error budget

**Clock tolerances.** The FT232R's default clock source is its internal
12 MHz oscillator, specified at 11.98-12.02 MHz, which is +/-1667 ppm
([FT232R datasheet](https://ftdichip.com/wp-content/uploads/2020/08/DS_FT232R.pdf),
sections 5.4-5.5). Its 3 Mbaud and 2 Mbaud rates derive from the 48 MHz clock
that oscillator generates. The TTL-232R cable uses that default; no external
reference is assumed. The device side runs from the DE2-115 50 MHz oscillator
through the board PLL. The board manual does not give that oscillator's
tolerance in the material this budget uses. The budget assumes +/-100 ppm,
which is generous for a crystal oscillator. Even at that value the FPGA term
moves a stop sample by less than 0.4 ns, so the result does not depend on it.

**Model.** One host bit is `T_h = T / (1 + e_h)`, where `T` is the nominal bit
and `e_h` is within +/-1667 ppm. One device clock is `40 ns / (1 + e_f)`, with
`e_f` within +/-100 ppm. Every frame resynchronizes on its start edge, so the
error accumulates over one ten-bit frame (start, eight data bits, stop) and
never across frames. All four corner combinations of `e_h` and `e_f` are
evaluated.

- *Device receive.* The host start edge is captured by the first
  synchronizer flop 0..40 ns later. The receiver then samples bit `k` (start
  is 0, stop is 9) a fixed number of clocks after that capture. The
  synchronizer latency and the half-bit wait are already inside these
  offsets: `4, 12, 20, 29, 37, 45, 54, 62, 70, 79` clocks at 3 Mbaud
  (`8 + 1/3`) and `6, 18, 31, 43, 56, 68, 81, 93, 106, 118` at 2 Mbaud
  (`12 + 1/2`). Margin is the distance from each sample to the nearer edge of
  host bit `k`, which spans `[k T_h, (k + 1) T_h)`.
- *Host receive (device transmit).* Device bit `k` starts after
  `0, 8, 16, 25, 33, 41, 50, 58, 66, 75` clocks and the frame ends at 83
  (3 Mbaud); at 2 Mbaud it starts after `0, 12, 25, ..., 112` and ends at 125.
  FTDI does not document the FT232R's receive sampler. The model assumes a
  start-edge detection delay of 0..20.8 ns (one 48 MHz tick), a sample at bit
  centre `(k + 1/2) T_h` after detection, and a +/-20.8 ns majority-vote
  window around it. Margin is the distance from that window to the nearer
  device bit edge.

**Result.** Worst case over all corners, bits and quantization phases:

| Rate | Path | Margin, ideal clocks | Margin with tolerances | Share of a bit |
| --- | --- | ---: | ---: | ---: |
| 3 Mbaud (333.3 ns) | Device receive | 133.3 ns | 127.5 ns | 38% |
| 3 Mbaud | Host receive | 98.3 ns | **93.9 ns** | **28%** |
| 2 Mbaud (500 ns) | Device receive | 220.0 ns | 212.0 ns | 42% |
| 2 Mbaud | Host receive | 188.3 ns | 180.8 ns | 36% |

At 3 Mbaud the FT232R tolerance costs about 5.6 ns (1.7% of a bit) by the
stop sample. The binding path is the host sampling the device's late data
bits. There the device's fractional schedule runs up to 27 ns early and the
assumed vote window takes another 21 ns. That leaves 94 ns, 28% of a bit, for
cable edge rate, threshold skew and the undocumented details of the FT232R
sampler. This is positive and adequate for a short TTL cable, but it is not a
wide margin. 2 Mbaud raises the binding margin to 181 ns (36%). Because its
schedule error stays near one 40 ns clock while its bit is 1.5 times longer,
it does not simply halve every error.

**Decision.** The load rate stays at 3 Mbaud. If physical bring-up shows
framing or CRC errors that resends cannot absorb, the fallback is exactly
2 Mbaud, selected by changing `N2D_UART_LOAD_BAUD` alone. 2 Mbaud raises the
Doom wire time to 148 s. The serial-pin stream test drives and samples at
exactly 3 Mbaud and repeats a stream load with the host clock skewed to
+1667 ppm and -1667 ppm in both directions. The test samples every device bit
at its ideal centre and +/-100 ns (30% of a bit), and the samples must agree.

At 3 Mbaud the Doom manifest's wire time is 98.9 s. The remaining time of a
load is host USB scheduling and one stored-SDRAM digest scan of 7.3 million
words, which costs one debug line read per word.

## Streaming load session

`src/nand2doom/rtl/other/n2d_uart_stream.sv` streams an image into SDRAM while
the CPU is held in maintained Halt. It is the first router on the shared PHY.
Outside a session every byte passes to the bulk framer unchanged. When the
request start byte `0xa7` arrives while the bulk framer (`idle_o`), the
version-1 engine (`idle_o`, `frame_idle_o`) and the transmitter are all idle,
it opens a session and consumes that byte as a frame start. A `0xa7` at any
other time is ordinary legacy data. During a session no received byte, framing
error or transmit grant reaches the bulk framer or the engine, so no payload
residue can become a legacy command; the stream owns the transmitter and the
debug memory port. The engine sees no memory completions and must not request
memory while a session is open (asserted).

### Frames

All integers are little-endian. Every host frame is:

| Byte | Field |
| ---: | --- |
| 0 | Start `0xa7` |
| 1 | Kind: `0x48` Hello, `0x57` Write, `0x56` Digest, `0x45` End |
| 2..3 | Sequence u16, chosen by the host and echoed |
| 4..7 | SDRAM byte address |
| 8..11 | Length: Write 1..1024 payload bytes; Digest 1..64 MiB range bytes; Hello/End 0 |
| 12 | Header CRC-8/ATM over bytes 1..11 |
| 13.. | Payload: Write `length` bytes; Digest a 4-byte seed; Hello/End none |
| last 4 | IEEE CRC-32 (zlib) over bytes 1 through the last payload byte |

Every device reply is exactly ten bytes: `0x7a`, kind OR `0x80`, the sequence,
status, a u32 value and a CRC-8/ATM over bytes 1..8. Statuses reuse the
version-1 codes. Values are: Hello the identity `0x3153324e` (`N2S1`), Write
the frame address, Digest the raw CRC-32 register, End the number of Write
frames committed with status OK during the session.

A Digest scans `length` stored SDRAM bytes from `address` and continues the
reflected CRC-32 register from `seed`, without inversion. Chaining segments
with seed `0xffffffff` and each previous value as the next seed yields the
complement of the CRC-32 of the concatenated image, so one chain checks the
whole image; each intermediate value checks its own segment. The scan reads
backing SDRAM through the debug port, not the receive path.

### Receive, resynchronization and recovery

The parser hunts for `0xa7`, collects the header and checks its CRC-8. A bad
header is untrusted: it is dropped silently and hunting resumes at the next
byte. A good header with an unknown kind or an illegal length for its kind is
answered with command or length status, in order, and hunting resumes. A good
header otherwise fixes the frame length, so the payload and CRC-32 are
consumed exactly. A CRC-32 failure is answered with checksum status; an
alignment or range failure (33-bit end arithmetic, SDRAM only) with alignment
or range status. A UART framing error, or 1,000,000 clocks (40 ms) without a
byte inside a frame, abandons only that frame and resumes hunting.

A dropped byte therefore costs the damaged frame, which receives checksum
status after consuming the next frame's start byte, and the next frame, whose
header is never seen. A corrupt start or header costs that frame. Writes are
idempotent absolute-address stores, so recovery is host retransmission.
Replies leave in frame order; a reply for a later frame proves every earlier
unanswered frame was lost.

### Queue, commit and flow

Two 1 KiB payload slots in one 512x32 simple-dual-port RAM (`n2a_sdp_ram`)
let one frame be received while the previous one commits. A slot is reserved
when a good header arrives; a frame that finds both slots full is consumed and
dropped without a reply. Only a complete frame whose CRC-32 passes performs
memory work, and only while Halt and cache maintenance are acknowledged;
otherwise it is answered with not-halted status. No credit or per-frame
acknowledgement gates transmission: at 3 Mbaud a 1 KiB frame takes about
87,000 clocks on the wire, while committing its 256 words through the
eight-word atomic transactions (one line read and one line write per word)
takes a small fraction of that. Only a Digest, which scans for the length
of its range, requires the host to stop sending until its reply.

The in-order executor issues each Write as ascending transactions of at most
eight words through the unchanged `n2d_debug_memory_adapter` contract: request
arbitration, begin, one word at a time, commit, and wait for completion. The
last word of a frame whose length is not a multiple of four uses only its low
byte enables. Grant loss, a word error, or a 1,024-clock (`OP_TIMEOUT_CYCLES`,
4,096 in the platform) request, response or commit timeout aborts the current
transaction, waits for rollback completion and answers grant, memory or
timeout status; earlier transactions of the frame stay committed, which the
host's resend overwrites identically. A Digest uses the same transaction
sequence with reads. Each reply waits for the previous reply to finish; a
reply is shorter than the shortest frame, so replies keep pace.

### Session end

An End frame is answered with the committed-frame count, after which the
session closes once that reply has left the transmitter, returning the link to
the bulk framer and engine. The host sends nothing after End until its reply
arrives; frames queued behind End are discarded, and bytes arriving after the
close are legacy traffic. A session with no received byte, no queued frame, no memory work and an idle
transmitter for 50,000,000 clocks (2 s) also closes, so an abandoned host
cannot strand the link. Reset closes it as well.

Recovery is therefore bounded without reset or reprogramming. A host killed
mid-frame leaves a partial frame that is dropped 40 ms after its last byte; a
restarted host's Hello or End is then parsed normally, and End returns the
link to the legacy protocols at once. With no host at all, the session closes
2 s after that. Until one of those happens, legacy request bytes are hunted
through as stream data, so a host waits for an End reply or the idle bound
before a legacy command. The stream claims the link only while the bulk
framer is idle, so a bulk quarantine, which by its contract persists until
hardware reset, also keeps the stream from opening.

## Parser and bounded progress

The parser waits for `0xa5`, accumulates the fixed nine-byte header, optionally
stores at most 32 payload bytes, and compares the trailing CRC. No command side
effect occurs before the complete CRC passes. A framing error discards the
partial request. A gap of 512 cycles while a packet is incomplete returns a
timeout response using the command and sequence captured so far. Input is
parsed as a one-word payload under the same CRC and timeout rules. A normal host
uses stop-and-wait. A separate discard-only parser can nevertheless consume
one complete CRC-valid frame while an operation or response is active without
overwriting active request state. Its command and sequence occupy a one-entry
rejection slot, and a same-sequence BUSY response follows the active response.
Malformed overlap frames are discarded, and sending more requests before that
BUSY response violates the one-outstanding host contract.

Halt uses its independent `HALT_TIMEOUT_CYCLES` wait for both `halt_ack_i` and
`cache_maint_done_i`. The standalone default follows `OP_TIMEOUT_CYCLES`
(1,024 by default); the platform selects **65,536** Halt clocks independently
of its unchanged **4,096** short-operation clocks. The
[maintained Halt bound](../memory/MAS.md#maintained-halt-bound) derives the
full-cache, real-controller allowance. Expiry returns one timeout response but
does not clear the Halt request, cancel maintenance, release dirty data, or
send another response when completion arrives later. Ping exposes only the
core acknowledgement; it is not a maintenance or clock-continuity proof.
Resume is legal only with both asserted. It pulses
`cache_invalidate_o`, deasserts halt, waits one clock, then begins its OK
response. Reset-PC similarly requires the maintained halt, checks aligned
SDRAM range, and pulses `reset_pc_valid_o` without releasing halt.

The platform adapter connects this boundary to the implemented cache
maintenance handshakes in the [memory architecture](../memory/HAS.md). It
asserts `cache_maint_done_i` only after I-cache invalidation and D-cache
writeback/invalidation both finish successfully. A D-cache maintenance error
must withhold that combined completion, so Halt returns timeout without opening
host memory access. `cache_invalidate_o` starts the corresponding pre-resume
invalidation sequence; the adapter must not acknowledge a later host memory
transaction while that sequence is active.

The platform retries failed D-cache maintenance while halt remains asserted.
Until an error-free retry completes, Peek/Poke/Load receive `ST_NOT_HALTED` and
must not issue a memory request. A host may clear the external fault and send a
new Halt; that command returns OK only after the retry has completed.

## Host-memory transaction boundary

Peek, Poke, and Load require an acknowledged, cache-maintained halt. Legal
bursts are 1 through 8 aligned words entirely within one of these windows:

- SDRAM `0x0000_0000..0x03ff_ffff`;
- framebuffer `0x1000_0000..0x1000_ffff`;
- palette `0x1001_0000..0x1001_0fff`.

The bridge asserts `arb_req_o` and issues no memory request until
`arb_grant_i`. Grant must remain asserted through the transaction. One word is
outstanding at a time through the request/response ready-valid channel.
`mem_txn_begin_o` starts an exclusive transaction; write responses acknowledge
staging, not externally visible commit. After every word succeeds,
`mem_txn_commit_o` starts publication, but does not itself indicate success.
The bridge enters commit-wait, keeps `arb_req_o` asserted, and emits no serial
response until `mem_txn_done_i`. `mem_txn_error_i` then selects memory error
instead of OK. Grant loss, memory error, or a 1024-cycle request/response or
commit timeout emits `mem_txn_abort_o` and enters abort-wait; grant remains
requested and the error response is withheld until `mem_txn_done_i` confirms
discard or rollback. Thus the memory adapter must discard uncommitted staging
and reverse any already-published lines before completion. This transaction
contract is the stable integration boundary for memory-controller and cache
arbitration integration.

The bridge assertions reject memory traffic outside halt/grant, simultaneous
commit/abort, unknown PHY busy state, and resume invalidation while halt remains
asserted. They use the common clocked forms with the engine's asynchronous
reset event control (`N2A_ASSERT_CLOCKED_ARST_FATAL*`), the PHY check the
synchronous `N2A_ASSERT_CLOCKED_FATAL`, and the bulk framer's two history
properties `N2A_ASSERT_AFTER_RESET`, each armed one edge after reset release
as before. The stream router's `N2A_ASSERT_CLOCKED_ARST_FATAL` checks reject a
queue above two entries, any byte reaching the legacy path during a session,
memory access outside maintained Halt, simultaneous commit and abort, and a
payload write into an occupied slot; `n2d_uart_debug` rejects an engine memory
request during a session.

## PS/2 keyboard receiver

`src/nand2doom/rtl/other/n2d_ps2_keyboard.sv` is a receive-only 25 MHz PS/2 Set-2
endpoint. Separate `n2a_cdc_bit_sync` instances synchronize the idle-high clock
and data pins. A registered synchronized clock level detects falling edges;
the synchronized data level is sampled only on those edges.

The first low sample starts a frame. The next eight samples shift the byte LSB
first, followed by odd parity and a high stop bit. A high start sample, bad
parity, or low stop discards the frame and sets the matching sticky diagnostic.
An active frame with no falling edge for 5,000 clocks (200 microseconds) is
discarded and sets timeout. Every discard also clears pending prefix state so a
later valid byte cannot inherit a stale extended or break qualifier.

Valid `E0` and `F0` bytes set pending extended and break qualifiers. The next
non-prefix byte creates one 10-bit event: bit 9 extended, bit 8 break, and bits
7:0 scan code. A valid event is stored in an eight-entry circular FIFO. When
full, a new event is dropped and sticky overflow is set; a pop on the same edge
makes room and accepts that event. Reset enables receive and clears all state.

The FIFO has four push requesters. Total priority is CONTROL, physical PS/2,
UART injection, CPU INJECT, then the scan-inject byte stream. CONTROL
suppresses all pushes on its accepted edge. Physical completion suppresses UART
ready, MMIO INJECT ready and scan-inject ready even when the physical event is
dropped because the FIFO is full. UART valid is held by `n2d_uart_debug` until
ready. A legal MMIO INJECT request is not marked ready until it owns a slot. A
DATA pop participates in the space calculation, so pop plus physical, UART or
scan-inject push preserves the full count. Local assertions require no more
than one accepted push per edge.

The scan-inject port (`scan_inject_valid_i`, `scan_inject_byte_i`,
`scan_inject_ready_o`) carries raw Set-2 bytes from the
[common JTAG keyboard endpoint](../../common/jtag/HAS.md). An offer lasts one
cycle and is accepted only on the edge where ready is high; the producer
retries a refused byte. `E0` and `F0` set the port's own pending extended and
break qualifiers and are always ready. Any other byte forms the event
`{extended, break, byte}` and is ready only when CONTROL, a physical
completion, UART valid and an accepted MMIO INJECT are all absent and a slot
is free (a same-edge pop counts). Acceptance of that byte clears both
qualifiers; a refusal keeps them, so a resubmitted suffix completes the same
event. Reset is the only other clear: CONTROL writes, receive disable and
physical errors do not touch the scan-inject qualifiers, and a refusal never
sets the physical overflow diagnostic.
Disabling receive abandons a partial frame and pending prefixes but preserves
queued events and diagnostics.

Every accepted valid CONTROL write, including one that leaves receive enabled,
abandons the active frame and pending prefixes. This priority rule also
suppresses an event whose stop edge is observed on that clock. It prevents a
clear or enable update from leaving an unfinishable frame that later reports a
false timeout. The next low start edge begins normal receive immediately.

### PS/2 MMIO registers

The module receives a 12-bit offset within platform window `0x2000_2000` and a
single-outstanding ready/valid request/response channel. Responses remain
stable under backpressure. All defined words are naturally aligned.

| Offset | Access | Definition |
| ---: | --- | --- |
| `0x000` DATA | read | Bit 31 valid; bit 9 extended; bit 8 break; bits 7:0 scan code. An accepted valid read pops exactly one event. Empty reads return zero. |
| `0x004` STATUS | read | Bit 0 valid, bit 1 empty, bit 2 full, bits 6:3 count, bits 8/9/10/11 sticky overflow/parity/frame/timeout, bit 12 receiver enabled. |
| `0x008` CONTROL | read/write | Read bit 0 enabled. A byte-lane-zero write sets enable from bit 0, clears FIFO when bit 1 is one, and clears diagnostics when bit 2 is one. Every valid write abandons partial receive state; clear operations take priority over simultaneous receiver activity. |
| `0x00c` INJECT | write | Full-word write only. Bits 31:10 must be zero and bits 9:0 are one Set-2 event. Reads and malformed writes error. A legal write backpressures while another source has priority or no FIFO slot is available. |

Writes to DATA or STATUS, unmapped offsets, or CONTROL writes selecting upper
byte lanes return an error with no side effect. A CONTROL write with no active
byte lane is accepted and has no side effect.
The board tops `n2d_de10_lite` and `n2d_de2_115` (on-board connector) connect the
`PS2_CLK`/`PS2_DAT` input levels directly to this portable receiver through `n2d_system`; there is
no pin adapter module. Electrical pin constraints stay with the Quartus top; no
vendor simulation library enters this block.

### JTAG keyboard composition

`n2d_system` instantiates `n2d_jtag_tap` (`u_jtag_tap`) and the common
`n2a_jtag_keyboard` (`u_jtag_keyboard`) on `clk_i` and `reset_i`, and connects
the endpoint's `inject_*` byte handshake to the keyboard's scan-inject port.
The endpoint owns the IR1/IR2 wire protocol, the TCK/system crossings and the
Intel hub's late-TDI rule (the command is the last 64 bits shifted in); its
contract is the [common endpoint MAS](../../common/jtag/MAS.md).

`n2d_jtag_tap` has two backends with the same module name, selected by source
list like the DE10-Lite clock pair:
`src/nand2doom/rtl/other/n2d_jtag_tap_intel.sv` wraps the common
`n2a_jtag_virtual` (`sld_virtual_jtag`, manual instance 0, two-bit IR) and is
listed only by the Quartus source list together with
`src/common/rtl/n2a_jtag_virtual.sv`;
`src/nand2doom/rtl/other/n2d_jtag_tap_portable.sv` holds TCK and every scan
strobe low and is listed by every Verilator target, so the endpoint's scan
domain stays in reset and offers nothing. Board tops are unchanged: the
primitive is internal to `n2d_system`. The DE10-Lite SDC constrains the hub
TCK and the timed mailbox buses with the budget used by the other projects'
JTAG keyboards.

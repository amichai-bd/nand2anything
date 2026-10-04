# nand2doom host-debug and input architecture

## Purpose

The platform has three external transport paths:

- one 25 MHz UART endpoint for deterministic host control, image loading,
  memory peek/poke, and bounded debug;
- one receive-only PS/2 Set-2 keyboard endpoint for game input;
- one host keyboard over the USB-Blaster Virtual JTAG cable, so the game is
  playable without a PS/2 keyboard attached.

PS/2, the bounded UART input command and the JTAG keyboard converge before
software: all produce the same ten-bit Set-2 event stream in one eight-entry
FIFO. UART and JTAG injection are host transports, not further software input
devices.

Neither path changes the CPU ISA. Address decode and CPU-visible registers are
owned by the [platform](../platform/HAS.md#address-map).

## UART host debug

The [host CLI](../../../tools/n2d-uart/SPEC.md) owns optional serial transport,
identity gating, pre-open manifest validation, acknowledged loading, and explicit
resume. Its dry-run and mock tests require no hardware or serial dependency.

The physical UART is 8-N-1, LSB first. Its rate is a build parameter whose
bit period follows the system clock: the default is 1 Mbaud, exactly 25 system
clocks per bit, and a load-rate build runs the whole link at 3 Mbaud, the
FTDI FT232R maximum, as 8 1/3 clocks per bit
([link rate](MAS.md#link-rate)). The byte PHY is the common
`n2a_uart_rx`/`n2a_uart_tx`. Packet framing and debug policy remain
nand2doom-owned.

The packet protocol carries a version, command, sequence number, 32-bit byte
address, 32-bit data words, four byte enables, a bounded word count, response
status, and an integrity check. The exact version-1 encoding is owned by the
[UART debug MAS](MAS.md#version-1-wire-protocol), and the matching codec is
`src/nand2doom/tools/n2d_uart_debug_host.py`. The required command semantics
are:

| Command | Semantics |
| --- | --- |
| Ping/status | Available regardless of CPU state; reports implementation and halt state. |
| Halt | Requests a precise stop and responds only after cache maintenance and halt acknowledgement. |
| Resume | Releases a halted CPU with invalid caches. |
| Reset PC | Selects the reset vector while halted; it does not silently resume. |
| Load | Performs acknowledged ascending word writes while the CPU is held. |
| Peek | Reads one or a bounded burst of words while halt is acknowledged. |
| Poke | Applies legal byte enables to one or a bounded burst of words while halt is acknowledged. |
| Input | Enqueues exactly one Set-2 event while the CPU runs or is halted, without debug-memory or cache-maintenance traffic. |

Only one decoded host operation is outstanding, and a version-1 burst contains at most
eight aligned 32-bit words. Requests and responses carry the same sequence
number. For version-1 memory writes, malformed, unsupported, timed-out,
misaligned, out-of-range, busy, and memory-error requests return explicit
failure without a partial memory-write side effect. A Halt timeout instead
leaves the stop request asserted and maintenance active: it is not a promise
that CPU execution state stayed unchanged. Ping reports only core halt
acknowledgement, not cache coherence or software clock continuity.
One complete valid request arriving while an operation or response is active
is preserved in a rejection slot and receives a same-sequence BUSY response
after the active response; it cannot replace or modify the active operation.
The bridge obtains an exclusive transaction grant before issuing a memory
request. Writes become visible only after transaction commit completes; the
bridge retains its grant and emits no host response while commit or rollback
is active. A later publication failure restores every earlier published line
before returning a memory error, so the host observes either the entire burst
or its pre-transaction image. Grant loss, timeout, or a memory error aborts the
staged transaction and likewise waits for rollback completion. A retry policy, if later
added, must make duplicate writes detectable rather than silently repeating
them.

Initial reset holds the CPU stopped. Once SDRAM initialization completes, the
host may load SDRAM and optionally framebuffer/palette contents, select reset
PC, and resume. Runtime peek/poke requires a completed halt; it never snoops a
running cache. Side-effecting input reads and write-only control/injection
registers are not general peek targets. Host tools refuse game assets without the manifest
and provenance required by the [software policy](../software/HAS.md#doom-source-and-assets).

Version 1 host memory access is restricted to SDRAM, framebuffer, and palette
windows from the platform address map. System, video-control, PS/2, UART, and
unmapped addresses are rejected. Reset starts with `halt_req_o` asserted.
Resume first emits cache invalidation and then releases halt; an OK response
cannot begin before that invalidation event. Reset-PC is accepted only while a
precise cache-maintained halt is acknowledged and does not resume execution.

## Bulk transport

The capability-discovered [bulk extension](MAS.md#bulk-wire-extension) adds
up to 4096 bytes per serial write/read without changing version-1 atomicity.
Bulk writes target SDRAM only; bulk reads target SDRAM or framebuffer. Each
write packet passes CRC32 before any memory action and executes as ascending,
individually atomic eight-word transactions. A later memory failure leaves the
completed prefix committed and rolls back the failing subtransaction; the
error reports the committed byte count. Whole-bulk rollback is not promised.
Reads publish no data on a failed block. Both paths require maintained Halt.
The host must independently read back stored bytes to verify loading: a valid
received-packet CRC alone does not establish memory correctness.

Bulk readout does not itself establish a completed gameplay frame or matching
active palette. The capture owner retains frame/sequence/palette and clock
history handshakes, reading its SDRAM palette shadow rather than inactive MMIO.

## Streaming load

A [stream session](MAS.md#streaming-load-session) loads an image into SDRAM at
close to wire speed while the CPU is held in maintained Halt. The host opens it
with a stream frame at an idle legacy boundary; until the session ends, every
received byte belongs to the stream, so no legacy command can be formed from
image data. Each frame carries an absolute SDRAM address, a CRC-8 header and a
CRC-32 over the whole frame, and only a frame whose CRC passes is stored, as
ascending atomic eight-word transactions through the same debug memory port.
Frames are sent back to back with no per-frame stop-and-wait; two receive
slots let one frame commit while the next arrives. Replies return in frame
order with a status per frame.

Recovery is resynchronizing: a corrupt header, a dropped or corrupt byte, a
UART framing error or a stalled frame loses only the affected frames, after
which the receiver hunts for the next start byte. Because writes are
idempotent, the host resends every frame that was rejected, lost, or not
answered in time. A digest frame returns a CRC-32 of stored SDRAM bytes that
chains across segments into one whole-image digest, which the host compares
with the image before it selects the reset PC. The session ends with an End
frame or after two seconds of silence, returning the link to the bulk and
version-1 protocols. Physical board loads are a later acceptance step; the
simulation evidence is in the [DV plan](DV.md#streaming-load).

## PS/2 keyboard

Both asynchronous PS/2 pins pass through tagged two-flop synchronizers before
falling-edge detection. The receiver consumes the standard eleven-bit Set-2
frame: low start, eight LSB-first data bits, odd parity, and high stop.
Malformed frames are discarded and recorded in sticky diagnostics. The
receiver consumes `E0` extended and `F0` break prefixes; each following scan
code enters an eight-entry FIFO as a compact `{extended, break, scan_code}`
event. This preserves the boundary Doom needs for arrows and ordinary
make/release controls without embedding a keyboard layout or game policy in
hardware.

The CPU reads the oldest entry and explicitly pops it. The UART `CMD_INPUT`
command and write-only INJECT register provide the identical event format;
neither depends on physical-receiver enable. Status exposes valid,
empty, full, count, and sticky overflow/parity/frame/timeout errors. Control
enables the receiver and clears the FIFO or diagnostics. Every accepted valid
control write establishes a clean receive boundary by abandoning any partial
frame and pending prefixes. A receive while full drops the new
entry and sets overflow; a simultaneous pop permits the new entry. A partial
frame with no falling edge for 5,000 system clocks is discarded, clears prefix
state, and sets a sticky timeout diagnostic.
When operations coincide, CONTROL clear/enable is first, a completed physical
PS/2 event is next, UART injection is next, and a CPU INJECT write is last. A
same-cycle CPU DATA pop frees one slot. Physical input arriving while full is
dropped and sets sticky overflow. UART input holds valid under backpressure
and receives a bounded BUSY response if space never becomes available; it is
never silently lost. A legal CPU INJECT write is backpressured until its exact
event can be stored.

PS/2 transmit, layout translation, typematic policy, interrupts, and hot-plug
recovery are excluded from the first Doom milestone. Software maps qualified
Set-2 events to Doom controls.

## JTAG keyboard

The common [Virtual JTAG keyboard endpoint](../../common/jtag/HAS.md) gives
a host on the USB-Blaster a held command mailbox that offers raw Set-2 bytes,
up to four per command, exactly as a keyboard would send them. The input
block folds `E0` and `F0` bytes into qualifiers of the next byte with its own
prefix state, so a host stream forms the same `{extended, break, scan_code}`
events as physical input and enters the same FIFO. It is the lowest-priority
producer: CONTROL, a completed physical event, UART injection and a CPU INJECT
write each own the edge first, and no completing byte is taken without a free
slot. A prefix byte is always taken. A refused byte is never lost: the
endpoint reports the accepted prefix of the command and the host resubmits
only the refused suffix. The JTAG prefix state is cleared only by reset and by
the byte that completes its event; CONTROL operations do not touch it.

The [host tool](../../../tools/n2d-jtag-keyboard/SPEC.md) sends Doom actions,
raw events or text through the shared
[JTAG keyboard host transport](../../../tools/jtag/SPEC.md). The vendor
`sld_virtual_jtag` primitive is selected by the Quartus source list; Verilator
targets select an idle portable TAP, so simulated systems behave as with the
cable unused.

## Verification obligations

Python drives UART at the serial-pin level and independently constructs/checks
packets, CRC-8 integrity values, sequences, byte enables, errors, cache-safe
halt, resume/invalidation ordering, image loading, and readback. It injects
framing, checksum, address, length, inter-byte-timeout, grant-denial, request-
backpressure, later-word rollback, BUSY overlap, memory-error, and running
`CMD_INPUT` cases. Input coverage proves delayed FIFO readiness, bounded full
behavior, malformed encodings, and absence of halt, cache-maintenance,
arbitration, or debug-memory traffic. The
integrated serial/memory test injects a failure after one published word,
checks that no response starts and grant remains requested until reverse
rollback completes, proves the original line is intact, and then recovers. A
faster typed-transaction test may diagnose the debug bridge but cannot replace
one bounded serial load/peek/poke test.

Streaming tests drive the serial pin at exactly 3 Mbaud against the
8 1/3-clock PHY, and again with the host clock at the FT232R's +/-1667 ppm
oscillator limits. They sample the device's replies at each bit centre and
+/-100 ns. They stream several segments back to back with a corrupt payload,
a dropped byte, a corrupt header, a truncated last frame and a memory error,
recover them by resend, and compare every stored byte, sentinel and the
chained digest, including a stored-memory fault the receive path never saw.

Unified-input tests serialize good, bad-start, bad-parity, and bad-stop frames
with non-harmonic pin timing. They check FIFO order, every count boundary, overflow,
simultaneous pop/receive, PS/2/UART/MMIO source priority, UART backpressure,
disable, clear priority, malformed INJECT writes, and MMIO read side effects.
JTAG-input tests drive the endpoint's scan ports, including the Intel hub's
late-TDI padding, and prove that JTAG make/break events interleave with
physical, UART and CPU INJECT events without loss, duplication or per-source
reordering, that each higher-priority source wins a coincident edge, and that
prefix state survives a refused completing byte.

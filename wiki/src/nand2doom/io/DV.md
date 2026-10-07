# nand2doom I/O design-verification plan

## UART debug bridge

The [host-tool verification contract](../../../tools/n2d-uart/SPEC.md#verification-and-reference-inspection)
adds hardware-free byte-transport and manifest tests without replacing either
serial-pin target below. Host-only implementation changes run those two focused
targets for codec compatibility; they do not claim physical acceptance.

The `n2d_uart_debug` target runs
`src/nand2doom/dv/io/test_n2d_uart_debug.py` through Verilator and cocotb at
25 MHz against the flat-pin fixture `n2d_uart_debug_pins`, which exposes the
flat scalar pin names around the port-group product module. The Python codec in `n2d_uart_debug_host.py` is an independent wire
oracle for framing, little-endian fields, CRC-8, sequence matching, statuses,
and payload decoding. Stimulus and response observation use the actual UART
pins at 25 clocks per bit; a typed shortcut does not replace this test.

The deterministic seed-33 contract covers:

- ping identity and reset-held status;
- serial Load followed by Peek readback and a byte-enabled Poke;
- unrelated-memory sentinels across writes and rejected requests;
- an overlapping serial Poke rejected with same-sequence BUSY while the active
  Peek transaction and response complete unchanged, followed by recovery;
- resume cache-invalidation ordering, running-state rejection, delayed precise
  halt/cache-maintenance acknowledgement, and halted reset-PC;
- invalid version, command, checksum, alignment, address window, zero and
  oversized length, Load strobes, and Poke strobes;
- missing arbitration grant and request backpressure through bounded timeout
  and transaction abort;
- three-word writes that stage the first word, then suffer a later-word memory
  error, response timeout, or grant loss; each aborts exactly once without a
  commit or target/sentinel change, followed by successful load/readback;
- inter-byte timeout, physical UART framing error, and recovery with a final
  readback.
- `CMD_INPUT=0x20` while running, exact event stability under delayed ready,
  success without halt/cache/arbitration/memory activity, bounded BUSY while
  full, malformed address/count/strobe/data rejection, and recovery.

The `n2d_uart_debug_memory` target connects the actual serial bridge to the
debug memory adapter. Seed 31 injects an error on the second publication after
the first has completed. It proves grant remains requested, no UART response
starts before rollback completion, both words retain their original values,
the response is memory error, and a following load/peek succeeds.

Both target limits are 220,000 system clocks with a 60-second wall timeout.
Generated build logs, result XML, and optional waves stay below
`workdir/cocotb/`. The integrated rollback target does not replace the focused
error-localizing UART target.

## Full-cache maintained Halt

`n2d_halt_sdram` uses the product system, RV32IM core, both caches, retained-owner
arbiter and real SDRAM controller. Its independent Python burst-eight CAS-two
pin model (shared with the controller test) checks commands, timing, masks,
refresh and stored bytes. Ordinary UART-loaded RV32
stores dirty every D-cache line (2,048 in the product four-way geometry, which
the test reads from the fixture's `DCACHE_WAYS`), with every store retirement
checked and no earlier eviction permitted. A public serial Halt must succeed
only after all 16,384 halfword publications; all 32 KiB, including untouched
word lanes, are compared against address-derived expectations. Checks at the first reply
byte prevent a premature ACK from being hidden by later UART serialization.
The reply must start within the 49,938-clock maintained Halt budget (25,362
for two ways) of the
[memory MAS](../memory/MAS.md#maintained-halt-bound).
An old-code negative control must fail specifically for Halt timeout while
retaining the request, eventually completing writeback and emitting no late
success response. Generated evidence records request start, end of wire
request and first reply start separately; none is called internal state-entry
time. The test uses seed82, 500,000 cycles/20 ms and180s wall cap.

`n2d_halt_boundaries` reuses the same public-port fixture for clean and partially
dirty caches, an outstanding CPU data request held across Halt, and stalled or
repeatedly failing maintenance. The fetch-stall case blocks the controller
port on the first line response after the program marker, so the blocked
request is the loop's instruction refill regardless of SDRAM latency. Its
DV-only fault boundary rejects a write
before controller acceptance, with no write side effect; it never forces
cache state or supplies a fake successful maintenance response. Failures must
timeout finitely, keep Peek and Resume closed, and retain dirty data until the
explicitly removed simulated fault permits completion. When the stalled
fault holds an instruction refill, removing it completes the core drain with
no retirement, because a fetched instruction that has not entered execute is
discarded and refetched on Resume. Successful Resume
continues from retained PC/register state without replaying the filling stores.
The target is seed82, 1,500,000 cycles/60 ms and180s wall cap.

These tests establish logical timing/coherence of the real controller, not
physical-board success. Existing UART atomicity/rollback, bulk quarantine,
cache, core and board-pin targets remain required compatibility gates; the
capture owner separately runs production Capture/Client and full Doom on the
final combined source closure before physical recovery is considered.

## Bulk transport

The seed-81 `n2d_uart_bulk` serial-pin target covers 4/32/36-byte boundaries,
two distinct 4096-byte blocks, surrounding sentinels and legacy Ping after
each successful bulk exchange. Per-transfer staging/commit deltas forbid
duplicate writes; full memory equality and unchanged write counts prove reads
are side-effect free. Both reads and writes complete one existing atomic
transaction per eight-word chunk; counting read commits does not permit extra
publication.

The test moves about 16.5 KB through the pins at 1 Mbaud: 4,404,492 cycles
of its 5,000,000-cycle budget. A cocotb memory model samples every clock, so
the test is bound by Python, not by Verilator. On the WSL lab host it ran in
140 s wall time (8 s compile, 131 s simulation, about 34,000 cycles/s) on an
idle host. Under concurrent load it exceeded the previous 180 s bound.
`timeout_seconds` is therefore 600: about four times the idle measurement,
as a safety envelope rather than an acceptance limit. Shortening the test
would drop the two 4096-byte blocks it is required to cover.
`n2d_uart_bulk_negative` ran in 76 s and keeps its 180 s bound.

The byte-layer `n2d_uart_bulk_router` additionally sends all 65535 bytes of
the maximum declared oversized body, tests response-byte stability under
stalls and checks no legacy dispatch. This inexpensive bound check supplements
the real serial-pin negatives rather than replacing their framing/timing.
Its DV-only fixture scales the absolute/gap counters to 70000/1024 cycles:
the full65535-byte body fits, while alternate-cycle drip input times out at the
absolute bound without a gap timeout. Public serial stimulus additionally
pauses a valid body for1ms, beyond the legacy gap, and still verifies all bytes;
truncated bulk input exercises the real default40ms receive gap.

`n2d_uart_bulk_negative` checks embedded valid legacy Halt/Resume bytes in
corrupt, oversized and truncated bodies; invalid ranges, read failures with
zero exposed payload, grant/backpressure timeout, bulk-during-legacy BUSY,
and quarantine with no stray command dispatch. `n2d_uart_bulk_memory` uses
the real debug adapter: inject a late second-chunk publication failure under
variable response delays and refresh-like request stalls, prove the first
32 bytes committed, the current chunk restored, sentinels retained and grant
held until rollback completes. A subsequent Resume is ignored in quarantine.

`n2d_bulk_frame` retains the existing compiled C/input/cache/VGA independent
oracles, then reads the actual full 64000-byte framebuffer and an independently
constructed 1024-byte SDRAM palette fixture in exactly 17 bulk DATA exchanges.
It compares all bytes and the held-Halt state. This raw datapath test is **not**
the firmware READY/accepted-sequence/release/clock-history proof: that
acceptance runs separately on the combined firmware/source closure with the
bulk consumer.

Host tests use an independent stdlib CRC32 reply model, byte-fragmented reads,
sequence wrap, checked-prefix versus uncertain loss, no retries, no partial
snapshot publication, all masked tail sizes, poisoned mismatch handling,
confinement and whole-operation reservation. The deterministic model charges
16 ms per response plus 1 Mbaud wire time; physical throughput is a later gate.

## Streaming load

The seed-125 `n2d_uart_stream` target composes the product `n2d_uart_debug`
at `BAUD=N2D_UART_LOAD_BAUD` (3 Mbaud, 8 1/3 clocks per bit) with the actual
`n2d_debug_memory_adapter` in `src/nand2doom/dv/io/n2d_uart_stream_memory.sv`,
which also exposes the halt acknowledgement and scales the stream bounds to a
4,000-clock frame gap and a 40,000-clock idle session. A Python 16-byte line
model with seeded 4..13-clock response latency backs SDRAM; every untouched
line holds a sentinel. The host side is independent of the RTL: it drives the
serial pin on absolute 333.33 ns bit edges (exact 3 Mbaud, not clock-aligned)
and samples every device bit at its ideal centre and +/-100 ns, all three of
which must agree. Frames are built by the host codec, and malformed frames by
a separate encoder in the test.

The deterministic contract covers:

- session open by Hello with the `N2S1` identity, then a Write before Halt
  answered not-halted with no memory traffic;
- range, alignment, unknown-kind and illegal-length frames answered in order
  with their statuses and no memory traffic;
- three segments (2,500 bytes, 3,075 bytes with a three-byte tail word, and
  1,024 bytes ending exactly at 64 MiB) streamed as one continuous burst of
  frames with a corrupt payload byte (checksum reply), a dropped payload byte
  (checksum reply for that frame, no reply for the next), a corrupt header
  (no reply) and a truncated last frame (no reply after the gap bound);
  replies must arrive in increasing sequence order;
- resend of every unacknowledged frame in pipelined rounds, with an injected
  line-publication error in the first round answered memory status after the
  adapter's rollback, until all frames commit;
- exact stored bytes of every segment, unchanged sentinels around the
  segments and in the tail lane, and no line written outside the segments;
- a chained Digest per segment, each equal to the CRC-32 continuation of the
  model's stored bytes and together equal to the image CRC-32, and a digest
  that detects a byte flipped directly in stored memory;
- End returning the committed-frame count, after which a version-1 Ping
  succeeds at the same rate;
- a host killed after 200 bytes of a Write: after the gap bound, a restarted
  host's End is answered and a Ping succeeds at once; and the same truncation
  with no further host traffic, after which a Ping succeeds once the gap and
  idle bounds have passed, with no memory written by either truncated frame;
- the FT232R's oscillator tolerance: Hello, two back-to-back Writes, a
  Digest and End repeated with the host bit period skewed to +1667 ppm and
  -1667 ppm in both directions, still with the +/-100 ns sampling check.

The bound is 3,000,000 clocks and 900 seconds. The `n2d_de2_115` board target
drives its JP5 UART at exactly 3 Mbaud in absolute time and also streams two
back-to-back Write frames through the board top, checks the chained stored
digest and End, and Peeks the stored tail word. `common_uart_fractional`
separately checks the fractional PHY's edge grid. The host loader's resend
policy is covered by hardware-free unit tests in
`src/nand2doom/tools/tests/test_n2d_uart_stream.py`
([host contract](../../../tools/n2d-uart/SPEC.md#streaming-load)).

```text
python3 tools/build/build.py test n2d_uart_stream --verilator VERILATOR_PATH --seed 125
```

## Unified PS/2 and host input

The `n2d_ps2_keyboard` target serializes Set-2 frames on the asynchronous pins
with a non-harmonic period and uses only the public MMIO interface to observe
events and status. Deterministic seed 34 covers ordinary make/break and
extended make/break sequences, exact FIFO ordering and every count boundary,
overflow/drop-new behavior, response backpressure, receiver disable, FIFO and
diagnostic clear priority, malformed start/parity/stop frames, partial-frame
timeout, a diagnostic clear coincident with stop, a mid-frame control clear,
recovery without ghost timeout/event or stale prefix, and invalid MMIO
accesses. It also covers UART-only injection while physical receive is
disabled, physical-over-UART, UART-over-MMIO, physical-over-MMIO, pop-plus-UART
at full count, CONTROL-over-UART, full UART backpressure, legal INJECT, and
malformed INJECT without event loss or duplicate acceptance. The target is
bounded to 50,000 system clocks with a 60-second wall
timeout. Common synchronizer regression is retained separately.

## JTAG keyboard input

The `n2d_jtag_input` target drives the simulation-only
`src/nand2doom/dv/io/n2d_jtag_input_fixture.sv`, which composes the common
`n2a_jtag_keyboard` with `n2d_ps2_keyboard` exactly as `n2d_system` wires them
and exposes the endpoint's neutral scan ports, the physical PS/2 pins, the
UART input-event port, the MMIO channel and the offer link. The test reuses the
[common endpoint Bench](../../common/jtag/DV.md) on a free-running 25 MHz
clock and observes events only through DATA/STATUS and the endpoint's wire
status. Deterministic seed 128 covers:

- every Doom action translated by the n2d host tool, and text through the
  shared translation, landing as exact make/break events, plus one extended
  break carried by a single command over a seven-bit padded hub scan;
- prefixes taken while the FIFO is full, the completing byte refused without
  setting overflow, and the resubmitted suffix completing the same event after
  a pop;
- a sweep of sixteen alignments of each competing operation (CONTROL,
  physical completion, UART valid, CPU INJECT) against a JTAG offer launched
  with TCK stopped: the competitor always lands, a coincident offer is
  refused, and the host's resubmitted byte follows the competitor;
- concurrent physical, UART, CPU INJECT and JTAG streams with disjoint scan
  codes and a CPU reader: every source's sequence arrives complete, once and in
  order, with no overflow.

A white-box monitor checks every offer against the arbitration rule (prefixes
always taken; a completing byte taken exactly when no higher-priority push owns
the edge and a slot is free) and requires each refusal reason to occur. The
target is bounded to 1,500,000 system clocks with a 300-second wall timeout.
The `n2d_ps2_keyboard` target is unchanged and leaves the scan-inject port
idle. System targets select the idle portable TAP and list
`src/nand2doom/dv/io/n2d_jtag_system_lint.v`, whose only waivers are the
endpoint's two reset synchronizers (`SYNCASYNCNET` on `u_sys_reset` and
`u_scan_reset` stages, each asserting asynchronously and releasing in its own
domain); `test_quartus` lints the Intel TAP against the common
`sld_virtual_jtag` port stub. The host tool is
covered hardware-free by `src/nand2doom/tools/tests/test_n2d_jtag_keyboard.py`.

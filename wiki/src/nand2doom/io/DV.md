# nand2doom I/O design-verification plan

## UART debug bridge

The [host-tool verification contract](../../../tools/n2d-uart/SPEC.md#verification-and-reference-inspection)
adds hardware-free byte-transport and manifest tests without replacing either
serial-pin target below. Host-only implementation changes run those two focused
targets for codec compatibility; they do not claim physical acceptance.

The `n2d_uart_debug` target runs
`src/nand2doom/dv/io/test_n2d_uart_debug.py` through Verilator and cocotb at
25 MHz against the flat-pin fixture `n2d_uart_debug_pins`, which preserves the
former scalar pin names around the port-group product module. The Python codec in `n2d_uart_debug_host.py` is an independent wire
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
arbiter and real SDRAM controller. Its independent Python CAS-two pin BFM
checks commands, masks, refresh and stored bytes. Ordinary UART-loaded RV32
stores dirty all 1,024 cache lines, with every store retirement checked and
no earlier eviction permitted. A public serial Halt must succeed only after
all 8,192 halfword publications; all 16 KiB, including untouched word lanes,
are compared against address-derived expectations. Checks at the first reply
byte prevent a premature ACK from being hidden by later UART serialization.
An old-code negative control must fail specifically for Halt timeout while
retaining the request, eventually completing writeback and emitting no late
success response. Generated evidence records request start, end of wire
request and first reply start separately; none is called internal state-entry
time. The test uses seed82, 500,000 cycles/20 ms and180s wall cap.

`n2d_halt_boundaries` reuses the same public-port fixture for clean and partially
dirty caches, an outstanding CPU data request held across Halt, and stalled or
repeatedly failing maintenance. Its DV-only fault boundary rejects a write
before controller acceptance, with no write side effect; it never forces
cache state or supplies a fake successful maintenance response. Failures must
timeout finitely, keep Peek and Resume closed, and retain dirty data until the
explicitly removed simulated fault permits completion. Successful Resume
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
the firmware READY/accepted-sequence/release/clock-history proof: issue #68's
separate combined-source integration must run that unchanged acceptance with
the adopted bulk consumer and exact firmware/source closure.

Host tests use an independent stdlib CRC32 reply model, byte-fragmented reads,
sequence wrap, checked-prefix versus uncertain loss, no retries, no partial
snapshot publication, all masked tail sizes, poisoned mismatch handling,
confinement and whole-operation reservation. The deterministic model charges
16 ms per response plus 1 Mbaud wire time; physical throughput is a later gate.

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

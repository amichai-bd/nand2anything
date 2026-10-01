# DE10-Lite memory and boot microarchitecture

> **Retained board page (#73 cacheless implementation): historical, verification-only (#102).** The canonical DE10-Lite board composition of the single `n2l_` implementation is owned by [`platform/HAS.md`](../platform/HAS.md), [`platform/MAS.md`](../platform/MAS.md) and [`platform/DV.md`](../platform/DV.md); the contracts below are kept for the retained oracles under `src/nand2linux/dv/retained/` and their obligation rows in `src/nand2linux/cfg/consolidation_map.json`. No native or physical acceptance of the canonical board is implied here.

## Composition and reuse audit

Reuse common reset synchronizer, CDC and compatible UART byte PHY contracts.
Common synchronous RAM provides local storage where its one-port contract
fits. Doom's controller accepts 128-bit lines but uses eight BL1 operations
and a different clock/capture convention; it is not the BL8/180-degree
controller required here and remains unchanged. The Linux controller adapts
the pinned donor BL8 sequencer, retains the transitive MIT notice, and exposes
separate DQ input/output/enable at the synthesizable controller boundary.
Only the board PHY owns tri-state DQ and clock pins.

The donor n2l_mem_ctrl is omitted: its cache fill/data/fetch channels and
posted merging write buffer are unnecessary for this blocking profile.
A new project-owned arbiter captures one I or D transaction, saves its owner,
address, write data and mask, holds requests stable through refresh, and
registers the selected response word. D wins simultaneous idle arbitration;
an already selected I request completes before D. Identical consecutive
stores are distinct accepted transactions, never deduplicated by payload.

## Variable latency integration

The existing SoC ties memory ready high and assumes combinational fetch plus
registered one-cycle data. The board profile must replace these assumptions.
Instruction responses are address-bound registers, consumed once; redirects
must discard stale pending fetches without misrouting their eventual response.
Data responses remain stable until the pipeline consumes them. Halt cannot
acknowledge while a captured write or response remains unconsumed. Reset
cancels ownership and any later completion from that reset epoch.

Fetch cancellation is an explicit CPU redirect/debug-PC-reset pulse propagated
through the SoC to the adapter, not inferred solely from an address change.
This also covers a redirect/refetch to the same physical address. Cancellation
suppresses ready/accept on that edge, marks an outstanding I transaction for
discard, and drains its backend completion without presenting it to the CPU.
A completed I response is discarded immediately. No new I request is accepted
until the old slot has drained; the D slot and accepted stores are unaffected.

Audit found that existing atomic READ/MODIFY and MMU PTE sequencers advance
on fixed cycles even when the main pipeline is held. The cache-oriented PTE
retry relies on retained lines and a bounded retry count. A single-word
blocking adapter cannot satisfy that by replay alone. Integration therefore
requires explicit functional wait handling for these sequencers, retaining
the fixed-memory behavior when no wait is asserted. No cache subsystem or
timing-motivated donor CPU overwrite is authorized by this choice.

Responses cross registered boundaries: SDRAM burst capture, transaction-owned
word selection, then architectural response consumption. A live DQ/line-select
path must not feed a same-cycle AMO store or next-level PTE request. Writes
complete only after device recovery/precharge, and the adapter records their
completion before permitting halt or a later conflicting access.

## Timing disposition

Donor cached a0e2547 failed 25 MHz by 21.338 ns (16.3 MHz). Its 200 worst
endpoints were D-cache TQ merge buffers. Those tags, way muxes, TQ endpoints
and write-buffer forwarding are absent here. AMO arithmetic, PTE address
formation, load-use forwarding, branch redirect and high-fanout hold logic
remain and require actual destination STA. The donor P1 atomic capture and
cache compare changes at the selected pin have Verilator evidence only;
19–22 MHz is an estimate. P2 walker/P3 load-use changes are unimplemented
proposals, not imported fixes. No donor timing number proves this profile.

Destination 93296ba fits but fails 25 MHz setup by 15.088 ns, with the measured
decode-to-data-TLB path and reported Fmax18.15 MHz. The owner explicitly
authorized the 12.5 MHz Linux board exception on 2026-09-18 in issues73/85.
No CPU retiming or cache change follows from this choice. Fresh destination
fit and all-corner internal/SDRAM setup/hold, clock uncertainty and routed pad
clock checks remain required; neither the exception nor a donor result waives
timing, ignored constraints or the SDRAM fabric-clock route concern.

The board PLL divides the 50 MHz reference by four for both SoC and SDRAM;
SDRAM is shifted40000 ps. No pixel-clock implementation belongs to issue73.
Refresh scheduling retains conservative2/2/3/2/2-cycle minima. At age62 the
controller refuses another request; at most one BL8 transaction is active.
The acceptance-to-refresh path is bounded conservatively by24 clocks including
ACTIVATE/wait, the longest burst/recovery, PRECHARGE/wait, completion and idle
arbitration. The35-clock margin to deadline97 therefore covers this service
bound. Pin DV exercises contention near the threshold and checks every refresh
gap; native timing must separately meet the unchanged nanosecond pad delays.

### Blocking handshake cycles

In blocking mode, the memory adapter captures an issued Q103H request on an
unheld edge. It asserts a registered pending level on the following cycle,
which holds Q104H and the atomic/MMU sequencers. Request-valid may remain
high; only `valid && !backend_wait` is an acceptance. Backend wait depends
on registered ownership/completion, never on combinational request-valid.
The adapter registers response data and completion before dropping wait.
The release edge consumes that response and may accept a new request,
including an identical consecutive store. Store completion uses the same
handshake and keeps atomic DONE and halt acknowledgement blocked until drain.

While waiting, atomic READ/MODIFY side effects are disabled, but reservation
clear remains active. MMU state and PTE outcome/fill enables hold; flush and
fetch kill still cancel the walk. The backend drains a canceled physical
request; its response cannot fill a canceled walk. Reset clears all pending
ownership; the backend must reset together or discard old-epoch completions.
The legacy PTE retry remains unchanged when blocking wait is inactive.

Each captured I/D request must reach backend completion within 8192 clocks,
including the 2500-clock SDRAM initialization and the other port's single
outstanding transaction. Simulation asserts this progress bound per slot.
Completed responses held for a stopped consumer have no consumption deadline.

## Boot map and serial protocol

The board-only decode adds 16 KiB read-only ROM at 0x00010000 and 16 KiB
writable boot workspace at 0x00020000. Reset PC is 0x00010000; stack starts
at 0x00024000. These ranges do not alias the 64 MiB SDRAM aperture. The fixed
simulation profile retains its original decode. ROM instruction/data reads
are synchronous: `n2l_board_memory` composes the common `n2a_rom`
(4096 x 32, address `request_address[13:2]`) named by the top-level
`BOOT_FILE` parameter of `n2l_de10_lite`. The ROM reads the live request
address: the edge that accepts a local request (E1) also presents that
address to the ROM, `LOCAL_READ` latches the ROM word at E2, `LOCAL_DONE`
advances to `DONE` at E3, and `DONE` raises the one-cycle `response_valid`
at E4 with the latched word. Four common byte RAM lanes implement the
workspace. Both
respond independently of SDRAM initialization. The backend serializes local
and SDRAM requests and returns a registered completion for each accepted word.

Loader protocol is N2A1, little endian, 8N1. P returns ACK (0x06) followed by
N2A1 and begins a new session only after error drain has observed a quiet
interval. B takes a u16 divisor (108 or 25 only), ACKs/drains at the old baud,
then changes rate. W takes address:u32, length:u32, bytes, IEEE CRC32:u32;
Z takes address/length; R takes address/length and returns ACK, raw bytes and
CRC32. W/Z/R chunks are nonempty, 4-byte aligned and at most 256 bytes. Only
[0x80200000,0x84000000) is loadable; no arithmetic wrap or local boot workspace
access is accepted. W/Z invalidate all prior verification certificates.
V takes address/length/CRC and verifies the whole firmware, kernel or DTB
region against bytes read from memory; it certificates that exact extent.
G takes entry and DTB addresses, requires verified firmware and DTB extents,
requires entry at the firmware base and DTB at the configured base, ACKs and
drains the transmitter, then jumps with a0=0/a1=DTB. Kernel verification is
required for Linux host plans; the original small-payload DV handoff may use
firmware and DTB alone. No write may follow V without invalidating G.

Errors reply NAK (0x15) plus a reason and poison G. The parser drains until a
one-second quiet interval rather than interpreting a rejected payload as
commands; P then resets certificates/poison. Each byte/TX/drain wait is bounded
by one second of the selected 12.5 MHz cycle counter. DV may compile an explicitly
recorded shorter timeout to exercise truncation within focused bounds; its
ROM hash is distinct from production. Firmware faults poison and park.

RX overrun is sticky in software across command, response and drain boundaries.
Every observed LSR.OE immediately poisons the session and invalidates both
certificates, including while transmitting R or computing V. Dispatch never
clears OE. Bounded quiet recovery alone clears transport error bookkeeping;
it leaves poison set. A clean P exchange starts a new session with no
certificates. Data or newly observed OE restarts the recovery quiet interval.
An R response already in progress finishes its bounded frame before recovery;
no NAK is inserted into binary reply data and no queued command is dispatched.

V checks status after its memory CRC before installing a certificate. All
reply completions poll status through physical drain. G checks status once more
after drain immediately before committing the jump; this cannot predict bytes
arriving after that final observation. B checks status before ACK and after
old-rate drain. A post-ACK B fault poisons and parks at the old divisor because
host/target baud agreement is uncertain; reset requires separate authorization.
The host probes P at the requested baud after B and its drain delay, before any
memory command. B ACK alone does not establish a usable session. A failed probe
aborts without retry, alternate-rate guessing or automatic reset.

The board UART uses one SoC clock per divisor unit (prescale 1), so the Linux
16550 DT clock-frequency is 200000000 (16 times 12.5 MHz), while its CLINT
timebase is 12500000. This is the standard 16550 divisor convention,
not a 200 MHz FPGA clock. The fixed simulation profile keeps prescale 16 and
its existing DT. Board firmware and board DT are separately generated inputs.

The board-generated DT describes SDRAM only as Linux memory. ROM
`[0x00010000,0x00014000)` and workspace `[0x00020000,0x00024000)` lie outside
that range and require no `reserved-memory` subtraction from SDRAM. Board
generation omits the flat template's `bootrom@80000000`/4 KiB reservation;
the original flat template retains it for its RAM-resident reset stub. This is
a profile-specific map correction, not evidence that the old label caused a
boot failure. OpenSBI's firmware reservation/fixup remains its own boot step.
The manifest records both local boot ranges and the generated Linux memory
range; board model/timebase/UART values come from the board configuration.
Generation rejects changed or additional flat reservation content, so a future
reserved child cannot disappear silently from the board projection.

Error drain has a two-second total bound. If no one-second quiet interval
occurs within it, the loader parks and requires an explicitly scheduled reset;
the host must not retry against an uncertain parser state. G also checks DTB
magic and declared total size against its verified extent.

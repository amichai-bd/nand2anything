# nand2linux platform high-level architecture (DE2-115)

The controlling #362 target is CPU/cache/TQ25, MC/owner50 and controller/IO100.
The [MC50 feasibility contract](../platform/memory-clock-domain.md#mc50-feasibility)
separately qualifies the primary-reference MC clock/reset and both boundaries;
MC100 development evidence does not establish this target.
This page owns the architecture of the one canonical `n2l_` implementation.
Its source reference is owner-authored Linux baseline commit
`45c50549943d6bebe51b252e7c2bd29fd5ade04c`, which supplies the CPU, MMU/TLB,
instruction and data caches, memory controller, SDRAM, N2L1 boot ROM, VGA and
Linux console driver together. The reference
`9b6eb19b5a45eb863988929bb55b979b7e15dca8` is an audit comparison, not a
selected implementation. Destination builds and behavior/timing review are
required; reference physical success is not destination evidence.

The product RTL is the single `n2l_` implementation
under `src/nand2linux/rtl/{core,ls,other}/` (CPU, MMU/TLB, I/D caches,
`n2l_mem_ctrl`/`n2l_sdram_ctrl`, boot ROM, UART, CLINT/PLIC, VGA, `n2l_soc`,
board top `n2l_de2_115`), with board constraints under `src/nand2linux/fpga/`
and software under `src/nand2linux/sw/`. The [layout map](../rtl-layout.md)
records the groups and exact source identities.

**Board (owner decision):** nand2linux supports the Terasic
[DE2-115](../fpga/DE2-115.md) only. The DE10-Lite is not a nand2linux target:
its capacity and utilization are already exhausted, and the planned
nand2linux logic will not fit it
([project architecture](../../../project/architecture.md#nand2linux-board)).

The source composition keeps the CPU, caches/TQs, MMU/TLB and peripherals
at 25 MHz. The MC (queues, write buffer, arbitration and late records), boot
owner mux, x32 SDRAM controller and IO run at 100 MHz. The synchronous 4:1
boundary is at cache/TQ-to-MC, as specified by the
[memory-clock contract](memory-clock-domain.md#crossing-rules).
Pixel/DAC
remain 25 MHz. Exact-source synthesis/timing and board qualification remain
separate from this source contract and are recorded in
[performance history](../../../perf-history/README.md).

The software-visible timebase remains 12.5 MHz: board `CLK_SCALE=2`
retains UART baud, CLINT time and boot-DMA limits. The PLL controller clock
is exactly four times the CPU clock with aligned rising edges; its device
clock has the same frequency at nominal -3000 ps. The
[MAS](MAS.md#100-mhz-controller-side-crossing) owns the cache crossing, boot-DMA registered mailbox,
I/O capture and reset timing. The board enables caches, SDRAM and the boot
ROM and ties off external DV host inputs. The SoC has no selectable flat-RAM
or packet-host implementation; see [composition](MAS.md#canonical-composition).
Font preload,
N2L2 and cache performance comparisons are not dependencies.

The receive-only PS/2 keyboard window is owned by
the [input HAS](../input/HAS.md): `0x2000_0000/0x100`, word-only accesses
faulting precisely before issue, PLIC source 2, the on-board PS/2 connector,
receiver timeout 200 us (5000 clocks at the DE2-115's 25 MHz), host port
ERROR, and a
receive-only Set 2 Linux driver. The memory map assigns
`0x2000_0100/0x100` to the integrated warm-reset supervisor;
the [reset HAS](../reset/HAS.md) owns its decoded register contract and
pending composed/physical acceptance.

The display is the reference VGA and matching VT driver. The text-only
measurement uses actual command roundtrips, the actual 80x30 text-memory values
as an ASCII grid and one authorized webcam still. Font-memory
readout, pixel reconstruction and a new capture kernel are not prerequisites
for this text-only measurement. A sequential text read is not an atomic raster
snapshot. The display has no snapshot ABI.
The [measurement contract](MAS.md#text-memory-measurement) owns evidence and limits.

See [module contracts](MAS.md) and [verification sequence](DV.md).

Warm reset is specified in the [reset block](../reset/HAS.md): `n2l_soc`
instantiates the supervisor `n2l_warm_reset` on the `N2L_N2L_WARM_RESET` bus window (map region `n2l_warm_reset`)
(0x2000_0100, 256 B; the map region and package constants are owned by the
memory map), splits the reset tree (`rst_func = rst || rst_warm`
for everything except the supervisor and the SDRAM command engine, which parks
and re-initialises on the atomic commit) and exports `rst_func`, `warm_busy`,
`warm_failed` and `platform_ready`. RAM and dirty cache contents are not
preserved. Scoped Verilator evidence covers the ROM restart and response/refresh
consumer scenarios; it does not establish physical board reset. The reset
verification contract is owned by [reset DV](../reset/DV.md); physical
reset acceptance is not established.

## Reservation and unsupported host RAM writes

The single hart reserves one translated physical word on `lr.w`; a new LR
replaces the prior reservation. `sc.w` consumes the reservation on either
outcome. A completed AMO, an issued ordinary hart store, trap/mret redirect,
cold reset or functional warm reset clears it. Debug halt/resume and host
reads do not clear it. The [MAS](MAS.md#reservation-and-host-boundary) owns
the simultaneous-update priority.

Host keyboard bytes enter the existing PS/2 FIFO through the independent
[JTAG endpoint](../input/HAS.md#jtag-keyboard-wire-contract). Physical PS/2 has
priority; FIFO, MMIO and PLIC source 2 are shared. Both endpoint domains reset
with `rst_func_i`, so cold and warm resets share the keyboard FIFO epoch. The
UART bridge rejects keyboard opcode 0x20 and has no injection wiring.

The [UART host bridge](../hostbridge/HAS.md) inside `n2l_soc` drives
this host port for its VGA-text reads and its shared-window and
mailbox reads and writes whenever it has a request; the external
`host_mem_req` input keeps the port otherwise and every board/DV use leaves it
idle while the bridge works. VGA requests wait for `host_mem_req_ready`: core
VGA accesses and held core VGA responses take priority. Only an admitted
request may complete or affect memory; its producer retains address/control
until acceptance. The bridge adds no RAM writer: the shared host
window `n2l_hostwin` (`0x2001_0000`, 64 KiB on-chip, read/write from both sides) and the
mailbox `n2l_mailbox` (`0x2000_0200`, PLIC source 3) are device windows like
the VGA RAM, decoded by `n2l_bus` for the core and the host.

The external host RAM interface is read-only through the cache adapter.
Every host RAM WRITE returns ERROR, including zero and partial byte masks,
without a memory write or reservation change. Supported MMIO access is
separate. There is no external maintenance/coherent writer and
no multi-hart coherence promise. DV image loading is a separate reset-epoch
model operation, not a host RAM write while a reservation is live.

## UART receive diagnostics

The 16550 at `0x10000000` retains its standard byte registers at offsets
`+0..+7`. Two 32-bit read-only words in the same existing MMIO window expose
non-clearing error history: `+8` has the PHY framing-error count in bits
`15:0` and 16550 RX FIFO drop count in bits `31:16`; `+12` has the
console-mux RX queue drop count in bits `15:0` and zero in bits `31:16`.
All three are 16-bit modulo counters reset by the board functional reset;
a delta is unambiguous only when fewer than 65,536 events occur between
samples. The PHY counter includes a rejected false start or bad stop bit;
FIFO and mux counters count lost bytes at their respective queues. Their
reads and ignored writes neither pop RBR nor clear the standard LSR.OE bit.
The mux loss count matters because a byte can be dropped before reaching the
16550 FIFO. Simulation-only SoC consumers tie off the external PHY count.
No physical qualification of these registers has been claimed.

## UART rate policy

The production DMA image (`BOOT_DMA_ENABLE=1`, selected by
[`console_dma.json`](../../../../src/nand2linux/cfg/console_dma.json)) is
2 Mbaud-only. Cold-boot identification and control, the image transfer, the
Linux console, the host bridge and warm-reset re-arm all run at exact 2 Mbaud;
no 500 kbaud phase exists in that path. A host at any other rate drives the
loader into a sticky fault (see the control exchange below).

### N2L1 UART-loader and PMON UART build policy

The N2L1 UART-loader ROM reset/banner, monitor and base board DTS select 500000
baud. The 200 MHz 16550 reference gives divisor 25, hence
25 clocks per bit in 12.5 MHz units (50 at the DE2-115's 25 MHz, prescale 2). OpenSBI reads
`current-speed` from the DTB; Linux uses `stdout-path` and serial bootargs;
the boot PTY and relay preserve termios. The
[boot build policy](../../../tools/n2l-boot/SPEC.md#uart-build-policy) owns
qualification. Reset never selects a
fallback rate. This source contract does not replace recorded physical
results or qualify a newly compiled image. These UART-loader images are selected
only explicitly (`--baud 500000` or `115200`).

### Exact 2 Mbaud mode and DTB

The board RTL has an explicit divisor-6 exact-average 2 Mbaud timing mode:
at the DE2-115's 25 MHz, bit periods of 12 and 13 clocks average 12.5
clocks (500 ns); at the 12.5 MHz simulation timebase (`CLK_SCALE` 1), 6, 6, 6
and 7 clocks average 6.25. The 16550 and the runtime and boot PHYs share it.

[`nand2linux_2m.dts`](../../../../src/nand2linux/sw/platform/nand2linux_2m.dts)
includes the 500 kbaud base tree and overrides only `current-speed`,
`stdout-path`, and the serial console boot argument to 2000000. The 8250
divisor-6 register setting selects the board's exact-average 2 Mbaud PHY mode;
the nominal 200 MHz reference divided by 16 and 6 is not the physical rate
in that mode. The production DMA profile binds this DTB. Its source and
simulator check do not qualify OpenSBI, Linux, or the board.

## Boot-DMA manifest frame (version 1)

This is the version-1 hardware-loader wire contract. The
`BOOT_DMA_ENABLE=1` board generate implements it, and the production DMA
image accepts it in place of the N2L1 ROM command path. The hardware loader
identifies and hands off at exact 2 Mbaud; the boot PHY has no other rate.
The manifest, write, status, verification, diagnostic readout and release
frames are defined below. This contract does not by itself establish
physical qualification.

The first control exchange is byte-oriented and separate from the CRC-framed
image commands. Every byte is exact 2000000 baud from cold reset. The host
sets its port to 2000000 once, before `I`, and never changes it. Hardware
answers `I` with the exact eight bytes `N2DMA\x01\x02\n` (version 1, two
receive credits). After receiving all eight bytes, the host sends ASCII `B`;
hardware answers ASCII `b`. `B` hands the link to the DMA engine; it does
not change rate. The FPGA waits for that byte's stop bit and FIFO to drain,
an idle RX shifter, and 20 us of quiet (four characters: 250 clocks at
12.5 MHz, 500 at 25 MHz) before the engine owns the link.

The host adds its own quiet guard of at least 20 ms, measured from the
receipt of the last byte, after the complete hello and before `B`, and
after `b` and before `M`. It writes nothing during either window and keeps
reading. Any byte received in the window is logged and ends the transaction
before the next write (reset and reidentify). A host that cannot hold the
guard inside its transaction deadline fails before writing. This is a host
minimum only; the FPGA contract above is unchanged. 20 ms exceeds the 16 ms
FTDI latency timer of the qualified cold loads. No backend or latency setting
can therefore shorten the gaps below those loads' gaps. The two guards cost
40 ms per load.

`I` can be repeated after its prior reply
drains; an uncertain `B`, unexpected byte, pre-handoff UART error, or a byte
sent at any other rate (for example a host left at 500 kbaud) leaves the
handoff in sticky `FAILED` with no reply and no engine release. There is no
silent rate fallback. Recovery is a cold reset, which on the board is a
remote SOF reprogram (the console's USB-Blaster `pipeline.program`); no KEY0
or power cycle is needed. This exchange is implemented in
`n2l_boot_uart_handoff`.

The manifest is exactly 86 bytes, in this order. Every multibyte integer is
little-endian. CRC128-N2P values use the byte order specified in the
[playground digest contract](../../nand2playground/dma/HAS.md#stored-image-verification-and-recovery-policy).

| Byte offset | Field | Bytes |
| --- | --- | ---: |
| 0 | Opcode `M` | 1 |
| 1 | Format version `1` | 1 |
| 2, 6, 10 | Firmware base, declared byte length, expected CRC128 | 4, 4, 16 |
| 26, 30, 34 | Kernel base, declared byte length, expected CRC128 | 4, 4, 16 |
| 50, 54, 58 | DTB base, declared byte length, expected CRC128 | 4, 4, 16 |
| 74, 78 | Firmware entry, DTB pointer | 4, 4 |
| 82 | IEEE CRC32 of bytes 0–81, initial `0xffffffff`, final complement | 4 |

The hardware decoder emits the fields only after all 86 bytes arrive and the
CRC and version pass. A bounded interbyte timeout or UART error faults this
control frame. The epoch tracker then validates the pinned bases, window
capacities, entry and DTB pointer before allocating a generation. The fixed
windows are the canonical
[memory-map regions](../../../../src/nand2linux/cfg/memory_map.yaml):
firmware `0x80200000` (2 MiB), kernel `0x80400000` (32 MiB) and DTB
`0x83ff0000` (64 KiB). Each length is nonzero and at most its window, the
entry is the firmware base and the DTB pointer is the DTB base, so declared
ranges cannot overlap, leave RAM or wrap.

The `M` opcode byte deactivates any prior manifest and its verification
before the rest of the frame arrives. A complete bad-CRC, wrong-version or
layout-rejected frame therefore leaves **no** active manifest: it receives
`m` status 0, and no `W`, `Q`, `V`, `R` or `G` is accepted until a later
`M` succeeds. A replacement attempt never restores the earlier image. The
host must not infer acceptance from transmission; the reply must name the
allocated nonzero generation.

Generations are allocated sequentially from 1 after each cold reset or warm
re-arm and never wrap. Once generation `0xffffffff` has been allocated, a
further `M` is not admitted: it faults the boot epoch with no successful `m`, and only a
cold reset (which restarts allocation at 1) recovers.

### Manifest, write and recovery frames

These are the version-1 frames. Each frame ends with a little-endian IEEE
CRC32 (reflected, initial `0xffffffff`, final complement) over every
preceding byte, including its opcode. Fixed-size replies make lost or
corrupt bytes detectable. A UART framing error or an unparseable frame makes
the loader fault and requires reset/reidentification; a CRC does not
authenticate data.

| Direction | Frame before CRC32 | Total bytes | Meaning |
| --- | --- | ---: | --- |
| Device to host | `m status:u8 generation:u32 credits:u8` | 11 | Reply to `M`; status 1 allocates a nonzero generation, status 0 rejects and reports generation 0. Credits is 2 only on success, otherwise 0. |
| Host to device | `W role:u8 sequence:u16 generation:u32 offset:u32 length:u16 reserved:u16 payload:length` | `20 + length` | One chunk write. The 16-byte header occupies bytes 0 (`W`), 1 (role: 0 firmware, 1 kernel, 2 DTB), 2–3, 4–7, 8–11, 12–13 and 14–15 (reserved, zero). `length` is 1..4096 and `payload` is exactly that many bytes. The trailing CRC32 covers header and payload. The effective SDRAM address is the role base plus `offset`. |
| Device to host | `a generation:u32 sequence:u16 status:u8 credit_return:u8` | 13 | Reply to one `W`; status 1 follows completed SDRAM stores and idle controller, status 0 is a prewrite rejection. One logical send credit returns after the complete reply transmits. |
| Host to device | `Q generation:u32` | 9 | Ask for the committed cursor of that generation after the host stops transmitting writes. |
| Device to host | `q generation:u32 next_sequence:u32 next_role:u8 next_offset:u32 credits:u8` | 19 | Ordered status after all accepted writes and earlier replies drain. `next_sequence` is 0..65536, the first uncommitted sequence; role 3 means all three ranges complete. Credits is 2 because the two receive slots are free. |
| Host to device | `V generation:u32` | 9 | Request one complete backing-SDRAM verification after all declared chunks commit. |
| Device to host | `v generation:u32 status:u8 firmware_crc128 kernel_crc128 dtb_crc128 write_wait_cycles:u32 scan_wait_cycles:u32 scan_cycles:u32` | 70 | Report the three actual stored-SDRAM digests in manifest order. Status 1 means all three matched and the unchanged epoch is verified; status 0 means a digest mismatch. The counters are 12.5 MHz cycles: write and scan waits accumulate since cold reset while waiting for SDRAM request admission or read response; scan cycles count this scan from admitted start to result. Counters wrap modulo 2^32 and are diagnostic, never part of release authorization. |
| Host to device | `R generation:u32 role:u8 offset:u32 length:u16` | 16 | Optional read of 1..4096 declared bytes. Role is 0 firmware, 1 kernel or 2 DTB; the interval must remain inside that manifest role. |
| Device to host | `r generation:u32 role:u8 offset:u32 length:u16 data:length` | `16 + length` | Exact backing-SDRAM bytes from the requested interval, including unaligned first and last lines. The trailing CRC32 covers header and data. |
| Host to device | `G generation:u32` | 9 | Request the final boot handoff for the verified generation; no host entry or DTB override exists. |
| Device to host | `g generation:u32 status:u8` | 10 | Status 1 authorizes the host to send the commit token after this entire frame drains; any failed admission faults the boot epoch and cannot return success. |
| Host to device | `C generation:u32` | 9 | One final commit token after a successful `g`; it receives no reply and cannot be retried after an uncertain transmission. |

The `a` reply's `credit_return` is exactly 1. The two logical send credits
cannot exceed the two physical receive slots, and a host `W` without a
logical credit faults the epoch even if a previously used slot is now free.
A `W` names the next chunk of the pinned manifest in firmware, kernel, DTB
order: 4 KiB-aligned offsets, full 4096-byte chunks except an exact short
tail. Sequence starts at 0 in each generation and increases by one per
chunk across all three roles without wrap; `65535` is the last legal
sequence, and a new generation is required beyond it. The header is checked
with 33-bit address/end arithmetic before any SDRAM store. A bounded-length
frame with a bad role, sequence (including one after `65535`), generation,
offset, chunk size, nonzero reserved field or CRC is drained and NAKed
(`a` status 0) and stays uncommitted. The exception is a `W` whose sequence
equals that of the other in-flight frame, whose `a` reply is still pending:
it faults the epoch instead of receiving a NAK. A length
of 0 or above 4096, or a truncated frame, cannot be resynchronized and faults
the epoch. `a` replies are ordered by
sequence even when two frames are in flight; a complete prewrite rejection
does not advance the committed cursor. A generation mismatch in `Q` receives
no status cursor that the host may trust; the host resets and reidentifies.
`Q` is accepted only between complete frames, after the host has stopped
sending `W`. It waits for both receive slots, the writer and previous replies
to drain before taking one cursor snapshot. The wait has a finite timeout;
a write that may have partially reached SDRAM faults the epoch and produces
no success status. The response's role and offset name the first uncommitted
chunk in the pinned manifest and must match the host's own chunk map.

If the host loses an `a` reply, it does not replay that write. It first reads
and validates `q`: every sequence below `next_sequence` committed, while a
sequence at or above it is safe to retry only when the healthy `q` snapshot
proves all earlier accepted writes drained. A failed or missing `q`, wrong
generation, impossible cursor, or disagreeing role/offset requires reset and
reidentification. The status query does not repair a UART framing fault or
an uncertain partial SDRAM write.

`V` waits for both logical credits, all prior replies and writes, the SDRAM
controller and UART receive path to drain. It then scans the complete pinned
manifest ranges through SDRAM read responses. The `v` reply is emitted only
after the scan completes; its digests are little-endian CRC128-N2P values
computed from stored bytes. The hardware retains verified state only if all
three digests match in the same generation and no later mutation or fault
occurs. A missing `v`, wrong generation, CRC failure, scan fault or UART error
cannot authorize CPU release. A mismatch reports the actual digests for
diagnosis but leaves release forbidden; a new manifest epoch and full rescan
are required after repair. The TX path must drain the final `v` stop bit
before a later handoff command can be admitted.

`R` is accepted only after a valid manifest and complete draining of earlier
writes and replies. It reads the existing 16-byte SDRAM lines through the DMA
mux, buffers one line, and streams at most 4 KiB back with CRC32. It leaves the
verified epoch unchanged. A malformed request, SDRAM wait timeout, UART fault
or extra byte faults the epoch; a diagnostic read never substitutes for `V`.
At 12.5 MHz a 2 Mbaud 8N1 byte spans 62.5 SoC cycles (125 at 25 MHz). Product
receive gaps allow at least one whole second on the board (the engine's
`CLK_SCALE` scales every limit); the short fixture limits are simulation-only.

### Verified CPU release

The boot DMA parser accepts `G` only after a successful `v` has fully drained,
the same manifest generation remains verified, both receive credits are free,
all SDRAM writes and responses are drained, and the controller is idle. A
malformed or stale `G` faults the epoch. The device transmits one successful
`g` at exact 2 Mbaud while it still owns the UART; the host waits for its
complete CRC-checked reply before sending exactly one `C` for that generation.
There is no host-supplied entry or DTB address in either command. An absent,
duplicate, malformed or stale `C` cannot release the CPU. If the host cannot
prove whether `C` was delivered, it resets and reidentifies instead of
replaying it.

After `C`, hardware requires an empty receive path, idle RX shifter, fully
drained TX FIFO and stop bit, no SDRAM request or response, an idle SDRAM
controller and a continuous quiet interval longer than one 2 Mbaud 8N1
character (at least 80 SoC clocks). Any byte, UART error, memory mutation,
lost verification or reset before transfer cancels release and faults the
epoch. Only then does hardware assert `verified_release` to the SDRAM owner
mux and latch a boot record, stable for that CPU epoch, containing the verified
generation, manifest-pinned firmware entry and DTB pointer. The CPU UART
starts empty after ownership transfer. A new cold reset invalidates the record
and returns SDRAM/UART ownership to DMA. In DMA-enabled mode, an accepted
warm-reset request may return ownership only after the existing supervisor
halts all producers, drains CPU/cache traffic and commits a safe SDRAM reset.
Its functional reset invalidates the boot record and verified image epoch,
holds the CPU, and re-arms the boot UART at exact 2 Mbaud, so the host keeps
its 2 Mbaud rate across the reset. A new identification, manifest, stored
SDRAM verification and release exchange are required before CPU execution.
Failed quiescence or reinitialization never grants DMA ownership or CPU release.
If readiness times out after the safe reset, the sticky supervisor fault also
blocks a later verified-release pulse even if SDRAM readiness recovers. Only a
cold reset clears that fault.
The non-DMA profile retains its existing warm CPU restart.

In DMA mode the boot ROM's final 16-byte line at `0x80000ff0` exposes four
little-endian words: status (`0x3244324e` when valid, `0x3144324e` while
pending), nonzero generation, firmware entry and DTB pointer. The first four
ROM lines instead contain the short machine-mode stub from
`src/nand2linux/sw/firmware/boot_dma_start.S`. It checks status and
generation, loads the two hardware addresses, executes `fence` and
`fence.i`, sets `a0=mhartid`, and jumps to the entry. A bad record loops at
the ROM park instruction. The ordinary N2L1 reset path is selected only when
DMA boot mode is disabled.

In verified-DMA mode, the reset ROM reads that record and uses its existing
fence/`fence.i` jump stub with the record's entry and DTB. An absent or invalid
record parks the ROM; it cannot enter N2L1 command dispatch or accept an N2L1
`G`. N2L1 UART-loader mode is a separate build/profile selection. The
production DMA image implements this release and ROM path.

## Performance counters

The [PMON contract](../pmon/HAS.md), [implementation](../pmon/MAS.md) and
[verification plan](../pmon/DV.md) own standard programmable counter behavior.

## CPU pipeline and cache-array service

The CPU registers Fetch Q100, Decode Q101, Execute Q102, memory/tag Q103,
memory/data Q104 and architectural Writeback Q105. A ready buffer hit delivers
one instruction from Fetch to Decode per edge; holds preserve PC, word and
faults together. On the DE2-115 both caches use 16-byte lines:
- **I-cache:** 64 KiB, 8 ways, 512 sets (8 KiB per way), physically indexed
  and tagged, tree-PLRU, with valid flops cleared in one cycle by fence.i.
- **D-cache:** 16 KiB, 4 ways, 256 sets, with tag = Sv32 physical page number.

The two geometries are separate parameters: the D-cache keeps one way within
the 4 KiB page, and the physically indexed I-cache has no page rule
([cache geometry](MAS.md#cache-geometry)). Each has one line-wide
logical data RAM selected by the preceding synchronous tag read.
No data read occurs on a demand miss or idle cycle. RAM writes remain full-line;
byte masks and merge ordering belong to cache/TQ logic. The
[owning edge/forwarding contract](MAS.md#pipeline-and-selected-array-edges)
distinguishes two read edges, admission waits, data response and the ending
WB retirement edge.

The instruction fetch buffer retains eight physical cache lines across branches,
with exact consumption-based LRU and protection for the current qualified line.
Two separate registered sequential ahead slots hide the unchanged two-cycle
L1 lookup. Additional offers stay in the same translated page/RAM window and
are L1-hit-only: an unpromoted miss returns its owner and I-TQ credit without
memory traffic. A matching qualified demand takes priority over cancellation.
The original consumption-triggered next-line memory-prefetch policy remains
limited to one sequential line, within the same page/RAM window. Demand precedes new speculative work; accepted memory
transactions finish without preemption. The [platform MAS](MAS.md#retained-instruction-lines-and-refill-ownership)
owns reservation, RAM admission, response and invalidation timing. A miss
refills from RAM without probing the D-cache; `fence.i` cleans the D-cache
first, so self-modifying code follows the RISC-V Zifencei contract.

Interrupts are accepted between instructions from registered state only: the
CPU samples the CLINT/PLIC lines into `mip` every edge and never consults the
in-flight access's address, translation, fault or cache readiness to decide.
A CSR read observes device effects on the interrupt state exactly as with
write-through lines; an interrupt a device store raises may land one
instruction later than with them, which is legal for an asynchronous
interrupt. The [MAS](MAS.md#interrupt-acceptance) owns the rule, its replay
and its latency.

Ordinary loads and stores are translated in Q103 with the 16 KiB caches'
virtually indexed, physically tagged geometry: a D-TLB miss, page fault,
access fault or misaligned address makes the instruction replay and then
walk or trap precisely, with no memory or device side effect before the
verdict. The [MAS](MAS.md#data-side-vipt-and-late-faults) owns the verdict,
the replay record and the guard on younger irrevocable effects.

Logical cache/TQ-to-MC queue acceptance is distinct from physical SDRAM
acceptance. After reset release, valid aligned phase and the existing
ownership/quiesce/epoch admission controls, preinitialization logical reads
and serial auxiliary requests retain their owners/payloads under queue capacity
and wait for the engine. No no-ready auxiliary or posted pulse is discarded
by an engine-ready gate. Only physical SDRAM take requires legal engine
readiness. Credits describe queue capacity, not a new initialization policy.
MC stall/init cycle counters and the pending-read watchdog remain in CPU-cycle
units via the aligned CPU tick; transaction events remain exact fast counts.
The inherited8192CPU-cycle watchdog is not shortened to8192fast cycles.

Simulation-only halt/host input ports use an explicitly labelled virtual CPU
registered-producer contract. Complete control/request fields launch just after
a measured CPU rising edge and hold through the next pre-edge sampling. Cold
abort may seed fields asynchronously. This model qualifies functional stimulus;
it creates no physical register or SDC endpoint and adds no product transport
stage. Actual board constants and internal registered hostbridge sources retain
their independently inventoried physical contracts.

# nand2linux platform architecture (DE2-115)

The platform is the single `n2l_` implementation under
`src/nand2linux/rtl/{core,ls,other}/`: RV32IMA/Sv32 CPU, MMU/TLB, I/D caches,
`n2l_mem_ctrl`/`n2l_sdram_ctrl`, boot ROM, UART, CLINT/PLIC, VGA, `n2l_soc` and
board top `n2l_de2_115`, with constraints in `src/nand2linux/fpga/` and software
in `src/nand2linux/sw/` ([layout map](../README.md#rtl-layout)). Its source reference is
owner-authored Linux baseline `45c50549943d6bebe51b252e7c2bd29fd5ade04c`;
`9b6eb19b5a45eb863988929bb55b979b7e15dca8` is an audit comparison only, and
reference physical success is not destination evidence. The vendor-neutral full-product [ASIC boundary](ASIC.md) retains the board composition.
The [MAS](MAS.md) owns
module contracts and the [DV plan](DV.md) owns verification.

<!-- wiki-budget: the platform's software- and host-visible contracts (UART, boot-DMA wire protocol, release) are one interface and are kept together -->

## Board, clocks and composition

| Item | Contract |
| --- | --- |
| Board | Terasic [DE2-115](../fpga/DE2-115.md) only; the DE10-Lite is not a target ([owner decision](../../../project/architecture.md#nand2linux-board)). |
| Clocks | CPU, MC, caches/TQs, MMU/TLB and peripherals at 25 MHz; x32 SDRAM controller and IO at 100 MHz through the [controller-side crossing](MAS.md#100-mhz-controller-side-crossing); pixel/DAC at 25 MHz. The controller clock is exactly 4x the CPU clock with aligned rising edges; the device clock is 100 MHz at nominal -3000 ps. |
| Timebase | Software-visible rates are in 12.5 MHz units: board `CLK_SCALE=2` keeps UART baud, CLINT time and boot-DMA limits. |
| Composition | Caches, SDRAM and boot ROM enabled; external DV host inputs tied off; no selectable flat-RAM or packet-host implementation ([composition](MAS.md#canonical-composition)). Font preload, N2L2 and cache performance comparisons are not dependencies. |
| Evidence | Exact-source synthesis/timing and board qualification are separate from this contract and recorded in [performance history](../../../perf-history/README.md). |

## Address map and devices

| Window | Contract owner |
| --- | --- |
| RAM `0x8000_0000..0x83ff_ffff`, boot ROM overlay of the first 4 KiB | [MAS memory map](MAS.md#100-mhz-controller-side-crossing) |
| UART 16550 `0x1000_0000`, CLINT, PLIC | Reference address map; diagnostics below |
| PS/2 `0x2000_0000/0x100` | [Input HAS](../input/HAS.md): word-only accesses faulting precisely before issue, PLIC source 2, receiver timeout 200 us (5000 clocks), host port ERROR, receive-only Set 2 driver |
| Warm reset `0x2000_0100/0x100` | [Reset HAS](../reset/HAS.md) |
| Mailbox `n2l_mailbox` `0x2000_0200` (PLIC source 3), host window `n2l_hostwin` `0x2001_0000` (64 KiB) | [Hostbridge HAS](../hostbridge/HAS.md) |
| VGA `0x3000_0000/0x4000` | [Display baseline](MAS.md#display-and-software-baseline) and [text-memory measurement](MAS.md#text-memory-measurement) |

The display is the reference VGA and VT driver. The text-only measurement uses
actual command roundtrips, the 80x30 text-memory values as an ASCII grid and one
authorized webcam still; font readout, pixel reconstruction and a capture kernel
are not prerequisites, a sequential read is not an atomic raster snapshot, and
there is no snapshot ABI.

**Warm reset.** `n2l_soc` instantiates `n2l_warm_reset` on the
`N2L_N2L_WARM_RESET` window (map region `n2l_warm_reset`), splits the reset tree
(`rst_func = rst || rst_warm` for everything except the supervisor and the SDRAM
command engine, which parks and reinitializes on the atomic commit) and exports
`rst_func`, `warm_busy`, `warm_failed` and `platform_ready`. RAM and dirty cache
contents are not preserved. Scoped Verilator evidence covers the ROM restart and
consumer scenarios; physical reset acceptance is owned by [reset DV](../reset/DV.md).

## Reservation and host boundary

The single hart reserves one translated physical word on `lr.w`; a new LR
replaces it. `sc.w` consumes it on either outcome. A completed AMO, an issued
ordinary hart store, a trap/mret redirect, cold reset or functional warm reset
clears it; an accepted held-loader SDRAM write also clears it. Debug
halt/resume and host reads do not. The
[MAS](MAS.md#reservation-and-host-boundary) owns simultaneous-update priority.

Host keyboard bytes enter the PS/2 FIFO through the
[JTAG endpoint](../input/HAS.md#jtag-keyboard-wire-contract); physical PS/2 has
priority and FIFO, MMIO and PLIC source 2 are shared. Both endpoint domains
reset with `rst_func_i`. The UART bridge rejects keyboard opcode 0x20.

The [UART host bridge](../hostbridge/HAS.md) drives the host port for VGA-text,
host-window and mailbox accesses whenever it has a request; the external
`host_mem_req` keeps the port otherwise and stays idle in every board/DV use.
VGA host requests wait for `host_mem_req_ready` (core VGA accesses and held core
responses have priority); only an admitted request completes, and its producer
holds address/control until acceptance. The external host RAM interface is
read-only: every host RAM WRITE (any byte mask, including zero) returns ERROR
with no memory write or reservation change. The common endpoint's dedicated
held-loader adapter below is a separate coherence contract; there is no
multi-hart coherence promise. DV image loading is a separate reset-epoch
model operation.

## UART

### Common endpoint loader hold

The common endpoint adoption is tracked by [#628](https://github.com/amichai-bd/nand2anything/issues/628).
Its SDRAM loader admission is separate from the external host port, which
continues to reject RAM writes. `n2l_uart_mem_hold` requests hart halt, pulses
the existing cache clean/invalidate service, waits for both caches and memory
to drain, resets the now-clean cache state and waits for tag initialization.
Only then may the adapter acknowledge Hold. Integration must include every
admitted memory and host transaction in the drain input; debug halt alone is
insufficient. Accepted held SDRAM writes clear the LR reservation so a stale
SC cannot overwrite host data. Release without Entry preserves PC, registers
and MMU/TLB state and waits for any
outstanding endpoint transaction, even one whose UART request timed out.
Page-table edits therefore require a fresh Entry epoch or a guest SFENCE;
plain Hold/Release does not implicitly reset translation state.
Each wait is bounded; failure keeps halt asserted until reset, never grants
held access, and cannot recover merely because the delayed input arrives.

The endpoint map uses project identity `0x206c326e` (little-endian `n2l `),
held read/write SDRAM at `0x80001000`, size `0x03fff000`, and held/live
read-only VGA at `0x30000000`, size `0x4000`. The first 4 KiB ROM overlay
is never writable through this loader; the common range check rejects an
entire request crossing either window boundary before any word is issued.
VGA control, text and font layout remain owned by the [MAS](MAS.md).

The separate bench Entry contract pins PC `0x80200000` and DTB `0x83ff0000`.
It does not assert DMA verification or manufacture a manifest generation.
`n2l_uart_mem_epoch` arms only after a successful Entry response while
coherently held. Any other command except Release, malformed frame, UART
error or failed response cancels the arm. Extra received bytes during a
control response invalidate it even after the common status byte was sent.
Release commits only after a successful response, physical FIFO and shifter
drain, RX idle and all memory transactions drained. An unarmed Release
resumes the hart; an armed Release selects the distinct N2B1 record and
starts the SDRAM-preserving bench reset sequence. The endpoint and PHY remain
alive throughout. After memory parks safely, functional reset waits for a
pixel-domain assertion acknowledgment, then cache initialization and pixel
deassertion. Quiesce drops before waiting for engine readiness, while
admission remains blocked; only then may new execution start. Every wait
has a finite fail-closed bound. Cold and existing warm reset clear this
bench state and retain priority.

Cold UART ownership starts unclaimed. Common Identify/Hold/load is available
before a legacy boot. The first byte forwarded to a legacy loader claims that
boot exchange until actual CPU handoff or cold/warm reset; interrupted and
failed exchanges retain ownership indefinitely, and an embedded `0xa8` stays
payload. DMA handoff is its existing `boot_cpu_run`; N2L1 handoff requires a
retired instruction outside the ROM overlay in SDRAM. Runtime endpoint
frames require the existing hostbridge parser to be idle with no owed
response or host transaction. Console output waits during each endpoint
response: the mux backpressures baud-mode 16550 dequeue before its queue
fills, reserving capacity for registered bytes. Endpoint-enabled consumers
therefore use the real baud-mode FIFO, not `SIM_FAST_TX`.

### UART receive diagnostics

The 16550 at `0x1000_0000` keeps its byte registers at `+0..+7`. Two read-only
words expose non-clearing error history:

| Offset | Bits | Counter |
| --- | --- | --- |
| `+8` | `15:0` | PHY framing errors (including rejected false start or bad stop bit) |
| `+8` | `31:16` | 16550 RX FIFO drops |
| `+12` | `15:0` | Console-mux RX queue drops (bits `31:16` zero) |

All three are 16-bit modulo counters reset by board functional reset; a delta is
unambiguous below 65,536 events between samples. Reads and ignored writes
neither pop RBR nor clear LSR.OE. Simulation-only SoC consumers tie off the PHY
count. No physical qualification is claimed.

### UART rate policy

| Profile | Rate contract |
| --- | --- |
| Production DMA image (`BOOT_DMA_ENABLE=1`, [`console_dma.json`](../../../../src/nand2linux/cfg/console_dma.json)) | 2 Mbaud only: identification, image transfer, Linux console, host bridge and warm re-arm all at exact 2 Mbaud; any other host rate drives the loader into sticky fault. Binds [`nand2linux_2m.dts`](../../../../src/nand2linux/sw/platform/nand2linux_2m.dts). |
| N2L1 UART loader and PMON builds | Selected only explicitly (`--baud 500000` or `115200`). ROM reset/banner, monitor and base DTS use 500000 baud: 200 MHz reference, divisor 25 = 25 clocks per bit in 12.5 MHz units (50 at 25 MHz). OpenSBI reads `current-speed`; Linux uses `stdout-path` and bootargs; the boot PTY and relay preserve termios. Reset never selects a fallback rate. The [boot build policy](../../../tools/n2l-boot/SPEC.md#uart-build-policy) owns qualification. |

**Exact 2 Mbaud mode.** Divisor 6 selects an exact-average mode shared by the
16550 and the runtime and boot PHYs: at 25 MHz bit periods of 12 and 13 clocks
average 12.5 (500 ns); at the 12.5 MHz simulation timebase (`CLK_SCALE` 1)
6, 6, 6, 7 average 6.25. `nand2linux_2m.dts` includes the 500 kbaud tree and
overrides only `current-speed`, `stdout-path` and the console argument to
2000000; the nominal 200 MHz / 16 / 6 is not the physical rate in this mode.
The [MAS](MAS.md#uart-pin-transmitter) owns PHY timing.

## Boot-DMA manifest frame (version 1)

The `BOOT_DMA_ENABLE=1` board implements this hardware-loader wire contract in
place of the N2L1 command path; it does not by itself establish physical
qualification.

**Control exchange.** Every byte is exact 2000000 baud from cold reset; the
host sets 2000000 once, before `I`, and never changes it. Hardware answers `I`
with the eight bytes `N2DMA\x01\x02\n` (version 1, two receive credits). After
all eight, the host sends `B`; hardware answers `b`. `B` hands the link to the
DMA engine without a rate change. The FPGA waits for that byte's stop bit and
FIFO drain, an idle RX shifter and 20 us of quiet (four characters: 250 clocks
at 12.5 MHz, 500 at 25 MHz). `I` may repeat after its reply drains. An uncertain
`B`, unexpected byte, pre-handoff UART error or a byte at another rate leaves
the handoff in sticky `FAILED` with no reply and no engine release
(`n2l_boot_uart_handoff`). Recovery is a cold reset: a remote SOF reprogram
(the console's USB-Blaster `pipeline.program`), not KEY0 or a power cycle.

**Host guards.** The host keeps at least 20 ms of quiet, from receipt of the
last byte, after the complete hello and before `B`, and after `b` before `M`.
It writes nothing and keeps reading; any byte received ends the transaction
before the next write (reset and reidentify). 20 ms exceeds the 16 ms FTDI
latency timer of the qualified loads; the two guards cost 40 ms per load. Each
guard's deadline is fixed once at guard start + 20 ms + 100 ms slack and never
slides; the whole-transfer deadline must contain it before the guard starts.
An empty read or sleep may succeed strictly before the deadline; an
exact-deadline or late return, non-finite clock or clock regression faults the
session before another write (received bytes are retained) and a faulted
session cannot resume. The host's `DMA clock/deadline violation` describes this
clock check only, not a board or RTL root cause.

**Manifest.** Exactly 86 bytes; integers little-endian; CRC128-N2P byte order as
in the [playground digest contract](../../nand2playground/dma/HAS.md#stored-image-verification-and-recovery-policy).

| Offset | Field | Bytes |
| --- | --- | ---: |
| 0 | Opcode `M` | 1 |
| 1 | Format version `1` | 1 |
| 2, 6, 10 | Firmware base, length, expected CRC128 | 4, 4, 16 |
| 26, 30, 34 | Kernel base, length, expected CRC128 | 4, 4, 16 |
| 50, 54, 58 | DTB base, length, expected CRC128 | 4, 4, 16 |
| 74, 78 | Firmware entry, DTB pointer | 4, 4 |
| 82 | IEEE CRC32 of bytes 0-81 (initial `0xffffffff`, final complement) | 4 |

Fields are emitted only after all 86 bytes arrive with valid CRC and version; a
bounded interbyte timeout or UART error faults the frame. The epoch tracker then
requires the [memory-map](../../../../src/nand2linux/cfg/memory_map.yaml) windows:
firmware `0x80200000` (2 MiB), kernel `0x80400000` (32 MiB), DTB `0x83ff0000`
(64 KiB); each length nonzero and within its window; entry = firmware base; DTB
pointer = DTB base. Ranges therefore cannot overlap, leave RAM or wrap.

The `M` opcode byte deactivates any prior manifest and verification
immediately, so a bad-CRC, wrong-version or rejected frame leaves **no** active
manifest: it gets `m` status 0 and no `W`, `Q`, `V`, `R` or `G` is accepted until
a later `M` succeeds; nothing restores the earlier image. Generations allocate
sequentially from 1 after each cold reset or warm re-arm and never wrap: after
`0xffffffff` a further `M` faults the epoch and only cold reset recovers.

### Manifest, write and recovery frames

Every frame ends with IEEE CRC32 (reflected, initial `0xffffffff`, final
complement) over all preceding bytes. Fixed-size replies make loss detectable.
A framing error or unparseable frame faults the loader; CRC is not
authentication.

| Dir | Frame before CRC32 | Bytes | Meaning |
| --- | --- | ---: | --- |
| D→H | `m status:u8 generation:u32 credits:u8` | 11 | Status 1: nonzero generation, credits 2. Status 0: generation 0, credits 0. |
| H→D | `W role:u8 sequence:u16 generation:u32 offset:u32 length:u16 reserved:u16 payload` | `20 + length` | Header bytes 0 `W`, 1 role (0 firmware, 1 kernel, 2 DTB), 2-3, 4-7, 8-11, 12-13, 14-15 (zero). `length` 1..4096. Address = role base + `offset`. |
| D→H | `a generation:u32 sequence:u16 status:u8 credit_return:u8` | 13 | Status 1 after completed SDRAM stores and idle controller; 0 is a prewrite rejection. `credit_return` is 1, returned after the reply transmits. |
| H→D | `Q generation:u32` | 9 | Committed-cursor query after the host stops sending `W`. |
| D→H | `q generation:u32 next_sequence:u32 next_role:u8 next_offset:u32 credits:u8` | 19 | After all accepted writes and earlier replies drain; `next_sequence` 0..65536; role 3 = all complete; credits 2. |
| H→D | `V generation:u32` | 9 | One complete stored-SDRAM verification after all chunks commit. |
| D→H | `v generation:u32 status:u8 firmware_crc128 kernel_crc128 dtb_crc128 write_wait_cycles:u32 scan_wait_cycles:u32 scan_cycles:u32` | 70 | Actual stored digests in manifest order; status 1 = all match and epoch verified. Counters in 12.5 MHz cycles, wrapping modulo 2^32, diagnostic only. |
| H→D | `R generation:u32 role:u8 offset:u32 length:u16` | 16 | Optional read of 1..4096 bytes inside one role. |
| D→H | `r generation:u32 role:u8 offset:u32 length:u16 data` | `16 + length` | Exact backing-SDRAM bytes, including unaligned first/last lines. |
| H→D | `G generation:u32` | 9 | Final handoff request; no host entry or DTB override exists. |
| D→H | `g generation:u32 status:u8` | 10 | Status 1 authorizes `C` after this frame drains; any failed admission faults the epoch. |
| H→D | `C generation:u32` | 9 | One commit token after a successful `g`; no reply; never retried after an uncertain transmission. |

**Writes.** Two logical send credits never exceed the two receive slots; a `W`
without a credit faults the epoch even if a slot is free. `W` names the next
chunk in firmware, kernel, DTB order: 4 KiB-aligned offsets, full 4096-byte
chunks except an exact short tail. Sequence starts at 0 per generation and
increases across roles without wrap; 65535 is the last legal value. The header
is checked with 33-bit address/end arithmetic before any store. A bounded frame
with a bad role, sequence (including after 65535), generation, offset, chunk
size, nonzero reserved field or CRC is drained, NAKed and stays uncommitted,
except that a `W` repeating the sequence of the other in-flight frame (reply
pending) faults. Length 0, length above 4096 or a truncated frame faults. `a`
replies follow sequence order; a rejection does not advance the cursor.

**Recovery.** `Q` is accepted only between complete frames after the host
stops sending `W`; it waits (finite timeout) for both slots, the writer and
earlier replies, then snapshots one cursor whose role and offset must match the
host's chunk map. A write that may have partially reached SDRAM faults with no
success status. After a lost `a`, the host never replays blindly: sequences
below `next_sequence` committed; a sequence at or above it may be retried only
from a healthy `q`. A missing or wrong `q` requires reset and reidentification;
`Q` does not repair a framing fault or uncertain partial write.

**Verification and readback.** `V` waits for both credits, earlier replies and
writes, the controller and UART RX to drain, scans every declared byte through
SDRAM reads and replies only after the scan. Verified state is retained only if
all three digests match in that generation with no later mutation or fault. A
missing `v`, wrong generation, CRC failure, scan fault or UART error cannot
authorize release; a mismatch reports actual digests and requires a new epoch and
full rescan. `R` is accepted after a valid manifest and complete drain, reads
16-byte lines through the DMA mux one line at a time, streams at most 4 KiB with
CRC32 and leaves the verified epoch unchanged; a malformed request, SDRAM wait
timeout, UART fault or extra byte faults; `R` never substitutes for `V`. A
2 Mbaud 8N1 byte spans 62.5 cycles at 12.5 MHz (125 at 25 MHz); product receive
gaps allow at least one second (scaled by `CLK_SCALE`); short fixture limits
are simulation-only.

### Verified CPU release

`G` is accepted only after a successful `v` has drained, the same generation is
still verified, both credits are free, all SDRAM writes and responses have
drained and the controller is idle; a malformed or stale `G` faults. The device
sends one `g` while it still owns the UART; the host sends exactly one `C` after
the complete CRC-checked reply. An absent, duplicate, malformed or stale `C`
cannot release; an uncertain `C` means reset and reidentify.

After `C`, hardware requires an empty receive path, idle RX shifter, drained TX
FIFO and stop bit, no SDRAM request or response, an idle controller and quiet
longer than one 8N1 character (at least 80 SoC clocks in 12.5 MHz units). Any
byte, UART error, memory mutation, lost verification or reset cancels release
and faults. Only then does hardware assert `verified_release` to the SDRAM owner
mux and latch a boot record (generation, pinned firmware entry, DTB pointer)
stable for that CPU epoch; the CPU UART starts empty. Cold reset invalidates the
record and returns SDRAM/UART ownership to DMA. In DMA mode, an accepted warm
reset returns ownership only after the supervisor halts producers, drains
CPU/cache traffic and commits a safe SDRAM reset; its functional reset
invalidates the record and image epoch, holds the CPU and re-arms the boot UART
at 2 Mbaud, so a new identification, manifest, verification and release are
required. Failed quiescence or reinitialization never grants DMA ownership or
release; a readiness timeout's sticky fault also blocks a later release until
cold reset. The non-DMA profile keeps its warm CPU restart.

In DMA mode the boot ROM's last line `0x80000ff0` holds four little-endian words:
status (`0x3244324e` valid, `0x3144324e` pending), nonzero generation, firmware
entry and DTB pointer. The first four ROM lines hold the stub from
`src/nand2linux/sw/firmware/boot_dma_start.S`: check status and generation, load
both addresses, `fence`, `fence.i`, `a0=mhartid`, jump to entry. A bad record
parks the ROM; it cannot enter N2L1 dispatch or accept an N2L1 `G`. The N2L1
reset path is used only when DMA boot is disabled.

## Performance counters

The [PMON contract](../pmon/HAS.md), [implementation](../pmon/HAS.md#implementation) and
[verification plan](../pmon/DV.md) own programmable counters.

## CPU pipeline and cache-array service

| Area | Contract ([MAS](MAS.md)) |
| --- | --- |
| Pipeline | Fetch Q100, Decode Q101, Execute Q102, memory/tag Q103, memory/data Q104, Writeback Q105. A ready buffer hit delivers one instruction per edge; holds preserve PC, word and faults ([edges](MAS.md#pipeline-and-selected-array-edges)). |
| I-cache | 64 KiB, 8 ways, 512 sets, 16-byte lines, physically indexed and tagged, tree-PLRU, valid flops cleared in one cycle by `fence.i` ([geometry](MAS.md#cache-geometry)). |
| D-cache | 16 KiB, 4 ways, 256 sets, 16-byte lines, tag = Sv32 physical page number; one way fits a 4 KiB page. |
| Arrays | One line-wide data RAM per cache, read only after a tag hit selects the line; no data read on a miss or idle cycle; full-line writes. |
| Fetch buffer | Eight retained physical lines with exact consumption-based LRU and current-line protection; two registered sequential ahead slots (same page/RAM window, L1-hit-only); one-line consumption-triggered memory prefetch; demand first ([refill ownership](MAS.md#retained-instruction-lines-and-refill-ownership)). |
| Coherence | I misses refill from RAM without probing the D-cache; `fence.i` cleans the D-cache first (RISC-V Zifencei). |
| Interrupts | Accepted between instructions from registered state only; device-raised interrupts wait for the first eligible instruction ([acceptance](MAS.md#interrupt-acceptance)). |
| Data translation | Loads/stores translate in Q103 (VIPT); a D-TLB miss, page or access fault, or misalignment replays and then walks or traps precisely with no side effect ([VIPT](MAS.md#data-side-vipt-and-late-faults)). |

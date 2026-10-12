# UART–SDRAM DMA playground

A CPU-free throughput testbed: [`n2p_dma`](../../../../src/nand2playground/rtl/dma/n2p_dma.sv)
moves UART frames into SDRAM lines and back. It reuses the nand2linux
[UART PHY](../../../../src/nand2linux/rtl/other/n2l_uart_phy.sv) unchanged and an
owner-authored local adaptation of the nand2linux SDRAM engine
([`n2p_sdram_ctrl`](../../../../src/nand2playground/rtl/sdram/n2p_sdram_ctrl.sv),
pin-level [`n2p_sdram_model`](../../../../src/nand2playground/dv/dma/n2p_sdram_model.sv)),
keeping the 16-byte, eight-beat line contract without changing nand2linux.
**12.5 MHz** is an explicit comparison profile matching nand2linux.

## Memory boundary

One request moves one 16-byte line: valid/ready, read or write, 26-bit SDRAM
byte offset aligned to 16 (64 MiB bound), 128-bit data and 16-bit byte-write
mask; a read returns valid plus 128-bit data. The controller issues one
eight-beat 16-bit burst and keeps Linux's conservative 5,000-cycle
initialization and refresh rules. The fixture requests refresh every 62 clocks
with a 97-clock deadline (the Linux board's 35-clock margin).

| Profile | Read capture | Model phase |
| --- | --- | --- |
| Baseline compatibility fixture | 2 | matching delay |
| Fitted board top and end-to-end board-phase simulation | 1 | board read phase |

An independent board-pin device test distinguishes capture 1 from wrong
capture 2. Model checks do not establish physical SDRAM timing.

## UART protocol, version 1

8N1, little-endian. Fixed elaboration-time bit divisors at 12.5 MHz: 25
(500000 baud), 13 (about 961538), 6 (about 2083333, the experiment target, not
a qualified board rate).

| Message | Format | Rules |
| --- | --- | --- |
| Credit | `C count:u8` after SDRAM init | One credit per 256-byte receive slot: compatibility fixture `C 02` (two slots), bandwidth board `C 20` (32 slots). Returned only after the frame commits or is rejected and its reply is sent. |
| Write | `W seq:u8 offset:u32 data[256] crc32:u32` | CRC over `seq \|\| offset \|\| data`; offset 256-aligned within 64 MiB; one credit reserves a full slot; `seq` increases modulo 256, duplicates or gaps are errors. |
| Write reply | `A seq 01` / `N seq 01` | `A` once all 16 lines reached the engine and it is idle; `N` for bad CRC or address, nothing committed. Both return one credit. The host stops on `N`; no retry or rollback. |
| Read | `R seq:u8 offset:u32 count:u16 crc32:u32` | CRC over `seq \|\| offset \|\| count`; 16-aligned, 16..65520 bytes, multiple of 16, previously written; admitted after outstanding writes commit. |
| Read reply | `D seq count:u16 data[count] crc32:u32` | CRC over `seq \|\| count \|\| data`; streams continuously; the host bounds receive time and checks every byte. |
| Verify | `V seq:u8 offset:u32 count:u32 expected_crc128[16] crc32:u32` | CRC32 over all bytes after the opcode; 16-aligned, count ≥ 16, within 64 MiB; starts after writes and replies drain. |
| Verify reply | `v seq status:u8 epoch:u32 actual_crc128[16] crc32:u32` | Status 1 match, 0 mismatch; epoch is completed write frames since reset. |

A framing error, uncredited frame, invalid command or sequence, or
unserviceable read sets a sticky fault (no new frames until reset). Commands
have bounded lengths; there is no boot or `G` command. Frames are allocated,
committed and acknowledged in sequence order and commit only after their CRC
passes. Replies are paced, never dropped. `V` excludes writes and readout.

## Architecture

- **Receive:** slot count is a power-of-two parameter (2 x 256 B fixture,
  32 x 256 B = 8 KiB board) in one simple dual-port RAM (receive write, commit
  read). A credit reserves a slot before the `W` header; allocation, commit and
  reply advance on independent ring pointers. The parser checks sequence and CRC32.
- **State:** receive, commit and transmit phases and slot-independent state are
  one packed `n2p_dma_pkg::dma_state_t` register; per-slot pointers and the
  free, pending, reply, sequence and address vectors are separate registers
  sized by `SLOT_COUNT`; only the free vector resets (to all ones).
- **Commit:** reads one byte per two clocks, assembles 128-bit lines, offers
  them on valid/ready and waits for engine idle before the next; after sixteen
  lines raises `A seq 01` and frees the slot. Later slots keep filling.
- **Readout:** one `R` after all slots free streams up to 65,520 SDRAM bytes,
  CRC computed over the returned bytes. Unlike nand2linux's cache-visible `R`,
  the [roadmap](../../nand2linux/perf/decisions.md#directions) cannot equate them
  without a coherence design.
- **Verify:** one byte per clock into the CRC128 accumulator, compared in
  hardware.
- **Counters:** frames, line writes and reads, SDRAM waits, framing errors,
  fault; benchmarks report cycles for 2,048 bytes each way.

The DE10-Lite fit wrapper `n2p_dma_de10_lite` adapts the nand2linux PLL (12.5
MHz logic, 180-degree SDRAM clock on non-dedicated routing) and reuses the
reset synchronizer, UART PHY and SDRAM pins with `READ_CAPTURE=1`. Physical
qualification must still verify baud, 3.3 V wiring, repeated
write/digest/read and reset recovery.

## Stored-image verification and recovery policy

CRC128-N2P: polynomial `x^128+x^7+x^2+x+1`, initial zero, non-reflected, no
final xor, result bytes least significant first. It detects accidental errors
(collisions possible), not authentication or equality, and reads **stored
SDRAM**, never only UART data; exact readout stays the diagnostic reference.
The `verified` output covers only the most recent range and clears on a write,
new `V`, fault or reset; the host rejects a result older than a later write or
reset by epoch.

For a full image the host writes every segment (including zero fill), then
issues a final `V` per segment; all must share one unchanged epoch. On mismatch
it narrows with 4 KiB `V` ranges, rewrites failed ranges and repeats the final
scans. After an uncertain reply it queries status rather than replaying a
write. There is no manifest register, boot gate or CPU-cache ownership; those
are separate integration work.

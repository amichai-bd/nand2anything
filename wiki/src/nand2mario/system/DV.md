# nand2mario system verification

<!-- wiki-budget: eight composed targets each pin independent signature bytes, timing rules and bounds that the tests assert -->

## Common method

Targets run `n2m_system` (or the SDRAM fixture) on Verilator 5.052 with
owned programs ([software tools](../../../tools/n2m-sw/SPEC.md));
`N2M_SYSTEM_IMAGE` must be below `workdir/`. `registry:<target>:test`
builds the image via
[`system_regression.py`](../../../../src/nand2mario/tools/system_regression.py)
`--program <name>` in fresh directories.

| Target | `--program` | Source, layout, entry (`cpu_sw.py`) | Expansion |
| --- | --- | --- | --- |
| `n2m_system` | default | `system_smoke.asm`, `layout.json`, `system_smoke::start` | none |
| `n2m_system_background`, `n2m_system_vga` | `system_background`, `system_vga` | `background.asm`, `background_layout.json`, `background::start` | none |
| `n2m_system_objects` | `system_objects` | `objects.asm`, `objects_layout.json`, `objects::start` | none |
| `n2m_system_mbc1` | `system_mbc1` | `mbc1.asm`, `mbc1_layout.json`, `mbc1::start` | `--banks 64` |
| `n2m_system_sdram`, `n2m_system_preload`, `n2m_system_sdram_preload` | `system_sdram`, `system_preload`, `system_sdram_preload` | `sdram_boot.asm`, `sdram_boot_layout.json`, `sdram_boot::start` | `--banks 8` |
| `n2m_system_snapshot` | `system_snapshot` | `snapshot.asm` | none |

Manual form, shown for the MBC1 target (sources under `src/nand2mario/sw/system/`):

```sh
python3 src/nand2mario/tools/cpu_sw.py \
  --source src/nand2mario/sw/system/mbc1.asm \
  --layout src/nand2mario/sw/system/mbc1_layout.json --entry mbc1::start \
  --output workdir/nand2mario/system_mbc1/software
python3 src/nand2mario/tools/mbc1_image.py \
  --input workdir/nand2mario/system_mbc1/software/program.gb \
  --output workdir/nand2mario/system_mbc1/software/cartridge.gb --banks 64
N2M_SYSTEM_IMAGE=workdir/nand2mario/system_mbc1/software/cartridge.gb \
  python3 tools/build/build.py test n2m_system_mbc1
```

- **Power-up**: every store starts as seeded garbage; the image loads through the ROM load port during reset, one byte per edge, unless stated.
- **Oracle**: the independent [CPU model](../../../../src/nand2mario/dv/core/cpu_model.py) steps over the [memory model](../../../../src/nand2mario/dv/memory/memory_model.py) with [timer](../../../../src/nand2mario/dv/timer/timer_model.py), [interrupt](../../../../src/nand2mario/dv/interrupts/interrupts_model.py), [joypad](../../../../src/nand2mario/dv/joypad/joypad_model.py) and [serial](../../../../src/nand2mario/dv/serial/serial_model.py) hooks ([`peripheral_model.py`](../../../../src/nand2mario/dv/system/peripheral_model.py)), strict: reading an undefined byte fails. Every edge requires `fault_o`, `locked_o`, `stopped_o` low; every retirement is compared field by field. An interrupt retirement is accepted only with IME set and an enabled flag pending (the oracle pushes, vectors to the lowest bit, clears IME, acknowledges). The run ends at a HALT nothing can wake, with `halted_o` high.
- **Tick alignment**: ticks at a retirement edge are `floor(edges * 16384 / 390625)` since reset release; tick-driven models advance to the bus cycle of the retiring instruction (two ticks before completion for loads, stores and vector selection; one for HALT's sample). Peripheral accesses use single-data-access instructions (`LDH`, `LD A,[nn]`, `LD [nn],A`).
- **Cadence**: between a HALT or entry and the next, edges between retirements equal summed machine cycles x `390625/16384` within one machine cycle, so latency stretches nothing.
- **Negative controls**: each main comparison (and the smoke's serial string) must reject a one-bit, one-byte or one-pixel change.

## `n2m_system` smoke

Target `n2m_system`, 32 KiB/8 KiB on-chip, seed 42 recorded, directed.
[`system_smoke.asm`](../../../../src/nand2mario/sw/system/system_smoke.asm)
(LCD off) touches every region class, IF, the timer (TIMA `$FC` at 16,384
Hz, HALT into `$0050`), the joypad rows (bench presses Right, Up, A, Start
at `joypad_press_1`, releases at `joypad_release`, Down wakes HALT into
`$0060` at `joypad_woken`), serial `"N2M"` plus the recorded P1 (HALT into
`$0058` each) and a cancelled external-clock transfer.

**Buttons.** Labels come from the assembler's `symbols.json`. When a
retirement's PC-after equals a label (once each, never an entry), the bench
sets `buttons_i` on the next falling edge; the joypad samples on `R+1`, IF
bit 4 sets on `R+2`, and the oracle raises it at `ticks_at(R+2) + 1`; a
press on a HALT retirement enters the handler at that tick plus six.

| Check | Expectation |
| --- | --- |
| Interrupts | Every entry is timer (`$50`), joypad (`$60`) or serial (`$58`), taken from HALT six machine cycles after its source tick (visible at the next boundary, five-cycle dispatch, no extra fetch). One timer entry at the TIMA reload tick + 6; one joypad entry five ticks after the first boundary seeing its flag; four serial entries at completion + 6; exactly two scheduled falls. |
| Serial | `serial_tx_*` bytes exactly `"N2M"` + `$E7`, each on the oracle's completion tick. |
| Signature | Every program-defined WRAM, HRAM, VRAM, OAM byte equals the model; IE and IF match; at least 16 WRAM and all 127 HRAM bytes defined. |
| Pinned | `$C00E` `$FB`; `$C011` `$00`, `$C012` `$01`; `$C013` `$A5`, `$C014` `$E0`; `$C0F0-$C0F2` `01 A5 E0`; `$C017-$C020` `FF EA D6 C2 F0 FF E0 E7 E0 E0`; `$C0F3-$C0F5` `01 E7 E0`; `$C021-$C026` `FF 7F FE 5A 7E E0`; `$C0F6-$C0F8` `04 FF 7F`. |

Bounds: 260,000 edges, 1,500 retirements, 120 s; about 193,400 edges
(32,768 load) and 1,247 retirements, mostly the four 1024-tick transfers.

## `n2m_system` background frame

Target `n2m_system_background`:
[`background.asm`](../../../../src/nand2mario/sw/system/background.asm)
draws a signed-tile `$9C00` background with SCY `$73`, SCX `$65` (fine 5,
wrapping both ways), BGP `$1B`, LCDC `$89`, takes one VBlank into `$0040`
and HALTs with the LCD on.

Oracle adds static LCD registers and a predicted VBlank: the first
`frame_start_o` edge is the dot pulse ending LCD dot `92 + SCX[2:0]`; from
`floor(edges * 65536 / 390625)` the test derives the dot count at LCD
enable, the VBlank pulse edge (dot `144 * 456 - 1`), the first boundary
seeing IF (one edge after the pulse) and LY of later reads; no pixel may
appear while LCDC.7 is clear.

| Check | Expectation |
| --- | --- |
| Interrupt | Exactly one, bit 0 (`$40`), at the visibility boundary + 5. |
| Signature | Defined VRAM (48 + 16 + 1024) and WRAM equal the model; `$C000-$C003` the written values; `$C004-$C006` `1, 144, $E0`; IE 0. |
| Frame | From the next `frame_start_o`: pixels in order `(0,0)..(159,143)` with agreeing markers; the next `frame_start_o` after `70224 * 390625/65536` edges within a dot; 23,040 shades equal [`render_background`](../../../../src/nand2mario/dv/video/ppu_model.py), all four shades used (`frame.png`); IF VBlank set again with the CPU halted. |

Bounds: 2,000,000 edges, 30,000 retirements, 300 s, 60 ms; about 1.4 M.

## `n2m_system` objects frame

Target `n2m_system_objects`:
[`objects.asm`](../../../../src/nand2mario/sw/system/objects.asm) draws
background, window (WY 80, WX 100, LCDC `$F3`) and 40 objects (thirteen
candidates on lines 50-57, an X tie, priority, OBP1, flips, X 0 and 168,
all edges); its VBlank handler runs the HRAM DMA routine (page `$C1`, wait
40 x 4 cycles). The oracle adds the
[DMA model](../../../../src/nand2mario/dv/dma/dma_model.py) (immediate copy).

| Check | Expectation |
| --- | --- |
| DMA window | `active_o` rises exactly at the retirement tick of `LDH [$FF46], A`, lasts 160 machine cycles, and every retirement meanwhile (at least 80) is in HRAM. |
| Signature | Defined VRAM (128 + 2048), WRAM, HRAM, OAM match; all 160 OAM bytes equal the shadow; `$C000-$C008` registers and `$00`; `$C009-$C00C` `1, 144, $C1, $E0`; IE 0. |
| Frame | As background, equal to [`render_frame`](../../../../src/nand2mario/dv/video/ppu_model.py); exactly 64 x 67 window pixels and 8 overflow lines; at least 300 object pixels, 20 covered, one tie, lower-X win, X flip, Y flip, OBP1; four shades. |

Bounds: 3,000,000 edges, 30,000 retirements, 300 s, 120 ms; about 1.9 M.

## `n2m_system` MBC1

Target `n2m_system_mbc1`, 1 MiB/32 KiB backing. [`mbc1.asm`](../../../../src/nand2mario/sw/system/mbc1.asm)
(bank-0 code at `$0150`, template at `$4000`, bank number at `$7FFE`) is
expanded by [`mbc1_image.py`](../../../../src/nand2mario/tools/mbc1_image.py)
`--banks 64`: each bank holds its number at `$3FFE` and
`(bank * $25 + offset - $3F00) & $FF` at `$3F00-$3FFD`; type `$03`, ROM
`$05`, RAM `$03`, checksums recomputed. The program exercises mode 1 from a
WRAM routine (RAM banks, low-window banks 32/0, high-window 33), RAM enable
values, and calls `$4000` in ten banks: 1, 2, 1, 31, 33, 63, 33, 5 (69 & 63),
1 (`$21` keeps five bits), 35; no interrupts.

The cartridge is the [MBC1 model](../cartridge/DV.md#oracle); the 1 MiB ROM
is defined by the load. Code must execute from bank 0 and every table bank.
After HALT, WRAM and the eight cartridge RAM bytes (physical `$0000`,
`$1FFF`, `$2000`, `$3FFF`, `$4000`, `$5FFF`, `$6000`, `$7FFF` holding
`$50-$53`, `$60-$63`) match; `$C000-$C01F` is pinned (`$52`, bank-32
pattern, `$20`, `$21`, `$C3`, `$01`, `$50`, `$60`, `$FF`, `$50`, `$FF`, the
ten number/pattern pairs, count 10). Bounds: 2,000,000 edges (1,048,576 for
the load), 2,000 retirements, 300 s; about 1.09 M edges, 837 retirements.

## `n2m_system` VGA frame

Target `n2m_system_vga` (background program and oracle) captures one PPU
frame (`render_background`, `frame.png`), then, after the next swap with
`display_valid_o` high, all 420,000 VGA clocks on falling edges, each equal
to the [display model](../display/DV.md#oracle) `expected_frame`
(`vga.png`); the next `pixel_start_o` is 420,000 later. Bounds: 2,600,000 edges,
30,000 retirements, 300 s, 120 ms; about 2.1 M.

## `n2m_system` SDRAM boot

Target `n2m_system_sdram`:
[`n2m_system_sdram_fixture`](../../../../src/nand2mario/dv/system/n2m_system_sdram_fixture.sv)
(`CART_SDRAM`, loader at 8 clocks per bit, the [device model](../storage/DV.md#oracles)
on the pins with `FILL_SEED`, host-side UART PHYs, the host tool's
encoder). Image: [`sdram_boot.asm`](../../../../src/nand2mario/sw/system/sdram_boot.asm)
expanded to 8 banks (128 KiB; type `$03`, ROM `$02`, RAM `$03`).

| Step | Expectation |
| --- | --- |
| 0 | `core_reset_o` high during SDRAM init; an immediate PING shows `initialized` and `held` clear; from clock 5038 `core_reset_o` low and PING shows `initialized`. |
| 1 | HOLD (`held`, core reset high); 512 WRITE frames of 256 bytes, each OK with echoes (about 12.9 M clocks). |
| 2 | Inverted first chunk with bad CRC answers BAD_CRC; every 16th chunk and the last READ back equal; the model holds the header byte. |
| 3 | RELEASE; retirements recorded from before RELEASE (the core leaves reset on execution). Oracle with the MBC1 model, no interrupts, code from banks 0-7, unstretched cadence. BANK2 = 1 masks to bank 0 and BANK1 = 9 to bank 1 on 8 banks. |
| 4 | WRAM matches; `$C000-$C014` pinned: `$53`, `$FF`, `$FF`, `$60`, `$FF`, seven number/pattern pairs, `$01`, `$07`. |
| 5 | HOLD; the eight cartridge RAM bytes (`$50-$53` at bank offset 0, `$60-$63` at `$1FFF`) READ one by one; two 256-byte RAM READs at a bank start and the RAM end; no line event flags. |

Bounds: 30,000,000 edges, 1,500 retirements, 900 s (recommendation), 1.5 s
simulated; about 13.8 M edges, 586 retirements, 2.5-6 minutes, mostly the
UART load. It is in mario `level2` (574 s calibration exceeds the `level1`
600 s budget) and still required: `regress.py run --area mario --level level2`.

## `n2m_system` direct preload

Target `n2m_system_preload`: on-chip 128 KiB/32 KiB, loader at 8 clocks per
bit, the SDRAM boot image, bit-level UART host and the direct port. It
guards load-port routing (`u_loader.load_response_requested` must never fire).

| Step | Expectation |
| --- | --- |
| 0 | Garbage in stores and header registers; `core_reset_o` low at once. |
| 1 | Whole image via the direct port right after reset with the core running; each write held until ready (every second edge); all responses belong to the direct port; `system_load_response_requested` live. |
| 2 | PING, HOLD; 256-byte READs at start, header page, bank 1, bank 1 end, bank 4 pattern area, image end equal the image. |
| 3 | Held: 16-byte direct patch in bank 4 READ back; UART WRITE restores; direct rewrite right after that frame; final READ shows the original; header registers hold the preloaded header. |
| 4 | RELEASE and the SDRAM boot verification (oracle, banks 0-7, signatures, cartridge RAM over UART after HOLD). |

Bounds: 3,000,000 edges, 300 s. `n2m_system_sdram_preload` repeats it on the
SDRAM fixture: a byte-0 write presented in reset waits (ready low) through
SDRAM power-up, is accepted between core fetches and lands; the model ends
with the header word and bank 7's last word. Bounds: 4,000,000 edges, 900 s.

## `n2m_system` frame snapshot

Target `n2m_system_snapshot` ([`test_system_snapshot.py`](../../../../src/nand2mario/dv/system/test_system_snapshot.py)):
on-chip 32 KiB/8 KiB, loader at 8 clocks per bit,
[`snapshot.asm`](../../../../src/nand2mario/sw/system/snapshot.asm)
(scrolls every frame). The bench is an edge-triggered UART host sending the
[capture tool's](../../../tools/n2m-board/SPEC.md#frame-snapshot) exact
`frame_snapshot.plan_frames` sequence and decoding with `parse_record`.
PPU completions are recorded by frame ID.

| Step | Expectation |
| --- | --- |
| 1 | Before the first frame SNAP_PIN NO_FRAME, SNAP_READ NOT_PINNED; then wait for `display_valid_o`. |
| 2 | Three snapshots at least one completion apart: all OK; record and closing header agree; on-screen set at pin and end; shades equal the PPU frame of the ID; no `frame_swapped_o` while pinned. During the first pin one whole VGA frame equals the decoded frame scaled 3x and centred; one changed pixel must fail. |
| 3 | IDs strictly increase; pictures differ. |
| 4 | SNAP_PIN then HOLD: SNAP_READ NOT_PINNED, SNAP_PIN NO_FRAME; RELEASE. |

Bounds: 9,000,000 edges, 900 s; about 4.6 M edges, a minute (each snapshot
about 750,000 edges at an 80-clock simulated byte time).

## Menu/library and games

The [menu/library contract](../sw/HAS.md#verification) owns
`n2m_library`, `n2m_system_menu` and `n2m_system_menu_sdram`. Target unit
tests require every `n2m_system` consumer to list the library package and
engine before the system module (the capacity assertion references the
package even when disabled) and each UART consumer the common type package
first, rejecting missing, duplicate and late entries. `n2m_system_games`
is in [licensed game qualification](../conformance/DV.md#licensed-game-qualification).

## Limits

Not exercised here: STAT interrupts end to end ([video](../video/DV.md)),
bank policy under drops, repeats and LCD off ([display](../display/DV.md)),
mid-frame register changes, UART forwarding of serial, audio, STOP in the
composition (the core test owns it), the loader at 115200 baud, Quartus or
the board.

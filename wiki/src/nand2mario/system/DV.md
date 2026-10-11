# nand2mario system verification plan

## `n2m_system` smoke

The `n2m_system` cocotb target runs the composed top (timebase, CPU, DMA,
memory map, cartridge mapper with a 32 KiB / 8 KiB on-chip backing set by the
target's parameters, timer, interrupt flags, background PPU, joypad, serial
port, the display tier and the I/O fan-out) with Verilator 5.052 at the
25 MHz clock contract. It is directed;
the registry seed 42 is recorded for reproducible builder evidence.

Inputs: `N2M_SYSTEM_IMAGE` names the 32 KiB direct-entry image built from
[`system_smoke.asm`](../../../../src/nand2mario/sw/system/system_smoke.asm)
with the local [software tools](../../../tools/n2m-sw/SPEC.md); it must lie
below the repository `workdir/`. The program touches every memory-map region
class (ignored ROM write and readback, echo in both directions, absent
cartridge RAM, the unusable window, an unclaimed peripheral address
(`$FF7F`), VRAM and OAM ends, a full HRAM fill, a CALL/RET through the
stack; the LCD stays off, so no access is blocked), writes and reads
IF with IE zero, reads TAC/TIMA/TMA while the timer is disabled, resets DIV
and reads it twice about 90 machine cycles apart, then arms TIMA=`$FC` at
16,384 Hz with IE=timer, enables interrupts and HALTs. The timer overflow
reloads TMA=`$A5`, the interrupt wakes the CPU into the handler at `$0050`
(placed by the layout's `TIMER` vector slot), which counts the entry and
records TIMA and IF, returns with RETI, after which the main program reads
TIMA and IF, disables the timer and checks an eight-bit IE readback. It then
reads P1 with no row selected, selects the direction row, and at the label
`joypad_press_1` the bench presses Right, Up, A and Start: the program reads
the direction row, selects the action row (exposing A and Start, which
raises the joypad flag with IE zero), reads it, reads both rows, reads IF,
deselects and reads P1, clears IF; at `joypad_release` the bench releases
everything, the program reselects the direction row (nothing falls), reads
IF, arms IE=joypad and HALTs; at `joypad_woken` (the HALT retirement) the
bench presses Down, whose fall wakes the CPU into the joypad handler at
`$0060` (vector slot `JOYPAD`), which counts, records P1 and IF and returns;
the program reads P1 and IF, selects the action row (Down is unselected: no
fall) and reads IF. It then arms IE=serial and transmits `"N2M"` and the P1
byte the handler recorded, each by writing SB and SC=`$81` and HALTing until
the serial handler at `$0058` (slot `SERIAL`) counts and records SB and SC;
reads SB and SC after the last byte; starts an external-clock transfer
(SC=`$80`), waits about 100 machine cycles, reads SC and SB, cancels it and
reads SC and IF; and HALTs with IME clear.

Oracle: the independent Python [CPU model](../../../../src/nand2mario/dv/core/cpu_model.py)
steps over the Python [memory map](../../../../src/nand2mario/dv/memory/memory_model.py)
whose peripheral hooks are the [timer](../../../../src/nand2mario/dv/timer/timer_model.py),
[interrupt-flag](../../../../src/nand2mario/dv/interrupts/interrupts_model.py),
[joypad](../../../../src/nand2mario/dv/joypad/joypad_model.py) and
[serial](../../../../src/nand2mario/dv/serial/serial_model.py) models behind
[`peripheral_model.py`](../../../../src/nand2mario/dv/system/peripheral_model.py).
The test derives the tick count at every retirement edge from the edge count
since reset release (`floor(edges * 16384 / 390625)`, the timebase contract)
and advances the tick-driven models (timer, serial, scheduled presses) to
the machine cycle in which the retiring instruction touched the bus: two
ticks before the completing edge for loads and stores (their last machine
cycle fetches the next opcode) and for an interrupt entry's vector
selection, one tick before it for HALT's pending sample. The program only
accesses peripheral registers with instructions whose single data access is
in that cycle (`LDH`, `LD A,[nn]`, `LD [nn],A`).

Button script: the test reads the program labels from the `symbols.json`
the assembler writes next to the image. When a retirement's PC-after equals
a scripted label (each once, never an interrupt entry), the bench sets
`buttons_i` on the following falling edge and gives the oracle the same
buttons: the joypad samples them on the next edge `R+1` (after the
retirement edge `R`), a selected line falling sets IF bit 4 on edge `R+2`,
so the oracle raises the flag at tick `ticks_at(R+2) + 1`, the first machine
boundary at which the CPU can see it. A press on a HALT retirement must
enter the handler at that tick plus six.

Sequence and checks:

0. Power-up: every ROM, VRAM, WRAM, OAM and HRAM word is filled with seeded
   nonzero garbage through the simulator hierarchy before the first edge,
   because the stores have no power-up value. Only bytes the program defines
   may then match the oracle.
1. Hold `reset_i` high and write the whole image through the ROM load port,
   one byte per edge; then release reset.
2. On every rising edge, require `fault_o`, `locked_o` and `stopped_o` low
   and read `retirement_o`. Each valid retirement is compared field by field
   (PC before/after, opcode bytes and length, all byte registers, SP, IME,
   halted/stopped, interrupt classification) with the oracle. An interrupt
   retirement is accepted only when the oracle has IME set and an enabled
   flag pending; the oracle then pushes the return PC, enters the vector of
   the lowest pending bit, clears IME and acknowledges that flag. The run
   ends at a HALT retirement that no enabled interrupt can wake; `halted_o`
   must then be high.
3. Composed timing: within each run of instructions (between a HALT sleep or
   an interrupt entry and the next) the edges between retirements equal the
   oracle's summed machine cycles times `390625/16384` within one machine
   cycle, proving the real 23/24-edge cadence drives the CPU and the one-edge
   memory and peripheral latency causes no stall.
4. Interrupt timing: every interrupt retirement is a timer (bit 2, vector
   `$50`), joypad (bit 4, `$60`) or serial (bit 3, `$58`) entry taken from
   HALT exactly six machine cycles after its source tick: the flag becomes
   visible at the next machine boundary, which directly starts five-cycle
   dispatch without an extra opcode fetch
   ([core HAS](../core/HAS.md#complete-cpu-interface)). Exactly one timer
   entry at the oracle's TIMA reload tick plus six; exactly one joypad
   entry five ticks after the first boundary that sees its scheduled flag;
   one serial entry per oracle completion at its tick plus six, four in all.
   The oracle must have scheduled exactly
   two selected-line falls from the bench (the first press and the wake).
   Serial observation: the bytes seen on `serial_tx_valid_o`/
   `serial_tx_data_o` are exactly `"N2M"` + `$E7` and each is presented on
   the tick of the oracle's completion.
5. Exact signature: for WRAM, HRAM, VRAM and OAM, every byte the program
   defined (the model's defined set) is read back from the RTL store through
   the simulator hierarchy and compared with the model byte for byte; bytes
   the program never wrote carry no expectation. The IE bits the CPU sees and
   the IF flags equal the models'. The program must define at least 16 WRAM
   bytes and all 127 HRAM bytes. The oracle runs in strict mode and fails if
   the program ever reads a store byte before defining it.
6. Pinned evidence independent of the oracle: `$C00E`=`$FB` (TAC readback),
   `$C011`=`$00` and `$C012`=`$01` (DIV after its reset and 90 cycles later),
   `$C013`=`$A5` and `$C014`=`$E0` (reloaded TIMA and acknowledged IF after
   the interrupt), `$C0F0`=1, `$C0F1`=`$A5`, `$C0F2`=`$E0` (handler count and
   its TIMA/IF reads); joypad `$C017-$C020` = `FF EA D6 C2 F0 FF E0 E7 E0 E0`
   (no row; direction row, action row and both rows under Right+Up+A+Start;
   the raised flag; deselected; nothing raised after release; Down after the
   wake; acknowledged; no fall on the unselected row) and `$C0F3-$C0F5` =
   `01 E7 E0` (handler count, P1, IF); serial `$C021-$C026` =
   `FF 7F FE 5A 7E E0` (SB and SC after the last byte, SC and SB during the
   external-clock wait, SC after the cancel, IF) and `$C0F6-$C0F8` =
   `04 FF 7F` (handler count, SB, SC).
7. Negative controls: the WRAM comparison is re-run against the expected
   signature with one bit flipped and the serial string against one wrong
   byte; both must raise, proving the checks can fail.

Bounds: 260,000 system edges, 1,500 retirements, and the builder's 120-second
wall timeout. The expected run is about 193,400 edges including the
32,768-edge load and 1,247 retirements; the four 1024-tick serial transfers
are most of it.

Run:

```sh
python3 src/nand2mario/tools/cpu_sw.py \
  --source src/nand2mario/sw/system/system_smoke.asm \
  --layout src/nand2mario/sw/system/layout.json --entry system_smoke::start \
  --output workdir/nand2mario/system/software
N2M_SYSTEM_IMAGE=workdir/nand2mario/system/software/program.gb \
  python3 tools/build/build.py test n2m_system
```

The regression entry `registry:n2m_system:test` performs both steps through
`src/nand2mario/tools/system_regression.py` in fresh output directories.

## `n2m_system` background frame

The `n2m_system_background` cocotb target runs the same top with the image
built from [`background.asm`](../../../../src/nand2mario/sw/system/background.asm)
(`N2M_SYSTEM_IMAGE`, below `workdir/`). The program, with the LCD off, writes
three tiles at `$9000` and tile `$FF` at `$8FF0`, fills the `$9C00` map with
`(row + column) & 3` (3 becomes `$FF`), sets SCY `$73`, SCX `$65` and BGP
`$1B`, enables the LCD with LCDC `$89` (map `$9C00`, signed tile data,
background on), reads LCDC, SCY, SCX and BGP back into `$C000-$C003`, clears
IF, sets IE to VBlank, enables interrupts and HALTs. The first VBlank wakes
it into the handler at `$0040` (the layout's `VBLANK` vector slot), which
counts the entry and records LY and IF; the main program then disables IE,
stores the count, LY and IF at `$C004-$C006` and HALTs for good with the LCD
on. Scroll values make the background wrap in both directions and give a
fine scroll of 5.

Oracle: the smoke's CPU, memory, timer and interrupt-flag models plus the
PPU's static LCD registers (LCDC, SCY, SCX, LYC, BGP read back as written) and
a predicted VBlank. The test never reads PPU state: it records the active
edge of the first public `frame_start_o` pulse, which the video HAS fixes at
the dot pulse ending LCD dot `92 + SCX[2:0]`; from the timebase contract
(`floor(edges * 65536 / 390625)` dot pulses) it derives the dot pulse count
at LCD enable, the edge of the VBlank entry pulse (LCD dot `144 * 456 - 1`),
the first machine boundary at which the IF flag is visible (the flag is
registered one edge after the pulse) and the LY value of any later register
read.

Sequence and checks:

0. Power-up garbage, ROM load during reset and the retirement-by-retirement
   comparison with the oracle as in the smoke, including the interrupt entry
   rule. No pixel may appear while the oracle's LCDC.7 is clear.
1. Interrupt timing: exactly one interrupt retirement occurs, for bit 0
   (vector `$40`), and its tick equals the predicted visibility boundary plus
   five (dispatch starts at that boundary, with no extra wake fetch).
2. After the final HALT: every program-defined VRAM byte (48 + 16 + 1024)
   and WRAM byte matches the oracle; `$C000-$C003` equal the LCDC/SCY/SCX/BGP
   values written; `$C004-$C006` equal 1, 144 and `$E0` (one entry, LY read
   in line 144, VBlank acknowledged) independently of the oracle; IE is 0.
3. Frame capture: from the next `frame_start_o`, every `pixel_valid_o` pulse
   is consumed in order; coordinates must advance `(0,0), (1,0), ...,
   (159,143)` with `line_start_o` and `frame_start_o` agreeing, and the next
   `frame_start_o` must follow after `70224 * 390625/65536` system edges
   within one dot. The 23,040 shades equal
   [`render_background`](../../../../src/nand2mario/dv/video/ppu_model.py)
   over the oracle's VRAM and registers, pixel for pixel, and the frame uses
   all four shades. Afterwards the IF VBlank bit is set again (frames keep
   coming) while the CPU stays halted with IE 0. The frame is written as
   `frame.png` under the target's test directory.
4. Negative control: the frame comparison is re-run with one expected pixel
   changed and must raise.

Bounds: 2,000,000 system edges, 30,000 retirements, the builder's 300-second
wall timeout and a 60 ms simulated-time guard. The expected run is about
1.4 million edges: 32,768 for the load, about 500,000 for the program, one
frame waiting for the VBlank interrupt and up to two frames of capture.

Run:

```sh
python3 src/nand2mario/tools/cpu_sw.py \
  --source src/nand2mario/sw/system/background.asm \
  --layout src/nand2mario/sw/system/background_layout.json --entry background::start \
  --output workdir/nand2mario/system_background/software
N2M_SYSTEM_IMAGE=workdir/nand2mario/system_background/software/program.gb \
  python3 tools/build/build.py test n2m_system_background
```

The regression entry `registry:n2m_system_background:test` performs both
steps through `src/nand2mario/tools/system_regression.py --program
system_background` in fresh output directories.

## `n2m_system` objects frame

The `n2m_system_objects` cocotb target runs the same top with the image
built from [`objects.asm`](../../../../src/nand2mario/sw/system/objects.asm)
(`N2M_SYSTEM_IMAGE`, below `workdir/`). The program, with the LCD off,
writes eight tiles at `$8000` (blank, a checker of colors 1 and 3, stripes
of color 2, four sprite shapes with transparent holes, diagonals), fills
the `$9800` map with the checker except blank cells where
`(row + column) & 3 = 0`, fills the `$9C00` map with stripes and diagonals
alternating by row and column, copies a 40-entry OAM table into the WRAM
shadow `$C100-$C19F` and the eight-byte DMA routine into HRAM `$FF80`, sets
SCY 12, SCX 3, BGP `$E4`, OBP0 `$D8`, OBP1 `$6C`, WY 80 and WX 100, enables
the LCD with LCDC `$F3` (window map `$9C00`, window on, `$8000` tiles, map
`$9800`, 8x8 objects, objects on, background on), reads the eight LCD
registers and the DMA register back into `$C000-$C008`, clears IF, sets IE
to VBlank, enables interrupts and HALTs. The first VBlank wakes it into the
handler at `$0040`, which counts the entry, records LY, calls the HRAM
routine with page `$C1` (the routine writes DMA, then waits 40 x 4 machine
cycles in HRAM and returns), records the DMA readback and IF, and returns;
the main program then disables IE, stores the count, LY, DMA and IF at
`$C009-$C00C` and HALTs for good with the LCD on. The OAM table puts a
hidden X-0 object plus twelve overlapping objects with descending X on
screen lines 50-57 (thirteen candidates, ten kept, the smallest X wins the
overlaps), two objects sharing an X on line 100 (the lower index wins and
its holes show the other), a priority object over the checker (visible only
on blank cells), OBP1, Y-flip and both-flip objects, a priority object and an
OBP1 object over the window stripes, an object at X 168 and objects on all
four screen edges.

Oracle: the background test's CPU, memory, timer, interrupt-flag and LCD
register models plus the object/window registers and the Python
[DMA model](../../../../src/nand2mario/dv/dma/dma_model.py): a write to
the DMA register copies the source page into the memory model's OAM at
once (the program never touches OAM while the transfer runs), and the
retirement comparison therefore also proves the HRAM routine ran from
defined HRAM bytes.

Sequence and checks:

0. Power-up garbage, ROM load during reset, the retirement-by-retirement
   comparison and the VBlank entry prediction as in the background test.
1. DMA window: the DMA block's `active_o` is sampled every edge; it rose
   exactly at the retirement tick of the routine's `LDH [$FF46], A` (the
   write lands in the machine cycle before the retiring one, so the
   retiring cycle is the armed cycle), stayed high for exactly 160 machine
   cycles, and every instruction that retired while it was high (at least
   80) had its PC in HRAM.
2. After the final HALT: every program-defined VRAM (128 + 2048), WRAM, HRAM
   and OAM byte matches the oracle; all 160 OAM bytes are defined and equal
   the WRAM shadow; `$C000-$C008` equal the eight register values and `$00`
   (DMA before any write); `$C009-$C00C` equal 1, 144, `$C1` and `$E0`
   independently of the oracle; IE is 0.
3. Frame capture as in the background test; the 23,040 shades equal
   [`render_frame`](../../../../src/nand2mario/dv/video/ppu_model.py) over
   the oracle's VRAM, OAM shadow and registers, pixel for pixel. The
   renderer's coverage counts must show exactly 64 x 67 window pixels and 8
   overflow lines, at least 300 object pixels, 20 priority-covered pixels,
   one tie, one lower-X win, one X flip, one Y flip and one OBP1 pixel, and
   the frame uses all four shades. The frame is written as `frame.png`
   under the target's test directory.
4. Negative controls: the frame comparison rejects a changed window pixel
   and a changed sprite pixel.

Bounds: 3,000,000 system edges, 30,000 retirements, the builder's 300-second
wall timeout and a 120 ms simulated-time guard. The expected run is about
1.9 million edges: 32,768 for the load, about 1.4 million for the program
(two map fills, the OAM and HRAM copies), one frame waiting for the VBlank
interrupt and up to two frames of capture.

Run:

```sh
python3 src/nand2mario/tools/cpu_sw.py \
  --source src/nand2mario/sw/system/objects.asm \
  --layout src/nand2mario/sw/system/objects_layout.json --entry objects::start \
  --output workdir/nand2mario/system_objects/software
N2M_SYSTEM_IMAGE=workdir/nand2mario/system_objects/software/program.gb \
  python3 tools/build/build.py test n2m_system_objects
```

The regression entry `registry:n2m_system_objects:test` performs both
steps through `src/nand2mario/tools/system_regression.py --program
system_objects` in fresh output directories.

## `n2m_system` MBC1

The `n2m_system_mbc1` cocotb target runs the same top with a 1 MiB / 32 KiB
cartridge backing (the target's parameters) and the image built from
[`mbc1.asm`](../../../../src/nand2mario/sw/system/mbc1.asm): the 32 KiB
direct image the assembler produces (bank 0 code at `$0150`, the bank
template routine at `$4000` and the bank number `1` at `$7FFE`) is expanded
by [`mbc1_image.py`](../../../../src/nand2mario/tools/mbc1_image.py) into 64
banks, each a copy of the template with its own bank number at bank offset
`$3FFE` and the pattern `(bank * $25 + offset - $3F00) & $FF` at
`$3F00-$3FFD`, with header type `$03`, ROM size `$05`, RAM size `$03` and
both checksums recomputed. `N2M_SYSTEM_IMAGE` names the expanded image
below `workdir/`.

The program enables RAM, copies a position-independent routine to `$C800`
and runs it: in mode 1 it writes two bytes into each of the four RAM banks,
reads RAM bank 2 back, reads the bank-32 pattern and number through the
mode-1 low window (BANK2 = 1) and the bank-33 number through the high
window, shows that BANK2 = 2 masks to bank 0 in the low window and bank 1 in
the high window on a 64-bank image, then returns to mode 0 and reads RAM
bank 0. Back in bank-0 code it disables RAM (`$FF`), drops a write,
re-enables with `$1A`, disables with `$0B`, re-enables with `$FA`, and for
ten (BANK1, BANK2) pairs calls the routine at `$4000` of the selected bank,
which stores its own number and pattern byte: banks 1, 2, 1 (zero selects
one), 31, 33, 63, 33, 5 (69 & 63), 1 (`$21` keeps five bits) and 35. It
stores the entry count and HALTs; no interrupt is enabled.

Oracle and checks: the smoke's CPU oracle over the memory map whose
cartridge is the [Python MBC1 model](../cartridge/DV.md#oracle), strict, so
a read of an unloaded ROM byte or an unwritten RAM byte fails. Power-up
garbage fills the RAM backing and the map stores; the 1 MiB ROM store is
defined entirely by the load, so its simulator handle is left alone. Every
retirement is compared with the oracle, the fetch bank of each retirement is
recorded (code must execute from bank 0 and from every table bank), and the
23/24-edge cadence check proves the on-chip backing stalls nothing. After
the HALT every program-defined WRAM byte and every written cartridge RAM
byte (exactly eight: two per bank at physical `$0000`, `$1FFF`, `$2000`,
`$3FFF`, `$4000`, `$5FFF`, `$6000`, `$7FFF` holding `$50`-`$53` and
`$60`-`$63`) is read back from the RTL stores and compared, and the WRAM
signature `$C000-$C01F` is pinned independently of the oracle (RAM bank 2
`$52`, the bank-32 pattern byte, `$20`, `$21`, `$C3`, `$01`, `$50`, `$60`,
`$FF`, `$50`, `$FF`, the ten bank number/pattern pairs and the count 10).
Negative control: the WRAM comparison must reject one flipped byte.

Bounds: 2,000,000 system edges (1,048,576 of them the load), 2,000
retirements and the builder's 300-second wall timeout; the expected run is
about 1.09 million edges and 837 retirements.

Run:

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

The regression entry `registry:n2m_system_mbc1:test` performs all three
steps through `src/nand2mario/tools/system_regression.py --program
system_mbc1` in fresh output directories.

## `n2m_system` VGA frame

The `n2m_system_vga` cocotb target runs the same top with the same
background image (`N2M_SYSTEM_IMAGE`, below `workdir/`) and the same
retirement-by-retirement oracle as the background frame test (power-up
garbage in every store including the three frame-store banks, ROM load
during reset, the VBlank interrupt entry rule, the halt with the LCD on).
It then:

1. Captures one PPU frame from the next public `frame_start_o` in pixel
   order and compares it with `render_background` over the oracle's VRAM
   and registers (`frame.png`).
2. Waits for the first `pixel_start_o` that follows the completion by more
   than the display's output latency (the origin at or after the
   completion swaps that frame in; a later identical frame may replace it
   first, which the static content makes indistinguishable), requires
   `display_valid_o` high, and captures all 420,000 output clocks of that
   frame on the system's VGA pins, sampled on falling edges.
3. Requires every clock to equal the [display model's](../display/DV.md#oracle)
   `expected_frame` of the captured PPU frame: syncs at the common contract
   positions, black blanking and border, the 3x scaled centered image in
   the grey palette (`vga.png`); the next `pixel_start_o` follows after
   exactly 420,000 clocks.
4. Negative control: the VGA comparison is re-run with one source pixel
   changed and must raise; the frame uses all four shades.

Bounds: 2,600,000 system edges, 30,000 retirements, the builder's
300-second wall timeout and a 120 ms simulated-time guard. The expected
run is about 2.1 million edges.

Run:

```sh
python3 src/nand2mario/tools/cpu_sw.py \
  --source src/nand2mario/sw/system/background.asm \
  --layout src/nand2mario/sw/system/background_layout.json --entry background::start \
  --output workdir/nand2mario/system_vga/software
N2M_SYSTEM_IMAGE=workdir/nand2mario/system_vga/software/program.gb \
  python3 tools/build/build.py test n2m_system_vga
```

The regression entry `registry:n2m_system_vga:test` performs both steps
through `src/nand2mario/tools/system_regression.py --program system_vga` in
fresh output directories.

## `n2m_system` SDRAM boot

The `n2m_system_sdram` cocotb target runs the fixture
[`n2m_system_sdram_fixture`](../../../../src/nand2mario/dv/system/n2m_system_sdram_fixture.sv):
`n2m_system` with `CART_SDRAM` set and the loader at 8 clocks per bit, the
owned [SDRAM device model](../storage/DV.md#oracles) on the `dram_*` pins
(garbage-filled from `FILL_SEED`) and a host-side pair of common UART PHYs
so the bench exchanges loader frames byte by byte using the host tool's
encoder. The image is [`sdram_boot.asm`](../../../../src/nand2mario/sw/system/sdram_boot.asm)
expanded by [`mbc1_image.py`](../../../../src/nand2mario/tools/mbc1_image.py)
into 8 banks (128 KiB, header type `$03`, ROM size `$02`, RAM size `$03`).

Sequence and checks:

0. Power-up garbage in the map stores (the SDRAM fills itself); `reset_i`
   released; `core_reset_o` stays high while the SDRAM initializes: a PING
   sent at once answers with `initialized` clear and `held` clear, from
   clock 5038 `core_reset_o` is low and a PING answers `initialized`.
1. HOLD (response `held`, `core_reset_o` high), then 512 WRITE frames of
   256 bytes, each answered OK with its offset and length echoed; the load
   takes about 12.9 million clocks.
2. Negative control: a WRITE of the first chunk with inverted data and a
   corrupted CRC answers BAD_CRC; every 16th chunk and the last are READ
   back and equal the image, and the device model holds the header byte.
3. RELEASE (`core_reset_o` low). Retirements are recorded from before the
   RELEASE frame, because the core leaves reset when the loader executes the
   command, before the response is on the wire. Every retirement matches
   the smoke's CPU oracle over the memory map whose cartridge is the MBC1
   model (strict), no interrupt occurs, the fetch bank of each retirement is
   recorded (code executes from bank 0 and from every switched bank 1-7),
   and the 23/24-edge cadence check proves the SDRAM backing stretches no
   instruction. The program copies a mode-1 routine to WRAM, writes two
   bytes into each of the four RAM banks, reads RAM bank 3 and two bytes
   through the mode-1 low window with BANK2 = 1 (32 masks to bank 0 on an
   8-bank image: both read bank 0's unused `$FF`), returns to mode 0,
   reads RAM bank 0 and disabled RAM, visits banks 1-7 through the high
   window (number and pattern byte each), checks BANK1 = 9 masks to bank 1
   on an 8-bank image, stores the count and HALTs.
4. After the HALT: every program-defined WRAM byte matches the oracle and
   `$C000-$C014` is pinned independently (`$53`, `$FF`, `$FF`, `$60`,
   `$FF`, the seven number/pattern pairs, `$01`, `$07`).
5. HOLD again, then the oracle's eight defined cartridge RAM bytes
   (`$50-$53` at bank offsets 0 and `$60-$63` at `$1FFF`) are READ back
   over the UART one by one and compared, two 256-byte RAM READs cover a
   bank start and the RAM end, and no line event flag was raised during the
   run.
6. Negative control: the WRAM comparison must reject one flipped byte.

Bounds: 30,000,000 system edges, 1,500 retirements, the builder's
900-second wall timeout (a recommendation) and a 1.5 s simulated-time
guard; the expected run is about 13.8 million edges, 586 retirements and
2.5 to 6 minutes of wall time depending on host load, almost all of it the
UART load at 8 clocks per bit.

Run:

```sh
python3 src/nand2mario/tools/cpu_sw.py \
  --source src/nand2mario/sw/system/sdram_boot.asm \
  --layout src/nand2mario/sw/system/sdram_boot_layout.json --entry sdram_boot::start \
  --output workdir/nand2mario/system_sdram/software
python3 src/nand2mario/tools/mbc1_image.py \
  --input workdir/nand2mario/system_sdram/software/program.gb \
  --output workdir/nand2mario/system_sdram/software/cartridge.gb --banks 8
N2M_SYSTEM_IMAGE=workdir/nand2mario/system_sdram/software/cartridge.gb \
  python3 tools/build/build.py test n2m_system_sdram
```

The regression entry `registry:n2m_system_sdram:test` performs all three
steps through `src/nand2mario/tools/system_regression.py --program
system_sdram` in fresh output directories.
It sits in mario `level2`: its calibration measured
574 s and a review rerun 382 s, which on top of the rest of mario `level1`
(another 500 to 600 s of a whole-group run at two or three jobs) would put
that group well past its soft 600-second budget. It remains required
acceptance for the SDRAM backing and is run explicitly
(`regress.py run --area mario --level level2`).

## `n2m_system` direct preload

The `n2m_system_preload` cocotb target runs `n2m_system` itself (on-chip
backing, 128 KiB / 32 KiB set by the target's parameters, loader at 8 clocks
per bit) with the [SDRAM boot image](#n2m_system-sdram-boot). The bench plays
the host on `uart_rx_i`/`uart_tx_o` at the bit level and drives the direct
preload port. It guards the routing of the shared load port: before the fix,
the first direct write after reset delivered its response to the idle loader
and tripped `u_loader.load_response_requested`.

Sequence and checks:

0. Power-up garbage in every store and in the mapper's header registers;
   reset released; `core_reset_o` low at once (the on-chip backing needs no
   initialization).
1. The whole image is written through the direct preload port, starting
   right after reset with the console core running whatever the backing
   holds; each write is held until `rom_load_ready_o` accepts it, which the
   on-chip backing does on every second edge (one write outstanding). Every load response
   belongs to the direct port; the loader's assertion and the system's
   `system_load_response_requested` are live throughout.
2. PING (initialized, not held, no flags) and HOLD over the UART; 256-byte
   READs at six offsets (start, header page, bank 1, bank 1 end, bank 4
   pattern area, image end) equal the image, proving the direct writes landed
   and the loader receives exactly its own responses.
3. With the core held: a 16-byte direct patch in bank 4's unused pattern
   bytes, READ back over the UART; a UART WRITE restoring the original
   bytes; a direct rewrite of the same bytes right after that frame; a
   final READ shows the original. The mapper's header registers hold the
   image's header captured from the direct preload.
4. RELEASE and the SDRAM boot test's verification: every retirement matches
   the oracle at the unstretched cadence, code executes from banks 0-7, the
   exact and pinned WRAM signature, and after a second HOLD the cartridge RAM
   read back over the UART, with the WRAM negative control.

Bounds: 3,000,000 system edges and the builder's 300-second wall timeout.

`n2m_system_sdram_preload` runs the same scenario on the
[SDRAM boot fixture](#n2m_system-sdram-boot) (SDRAM backing, host PHYs, the
fixture now passes the direct preload port through). Before step 1 a direct
write of byte 0 is presented while system reset is still high: `rom_load_ready_o`
stays low through reset and the SDRAM power-up (the core stays in reset
too), rises only once the SDRAM initialized (within a few clocks, between
the now-running core's fetches, which win a shared edge), the held write is
accepted on that edge and lands in the device model. The preload then
runs through the controller at its own pace (each write held until ready),
and after the verification the device model holds the header word and the
last word of bank 7. Bounds: 4,000,000 system edges and the builder's
900-second wall timeout.

The regression entries `registry:n2m_system_preload:test` and
`registry:n2m_system_sdram_preload:test` build and expand the image through
`src/nand2mario/tools/system_regression.py --program system_preload` and
`--program system_sdram_preload` in fresh output directories.

## `n2m_system` frame snapshot

The `n2m_system_snapshot` cocotb target runs `n2m_system` (on-chip backing,
32 KiB / 8 KiB, loader at 8 clocks per bit) under
[`test_system_snapshot.py`](../../../../src/nand2mario/dv/system/test_system_snapshot.py)
with the owned [`snapshot.asm`](../../../../src/nand2mario/sw/system/snapshot.asm):
the background program's tiles and diagonal map, the LCD turned on, and a
VBlank handler that adds 3 to SCX and 1 to SCY every frame, so consecutive
frames differ. The image is written through the direct preload port during
reset; the bench is the UART host on `uart_rx_i`/`uart_tx_o` (an
edge-triggered bit-level receiver) and sends the
[capture tool's](../../../tools/n2m-board/SPEC.md#frame-snapshot) exact
request sequence (`frame_snapshot.plan_frames`), decoding each record with
the tool's `parse_record`.

The PPU frame oracle is the public pixel stream: every completed frame is
recorded under its completion number since the core reset, which is the
frame ID the display assigns. Sequence and checks:

0. Power-up garbage in every store and the three frame banks; the image
   preloaded; reset released.
1. Before the first frame: SNAP_PIN answers NO_FRAME and SNAP_READ
   NOT_PINNED; then the bench waits for `display_valid_o`.
2. Three snapshots, one PPU completion apart at least. Each: every
   response OK, the 5,768-byte record and the closing header with equal
   identity, the on-screen flag set at the pin and at the end, the decoded
   shades equal pixel for pixel to the PPU frame of the record's ID, and no
   `frame_swapped_o` pulse between the pin and the closing release (the
   display is frozen while pinned). During the first pin, before any read,
   one whole VGA output frame is captured and equals the decoded frame
   scaled 3x and centred, clock by clock; the same comparison with one
   changed source pixel must fail (negative control).
3. The IDs strictly increase and the three pictures differ.
4. SNAP_PIN, then HOLD: the core reset clears the pin, so SNAP_READ answers
   NOT_PINNED and SNAP_PIN NO_FRAME; RELEASE.

Bounds: 9,000,000 system edges and the builder's 900-second wall timeout;
the run is about 4.6 million edges and about a minute (each snapshot is
about 750,000 edges because a simulated byte time of 80 clocks is far
shorter than the pixel-byte read at the board's 2,170-clock byte time).
The regression entry `registry:n2m_system_snapshot:test` assembles the
program through `src/nand2mario/tools/system_regression.py --program
system_snapshot` in a fresh output directory.

## Limits

These tiers prove CPU execution out of RTL memory with the real timebase, the
timer, joypad and serial paths through the interrupt-flag register, the
bench-driven button input and the serial observation port, the
background layer of one static frame through CPU-written VRAM with one
VBlank interrupt, the complete picture (window, objects, OAM DMA from the
VBlank handler) of a second static frame, MBC1 ROM/RAM banking through the
mapper and the on-chip backing with code executing from switched banks,
the background frame on the VGA pins through the display tier, the UART
load of a multi-bank image into the SDRAM backing with the console booting
from it at full speed, and the UART readback of displayed frames of a
running program. They do not exercise STAT interrupts end to end (covered by the
[video DV plan](../video/DV.md)), the bank policy under frame drops,
repeats and LCD off (covered by the [display DV plan](../display/DV.md)),
mid-frame register changes, UART forwarding of the serial port, audio, STOP
entry and wake in the composition (the core test owns the STOP policy and
wake contract), the loader at 115200 baud, Quartus synthesis or the board;
those are later tiers of the
[system HAS](HAS.md#acceptance-tiers).

## Original menu/library scenario

The [menu/library verification contract](../sw/menu.md#verification)
owns `n2m_library`, `n2m_system_menu` and `n2m_system_menu_sdram`. The system
scenarios build the unchanged menu and original test images, load the actual
library backing through their public transports, and check
source pixels against the independent layout/font model. They observe real
core resets around direct and MBC1 game selection/return. The existing
ordinary cartridge targets continue with the library option disabled.

The project target unit tests require every registered `n2m_system` consumer
to list the library package and engine before the system module, including
ordinary cartridge, licensed-game and PPU-trace targets. The capacity assertion
references the library package even when the library option is disabled. Each
Mario UART consumer also lists the common type package before both UART
modules. Missing, duplicate and late dependencies are rejected by negative
source-list tests; the licensed-game target retains its default-off library
configuration and separately pinned program inputs.

## Licensed game compatibility

The `n2m_system_games` target and
[`test_system_games.py`](../../../../src/nand2mario/dv/system/test_system_games.py)
exercise unmodified pinned games on this same system. The
[game qualification contract](../game-qualification.md) owns the finite
scenarios, acquisition/license checks, independently generated DMG title
oracles, input observations, evidence and hardware handoff. These compatibility
runs complement the precise instruction and peripheral oracles above; they do
not establish full game correctness or physical acceptance.

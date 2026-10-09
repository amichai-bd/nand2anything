# nand2mario DE10-Lite board verification

The additional 25 MHz [DE2-115 profile](DE2-115.md) preserves this DE10-Lite
contract and owns its electrical adapter and verification.

## Board smoke: `n2m_de10_lite`

Target `n2m_de10_lite` (seed 97, directed; 8,000,000-edge simulated bound;
900 s wall bound, a recommendation) elaborates
[`n2m_de10_lite_fixture`](../../../../src/nand2mario/dv/fpga/n2m_de10_lite_fixture.sv):
the real board top with the portable clock and JTAG backends, the owned
[SDRAM device model](../storage/DV.md) on its SDRAM pins and the resolved
`DRAM_DQ` bus between them. The model drives the bus only in its CL2 read
window, and a fixture assertion fails on contention. It is clocked by the
inverse of the `DRAM_CLK` pin, so a wrong pin phase reaches the model as a
wrong capture edge and returns its poison word. The target sets
`UART_CLKS_PER_BIT` 8 (the loader's simulation rate) and `HEARTBEAT_BIT` 20
so the heartbeat toggles inside the run. The regression entry
`registry:n2m_de10_lite:test` assembles the owned background program with
the system recipe (`--program de10_lite`) first. The
[test](../../../../src/nand2mario/dv/fpga/test_de10_lite.py) plays the board
and the host and checks, from the pins wherever a pin exists:

1. **Clock and reset.** With KEY0 pressed the core-reset LED is lit and the
   lock LED dark; after release, lock is reported and the board reset
   releases within three system edges while the core stays held (LEDR1)
   until the SDRAM is initialized; `DRAM_CKE` is high and `DRAM_CS_N` low.
   CPU status LEDs, button and serial LEDs and every digit read zero.
2. **Load over the UART pins.** An 8-N-1 host bit-bangs `UART_RXD` and
   samples `UART_TXD` at mid-bit with the [loader](../uart/HAS.md) frame
   encoder: a PING before initialization reports an uninitialized backing;
   after initialization the core runs and a PING reports it initialized;
   HOLD resets the core (LEDR1); every 256-byte WRITE chunk of the 32 KiB
   image is acknowledged with its offset and length; READs of the first two
   and the last chunk return the image, and the cartridge-type header byte
   is in the device model's array; RELEASE starts the core.
3. **Program.** The program runs from SDRAM to its final HALT (IE cleared)
   with no fault, lockup or STOP LED; the halted LED is lit and HEX3..HEX0
   decode to the last retired `pc_after`, HEX5..HEX4 to `00` with the serial
   LED dark. Every retirement is not re-checked here: the
   [VGA frame test](../system/DV.md#n2m_system-vga-frame) owns the oracle
   comparison of this program and the
   [SDRAM boot test](../system/DV.md#n2m_system-sdram-boot) the SDRAM
   execution cadence.
4. **VGA.** One PPU frame observed on the system's pixel stream uses all
   four shades; the next complete 640x480 output frame captured clock by
   clock on `VGA_R/G/B/HS/VS` equals that frame scaled and centered by the
   independent display model, with the display-valid LED lit. A one-pixel
   corruption of the expectation must be rejected. The capture is written
   to `board_vga.png` under the test directory.
5. **Heartbeat.** LEDR7 equals bit 20 of the edge count since reset release,
   sampled away from a toggle, after at least two toggles.
6. **JTAG joypad.** A bench host drives the portable TAP like the Intel hub
   (TCK at a quarter of the system clock, seven late-TDI padding bits) and
   checks every status word: clean reset status; Start (`5A`) pressed;
   Up (`E0 75`) pressed with Start held; both released across two commands
   (`F0 5A E0 F0`, `75`), proving the prefix state spans commands; an
   unmapped key's make and break leave the joypad unchanged. The joypad
   byte and the button LED are checked after each step.
7. **Board fallback.** `SW` Right and B, then KEY1 (Start), reach the joypad
   within three sample periods; a switch pulse of one third of a sample
   period never does.

Every press is checked on `n2m_system.buttons_i`, the joypad's input; the
joypad's own register behavior is the [joypad DV](../joypad/DV.md)'s.
The board top's Quartus-only files are never simulated.

## Structural and tool checks

[`test_n2m_board.py`](../../../../src/nand2mario/tools/tests/test_n2m_board.py)
runs without Quartus or a board. It checks that every port bit of the board
top has exactly one distinct pin; that shared pins equal the nand2doom
DE10-Lite manifest; that the Quartus list selects only the Intel clock,
JTAG and RAM backends (plus `n2a_jtag_virtual`) and no DV file, the
simulation target only the portable ones, and that the two closures are
otherwise identical; manifest rejections (clock, duplicate pin, escaping
source, unknown key, parameter name, timeout); a write-free plan; the staged
QSF's `SYNTHESIS=1`, parameters and pins; output confinement; the button
translation against the RTL map; inert joypad and programming dry runs and
their refusals; the exact `quartus_pgm` command; and CLI help. The common
backend scanner covers this manifest through its `src/*/cfg/*quartus*.json`
glob.

## Hardware evidence

The Quartus build of the manifest is a separate stage: record the command,
tool version, source revision, fitted resources, every corner's slack and
Fmax and the warning set in the PR. Programming and observed monitor
behavior require owner authorization and the board webcam procedure; they
are not part of this plan's automated gates.

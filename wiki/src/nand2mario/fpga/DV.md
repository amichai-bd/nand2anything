# nand2mario board verification

## Board smoke: `n2m_de10_lite`

Target `n2m_de10_lite` (seed 97, directed; 8,000,000 edges; 900 s wall, a
recommendation):
[`n2m_de10_lite_fixture`](../../../../src/nand2mario/dv/fpga/n2m_de10_lite_fixture.sv)
holds the real top with the portable clock and the common Virtual JTAG stub, the
[SDRAM model](../storage/DV.md) on the resolved `DRAM_DQ` (driven only in
its CL2 window; contention asserted) clocked by inverted `DRAM_CLK`, so a
wrong pin phase returns poison. `UART_CLKS_PER_BIT` 8, `HEARTBEAT_BIT` 20.
`registry:n2m_de10_lite:test` first assembles the background program
(`--program de10_lite`). The
[test](../../../../src/nand2mario/dv/fpga/test_de10_lite.py) checks from
the pins:

| Step | Expectation |
| --- | --- |
| Clock and reset | KEY0 held: LEDR1 lit, lock dark; after release lock, board reset releases within three edges, core held (LEDR1) until SDRAM init; `DRAM_CKE` high, `DRAM_CS_N` low; status LEDs and digits zero. |
| UART load | Bit-banged 8-N-1 host with the [loader](../uart/HAS.md) encoder: PING uninitialized, then initialized with the core running; HOLD (LEDR1); every 256-byte chunk of the 32 KiB image acknowledged; first two and last chunks READ back; header type byte in the model; RELEASE. |
| Program | Runs from SDRAM to HALT; no fault, lock or STOP LED; halted LED; HEX3..0 the last `pc_after`, HEX5..4 `00`, serial LED dark. Retirement oracle and SDRAM cadence belong to the [VGA frame](../system/DV.md#n2m_system-vga-frame) and [SDRAM boot](../system/DV.md#n2m_system-sdram-boot) tests. |
| VGA | A four-shade PPU frame; the next 640x480 frame on `VGA_R/G/B/HS/VS` equals the display model's scaled image, display-valid LED lit; a one-pixel corruption must fail (`board_vga.png`). |
| Heartbeat | LEDR7 equals bit 20 of the edge count, after two toggles. |
| JTAG joypad | Common `sld_virtual_jtag` stub under the board's `n2a_jtag_virtual`, driven by the common [stub host](../../../../src/common/dv/jtag/vjtag_stub_host.py) like the Intel hub (TCK a quarter of the clock, seven late-TDI padding bits), every status word checked: reset; Start (`5A`); Up (`E0 75`) with Start held; both released across commands (`F0 5A E0 F0`, `75`); an unmapped key changes nothing; joypad byte and LED after each. |
| Fallback | `SW` Right and B, then KEY1 (Start), reach the joypad within three sample periods; a one-third-period pulse never does. |

Presses are checked on `n2m_system.buttons_i`; Quartus-only files are never
simulated.

## Structural and tool checks

[`test_n2m_board.py`](../../../../src/nand2mario/tools/tests/test_n2m_board.py)
(no Quartus or board): one distinct pin per port bit; shared pins equal the
nand2doom manifest; the Quartus list has only Intel clock, JTAG, RAM backends
(plus `n2a_jtag_virtual`) and no DV file, the simulation target only
portable ones, closures otherwise identical; manifest rejections (clock,
duplicate pin, escaping source, unknown key, parameter name, timeout);
write-free plan; staged QSF `SYNTHESIS=1`, parameters, pins; output
confinement; button translation against the RTL map; inert joypad and
programming dry runs and refusals; exact `quartus_pgm`; CLI help. The
common backend scanner covers the manifest via `src/*/cfg/*quartus*.json`.

## DE2-115 board smoke: `n2m_de2_115`

The [DE2-115 profile](HAS.md#de2-115-profile) runs the same smoke (seed 97,
1800 s wall, a recommendation) plus: every VGA pixel sampled at the DAC
rising edge, nibble replication, constant DAC controls, upper byte masks,
and the full 5,768-byte snapshot record over UART against the PPU frame.
Structural tests compare shared pins and standards, source closures,
device/family and inert plans, and refuse wrong receipt hashes and IDCODEs.
`CART_LIBRARY=1` is covered by the system menu scenario.

## Hardware evidence

Quartus builds record command, tool version, source revision, resources,
per-corner slack and Fmax and warnings in the PR. Programming and observed
behavior need owner authorization and the board webcam procedure.

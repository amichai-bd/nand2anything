# Virtual JTAG keyboard verification

## Strategy

`python3 tools/build/build.py test n2a_jtag_keyboard_contract` composes the
endpoint with sink `n2a_jtag_keyboard_fixture.sv` (ready always or for exactly
`limit` bytes, recording handshakes). `test_jtag_keyboard.py` drives the scan
ports as the hub does (`Bench.scan(pad=...)` adds leading hub bits) and checks
public behavior only. Seed 74; 500000 cycles / 120 s; `timescale 1ns/1ps`.

## Test map

| Behavior | Check |
| --- | --- |
| Delivery | Ordered Set-2 bytes; exact accepted/refused prefix and replay |
| IR handling | IR0/3 bypass; IR2 status without submit; IR change aborts a partial scan |
| Scan errors | Short scans (0, 1, 63 bits) latch the sticky error and fail closed |
| Hub padding | Pads 1, 7, 9 accept the last 64 bits with unchanged status readout; per pad, the pre-fix first-64-bit capture would be malformed, so that RTL fails as it did on the board |
| Protocol errors | Malformed framing and wrong sequence latch their first failure |
| Clocks and reset | Stopped TCK while system delivery continues; reset at every offered prefix |
| Busy and wrap | Busy submission refused without overwrite; sequence wrap |

## Consumer compositions

The `Bench` is the base for consumer tests:

| Consumer target | Adds | Owner |
| --- | --- | --- |
| `n2l_jtag_keyboard_contract`, `n2l_jtag_host_session` | `n2l_ps2` FIFO, MMIO CONTROL/DATA, physical receiver | [nand2linux input DV](../../nand2linux/input/DV.md#jtag-and-physical-input-composition) |
| `hack_jtag_keys` | `hack_ps2_keys`, KBD values | [nand2tetris system DV](../../nand2tetris/system/DV.md) |
| `n2d_jtag_input` | `n2d_ps2_keyboard`, physical, UART and CPU INJECT producers | [nand2doom io DV](../../nand2doom/io/DV.md#jtag-keyboard-input) |

Board-top targets elaborate the top's `n2a_jtag_virtual` on the
`sld_virtual_jtag` stub and play the hub with
[`vjtag_stub_host.py`](../../../../src/common/dv/jtag/vjtag_stub_host.py)
(`StubHost`: the same IR1/IR2 scans with seven hub pad bits, every status
word checked):

| Board target | Sink checked | Owner |
| --- | --- | --- |
| `n2d_de10_lite`, `n2d_de2_115` | Input-FIFO writes `{extended, break, code}` | [nand2doom io DV](../../nand2doom/io/DV.md#jtag-keyboard-input) |
| `n2m_de10_lite`, `n2m_de2_115` | `n2m_scancode_buttons` joypad byte and LED | [nand2mario FPGA DV](../../nand2mario/fpga/DV.md) |

The nand2tetris and nand2linux board tops are linted, not simulated: their
fixture targets above compose the same endpoint-to-sink wiring.

The host protocol, persistent Tcl process and translation are covered
hardware-free by `tools/jtag/tests/test_n2a_jtag_keyboard.py`. Native fit,
timing and physical typing are each consumer's evidence.

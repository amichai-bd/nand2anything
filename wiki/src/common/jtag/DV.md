# Endpoint verification

The shared registry target `n2a_jtag_keyboard_contract` (`cfg/targets.json`;
`python3 tools/build/build.py test n2a_jtag_keyboard_contract`) composes the
endpoint with a test-owned sink in `src/common/dv/jtag/n2a_jtag_keyboard_fixture.sv`:
the test drives `inject_ready_i` (always ready, or ready for exactly `limit`
bytes) and records every accepted handshake. `test_jtag_keyboard.py` drives the
neutral scan ports as the hub presents them (`Bench.scan(pad=...)` models the
hub's leading junk bits and extra Shift-DR cycles) and checks only public wire
and status behavior: ordered Set-2 bytes, exact accepted/refused prefix and
replay, IR0/3 bypass and IR2 status with no submit, IR change aborting a
partial scan, short scans (0, 1, 63 bits) latching the sticky error and
failing closed, hub-padded scans (pad 1, 7, 9) accepting the last 64 bits with
unchanged status readout, malformed framing and wrong sequence latching their
first failure, stopped TCK while system delivery continues, reset at every
offered prefix, busy submission refusal without command overwrite, and
sequence wrap. The padded-scan block also asserts, per pad, that the first-64
bit capture of the pre-fix RTL would be a malformed command, so that RTL fails
this test as it failed on the board. Seed 74 is fixed; the run is bounded to
500000 cycles / 120 s; `timescale` is `1ns/1ps`.

The `Bench` is the base for consumer compositions. nand2linux
`n2l_jtag_keyboard_contract` (+`_12m5`) and `n2l_jtag_host_session` extend it
with the `n2l_ps2` FIFO, MMIO CONTROL/DATA and the physical receiver
([nand2linux input DV](../../nand2linux/input/DV.md#jtag-and-physical-input-composition));
nand2tetris `hack_jtag_keys` extends it with `hack_ps2_keys` and checks KBD
values ([nand2tetris system DV](../../nand2tetris/system/DV.md)); nand2doom
`n2d_jtag_input` extends it with `n2d_ps2_keyboard` and mixed physical, UART
and CPU INJECT producers ([nand2doom io DV](../../nand2doom/io/DV.md#jtag-keyboard-input)). The host
protocol, persistent Tcl process and translation are covered hardware-free by
`tools/jtag/tests/test_n2a_jtag_keyboard.py` ([tool SPEC](../../../tools/jtag/SPEC.md)).

`n2a_jtag_virtual` is board-only and has no simulation; board tops lint it
against `src/common/dv/jtag/sld_virtual_jtag_lint_stub.sv`. Native fit and
timing acceptance and physical typing are each consumer's evidence, not this
page's.

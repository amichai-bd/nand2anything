# Endpoint implementation

Both domains' records are `n2a_types_pkg` types (`jtag_keyboard_scan_t`,
`jtag_keyboard_system_t` and its `jtag_keyboard_phase_t` phase), so their
register names, which the board SDCs match, are unchanged by the package.

The TCK domain (`scan_q`) holds the shift register, the last admitted command,
the held response and a toggling request. Capture-DR loads the response with
live `busy`/`error` bits; Shift-DR shifts TDI in while counting up to 65 bits;
Update-DR under IR1 admits the command only when the scan was open, at least 64
bits were shifted and no command is outstanding, otherwise it sets the sticky
error. Because the hub delivers TDI late and pads the scan, the command is the
last 64 bits shifted (`shift_data` keeps shifting past 64), and the host still
reads the node's first 64 TDO bits because TDO is the shift register's LSB from
Capture-DR on. IR0/3 are a one-bit bypass flop.

The system domain (`q`) captures the command after `u_req` synchronization
(`KBD_IDLE` to `KBD_DECODE`), validates identity, count, reserved byte and
sequence, then for each byte offers one registered byte/valid (`KBD_OFFER`) and
samples the consumer's `inject_ready_i` into a register; `KBD_ACCOUNT`
increments the accepted prefix and cumulative total or terminates on refusal.
`KBD_FINISH` holds the
completion before the acknowledgement passes through `u_ack`. A duplicate
compares all 64 command bits and only acknowledges the already held response;
there is no separate replay register. Malformed and sequence errors preserve
the first error until reset.

Both protocol state and the scalar synchronizers use their destination
domain's common `n2a_reset_sync` output. Raw reset asynchronously asserts both
synchronizers; deassertion reaches state only after two local clocks, so a
stopped TCK retains scan-domain reset until TCK resumes. There is no reset
bypass around these release synchronizers. Board SDCs keep the command and
response buses timed (max 80 ns system-side capture, max 100 ns TCK-side
capture, min 0) and cut only the explicitly named first synchronizer stages;
each consumer's board page owns its SDC (nand2linux [DE2-115](../../nand2linux/fpga/DE2-115.md),
nand2tetris [DE2-115](../../nand2tetris/fpga/DE2-115.md)).

`n2a_jtag_virtual` instantiates `sld_virtual_jtag` with
`sld_auto_instance_index="NO"`, instance 0 and `sld_ir_width=2`; its 21
unused optional outputs are left unconnected. For Verilator lint of a board
top, `src/common/dv/jtag/sld_virtual_jtag_lint_stub.sv` declares exactly the
ports and parameters the wrapper uses.

Provenance: owner-authored nand2linux RTL (previously
`src/nand2linux/rtl/other/n2l_jtag_keyboard.sv` and `n2l_jtag_virtual.sv`),
promoted unchanged in behavior; the only edits are the module names and
comments.

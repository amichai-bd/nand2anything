# Virtual JTAG keyboard endpoint

Consumers: nand2linux [`n2l_soc`](../../nand2linux/input/HAS.md#jtag-keyboard-wire-contract)
(injecting into the `n2l_ps2` FIFO; `n2l_de2_115` and `n2l_de10_lite` bind
the primitive) and nand2tetris [`hack_de2_115`](../../nand2tetris/fpga/DE2-115.md)
(injecting into `hack_ps2_keys` beside the physical receiver) and nand2doom
[`n2d_system`](../../nand2doom/io/HAS.md#jtag-keyboard) (the lowest-priority
producer of the unified Set-2 input FIFO). The host side
is the shared [JTAG keyboard tool](../../../tools/jtag/SPEC.md).

`n2a_jtag_keyboard` is one held command/response mailbox between a host on the
Intel Virtual JTAG hub and a consumer's PS/2 scan-code byte stream. It has no
byte FIFO, host reset, trace or configuration: the consumer accepts each
offered byte (`inject_valid_o`, `inject_byte_o`, one cycle, sampled with
`inject_ready_i` in that same cycle) or refuses it. `n2a_jtag_virtual` is the
board-only wrapper of `sld_virtual_jtag` (manual instance 0, two-bit IR); it is
never a simulation input, and fixtures drive the neutral scan ports
(`tck_i`, `ir_i`, `capture_i`, `shift_i`, `update_i`, `update_ir_i`, `tdi_i`,
`tdo_o`) directly.

## Wire contract

IR1 submits a 64-bit command; IR2 captures status and never submits on
Update-DR. IR0/3 are one-bit bypass. Changing IR aborts a partial scan.
Commands shift least significant bit first: `63:56=A3`, `55:48=count 1..4`,
`47:40=sequence`, `39:32=0`, and `31:0=raw Set-2 bytes, first byte in bits
7:0`. An IR1 submit requires at least 64 shifted bits after Capture-DR and no
outstanding command; the command is the last 64 bits shifted in. The Intel
Virtual JTAG hub delivers TDI to the node late: on the DE2-115 a host
`-length 64` scan reaches the node as seven leading hub bits, the host's 64
bits and 71 Shift-DR cycles, while the host still reads the node's first 64 TDO
bits. A shorter scan or any other invalid scan sets a sticky scan error and
blocks further submissions until reset.

Status is `63:56=5A`, `55=busy`, `54=sticky scan error`, `53:51=code`,
`50:48=accepted prefix 0..4`, `47:40=0`, `39:32=sequence`, and
`31:0=cumulative accepted bytes`. Codes are 0 reset, 1 accepted, 2 refused
prefix, 3 malformed command, and 4 wrong sequence. Codes 1/2 consume one
sequence, including zero-byte refusal. Sequence and cumulative total wrap.
Only bytes the consumer took on the inject handshake count as accepted; the
first refused byte terminates the batch, and already accepted bytes keep their
accounting whatever the consumer does with them afterwards.

An exact replay of the last admitted command returns the held completion
without reinjection. A malformed command or wrong sequence latches the first
protocol failure and blocks injection until reset. A host attaches only to
nonbusy, clean status: reset means next sequence/total zero; codes 1/2 mean
next sequence is last sequence plus one. Error, unexpected reset or uncertain
delivery stops input pending explicit recovery; never automatically replay
keys.

## Reset and clocks

`reset_i` is asserted asynchronously (active high) and released through
common synchronizers independently for `clk_i` and `tck_i`; the consumer
passes its own system reset. Injection is masked while the system-side state is
in reset. Stopping TCK does not stall `clk_i` delivery of an accepted command;
a command submitted before TCK stops still completes and its status is read
once TCK resumes. The host must clock the TAP out of reset before expecting a
valid capture. The endpoint is clock-frequency independent (both consumers
run it at their system clock, 25 or 12.5 MHz).

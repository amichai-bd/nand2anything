# Virtual JTAG keyboard endpoint

`n2a_jtag_keyboard` is one held command/response mailbox between a host on the
Intel Virtual JTAG hub and a consumer's PS/2 Set-2 byte stream: no byte FIFO,
host reset, trace or configuration. `n2a_jtag_virtual` is the board-only
wrapper of `sld_virtual_jtag`. The host side is the
[JTAG keyboard tool](../../../tools/jtag/SPEC.md).

Every project board top binds `n2a_jtag_virtual` itself and keeps its own
key mapping; no project has a private JTAG keyboard TAP or wrapper.

| Consumer | Board tops binding `n2a_jtag_virtual` | Sink and mapping |
| --- | --- | --- |
| nand2linux [`n2l_soc`](../../nand2linux/input/HAS.md#jtag-keyboard-wire-contract) | `n2l_de2_115` | `n2l_ps2` FIFO |
| nand2tetris `hack_de2_115` ([board port](../../nand2tetris/system/HAS.md#de2-115-board-port)) | `hack_de2_115` | `hack_ps2_keys`, beside the physical receiver |
| nand2doom [`n2d_system`](../../nand2doom/io/HAS.md#jtag-keyboard-composition) | `n2d_de10_lite`, `n2d_de2_115` | lowest-priority producer of the Set-2 input FIFO |
| nand2mario [board tops](../../nand2mario/fpga/HAS.md) | `n2m_de10_lite`, `n2m_de2_115` | `n2m_scancode_buttons` Set-2-to-joypad decoder, always ready |

## Interface

The consumer takes each offered byte (`inject_valid_o`, `inject_byte_o`, one
cycle, with `inject_ready_i` sampled in that cycle) or refuses it. Fixtures
drive the neutral scan ports `tck_i`, `ir_i`, `capture_i`, `shift_i`,
`update_i`, `update_ir_i`, `tdi_i`, `tdo_o` directly; board-top simulations
elaborate `n2a_jtag_virtual` on the `sld_virtual_jtag` stub below. The endpoint is clock-frequency independent
(consumers run it at 25 or 12.5 MHz).

## Wire contract

IR1 submits a 64-bit command; IR2 captures status and never submits on
Update-DR; IR0/3 are one-bit bypass. Changing IR aborts a partial scan.

| Word | Bits (LSB shifted first) |
| --- | --- |
| Command | `63:56=A3`, `55:48=count 1..4`, `47:40=sequence`, `39:32=0`, `31:0=raw Set-2 bytes, first in 7:0` |
| Status | `63:56=5A`, `55=busy`, `54=sticky scan error`, `53:51=code`, `50:48=accepted prefix 0..4`, `47:40=0`, `39:32=sequence`, `31:0=cumulative accepted bytes` |

Codes: 0 reset, 1 accepted, 2 refused prefix, 3 malformed command, 4 wrong
sequence. Codes 1/2 consume one sequence, including zero-byte refusal; sequence
and total wrap. Only bytes taken on the inject handshake count; the first
refused byte ends the batch.

- An IR1 submit needs at least 64 bits shifted after Capture-DR and no
  outstanding command; the command is the last 64 bits shifted. The hub
  delivers TDI late: on the DE2-115 a host `-length 64` scan reaches the node
  as seven leading hub bits plus the 64 (71 Shift-DR cycles), while the host
  still reads the node's first 64 TDO bits. A shorter or otherwise invalid scan
  sets a sticky scan error that blocks submissions until reset.
- An exact replay of the last admitted command returns the held completion
  without reinjection. A malformed command or wrong sequence latches the first
  failure and blocks injection until reset.
- A host attaches only to nonbusy, clean status: after reset the next sequence
  and total are zero; after codes 1/2 the next sequence is last plus one.
  Error, unexpected reset or uncertain delivery stops input pending explicit
  recovery; keys are never replayed automatically.

## Reset and clocks

`reset_i` (active high, the consumer's system reset) asserts asynchronously and
is released by separate common `n2a_reset_sync` instances for `clk_i` and
`tck_i`, with no bypass. Injection is masked while the system side is in reset;
a stopped TCK keeps scan-domain reset until TCK resumes, and the host must clock
the TAP out of reset before expecting a valid capture. Stopping TCK does not
stall delivery of an accepted command; its status is read once TCK resumes.

## Architecture

Both domains' records are `n2a_types_pkg` types (`jtag_keyboard_scan_t`,
`jtag_keyboard_system_t`, `jtag_keyboard_phase_t`), so register names that board
SDCs match are stable.

- **TCK domain (`scan_q`):** shift register, last command, held response,
  toggling request. Capture-DR loads live `busy`/`error`; Shift-DR counts to 65;
  Update-DR under IR1 admits or sets the error. TDO is the shift LSB, so the
  host reads the first 64 bits while `shift_data` keeps the last 64.
- **System domain (`q`):** after `u_req`, `KBD_IDLE` → `KBD_DECODE` (validate)
  → per byte `KBD_OFFER` (registered offer, registered ready) → `KBD_ACCOUNT` →
  `KBD_FINISH`, held until `u_ack`. A duplicate compares all 64 bits and only
  re-acknowledges.

Board SDCs keep the command and response buses timed (max 80 ns system-side,
max 100 ns TCK-side, min 0) and cut only the named first synchronizer stages;
each consumer's board page owns its SDC.

`n2a_jtag_virtual` instantiates `sld_virtual_jtag` with
`sld_auto_instance_index="NO"`, instance 0, `sld_ir_width=2`; its 21 unused
optional outputs are unconnected. Board-top lint and simulation use
`src/common/dv/jtag/sld_virtual_jtag_stub.sv`, which declares exactly the
ports and parameters used. Its scan outputs are bench-owned variables
(`tck_q`, `tdi_q`, `capture_q`, `shift_q`, `update_q`, `update_ir_q`,
`ir_q`) with no RTL driver: idle at zero, so the scan domain stays in reset,
until a board test deposits hub scans into them. It is never a synthesis
input; each Quartus list carries the real `n2a_jtag_virtual.sv` alone.

Provenance: owner-authored nand2linux `n2l_jtag_keyboard.sv` and
`n2l_jtag_virtual.sv`, promoted with only module names and comments changed.

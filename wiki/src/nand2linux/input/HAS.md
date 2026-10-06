# Linux receive-only PS/2 keyboard input

This page owns the receive-only PS/2 keyboard window of the canonical `n2l_`
SoC: the peripheral [`n2l_ps2`](../../../../src/nand2linux/rtl/other/n2l_ps2.sv),
its window on [`n2l_bus`](../../../../src/nand2linux/rtl/other/n2l_bus.sv), its
PLIC source, its board pins and the receive-only Linux driver. The physical
receiver is the common [`n2a_ps2_rx`](../../common/ps2/HAS.md); the raw-byte
register facts are owned by
[`cfg/memory_map.yaml`](../../../../src/nand2linux/cfg/memory_map.yaml)
(`registers.board` ps2 offsets/masks/fields, bound to the canonical window by
`regions.n2l_ps2` and `registers.n2l_ps2`). RTL evidence is owned by the
[DV plan](DV.md).

## Peripheral

### Linux interactive destination

The current source recipe installs a single persistent `n2l-console` owner
instead of BusyBox script plus a fallback shell. UART and Linux VT translated
keyboard input share the boot shell PTY; an enabled relay explicitly takes
local input for its exact child reservation and returns it only after verified
cleanup. There is no second tty1 shell or raw-scancode userspace interpreter.
Ownership loss disables keyboard routing, not permission to guess a new PTY.
The [local handoff contract](../../../../src/nand2linux/sw/console/README.md)
defines the failure and restoration boundary. This source recipe is not a
built/deployed-image or physical-keyboard qualification claim.

The peripheral consumes n2a_ps2_rx and queues eight raw bytes; DATA bits 7:0 are
the scan code, bit 8 the byte's parity error, bit 9 its frame error. E0/F0 remain
bytes, not Doom extended/break flags. Malformed complete frames retain tags;
invalid start and timeout only set diagnostics. Software must discard or
error-handle tagged bytes. Receive-only default Set 2 is an explicit limitation:
no full atkbd, LED, reset, scan-set negotiation or command/ACK support is claimed
and none can be added without a transmit path.

Local register selectors are 0 DATA, 1 STATUS, 2 CONTROL, 3 invalid.
STATUS bits: 0 valid, 1 empty, 2 full, 6:3 count, 7 overflow, 8 parity seen,
9 frame seen, 10 any error (including timeout), 11 clock activity; others zero.
DATA empty reads return zero; STATUS distinguishes an actual zero byte.
CONTROL bit 0 enable (persistent), bit 1 clear FIFO, bit 2 clear every sticky
diagnostic including activity bit 11; the pulse bits read zero. CONTROL accepts
only strobe 0xf with no bit above 2; anything else errors locally with no
control side effect. Asynchronous reset disables reception and empties
FIFO/diagnostics/response (CONTROL reset value 0). CONTROL aborts a partial
frame and wins over a coincident receive. Disable preserves queued data. FIFO
overflow drops the new byte and marks the sticky flags; a simultaneous pop and
push when full accepts both and returns the old head. The
[JTAG keyboard endpoint](#jtag-keyboard-wire-contract) may push a scancode byte
through the peripheral's inject port (`inject_valid_i/inject_byte_i`,
accepted only when no received byte lands, CONTROL is not written and the
FIFO has space; parity/frame flags 0): to the window and the driver it is a
received byte. `data_pending` is the
level `enable && nonempty`: disable masks it without discarding data;
diagnostics alone never assert it.

## Window and legal accesses

| Fact | Value | Owner |
| --- | --- | --- |
| Window | `0x2000_0000`, 256 bytes (`regions.n2l_ps2`, platform `n2l`) | memory map |
| DATA | `+0x4c`, read pops one byte, mask `0x3ff` | `registers.board.offsets.ps2_data` |
| STATUS | `+0x50`, read-only, mask `0xfff` | `registers.board.offsets.ps2_status` |
| CONTROL | `+0x54`, write mask `0x7`, read mask `0x1`, reset 0 | `registers.board.offsets.ps2_control` |
| Interrupt | PLIC source 2, level `enable && nonempty`; UART stays source 1 | `registers.n2l_ps2.plic_source` |
| Receiver clock | the SoC clock (`n2l_soc.SOC_CLK_HZ`): 25 MHz simulation default, **12.5 MHz** on the DE10-Lite, 25 MHz on the DE2-115 | this page, [platform HAS](../platform/HAS.md) |

The window occupies the legacy `mmio`/`uart_ctrl` bytes only numerically:
those regions are platform `legacy` and never decoded by `n2l_soc`; the map's
region tests reject any unscoped same-platform overlap.

A core data access into the window is **legal** exactly when it is a naturally
aligned full-word (`byte_en == 4'hf`, `address[1:0] == 0`) read of DATA, STATUS
or CONTROL, or such a write of CONTROL with `wr_data[31:3] == 0`, and it is
neither an lr/sc/amo nor the Sv32 walker's page-table read
(`n2l_pkg::ps2_access_is_legal`). Every other shape (byte, halfword,
misaligned, other offset in the window, DATA/STATUS write, reserved CONTROL
bit, atomic, PTE) is a **load/store access fault (mcause 5/7) raised in Q102H
before the request is issued**, with the existing misalignment precedence
(mcause 4/6 first). Hence a rejected DATA read never pops and never alters
diagnostics, and the peripheral only ever sees legal requests. An access into
the adjacent `0x2000_0100..0x2000_01ff` aperture follows the
[warm-reset register contract](../reset/HAS.md), not the PS/2 decoder.
The remaining `0x2000_0200..0x2000_ffff` legacy aperture stays unmapped
(fault). The PS/2 window is not fetchable.

## Outer adapter (one-shot acceptance)

`n2l_bus` presents `t_ps2_req` with `valid = core_ps2 && legal && ready_Q103H
&& !rst` and drives the peripheral's `response_ready` from `ready_Q103H`. The
peripheral's ready is therefore always high when a request is presented, so
presentation is acceptance: a held core request during a response stall
(`ready_Q103H` low) is accepted zero times, two consecutive advancing requests
are accepted twice, DATA pops at the accepting edge, and the registered
response travels and holds with the bus's Q104H context; reset clears both. No
edge detector, no second request slot, no combinational request into the
peripheral. The peripheral's local error is ORed into the bus error and
asserted never to fire.

The **host/image-load port is not routed to the window**: every host command
into `0x2000_0000..0x2000_00ff` answers ERROR with no side effect (the host arm
completes unconditionally in one cycle and cannot arbitrate a pop against the
core). A simultaneous core DATA read and host DATA read therefore yield exactly
one pop and one host ERROR. Host PS/2 support would need acceptance-driven
host completion and is out of scope.

## Board and clock

DE10-Lite `PS2_CLK`/`PS2_DAT` are GPIO[0]/GPIO[1] (`PIN_V10`/`PIN_W10`, 3.3 V
LVTTL, weak pull-ups, SDC false paths; [qsf](../../../../src/nand2linux/fpga/n2l_de10_lite.qsf)).
They enter `n2l_soc.ps2_clk/ps2_data` and are synchronised only inside
`n2a_ps2_rx`. The PS/2 blocks (`n2l_ps2`, `n2a_ps2_rx`, `n2a_cdc_bit_sync`) use
the common asynchronous active-high reset contract
([common/ps2/HAS.md](../../common/ps2/HAS.md): release synchronized by the
integrating domain), while `n2l_bus`, `n2l_plic` and the SoC assertions sample
`rst` synchronously, so one reset net is deliberately used both ways. On the
board that net is `n2l_reset_sync`'s registered, synchronized output
(`n2l_de10_lite` -> `n2l_soc.rst`), which meets the contract. The DV fixtures
(`n2l_ps2_bus_fixture.reset_i`, the `rst` inputs of `n2l_halt_fixture` and
`n2l_loader_fixture`) drive the reset directly from the testbench and hold it
for several clocks. Verilator's strict inventory therefore reports SYNCASYNCNET
on this net; the report reflects the contract rather than a board hazard, and
its disposition (an exact-message control entry or a registered reset copy) is
the SoC owner's decision after the fresh inventory, not granted here. The DE10-Lite
passes `SOC_CLK_HZ = 12_500_000`, so the receiver's
200 us frame timeout is **2500 clocks** (the 25 MHz DE2-115 and simulation: 5000); the
receiver's own `TIMEOUT_US` default is unchanged. A 5 V open-drain keyboard
needs level shifting; electrical, synthesis, timing and physical keyboard
evidence are separate, not implied by this page.

## Linux driver

[`n2l_ps2_kbd.c`](../../../../src/nand2linux/sw/linux/buildroot/package/n2l-ps2-kbd/src/n2l_ps2_kbd.c)
(package `n2l-ps2-kbd`, kernel extension `BR2_LINUX_KERNEL_EXT_N2L_PS2_KBD`,
`CONFIG_KEYBOARD_N2L_PS2=y`) is a platform input device for compatible
`nand2linux,ps2-rx` (device-tree node `ps2@20000000`, `reg 0x20000000 0x100`,
`interrupts <2>` on the PLIC; binding text beside the source). It uses only
`readl`/`writel` word accesses to DATA/STATUS/CONTROL, enables with clear FIFO
and clear diagnostics on open, drains the FIFO in the level interrupt handler,
decodes the default scan code Set 2 stream (E0 extended table, F0 release,
E1 Pause reported only as `MSC_SCAN`) into `KEY_*` press/release events plus
`MSC_SCAN`. Hardware typematic makes for a held key emit EV_KEY value 2;
new makes emit 1 and breaks emit 0. Software EV_REP is disabled to avoid
double repeat. Orphan breaks emit no extra key event. Unknown scan codes
clear pending prefixes but do not release unrelated held keys.
Tagged errors release every tracked held key and clear prefixes. STATUS
error (overflow, parity/frame or timeout) also discards the uncertain FIFO
epoch before further decoding; no lost keys are reconstructed or replayed.
Clock-activity sticky alone is not an error. Open/close and IRQ serialize
decoder/held-key state under an IRQ-safe lock. Close releases keys and disables
the receiver; a previously dispatched IRQ cannot consume keys after close.
Open discards old FIFO bytes. It sends nothing to the
keyboard: no reset, LEDs, typematic or scan-set commands, no serio port, no
atkbd. The actual decoder/IRQ/open/close functions have a host C harness with
fake input/MMIO boundaries; this does not qualify a kernel driver build/run,
Linux VT delivery or a physical keyboard. DTS plus FIFO reads do not prove it.

## Consumers and preserved interfaces

`n2l_soc` (`ps2_clk`, `ps2_data` inputs, `SOC_CLK_HZ` parameter, PLIC source
2), `n2l_bus` (Q102H metadata inputs, `ps2_req_Q103H`, `ps2_rd_*_Q104H`),
`n2l_cpu` (`dmem_word_Q102H`, `dmem_wr_data_check_Q102H`, `dmem_atomic_Q102H`
outputs), `n2l_de10_lite`, the DV fixtures `n2l_halt_fixture`/`n2l_loader_fixture`
(pins tied idle high). UART16550 (source 1), VGA, CLINT, PLIC register layout,
boot ROM, host RAM/CLINT/PLIC/UART/VGA paths and the debug ports are unchanged.

## JTAG keyboard wire contract

The endpoint is the common [`n2a_jtag_keyboard`](../../common/jtag/HAS.md),
whose HAS owns the wire contract below for every consumer; this section keeps
the nand2linux binding (the `n2l_ps2` FIFO as the sink, the host console as
the user). Manual Virtual JTAG instance 0 uses a two-bit IR. IR1 submits a 64-bit command;
IR2 captures status and never submits on Update-DR. IR0/3 are one-bit bypass.
Changing IR aborts a partial scan. Commands shift least significant bit first:
`63:56=A3`, `55:48=count 1..4`, `47:40=sequence`, `39:32=0`, and
`31:0=raw Set-2 bytes, first byte in bits7:0`. An IR1 submit requires at least
64 shifted bits after Capture-DR and no outstanding command; the command is the
last 64 bits shifted in. The Intel Virtual JTAG hub delivers TDI to the node
late: on the DE2-115 a host `-length 64` scan reaches the node as seven leading
hub bits, the host's 64 bits and 71 Shift-DR cycles, while the host still reads
the node's first 64 TDO bits. A shorter scan or any other invalid scan sets a
sticky scan error and blocks further submissions until system reset.

Status is `63:56=5A`, `55=busy`, `54=sticky scan error`, `53:51=code`,
`50:48=accepted prefix 0..4`, `47:40=0`, `39:32=sequence`, and
`31:0=cumulative accepted bytes`. Codes are 0 reset, 1 accepted, 2 refused
prefix, 3 malformed command, and 4 wrong sequence. Codes 1/2 consume one
sequence, including zero-byte refusal. Sequence and cumulative total wrap.
Only bytes written into the existing FIFO count as accepted. The first
refused byte terminates the batch: full FIFO, simultaneous physical reception,
or a legal MMIO CONTROL write can refuse it. Already accepted bytes retain
their accounting even if subsequent software clears or drains the FIFO.

An exact replay of the last admitted command returns the held completion
without reinjection. A malformed command or wrong sequence latches the first
protocol failure and blocks injection until system reset. A host attaches only
to nonbusy, clean status: reset means next sequence/total zero; codes 1/2 mean
next sequence is last sequence plus one. Error, unexpected reset or uncertain
delivery stops input pending explicit recovery; never automatically replay keys.
The endpoint has no host reset, trace, configuration, or additional FIFO.

Cold and functional warm reset reset the FIFO and both endpoint domains.
Assertion is asynchronous, release uses common synchronizers independently for
the system clock and TCK. Stopping TCK does not stall the system clock or FIFO:
an admitted command completes and holds its response until TCK resumes.
The DE10-Lite stays at 12.5 MHz; the DE2-115 and simulation run 25 MHz, TCK <=10 MHz.
The endpoint uses held-bus request/ack CDC and registers byte/valid before FIFO
arbitration and the acceptance result afterward. No acceptance is reported for
a merely staged byte. The UART opcode 0x20 is unsupported and explicitly rejected;
UART console, VGA, loading and Files retain their own transport.

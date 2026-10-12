# PS/2 keyboard input architecture

[`n2l_ps2`](../../../../src/nand2linux/rtl/other/n2l_ps2.sv) is the receive-only
default Set 2 keyboard window of `n2l_soc`: an eight-entry FIFO behind the
common [`n2a_ps2_rx`](../../common/ps2/HAS.md), a window on
[`n2l_bus`](../../../../src/nand2linux/rtl/other/n2l_bus.sv), PLIC source 2 and
the Linux driver; the common [JTAG keyboard](../../common/jtag/HAS.md) injects
into the same FIFO. It runs on the 25 MHz SoC clock with the common
asynchronous reset. Register facts are owned by
[`cfg/memory_map.yaml`](../../../../src/nand2linux/cfg/memory_map.yaml)
(`registers.board` PS/2 offsets/masks/fields, `regions.n2l_ps2`,
`registers.n2l_ps2`).

## Requirements

| ID | Requirement |
| --- | --- |
| PS2-R1 | Queue eight raw bytes with parity/frame tags; E0/F0 stay bytes. |
| PS2-R2 | STATUS/CONTROL behave as below; CONTROL wins over a coincident receive. |
| PS2-R3 | Only legal full-word accesses reach the peripheral; every other shape faults precisely in Q102H without side effect. |
| PS2-R4 | Each presented request is accepted exactly once; the host port never reaches the window. |
| PS2-R5 | PLIC source 2 is `enable && nonempty`. |
| PS2-R6 | The Linux driver decodes Set 2 into input events, discards uncertain epochs and sends nothing to the keyboard. |
| PS2-R7 | JTAG bytes count as accepted only when written into the FIFO. |

Receive-only Set 2 is a stated limitation: no atkbd, LED, reset, scan-set
negotiation or command/ACK support can exist without a transmit path.

## Interface

| Fact | Value | Owner |
| --- | --- | --- |
| Window | `0x2000_0000`, 256 bytes (`regions.n2l_ps2`, platform `n2l`), not fetchable | memory map |
| DATA | `+0x4c`, read pops one byte, mask `0x3ff` | `registers.board.offsets.ps2_data` |
| STATUS | `+0x50`, read-only, mask `0xfff` | `registers.board.offsets.ps2_status` |
| CONTROL | `+0x54`, write mask `0x7`, read mask `0x1`, reset 0 | `registers.board.offsets.ps2_control` |
| Interrupt | PLIC source 2, level; UART stays source 1 | `registers.n2l_ps2.plic_source` |
| Receiver clock | `n2l_soc.SOC_CLK_HZ` = 25 MHz: the 200 µs frame timeout is 5000 clocks (`TIMEOUT_US` default unchanged) | [platform HAS](../platform/HAS.md) |
| Pins | DE2-115 `PS2_CLK`/`PS2_DAT` `PIN_G6`/`PIN_H5`, 3.3 V LVTTL, weak pull-ups, SDC false paths ([QSF](../../../../src/nand2linux/fpga/n2l_de2_115.qsf)); synchronised only in `n2a_ps2_rx` | board |

| Register | Bits |
| --- | --- |
| DATA | 7:0 scan code, 8 parity error, 9 frame error; empty read returns 0 |
| STATUS | 0 valid, 1 empty, 2 full, 6:3 count, 7 overflow, 8 parity seen, 9 frame seen, 10 any error (including timeout), 11 clock activity; others 0 |
| CONTROL | 0 enable (persistent), 1 clear FIFO, 2 clear every sticky diagnostic including bit 11; pulse bits read 0. Only strobe `0xf` with no bit above 2 is legal. |

The window shares legacy `mmio`/`uart_ctrl` addresses only numerically (those
are platform `legacy`, never decoded by `n2l_soc`). Neighbours:
`0x2000_0100..01ff` [warm reset](../reset/HAS.md), `0x2000_0200..02ff`
[mailbox](../hostbridge/HAS.md#mailbox); `0x2000_0300..0x2000_ffff` stays
unmapped (fault).

## Architecture

### Peripheral

Local selectors are 0 DATA, 1 STATUS, 2 CONTROL, 3 invalid (local error, no
control side effect). Entries are unreset 10-bit storage protected by the count;
pointers wrap at eight; bookkeeping uses the asynchronous-reset macros.
Malformed complete frames keep their tags; invalid start and timeout set only
diagnostics; software discards or handles tagged bytes.

| Event | Effect |
| --- | --- |
| Reset | Disabled, FIFO, diagnostics and response cleared (CONTROL 0). |
| CONTROL write | Aborts a partial frame combinationally, so a coincident stop edge cannot queue a stale byte; wins over a coincident receive. |
| Disable | Keeps queued data; masks `data_pending`. |
| Overflow | Drops the new byte, sets sticky flags. |
| Pop and push when full | Both accepted; the response register snapshots the old head first. |
| JTAG inject (`inject_valid_i/inject_byte_i`) | Accepted only when no received byte lands, CONTROL is not written and the FIFO has space; flags 0; a received byte to software. |

`data_pending` is `enable && nonempty`; diagnostics alone never assert it.

### Legality and bus adapter

A core access is **legal** exactly when it is a naturally aligned full-word
(`byte_en == 4'hf`, `address[1:0] == 0`) read of DATA, STATUS or CONTROL or such
a CONTROL write with `wr_data[31:3] == 0`, and neither lr/sc/amo nor a Sv32
walker PTE read (`n2l_pkg::ps2_access_is_legal(address, is_write, is_word,
wr_data, is_atomic, is_pte)`, used at Q102H and Q103H). Every other shape is a
**load/store access fault (mcause 5/7) in Q102H before issue**, after
misalignment (mcause 4/6), so a rejected DATA read never pops.

| Stage | Logic |
| --- | --- |
| `n2l_pkg` | Generated `N2L_N2L_PS2_BASE_ADDR`, `N2L_N2L_PS2_SIZE_BYTES`, `N2L_PS2_PLIC_SOURCE`; `bus_addr_is_ps2` (excluded from `bus_addr_is_unmapped`); `ps2_register_select` (`MMIO_PS2_{DATA,STATUS,CONTROL}_OFFSET` → 0/1/2, else 3); `t_ps2_req {valid, write, register_sel, strobe, wr_data}`. |
| `n2l_cpu` | Adds `dmem_word_Q102H` (`mem_width == MEM_ACCESS_WORD`), `dmem_wr_data_check_Q102H` (forwarded store word), `dmem_atomic_Q102H` (every lr/sc/amo phase); store/PTE flags from `dmem_lookup_write_Q102H`/`dmem_lookup_pte_Q102H`; the fault uses `dmem_access_fault_Q102H`, so priority and mtval are unchanged. |
| `n2l_bus` Q102H | `data_access_fault_Q102H = unmapped \|\| (is_ps2 && !legal)`. |
| `n2l_bus` Q103H | `ps2_req_Q103H.valid = core_ps2 && legal && ready_Q103H && !rst`; fields from the request; `response_ready` = `ready_Q103H`. |
| `n2l_bus` Q104H | `core_ps2_Q104H` context bit (`N2A_DFF_RST_EN`); read mux `ps2_rd_word_Q104H`; the peripheral error ORs into `mem_resp.error`. |
| `n2l_soc` | `SOC_CLK_HZ` (default 25 000 000) → `n2l_ps2.CLOCK_HZ`; ports `ps2_clk`, `ps2_data`; `plic_sources = {ext[7:3], ps2_irq, uart_irq, ext[0]}` (external bits 1, 2 masked); no `ps2_irq` port. |

Because the peripheral is always ready when presented, presentation is
acceptance: a request held across a stall is accepted zero times, two advancing
requests twice, DATA pops at the accepting edge, the response holds with the
Q104H context; reset clears both. Assertions: requests are legal, the
peripheral never errors, a request implies an advancing full-lane access, the
window overlaps no other, source 2 equals `data_pending`, and the response slot
equals `core_ps2_Q104H`. The host port answers ERROR to every command in the
window without side effect (it completes in one cycle and cannot arbitrate a
pop), so simultaneous core and host DATA reads give one pop and one ERROR.

### Reset

`n2l_ps2`, `n2a_ps2_rx` and `n2a_cdc_bit_sync` use the common asynchronous
active-high reset (release synchronized by the integrating domain) while
`n2l_bus`, `n2l_plic` and SoC assertions sample `rst` synchronously. On the
board that net is `n2l_reset_sync`'s registered output (`n2l_de2_115` →
`n2l_soc.rst`), which meets the contract; DV fixtures drive it directly for
several clocks, so Verilator reports SYNCASYNCNET. Its disposition belongs to
the SoC owner after a fresh inventory.

## Linux driver

[`n2l_ps2_kbd.c`](../../../../src/nand2linux/sw/linux/buildroot/package/n2l-ps2-kbd/src/n2l_ps2_kbd.c)
(package `n2l-ps2-kbd`, `BR2_LINUX_KERNEL_EXT_N2L_PS2_KBD`,
`CONFIG_KEYBOARD_N2L_PS2=y`) binds `nand2linux,ps2-rx` (`ps2@20000000`,
`reg 0x20000000 0x100`, `interrupts <2>`; binding beside the source).

| Behaviour | Rule |
| --- | --- |
| Access | Word `readl`/`writel` only. |
| Open / close | Open enables with clear FIFO and diagnostics (old bytes discarded); close releases keys and disables; a dispatched IRQ cannot consume keys after close. State is serialized under an IRQ-safe lock. |
| Decode | Set 2: E0 extended table, F0 release, E1 Pause only as `MSC_SCAN`; `KEY_*` events plus `MSC_SCAN`. New make 1, typematic make 2, break 0; software EV_REP disabled; orphan breaks emit nothing; unknown codes clear prefixes without releasing keys. |
| Errors | Tagged bytes release all held keys and clear prefixes; STATUS overflow/parity/frame/timeout also discards the FIFO epoch; nothing is replayed. Activity bit alone is not an error. |
| Keyboard | Sends nothing: no reset, LEDs, typematic or scan-set commands, serio or atkbd. |

The [console source contract](../../../../src/nand2linux/sw/console/README.md)
installs one persistent `n2l-console` owner: UART and VT-translated keyboard
input share the boot shell PTY; a relay takes local input for its exact child
reservation and returns it only after verified cleanup; loss of ownership
disables keyboard routing and never creates a fallback shell or guesses a PTY.
These are source recipes, not built-image or physical keyboard evidence.

## JTAG keyboard wire contract

The wire, status, replay and clocking contract is owned by the common
[`n2a_jtag_keyboard` HAS](../../common/jtag/HAS.md) and
[MAS](../../common/jtag/MAS.md). nand2linux binding:

- `n2l_soc` instantiates it as `u_jtag_keyboard` on `rst_func_i` beside
  `n2l_ps2`; `n2l_de2_115` binds the board-only `n2a_jtag_virtual`; Verilator
  fixtures drive the scan ports.
- The sink is the `n2l_ps2` FIFO. The first refused byte ends a batch: full
  FIFO, simultaneous physical reception or a legal CONTROL write. Bytes later
  cleared or drained by software stay accepted.
- Cold and functional warm reset clear the FIFO and both endpoint domains.
  The SoC runs 25 MHz, TCK ≤ 10 MHz; a stopped TCK never stalls the FIFO.
- The board SDC times the request/response buses (min 0 ns, max 80 ns system,
  max 100 ns TCK) and cuts only named scalar/reset first stages; every JTAG
  constraint target must exist in fitter and timing analysis or the SDC fails
  (only `quartus_map` skips the check).
- UART opcode `0x20` is rejected; UART console, VGA, loading and Files keep
  their own transport.

## Consumers and preserved interfaces

`n2l_soc` (`ps2_clk`, `ps2_data`, `SOC_CLK_HZ`, source 2), `n2l_bus` (Q102H
metadata, `ps2_req_Q103H`, `ps2_rd_*_Q104H`), `n2l_cpu` (the three Q102H
outputs), `n2l_de2_115` (passes `SOC_CLK_HZ` and pins), fixtures
`n2l_halt_fixture`/`n2l_loader_fixture` (pins idle high). The QSF lists
`n2a_cdc_bit_sync`, `n2a_types_pkg`, `n2a_ps2_rx` (after the memory backends)
and `n2l_ps2` (before `n2l_soc`) in registry order. UART, VGA, CLINT, PLIC
layout, boot ROM, host paths and debug ports are unchanged. The frozen
halt-closure lint control (`n2l_halt_lint.v`) predates these sources; its
regeneration is a [DV](DV.md) gate.

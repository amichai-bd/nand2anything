# PS/2 input implementation

`n2l_ps2` owns an eight-entry 10-bit FIFO and instantiates the common physical
receiver with its `CLOCK_HZ`. Entries are unreset storage; count protects
validity. Read/write pointers wrap at eight; accepted reads snapshot the old
FIFO head into the response register before a simultaneous write. All
bookkeeping uses canonical asynchronous-reset macros. A control write aborts
the receiver combinationally so a coincident stop edge cannot queue a stale
byte.

## Package (`n2l_pkg`)

Generated constants `N2L_N2L_PS2_BASE_ADDR`, `N2L_N2L_PS2_SIZE_BYTES`,
`N2L_PS2_PLIC_SOURCE` (map-annotated). Helpers: `bus_addr_is_ps2` (and its
exclusion from `bus_addr_is_unmapped`), `ps2_register_select` (offsets
`MMIO_PS2_{DATA,STATUS,CONTROL}_OFFSET` to selectors 0/1/2, else 3),
`ps2_access_is_legal(address, is_write, is_word, wr_data, is_atomic, is_pte)`
(the one legality predicate, used at Q102H and Q103H), and the request bundle
`t_ps2_req {valid, write, register_sel, strobe, wr_data}`.

## Core (`n2l_cpu`)

Three additive outputs beside `dmem_addr_Q102H`: `dmem_word_Q102H`
(`exe_ctrl.mem_width == MEM_ACCESS_WORD`), `dmem_wr_data_check_Q102H` (the
forwarded store word) and `dmem_atomic_Q102H` (`exe_ctrl.atomic_op != NONE`,
every phase of an lr/sc/amo). The existing `dmem_lookup_write_Q102H` and
`dmem_lookup_pte_Q102H` supply the store and PTE flags. The fault itself is
the existing `dmem_access_fault_Q102H` path, so priority, mtval and the
walker's PTE access fault are unchanged.

## Bus (`n2l_bus`)

`data_access_fault_Q102H = unmapped || (is_ps2 && !legal)`. At Q103H:
`core_ps2_Q103H` joins `core_mapped`, `core_ps2_legal_Q103H` re-evaluates the
predicate on the issued shape (`byte_en == 4'hf`, atomic/pte 0 because the
check already excluded them), `ps2_req_Q103H.valid = core_ps2 && legal &&
ready_Q103H && !rst`, `register_sel`/`strobe`/`wr_data` come straight from
the request. `core_ps2_Q104H` is one more `N2A_DFF_RST_EN` context bit; the
read mux selects `ps2_rd_word_Q104H`; `mem_resp.error` ORs the peripheral's
error; `resp_error_Q104H` also reports an illegal PS/2 shape at Q103H (never
reached in product operation). Assertions: PS/2 requests are legal, the
peripheral never errors, the one-shot request implies an advancing core
access with full lanes, and the window overlaps no other. The host arm does
not decode the window (ERROR).

## SoC (`n2l_soc`)

Parameter `SOC_CLK_HZ` (default 25 000 000) feeds `n2l_ps2.CLOCK_HZ`; ports
`ps2_clk`, `ps2_data`. `plic_sources = {ext[7:3], ps2_irq, uart_irq, ext[0]}`
(external bits 1 and 2 masked). `response_ready_i = core2dmem_ready_Q103H`.
Assertions: source 2 equals `data_pending`, a presented request is accepted
in its cycle (`request_ready`), the peripheral's response slot equals the
bus's `core_ps2_Q104H`. No `ps2_irq` output port (observable through the PLIC).

## Board (`n2l_de2_115`)

Passes `.SOC_CLK_HZ(SOC_CLK_HZ)` (25 000 000: timeout 5000 clocks) and the
`PS2_CLK`/`PS2_DAT` pins; LEDs unchanged. The QSF lists `n2a_cdc_bit_sync`,
the type-only `n2a_types_pkg`, `n2a_ps2_rx` (backend-neutral, after the memory
backends) and `n2l_ps2` (before `n2l_soc`) in the registry's order.

## Deliberate limits

### Linux console input ownership

The source implementation of the persistent boot-PTY and local relay handoff
is specified in [console source contract](../../../../src/nand2linux/sw/console/README.md).
It uses Linux VT translation, one input reader and the same boot shell before
and after a validated relay lifetime. Missing or uncertain handoff disables
local input; it never creates a fallback shell. This staged implementation is
not an assertion that the current image contains or deploys the wrapper.

No host access, no transmit, no `ps2_irq` port, no LED. `TIMEOUT_US` stays
the receiver's default. Doom, UART, VGA, CLINT, boot ROM untouched. The
halt-closure lint control (`n2l_halt_lint.v`) is frozen and predates these
sources; its regeneration is a recorded gate in [DV](DV.md).

## JTAG endpoint

The common [`n2a_jtag_keyboard`](../../common/jtag/HAS.md) is instantiated
in `n2l_soc` as `u_jtag_keyboard` on `rst_func_i`, alongside `n2l_ps2`. The
common `n2a_jtag_virtual` is the board-only Intel primitive wrapper bound by
`n2l_de2_115`; Verilator fixtures drive the neutral scan
ports directly. The two-bit IR and wire fields are owned by
[HAS](HAS.md#jtag-keyboard-wire-contract); the paragraphs below describe the
endpoint as this SoC uses it.

The TCK domain holds command and response buses and a toggling request.
The system domain captures the command after `u_req` synchronization, validates
it, and offers one registered byte/valid to the existing FIFO. OFFER samples
actual FIFO acceptance into a register; ACCOUNT increments prefix/total or
terminates on refusal. FINISH holds the completion before acknowledgement
passes through `u_ack`. A duplicate compares all 64 command bits and only
acknowledges the already held response; it allocates no separate replay-response
register. Malformed and sequence errors preserve the first error until reset.

Both protocol state and scalar synchronizers use the destination domain's
common `n2a_reset_sync` output. Raw system reset asynchronously asserts the two
reset synchronizers; deassertion reaches state only after two local clocks.
Stopped TCK therefore retains scan-domain reset until TCK resumes. The host
must clock the TAP out of reset before expecting a valid capture. There is no
reset bypass around these release synchronizers. The native SDC keeps request
and response buses timed with min0ns/max80ns (system) and min0ns/max100ns (TCK)
bounds, and cuts only explicitly named scalar/reset first stages. Every JTAG
constraint target must exist in the fitter and timing analyzer, or the SDC
fails; synthesis evaluates the file before the debug fabric exists, so only
`quartus_map` skips that check. Native implementation acceptance remains
separate from Verilator functional evidence.

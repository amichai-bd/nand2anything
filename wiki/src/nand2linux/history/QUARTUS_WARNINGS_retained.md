# Quartus diagnostic ownership (retained profile, historical)

> **Historical record (#102 E3).** Moved verbatim from `wiki/src/nand2linux/fpga/QUARTUS_WARNINGS.md`; describes the retained implementation (verification-only under `src/nand2linux/dv/retained/`; its obligations stay listed in `src/nand2linux/cfg/consolidation_map.json` until canonical tests prove retirement). Not a current specification: the canonical pages are `platform/`, `fpga/` and `rtl-layout.md`. Only relative links were re-resolved.

**Retired with the retained Quartus profile (issue #102, step R0).** The
contract file `src/nand2linux/cfg/quartus_warnings.json` and the
`n2l_quartus.py --check-warnings` classifier that consumed it were removed
together with the cacheless board source list, QSF and SDC; both are in git
history at the commits before that step. The single implementation's
diagnostic inventory is the 109-subject native contract owned by
[QUARTUS_FULL_WARNINGS.md](../fpga/QUARTUS_WARNINGS.md) and checked by
`cached_full_warnings.py`. The dispositions below describe the retained flow
as it was recorded and are not current acceptance.

The board configuration linked an exact diagnostic inventory identifying
message code, source basename and object; it did not waive a code globally.
Unknown warnings and every error failed the Python diagnostic check. Neither
diagnostic classification nor elaboration success proves timing.

| Diagnostic | Owning rationale and verification |
| --- | --- |
| 10036, listed `unused_record_fields`, `unused_fetch_bits`, `unused_address` | Explicit reductions document intentionally unconsumed record fields and address bits for Verilator. They drive no product output and are removed by synthesis. Platform architectural/device tests and adapter address/word/mask checks cover the consumed fields. Only the enumerated module/object pairs qualify. |
| 10036, listed `*_held_prev` | Common stable-while-held assertions retain a history bit. Quartus excludes the property consumer; Verilator keeps the asserted history. The exact enumerated histories cover fetch, decode, control, execution, M/AMO result and MA payload stability. Halt equivalence, variable-latency CPU, atomic and MMU tests exercise these histories. |
| 10036, `mmu_data_walk_Q102H`, `translated_Q102H`, `is_div_class_Q102H`, `next_paddr_Q102H`, `any_invalid`, `dmem_addr_aligned_Q103H`, `pte1_pending_q`, `pte0_pending_q`, `read_outstanding_q`, `irq_now` | These named signals feed assertions, not architectural outputs. Consumer examples are the data-walk/IRQ exclusion, translated-address validity, divide progress, TLB fill address/victim selection, aligned memory request, delayed PTE/AMO ownership, and UART IRQ/IIR consistency assertions. The property consumers remain enabled in Verilator; no functional control signal is suppressed. |
| 10036, UART `lsr` and `msr` | Read-word aliases explicitly referenced in `n2l_uart16550.read_word` for WORD1. Their expressions can be inlined into the returned register word. The fixed-device test checks line/modem-status readback; the public loader repeatedly reads LSR DR/THRE/TEMT. Keep their source semantics. Any later undriven read-data or lost-register warning requires separate diagnosis. |
| 10762, CLINT read/write cases and UART `read_word` case | Full 32-bit word indices exceed the tool's exhaustive case-check capacity. Each exact case has an explicit default: zero for read data, no action for writes. Platform tests exercise mapped and unmapped offsets, byte lanes and register effects. No address width is narrowed merely to avoid this diagnostic. |
| 10030 (any object) | No allowance. The board ROM is the explicit `n2a_rom` Intel backend (`altsyncram` `ROM` mode with the staged `.mif`), so an inferred-ROM write-net warning means the explicit backend was not selected; the classifier reports it as unclassified. Earlier records that classified `words.data_a/waddr_a/we_a` describe the former inferred `n2l_boot_rom` and are not reusable. |
| 12125, `db/altpll_0ml1.tdf` only | Quartus generates this exact design unit while elaborating the declared three-output `altpll`. Its `fiftyfivenm_pll` instance has input period 20000 ps, CLK0/CLK1 multiply 1 and divide 4, phases 0/40000 ps; CLK2 multiply 1 and divide 2, phase 0; all duty cycles 50, CLK0 compensation and normal operation. These match 12.5/12.5/25 MHz outputs from the 50 MHz reference. It is generated build data, not a missing repository source. Full fit and clock reports must still establish the actual relationships. The former two-output `altpll_itc1.tdf`, former 25 MHz `altpll_ctc1.tdf` and other undeclared design files are not covered. |

No 10037 constant-condition waiver is present: the five redundant array update
conditions were corrected. No 136021 invalid pin waiver is present: QSF node
values use bare names. No syntax, aggregate-string, latch, truncation, timing,
unconstrained-path or ignored-SDC warning is covered by this inventory.

The earlier 25 MHz fit also produced the following diagnostics. They are not
accepted by the elaboration inventory above and require exact report review on
the new 12.5 MHz build; a successful native exit alone is insufficient.

| Diagnostic / exact historical subject | Required disposition on the new build |
| --- | --- |
| 14284/14285 and two 14320 UART Mult0/Mult1 `le5a[16]` buffers | Historical generated `mult_7ms.tdf` SHA256 `56b6c84678396fe00523963c845bb6c1e60e98959b502049469fa36268a75d25` references this bit only at bit 20 of a 23-bit add operand; bit ordering is retained through `add6_result`, `sft9a`, `w389w`, whose final output selects bits 19:0. Upward carry cannot affect retained lower bits. Confirm the same generated connectivity and exact UART instances anew before accepting this rationale. UART divisor/frame/timeout and loader tests remain required. |
| 13024/13410, only `LEDR[3]` tied low | The board wrapper explicitly drives this unused indicator low. Confirm the report names only that pin, and retain structural output mapping checks. No other constant output is covered. |
| 292013 Lite LogicLock | Confirm no LogicLock assignment or region exists and no constraint was ignored; the historical fit reported no reserved region. A license message alone does not establish those facts. |
| 15064, PLL `clk[1]` to `DRAM_CLK` fabric route | The historical slow-85 report included post-PLL route latency, but did not measure dynamic jitter. New all-corner SDRAM setup/hold, clock uncertainty, phase and routed pad-clock identity must pass at 12.5 MHz. Positive historical I/O margins do not establish new timing closure. |

These conditional rationales are owning review criteria, not pattern-wide
warning suppressions. New diagnostic subjects or connectivity need a fresh
disposition before acceptance.

## Full-fit electrical and clock-check disposition

The following criteria apply only to this DE10-Lite/MAX10 board composition.
They do not extend the Python elaboration-warning inventory or suppress any
diagnostic. Independent report review must establish each condition against
the exact synthesized inputs. A successful tool exit alone is insufficient.

| Report entry | Exact applicability and required checks |
| --- | --- |
| 169177 with 19 associated 169178 pin entries | Require exactly DRAM_DQ[0..15], RESET_N, MAX10_CLK1_50 and UART_RXD, with locations matching `de10_lite.json`. RESET_N must be 3.3 V Schmitt Trigger; the other 18 entries must be 3.3-V LVTTL. This is the MAX10 voltage-interface advisory referring to AN447, not an invalid-location or timing warning. Board SDRAM/oscillator/reset connections and the external UART input remain subject to the electrical verification below. Any additional pin, changed location or different standard needs a new disposition. |
| `check_timing` no_clock=1 | The sole subject must be `n2l_de10_lite_clock:u_clock\|altpll:u_pll\|altpll_0ml1:auto_generated\|pll_lock_sync`. Confirm the vendor-generated dffe clock is `pll1.locked`, its data is1 and its active-low asynchronous clear is `!areset`. Its q qualifies the PLL locked indication; it is not a periodic product clock. Confirm the board wrapper routes loss of lock into both domain reset synchronizers, which release reset synchronously to the SoC and pixel clocks. No other unclocked register qualifies. |
| `check_timing` virtual_clock=1 | The sole row must have an empty clock name and reason `No virtual clock was found.` SDRAM is constrained against its actual generated pad clock instead of a virtual clock. Require the five expected constrained clock targets: reference, PLL clk[0], PLL clk[1], PLL clk[2], and DRAM_CLK/sdram_clock, with 50/12.5/12.5/25/12.5 MHz relationships, aligned SoC/pixel rising edges and the specified SDRAM phase. This does not permit virtual pins: the fit must report zero virtual pins. |
| `check_timing` no_output_delay=1 | The sole port must be DRAM_CLK, with the reason that this port has clock assignments. It exports generated `sdram_clock`, sourced from PLL clk[1] with divide1, rather than captured data. All SDRAM command, address, DQM and DQ data outputs must retain both min/max delays relative to that clock. No other output port qualifies. |
| `check_timing` partial_min_max_delay=1 | The sole assignment must be `-from [get_registers {*\|frame_gray_q*}] -to [get_registers {*\|frame_gray_meta_q*}]`, with reason `Max delay for this path exists but no min delay was set.` The SDC intentionally bounds all32 Gray source-to-first-sampler paths to20ns maximum while preserving natural related-clock hold analysis; it specifies no independent minimum-delay override. Require exactly32 same-index Gray paths in dedicated setup AND hold reports at every corner, launch PLL clk[2], latch PLL clk[0], valid clock uncertainty and positive slack including natural hold relationships. Require zero unconstrained setup/hold paths and no ignored constraint. An absent/partial hold report, different endpoints, additional assignment or any violation fails this disposition. No min0, false path or asynchronous-clock exception is implied. |

Only these four exact `check_timing` subjects qualify; every other issue count
must be zero. Every setup/hold category
in the unconstrained-path summary must be zero; ignored timing constraints
must be absent. Require positive all-corner core, SDRAM and pixel setup/hold, valid
clock uncertainty and the routed DRAM_CLK pad-clock relationship. The clock
output exception does not waive its route or I/O timing checks, and no new
false path or timing exception is implied.

The electrical advisory remains a physical verification obligation: the
firstmate verifies the DE10-Lite board connections and external UART adapter
voltage, wiring and applicable MAX10 interface requirements before bench use.
Fit placement, an I/O-standard label and timing closure do not measure voltage,
overshoot, clamp current or dynamic clock jitter. No electrical-compliance
claim follows solely from classifying this report entry.

For a documentation-only explanation carried forward from an existing native
run, verify that all staged synthesis inputs, including ROM and constraints,
are byte-identical. Bind the review to that original run and its exact input
commit; do not label it a new native execution at the documentation commit.

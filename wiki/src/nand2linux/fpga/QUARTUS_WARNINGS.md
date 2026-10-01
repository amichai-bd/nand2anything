# Quartus full-fit conditional diagnostic contract

> **Single implementation (#102 E3).** This page moved from `wiki/src/nand2linux/cached/QUARTUS_FULL_WARNINGS.md` and owns the one canonical `n2l_` implementation. The retained page it displaced is kept verbatim at [`history/QUARTUS_WARNINGS_retained.md`](../history/QUARTUS_WARNINGS_retained.md); its obligations remain visible there and in `src/nand2linux/cfg/consolidation_map.json` (`obligations`) until canonical tests prove each retirement. "Cached" in the text below names this implementation's origin (#85), not a second profile.

**Conditional disposition, not full native/physical approval.** This page and the
[exact inventory](../../../../src/nand2linux/cfg/cached/quartus_full_warnings.json)
bind the completed source/fit and final timing reviews. They preserve the native wrapper's original
INPUT_CHANGE_REQUIRES_REVIEW/exit1, despite Quartus reporting0errors/91warnings.
No RTL, SDC, firmware, software or native input changes are proposed.

All55 [elaboration subjects](../history/QUARTUS_WARNINGS_elaboration.md) recur unchanged after replacing
only the exact execution-tree prefix. The36 additions are16 RAM collisions,
10 optimization parents/children,3 SDC filters,3 unused-PS2 parent/children,
and one each LogicLock/current-strength/DRAM-route/voltage diagnostic. The
inventory preserves every occurrence, order, path, object and source/generated
hash. Generated sources and raw logs remain ignored; only facts/hashes are
tracked. The pure [parser](../../../../src/nand2linux/tools/cached_full_warnings.py)
requires tool exit0, exact version and full-compilation summary, and the exact
ordered91 warnings. It rejects new/missing/changed/duplicate/reordered warnings,
errors, critical/unknown forms and wrong prefixes. Even a match returns
`EXACT_INVENTORY_MATCH_ACCEPTANCE_PENDING`, never native/physical PASS. Caller
must bind all47 source/ROM inputs and generated/report identities separately.

## VGA CPU and pixel copies:16 separate subjects

All text/font x4lane x2copy276027 subjects remain in the inventory. Fitter
register packing maps `lane_rd_word` to eight `rtl_0` CPU copies, Single Clock,
mixed-port DONT_CARE; `pix_lane_byte` maps to eight `rtl_1` Dual Clock pixel
copies, also DONT_CARE. The warning's generic dual-clock wording cannot justify
treating all16 as pixel copies.

The **board-specific** CPU disposition depends on these simultaneous premises:

- n2l_bus derives read and write from distinct values of one MEM_CMD enum;
  n2l_vga preserves that exclusion for text/font enables. Atomics/walker still
  use that single-command interface, not a dual-read/write beat.
- `sel_advance` gates core reads and writes by ready_Q103H. Stalled core beats
  advance neither. RAM read address/core clock enable supports held output;
  this is not a resettable output-register claim.
- Board top ties host_mem_req to zero and BOARD disables the packet host for
  the entire response lifetime. Instantaneous CPU priority alone is inadequate:
  while Q104 is retained, a different live host could otherwise replace RAM
  read state. This disposition does not apply to a host-enabled composition.
- Q104 selection/valid and VGA read/subwindow state advance with ready; no
  stalled CPU write may mutate a retained response through the excluded host.

The source RAM header's general simultaneous read/write old-byte promise is
**not proved by this fit**. Do not import the prior cacheless common-RAM
OLD_DATA contract, claim standalone read-first, or apply this board exclusion
to arbitrary concurrent clients. Pixel same-byte read/write collisions remain
undefined during updates. Later coherent capture must exclude text/font writer
activity and establish stable settings; no immutable raster proof follows.

## Other fitted facts and optimization subjects

ROM is256x128/4M9K; every initialized MIF row was compared with staged ROM.
Cache data: eight64x128 arrays/32M9K, mixed Old data. Two tag arrays use6M9K,
mixed Old data; D-side remains100bits, I-side implements96 of logical100bits.
VGA uses16M9K, total58M9K across27 instances. Mixed-port Old data for cache/tag
is not replaced by unrelated same-port New-data-with-NBE report fields.

14284x2/14285x2 are exact parents of six14320 children. Four I-tag children
ram_block1a4..7 are packed modified bits4..7, not tags/valid/MRU. Reset sweep
zeros them; DATA_SIDE=0 forbids write-hit modification and fill_modified,
and fills preserve zero. D-side dirty state/eviction remains live. The two
Mult0/Mult1 le5a[16] children contribute internal bit20 of a23-bit sum, while
unsigned16x4 output retains[19:0];65535*15=983025 fits20bits. This exact
high-bit disposition is not arbitrary multiplier truncation permission.

21074x1/15610x2 name only deferred PS2 inputs; both remain inputs with pullups.
292013x1 reports unavailable LogicLock licensing; no LogicLock placement
contract is relied on, and it supplies no CDC-preservation evidence.

## Electrical and timing conditions remain open

15714x1 concerns exactly64 output/bidir pins lacking explicit current-strength
assignments. The inventory lists each name/location/direction/standard and
actual8mA fit value. Accepting these defaults needs the board's electrical
context; it is not equivalent to explicit strength constraints. Unused pins
are not newly driven, but reserved inputs may have weak pullups.

169177x1 concerns exactly22 pins:16 DRAM_DQ, PS2_CLK/PS2_DAT, KEY0/1,
MAX10_CLK1_50 and UART_RX. Their exact pins are enumerated. Location and I/O
standard report equality does not prove physical wiring/voltage; root retains
that verification.

332174x3 is retained, with a narrow final-path disposition. SDC12 references
sdram_clk before its creation at16; the audit log also retains one332174.
Final applied groups list `{c0,c1,sdram_clk}` versus `{c2}`; all three ignored
reports say no constraints ignored. Transfer matrices cut c0/c2 both ways,
while c0->sdram_clk375 and reverse128 rising-edge paths remain analyzed. Every
required SDRAM pad has a correctly clocked positive path. This establishes no
lost required SDRAM timing or uncut real c0/c2 path in this exact fit. It does
not prove collection membership at the earlier evaluation instant or the
disposition of nonexistent c2/sdram_clk paths. Changed SDC/order/source needs
fresh review; this is not a generic ignored-filter waiver.

15064x1 remains the nondedicated c1-to-DRAM_CLK route. Detailed pad paths include
the applied uncertainty (0.110ns SDRAM/c0;0.020ns same-domain/reference/pixel),
but do not independently quantify all switching-induced jitter. Residual
jitter/electrical assumptions remain root-owned board/physical checks.
No SDC, false-path or min-delay edit is made.

## Final timing evidence and exact exceptions

The independent timing handoff is hash-bound in the inventory. All1764 detailed
paths are positive across slow1200mV85C, slow1200mV0C and fast1200mV0C:1200 global,
324 SDRAM pad,84 VGA pad and156 chain/history/commit paths. Minimum global
hold is+0.139ns; all24 setup/hold domain TNS rows are0.000. SDRAM read16 pads
launch sdram_clk/latch c0, write38 pads launch c0/latch sdram_clk;14 VGA pads
launch/latch c2. Constraints are32 input rows min1.7/max7.0ns,76 SDRAM output
rows min-1.8/max2.5ns and14 VGA output rows0ns/c2. These are timing assumptions,
not fresh electrical measurements.

Exactly five clocks are present: clk_50=20ns(0/10), c0=80ns(0/40),
c1=80ns(40/80), c2=40ns(0/20), sdram_clk=80ns(40/80), with exact master/source/
targets checked. sdram_clk derives from c1 and targets DRAM_CLK; inverted=false
is correct because c1 already provides the half-cycle phase.

UCP is zero in all six setup/hold categories at all three corners, under the
declared exceptions. Exact nonzero check_timing subjects are:

| Subject | Count | Exact limit |
| --- | ---: | --- |
|no_clock|1|Vendor pll_lock_sync: D=1, clock=locked event, clear=areset; not payload clocking.|
|virtual_clock|1|No virtual clock; actual generated source/device clocks constrain required pads.|
|no_input_delay|3|KEY0/1 and UART_RX are asynchronous port false paths; PS2 is unused.|
|no_output_delay|12|LEDR0..9/UART_TX false paths and DRAM_CLK assigned clock output; no missing SDRAM/VGA data/sync pad.|

Other reported checks are zero, including partial delays, uncertainty, loops,
latches and generated-clock validity. Recovery/removal domain counts are zero:
all six summary files are **EMPTY (Nothing to report), not positive slack**.
Synchronous resets remain setup/hold paths; this does not certify general
asynchronous reset recovery, removal or MTBF.

10335 ignored attributes are supported by actual fitted paths, not assumed
honored.26 destinations per check/corner comprise16 synchronizer bits and10
history/frame-commit destinations: reference reset1, SoC reset1, UART meta1,
UART history1, settings meta9, settings frame-commit9, status3, pixel-reset1.
Exact source-bit correspondence and destination clocks are preserved, with
positive setup/hold. This is neither quantitative MTBF nor a bound on first-stage
asynchronous propagation. Nine-bit settings are software-stable samples plus
frame commit, not atomic CDC; three status bits are independent levels.
No immutable text/font/raster or old cacheless Gray/witness ABI proof follows.

LSR/MSR retain their conditional source-cone disposition: read_word consumes
them, but these reports are not a complete postfit Boolean proof. A fresh,
root-authorized exact-profile public UART known-pattern probe remains required
before full-load acceptance. No signal deletion/tie-low or physical PASS claim.

The fullcompile QSF mutation is not the elaboration suffix: after only CRLF to
LF it retains the original plus blank, LAST_QUARTUS_VERSION and equivalent
unused-pin tri-state assignment, with no final LF and **no UNC source/SDC
append**. Preserve raw identities and original wrapper failure. This contract
does not approve full native/physical delivery or authorize any tool run.

## native02 at `053f9c5`: exact 109-subject disposition (pre-program gate)

The consolidated cached closure of issue #102 was compiled natively once at
`053f9c504287e6c647ad9d8e5efb9dcc103b7c82` from the root-staged snapshot
(manifest `5ba878d6c6fa8785a3307472f7ebb7031c9053e4315051318294ec1e0cf5b761`): full compile
exit 0 in 680 s, timing audit exit 0 in 46 s, `0 errors, 109 warnings`. The
exact ordered inventory is
[`quartus_full_warnings_native02.json`](../../../../src/nand2linux/cfg/cached/quartus_full_warnings_native02.json)
(same schema as the historical file, which stays immutable at 91 subjects),
bound to the compile log `33cbf3f367cecf0d4c5c9eb512e86a423588fd0aa47e2f85e80316b275577178`,
the SOF `330f9ba2e71d6ee9fc932fce5967fdf98d9f071f13f89295137a5cc3792e6de3`, the
snapshot's 46 source hashes and Quartus `25.1std.0 Build 1129 Lite`. The
[checker](../../../../src/nand2linux/tools/cached_full_warnings.py) now takes
the population from the inventory's own counts and matched the preserved log
exactly; `test_cached_full_warnings_native02.py` pins the counts, the source
bindings and the checker's rejections. Every subject is an exact code, message
and, where located, file, line and source hash; no numeric whitelist exists.

| Code | Count | Disposition |
| --- | ---: | --- |
| 10036 | 29 | Unread objects: 24 carried from the historical inventory (BOARD=1-inactive packet-host and flat-RAM records, pipeline locals, dcache/uart diagnostics); 5 new and deliberate (the two `unused_data_init_done` sinks, `unused_record_fields`, and the two write-buffer alias vectors that only the compiled-out window assertion reads). Six historical subjects are gone: four dead locals removed at `bbf100c` and C1, and the UART `lsr`/`msr` pair whose source changed before #102. |
| 10037 | 7 | Constant enable in `N2A_DFF_ARRAY_RST_EN` (regfile, PLIC x3, 16550 x2, PHY). |
| 10230 | 1 | Regfile index localparam narrows the genvar to 5 bits. |
| 10335 | 10 | `ASYNC_REG` not honoured by Quartus. Every attributed pair is a declared `cdc_chains` synchroniser (reference and SoC reset, UART rx meta/sync, VGA settings 9 bits, VGA status 3 bits, pixel reset), and the native02 timing audit passed each chain's stage-to-stage path on its own clock. This is same-clock evidence for the synchroniser structure only: no cross-domain MTBF, no first-stage propagation bound, exactly the limit the historical disposition states. |
| 10762 | 3 | Case completeness not computable (CLINT, package word-index cases). |
| 12125 | 6 | Generated design files: the PLL and the five altsyncram variants of the common Intel memory backends; each variant is hash-bound in the fit acceptance run record. |
| 13039, 13040 | 1, 32 | New. The loop variable `c` of the package function `plic_read_word` lowered to 32 synthetic I/O cells and removed (Info 35027); total pins 70 equal the QSF's 70 assignments, virtual pins 0. Independent review (`review102/native02-plic13040`): index initialised and bounded to the two contexts, PLIC logic present (158 LE, 50 FF), high read bits grounded consistent with widths, no concrete source defect; the mapped read-mux equivalence is NOT proven by synthesis evidence. The historical compile had no such subject; the loop-with-return form predates #102. No source normalisation was made to silence it; the Linux boot's PLIC-routed UART interrupt is the behavioural check. |
| 14284, 14285, 14320 | 2, 2, 6 | Synthesised-away tag-array and multiplier bits; the historical nodes under the renamed hierarchy. |
| 15064 | 1 | PLL c1 to `DRAM_CLK` via general routing; SDRAM pad timing is owned by the audit's `sdram_write`/`sdram_read` endpoints, which passed. |
| 15610, 21074 | 2, 1 | PS2 inputs reserved and unused. |
| 15714 | 1 | All 64 output and bidirectional pins (LEDR, UART, VGA, SDRAM address, data and control, and the rest) carry no explicit drive-strength assignment; the historical 8 mA default disposition is retained. |
| 169177 | 1 | AN 447 advisory on the 22 pins declared 3.3-V LVTTL: a declaration check under the board contract's retained electrical assumptions, not a measurement. |
| 292013 | 1 | LogicLock licence note, feature unused. |
| 332174 | 3 | `set_clock_groups` names `sdram_clk` before `create_generated_clock`; the audit's ignored-constraint reports are empty (acceptance check). |

Gone versus the historical inventory: 3 x 10030 (inferred ROM nets, now the
common Intel ROM) and 16 x 276027 (VGA pixel RAMs are explicit dual-clock
altsyncram). Fit facts: 27 RAM instances, 58 M9K, 24,820 LE, 10,217 registers,
70 pins, 1 PLL; worst setup slack 14.5 ns, worst hold 0.144 ns across the three
corners. The fit acceptance at `fc75641` reports zero failures and is BLOCKED
only on the recorded QSF mutation (`LAST_QUARTUS_VERSION` and
`RESERVE_ALL_UNUSED_PINS_NO_OUTPUT_GND "AS INPUT TRI-STATED"`, the tool's
restatement of the frozen line-12 policy, consistent with the fit report's
`As input tri-stated with weak pull-up` reservation); that disposition is the
firstmate's, separate from the parser, and is not an automatic approval.

This section is a diagnostic disposition for the frozen image only: it is not
programming, boot or physical evidence, and any source change requires a fresh
native inventory.

## UART host bridge fit (#161, `q161-fit04`)

Full compile of `main` plus the bridge core through the console's staged flow
(`n2l_boot_build` → `n2l_quartus --stage` → `quartus_sh --flow compile`,
≈13.5 min wall): fitter successful, every STA setup/hold/recovery/removal
slack positive with TNS 0 in the slow 85C model (worst hold 0.319 ns and worst
setup 9.60 ns, both on the SoC clock `pll1|clk[0]`). Resources versus the same
sources without the bridge (console run `20260922-125411`):

| Resource | without bridge | with bridge | delta |
| --- | ---: | ---: | ---: |
| Logic elements | 25,792 (52 %) | 28,324 (57 %) | +2,532 |
| Registers | 10,406 | 11,379 | +973 |
| Memory bits | 241,920 | 243,968 | +2,048 |
| Pins / PLLs | 70 / 1 | 70 / 1 | 0 |

Warnings 58 versus 55. The three new lines are `276020` (inferred RAM with
read-during-write pass-through for the mux console FIFO `fifo_Q1H`, the mux
gated receive queue `rx_queue_Q1H` and the bridge burst buffer `words_Q1H`;
each is written and read in one clock domain and the pass-through matches the
RTL). The 16-byte packet hold is a packed register vector, so it infers no
RAM and adds no `12125` variant. Earlier fits of this branch showed `10030`
(`resp_Q1H[14..15]` undriven), a genuine unused-register finding fixed before
the MR, and one more `12125` for the hold buffer when it was still a memory.
Every other subject is carried from the table above.

## Shared window and mailbox fit (#167, `q167-fit03`)

Full compile of the #161 bridge plus the shared window through the same
console flow (998.4 s wall): fitter successful, every STA slack positive with
TNS 0 in the slow 85C model (worst hold 0.318 ns and worst setup
7.66 ns on the SoC clock). The window is four `n2a_tdp_ram` planes,
which the fitter reports as `True Dual Port`, `Single Clock`, 16,384 × 8 on
both ports, read-during-write `Old data` on port A, port B and mixed, 16 M9Ks
each (64 M9Ks, 524,288 bits) — the explicit `altsyncram` BIDIR shape the
common contract requests. Resources versus the bridge-only fit above:

| Resource | bridge only (`q161-fit04`) | with window + mailbox | delta |
| --- | ---: | ---: | ---: |
| Logic elements | 28,324 (57 %) | 31,130 (63 %) | +2,806 |
| Registers | 11,379 | 12,407 | +1,028 |
| Memory bits | 243,968 | 768,256 | +524,288 |
| Pins / PLLs | 70 / 1 | 70 / 1 | 0 |

The register growth is the mailbox block (SEQ, SIZE, OFFSET, 8 NAME and 8
SHA256 words, pending) plus the two bus arms' Q104H stages; the logic growth
is the lane-merge muxes of the mailbox, the two window arms in `n2l_bus` and
the four-plane read muxes.

Warnings 63 versus 58. New lines: three `12125` (the generated
`altsyncram_ekg2.tdf` variant that implements the four planes, and the
`decode_97a.tdf` / `mux_p1b.tdf` variants the fitter generated for the wider
bus decode; each variant is hash-bound in the fit record like the six above)
and two `10036` for the deliberate unread witnesses `unused_request_fields`
(`n2l_hostwin.sv`, the window-local index upper bits) and
`unused_ext_irq_source3` (`n2l_soc.sv`, the external interrupt bit that PLIC
source 3 now replaces) — the same project idiom as the five witnesses in the
109-subject table. An earlier fit of this branch with an *inferred* three-port
window RAM (`q167-fit01`) did not finish synthesis inside the flow's 1800 s cap
and is the reason the window uses the explicit contract. Every other subject
is carried from the tables above.

## Layout migration boundary

This inventory describes the recorded pre-refactor execution. Source relocation
and symbol/macro changes invalidate its live-input binding; it is not fresh
acceptance for the [flat RTL layout](../rtl-layout.md). Exact old diagnostics
remain unchanged as historical evidence. Current source/token and bounded
elaboration checks are reported separately.

## Bulk mailbox bridge fit

The bulk bridge source `c3171a1b2b700de1cdfb6fc147979f7e24f53976` retains
12.5 MHz SoC/SDRAM and 25 MHz VGA clocks. Quartus Prime Lite 25.1 targets
`10M50DAF484C7G`; the completed fit uses 31,555 logic elements, 12,561
registers, 779,008 memory bits, 70 pins and one PLL. The 64 KiB host window
is unchanged. The additional storage is the 256-byte burst staging buffer,
the expanded read-response buffer and the 1024-byte console TX FIFO.

Compared with the preceding mailbox fit, the complete diagnostic inventory
adds exactly four `276020` subjects for `burst_bytes_Q1H` banks and one
`12125` generated `altsyncram_m4g1.tdf` subject. No previous subject is
removed. The totals are 108 warning occurrences (68 unindented warnings),
versus 103 (63 unindented); nested diagnostics count toward the complete
inventory. These counts do not admit a future source or diagnostic change.

Each new bank fits as a single-clock, simple-dual-port 64-by-8 M9K. The
`276020` pass-through logic preserves the RTL's read-during-write semantics.
Burst collection and memory execution are separate phases: execution starts
only after the complete payload CRC passes, and another request cannot
replace the active payload. No uninitialized bank value may become an
admitted write. The `12125` variant is Quartus-generated MAX 10 memory logic
for those four banks, not an additional project source. Its exact generated
bytes, fitted instances and reports are bound by the retained fit manifest.
The existing response-buffer and console-FIFO pass-through dispositions
remain applicable; their storage depths change without changing their clocks.

The fit's 45 timing-summary rows have positive slack and zero total negative
slack; worst setup is 6.224 ns and worst hold is 0.118 ns. The completed staged
three-corner timing audit checks 2,424 detailed paths: 660 global setup/hold,
324 SDRAM pad, 84 VGA pad, 156 CDC/history/commit and 1,200 reset
recovery/removal paths. Endpoint counts and clock relationships pass at all
three corners. Its initial `332174` clock-name warning has the existing
ordering explanation: the final applied constraints include `sdram_clk`,
and each corner's ignored-constraint report is empty.

Current asynchronous input exceptions are exactly five: KEY0, KEY1, UART_RX,
PS2_DAT and PS2_CLK. PS2 is active in this composition. The other nonzero
check-timing subjects remain one vendor PLL-lock `no_clock`, one
`virtual_clock` (none defined), and 12 `no_output_delay` subjects for LEDR0..9,
UART_TX and the DRAM_CLK clock output. All six unconstrained setup/hold
categories are zero at every corner. Unlike the historical fit's empty
recovery/removal reports, this fit has populated positive paths: minimum
recovery is 69.270 ns and removal is 3.111 ns, with zero TNS. These results
apply only to the constrained paths and do not establish general reset MTBF.
This evidence establishes fitted mapping and static timing; simulation,
native protocol checks and physical transfers remain separate acceptance
requirements.

## DMA-enabled board fit

The DMA-enabled staged source at `b54436573825e49d0d0cc54f57576da782c16eb7`
(snapshot manifest SHA256
`40ad3b4d72faf48486b86508c0b743da96ed6e678f1e8f5893c469b7c65907a3`)
sets `BOOT_DMA_ENABLE=1`. Its completed Quartus
compile reports 33 fitted RAM rows occupying 113 M9Ks, including the 8192 × 8
DMA payload RAM (8 M9Ks), and one PLL. The compile log ends with zero errors
and 108 warning occurrences; 68 are unindented `Warning` lines. These are
facts of this source and image only. The earlier exact warning inventories do
not certify this compile or a later source revision.

The DMA payload RAM adds generated `altsyncram_a3u1.tdf` to the `12125`
subjects. The seven `276020` subjects name four host-bridge burst banks,
the bridge response buffer and the UART mux TX and RX queues; none names the
DMA payload RAM. The `10335` synchronizer-attribute warning still requires
the exact stage-to-stage timing audit, and `332174` still requires empty
ignored-constraint reports at all corners. No warning code or new generated
file is accepted by pattern alone. A fresh native run must bind the exact
source snapshot, compile log, generated headers and timing reports before an
acceptance verdict; Quartus completion by itself is synthesis evidence only.

For this exact fitted source, the retained `final-qual4/compile.log` has
SHA256 `2b1437d70835a000a1655f51d7b2fec9df7486415d971137cdcf77f0a0788fe1`.
Its 108 warning occurrences partition as follows; their exact normalized
messages are retained at
`workdir/local-issues/N2L-UART-DMA-qualification/observed-warning-inventory.json`
in the root checkout. The earlier native02 contract has 109 different subjects
and does not validate this run.

| Code | Count | This source's disposition |
| --- | ---: | --- |
| 10036 | 15 | Named unused witnesses, assertion-only signals and diagnostics; the 15 source declarations and uses were inspected. They do not feed the fitted output path. |
| 10037 | 9 | Nine constant `1'b1` array-enable conditions in `N2A_DFF_ARRAY_RST_EN`: regfile 1, instruction cache 2, PLIC 3, 16550 UART 2 and UART PHY 1. They are not baud-mode branches. |
| 10230 | 1 | The regfile generated index narrows to its five-bit register address. |
| 10335 | 10 | Declared synchronizer attributes are ignored by Quartus; the stage-path timing audit covers the identified chains. This is no MTBF claim. |
| 10762 | 5 | The CLINT, package word-index and warm-reset cases are too wide for Quartus's completeness check; RTL/default behavior and focused tests own functional coverage. |
| 12125 | 11 | One PLL, explicit/inferred RAMs and generated decode/mux files; the fit verdict binds the generated RAM bytes/instances and report set, including the DMA payload RAM. |
| 13039, 13040 | 1, 32 | The PLIC package loop variable becomes 32 removed synthetic I/O cells; 70 real pins equal the QSF assignments. The mapped read-mux equivalence is not proved by this warning review; PLIC behavior has separate simulation tests and physical Linux boot/UART observations. |
| 14284, 14285, 14320 | 2, 2, 6 | Removed tag-array and multiplier bits under the fitted hierarchy; the mapped RAM/function inventory and focused tests cover the surviving design. |
| 15064 | 1 | PLL SDRAM clock uses non-dedicated output routing; SDRAM pad setup/hold paths close at all audited corners. |
| 15714 | 1 | Incomplete drive-strength assignments retain the board's reviewed I/O assumption; this is not a physical voltage measurement. |
| 169177 | 1 | AN 447 advisory for 22 3.3-V LVTTL pins; board voltage and wiring are separate physical prerequisites. |
| 276020 | 7 | Four burst banks, response buffer and UART mux TX/RX queues use single-clock read-during-write pass-through, matching their RTL contract. |
| 292013 | 1 | LogicLock licence note; the feature is unused. |
| 332174 | 3 | `sdram_clk` is named before creation during the flow; final applied constraints and all-corner ignored-constraint reports are checked by the fit verdict. |

The counts sum to 108; no additional warning code occurs in this compile log.
The strict fit verdict binds source manifest
`40ad3b4d72faf48486b86508c0b743da96ed6e678f1e8f5893c469b7c65907a3`,
115 reports and positive all-corner setup and hold. This disposition is limited
to that log and image; it does not accept a future warning or replace behavioral
or physical qualification.

### Sequence-wrap source fit

The later sequence-wrap source at
`0e210a699c3a27698e916ed9ef0052f3e19bede1` was staged as manifest
`56ce833761c42cd272c9decb7904a18dc5a1aedeca254dcd0827115b8aadef48`.
All 75 staged RTL files are byte-identical to the reviewed product RTL at
`b642280672b5c3b0692de7daee9fc90963f767d9`. A direct Quartus 25.1std
compile and separate timing audit produced SOF SHA256
`8be0680f490afc2b3a67fece8c88dedbffd54f11a8a42c2969ed6b52c4ea6d8f`.
The compiled QSF differs from the staged QSF only by Quartus's two documented
version and unused-pin assignments after line-ending normalization. Its exact
manifest/before/after/tool/fitted-policy tuple is separately pinned in
`fit_acceptance.json`.

The fit uses 45,130 logic elements, 18,161 registers and 113 M9Ks across 33
RAM rows. The 108 warning occurrences have exactly the code counts in the
table above; the strict verdict also checks their source-scoped subjects and
the generated RAM headers. The three-corner minimum setup slacks are 19.641,
6.646 and 0.758 ns (fast 0 C, slow 0 C, slow 85 C); minimum hold slacks are
0.144, 0.266 and 0.309 ns in that order. Recovery and removal summaries also
have positive slack. Four recovery paths now run from the registered DMA
owner's `BOOT_CPU` release through the functional reset to PS/2
`q.response_data[0]`, `[1]`, `[10]` and `[11]`; the smallest of those four at
slow 85 C is 73.919 ns. That owner-to-reset topology is unchanged from the
prior DMA fit. The acceptance contract names only these four additional
recovery endpoint pairs for manifest `56ce8337...`; the previous DMA snapshot
retains its original recovery source set. Both still require all 200 reported
reset paths, their specified clock and destination groups, and positive slack.

The strict native verdict on this exact source, run record and reports is
`PASS` with zero failures and zero blocked findings. The root checkout's
ignored `workdir/local-issues/N2L-UART-DMA-qualification/cleanup-archives/`
holds `seq-wrap-fit-0e210a69-source-reports.tar.gz` (SHA256
`80fa8be5ccb584fc68891814d49ed32a0d0db2724959bd298146fcde36de145e`),
including the 86-file source snapshot, compile and audit phase records, all
generated reports, and the SOF. This is fitted mapping and static timing
evidence; physical behavior is a separate qualification.

## JTAG keyboard and 2 Mbaud-only DMA fit

The current fit combines the JTAG keyboard source, which replaces the UART
keyboard input with a Virtual JTAG endpoint in the SoC, with the 2 Mbaud-only
boot UART handoff of
[N2L-UART-DMA-07](https://gitlab-master.nvidia.com/ncd/ncd-agentic/sara/sara_sv/nand2anything/nand2anything/-/issues/264). Source head
`c199e33cc81d0575f0f3c6f378e5d7b4d96a1ae8` (its 80 staged sources are
byte-identical to that commit) was staged as manifest
`66d59db9894ac9d0f74acc00ab167f64c1f8f0b6ab9438196f58618218382d54` with
the installed Intel `sld_hub.vhd` copied byte-for-byte into the ignored
snapshot. Quartus 25.1std with two workers produced SOF SHA256
`1cf6b6edbbdf11805d35afa2205c1e79fffd63908d9d15e7e23e691249eaff96` using
45,814 logic elements, 18,680 registers, 844,544 memory bits, 113 M9Ks
across 33 RAM rows, 70 pins and one PLL. Relative to the earlier JTAG-only
fit (manifest `ae1c0783…`, SOF `aba3039b…`) the only design input that
differs is `n2l_boot_uart_handoff.sv`; the audit script additionally emits
the per-group reset report.

The compile log has 109 warning occurrences (69 unindented), subject for
subject identical to the JTAG-only fit. Each occurrence
has its own reviewed status and reason, source-bound where Quartus names an
RTL line, in the exact ordered inventory
`src/nand2linux/cfg/cached/quartus_full_warnings_jtag.json`; the retained log
matches it through `cached_full_warnings.match_inventory`. Relative to the
DMA-enabled table above the log adds exactly two occurrences and removes one;
every other code count is unchanged:

| Code | Count | This source's disposition |
| --- | ---: | --- |
| 12090 | 1 | `sld_hub` comes from the staged, hash-bound copy of the installed Intel library file instead of the megafunction search path. This is the declared staging, not a different entity. |
| 12241 | 1 | The only hierarchy with port warnings is `n2l_jtag_virtual|sld_virtual_jtag:u_vjtag`: its 21 optional TAP and virtual state-decode outputs (`jtag_state_*`, `virtual_state_*` and `tms`) are unused. The endpoint's protocol uses only the ports its DV exercises. |
| 332174 | 2 | Previously 3. The same `sdram_clk` ordering message now appears once in the fitter and once in timing analysis; the final applied constraints and all-corner ignored-constraint reports are checked by the verdict. |

No `128011` occurs. Synthesis-stage physical synthesis evaluates the SDC
before the JTAG debug fabric exists, and every JTAG collection is empty
there. Quartus reports the evaluating executable as `quartus_map` (ten
synthesis evaluations), `quartus_fit` (seven) and `quartus_sta` (one); all
empty collections occur only under `quartus_map`. The SDC's presence check
therefore skips only there and still fails the fitter and timing analyzer:
a copy with a misspelled synchronizer selector stops `quartus_sta` with
`Missing JTAG timing collection`. Without the guard the check aborted
synthesis-stage constraint loading and Quartus skipped that stage's timing-
driven optimization twice (`128011`); with it, register retiming runs again.

Both PHYs' identical two-flop `UART_RX` synchronizers survive in this fit.
Whether Quartus merges them depends on synthesis optimization (the unguarded
fit merged the console copy into the boot PHY), so the CDC inventory names
each PHY's `rx_meta_Q1H`→`rx_sync_Q2H` and `rx_sync_Q2H`→`rx_prev_Q3H`
chains exactly and fails closed on a merge.

The strict native verdict on this source, run record and 194 reports is
`PASS` with zero failures and zero blocked findings. Minimum setup slack is
19.641, 7.540 and 1.647 ns (fast 0 C, slow 0 C, slow 85 C) and minimum hold
slack is 0.120, 0.215 and 0.254 ns, all with zero TNS. The four JTAG
synchronizer chains, 64-bit command and 46-bit response held buses
(80/100 ns maximum, 0 ns minimum), both UART PHYs' chains and all earlier CDC
chains pass their exact pairings at every corner.
Minimum recovery is 12.005 ns and minimum removal 0.481 ns, both on
`jtag_tck`. The 200 worst removal paths per corner are the synchronized
JTAG scan reset, the Intel JTAG hub's own resets and the endpoint's
synchronized system reset into its SoC-side state; SoC removal slack for
the rest of the design (at least 1.167 ns, fast 0 C) is evidenced by the
per-clock summaries, and the per-group reset report times every PS2
destination group for recovery and removal at every corner. SoC reset assertion reaches the second stage of the
JTAG-domain `u_scan_reset` synchronizer and is analyzed as
`clk[0]`→`jtag_tck` recovery. The SDC false-paths only first stages, so the
pass is against an arbitrary relationship between asynchronous clocks, not
a meaningful bound. It establishes no reset MTBF.

Quartus appended 78 absolute references to the project's own SDC, 76
SystemVerilog and one VHDL file after its two known QSF metadata lines. The
exact snapshot/before/after/tool/fitted-policy tuple is pinned with
`same_file_aliases`, which accepts only same-order, same-option references
to the working copy's own files. This is fitted mapping and static timing
evidence; the JTAG protocol and physical keyboard behavior are separate
qualifications.

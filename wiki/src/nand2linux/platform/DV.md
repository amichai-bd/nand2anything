# nand2linux platform verification

## Common endpoint hold admission

`n2l_uart_mem_hold` exercises the loader's stronger-than-debug hold contract:
independently delayed hart halt, cache clean and memory drain; no cache reset
before both drain; no held acknowledgement before cache initialization;
release delayed by an orphaned endpoint transaction; timeout staying failed
after late recovery. It uses public ports at 25 MHz, seed 628, at most 160
cycles and a 60 s wall bound. This unit test does not establish the SoC drain
predicate, UART sharing, boot release or physical endpoint support; those are
integration acceptance under [#628](https://github.com/amichai-bd/nand2anything/issues/628).

`n2l_uart_mem_epoch` checks physical-drain and safe-offer delays, pixel
assert/deassert and cache readiness, SAFE_HOLD exit ordering, cancellation by
Identify, extra bytes and failed Release, and sticky timeout despite late
readiness. Each memory-safe, pixel assert/release, cache-init and engine-ready
wait independently times out; late readiness cannot revive it. The expanded
cases have a 600-cycle total bound and unchanged 32-cycle wait bounds.
Public control inputs model delayed domain acknowledgments; this
unit does not replace the actual crossing, reset-domain or SoC boot tests.

`n2l_uart_mem_link` checks cold Identify and the exact identity/window words,
held write/readback, ROM-straddling, end-straddling and overflow rejection
without writes, live VGA admission, running-write rejection and an interrupted
legacy exchange retaining embedded `0xa8` bytes after quiet. `n2l_uart_mem_soc`
uses the cached SoC, 25:100 MHz crossing and pin-level SDRAM model: load and
verify a guest, refuse a ROM-straddling write, wait for physical Release drain,
execute the distinct ROM stub, verify hart/DTB entry registers in guest code,
fill all 2400 visible text bytes and compare their live readback while
retirement continues. An overspeed burst must report overrun, followed by a
successful load at 125 clocks per byte (2 Mbaud 8N1). A second ordinary Hold
must flush a dirty guest word; host replacement and Release without Entry
must resume the existing hart and expose the replacement through its next
cached load and VGA store. The guest then establishes LR, waits without stores,
and resumes after another held host replacement; SC must fail and leave the
replacement intact. These targets require recorded execution evidence;
their presence is not FPGA fit or board qualification.

Python composition guards retain the disabled-endpoint halt fixture's exact
public/warm request ownership and logical-OR coercion. They reject endpoint
enablement or nonzero tied-off requests in that fixture, and reject live VGA
selection ahead of either host owner or an outstanding response. Canonical
caller inventory includes the enabled endpoint SoC target; packed aliases and
retained-source exclusion checks remain unchanged. Diagram checks require
curated endpoint definitions and fresh publications for both Linux profiles.

`n2l_uart_backpressure` connects the real baud-paced 16550 to a small mux
queue, blocks downstream TX until its upstream ready falls, then repeatedly
stalls and resumes it. All 16 queued bytes must emerge exactly once in order,
with no drop count or output during blocked cycles. This isolates queue
capacity propagation from common endpoint framing coverage.
Its strict inventory has 299 package-only warnings: the existing 293 full
`n2l_pkg` unused declarations/projection plus six unused hostbridge constants.
It reuses `n2l_unit_lint.v` and `n2l_uart_2m_mux_lint.v` without adding rules;
UART and fixture diagnostics remain errors.

### Endpoint integration diagnostic admission

At `4495f78c`, focused Verilator 5.052 `--lint-only --timing --assert --Wall`
inventories use each target's top, parameters, timescale and public-depth
settings. All 19 selected controlled compositions return zero diagnostics;
uncontrolled inventories deliberately return nonzero and are not behavior
PASS. Against `a0dd9718`, the 15 existing compositions below add no warning
identity. Eight lose only the unused `n2l_vga.pix_rst` subject because the
pixel acknowledgment now consumes it. Diagnostic control bytes are unchanged.

| Composition | Base/head uncontrolled occurrences |
| --- | --- |
| Loader smoke; DMA ROM UART | 162/162 each |
| DMA SoC; DMA pin ROM | 161/161; 156/156 |
| CPU profile | 182/182 |
| Halt, G2, host-write rejection, reset reservation, ROM shell, warm SoC | 170/169 each |
| Warm ROM; warm consumers response | 163/163 each |
| VGA bus; disabled VGA | 306/305; 298/297 |

The enabled ASIC composition adds the exact cold/warm-only UART reset
subject to its previous 135 subjects; [ASIC diagnostics](ASIC.md#exact-simulation-diagnostics)
own that disposition and the 136-subject binding. Its serial boundary smoke
checks cold common Identify before the unchanged legacy I/B handoff. New endpoint
SoC, console backpressure and crossing-drain compositions have respectively
163, 299 and 318 uncontrolled occurrences, all covered by the existing
controls. Literal source/configuration bindings include the six new endpoint
dependencies and explicitly named consumers; mutation rejection remains
required. These lint inventories do not replace scoped simulation, Fast,
Quartus timing or physical acceptance.

Verification owner for the [HAS](HAS.md) and [MAS](MAS.md). The SoC smoke is the
[bring-up monitor](../monitor/DV.md) (`n2l_monitor_smoke`); warm reset is owned
by the [reset DV plan](../reset/DV.md) (every SoC closure lists
`src/nand2linux/rtl/other/n2l_warm_reset.sv` before `n2l_soc.sv`), PS/2 by the [input DV plan](../input/DV.md)
and counters by the [PMON plan](../pmon/DV.md).

<!-- wiki-budget: requirement-to-test map for about 150 platform targets (CPU, caches, MC, SDRAM, boot DMA, UART, loader, Linux) with their oracles, bounds and admitted diagnostics; one page keeps shared closures and controls consistent -->

## Conventions

These rules apply to every target below unless a section says otherwise.

| Rule | Contract |
| --- | --- |
| Registry | Targets live in `src/nand2linux/cfg/targets.json` and run through `python3 tools/build/build.py test <target>`; seed, clock, `max_cycles` and wall bound are registry fields. Wall bounds are recommendations ([build SPEC](../../../tools/build/SPEC.md#wall-clock-bounds-are-recommendations)); cycle budgets are functional and derived (the test asserts the registry value equals its derivation). No retry or extension after a failure. |
| Observation | Public ports and passive DV taps only; no forcing of product state and no generated simulator internals. Retirement is sampled pre-edge and qualified by the post-edge committed count and shifted PC/instruction tail; a post-edge offer is never substituted. Phase or witness absence is a failure, never a skip. |
| Oracles | Independent Python models (`Machine` ISA model, byte-memory scoreboards, pin oracles) supply expected values, never RTL state. Host adversary tests exercise the actual drivers and oracles but are not HDL execution. |
| Diagnostics | Compiles keep assertions and `--Wall`. A strict uncontrolled inventory (exit 1) is inventory evidence, never lint or behavior PASS. An exact-message control lists each admitted subject as category plus full message in repository-relative and slash-bound absolute path forms (never `*src/` globs, categories, wildcards or `-Wno-fatal`); a guard test pins control bytes, the ordered HDL/header closure hash, target membership, top, visibility, clock, seed and budgets, and rejects widened, missing, duplicate or reordered rules. Changed covered sources need a fresh inventory and review, never a digest refresh. Subject and directive counts below are those recorded at admission; #301 later pruned rules that no longer match, so a control file may now hold fewer directives, and its guard test pins the current bytes. |
| Evidence | A result is attributed to the sources it ran on; a documentation-only head change does not imply rerun tests. Simulation is not synthesis, timing or physical evidence. |

**Shared SoC closure.** `n2l_halt_fixture` is the public-port adapter of the
unchanged `n2l_soc` over `n2l_sdram_model` (caches, MC, SDRAM controller in
closure). It loads images through the model backdoor under SoC reset (word-hex
grammar validated and range-checked; `reinitialize()` resets model protocol
state before each load), with `BOOT_ROM_ENABLE = 0`, `VGA_ENABLE = 0` (VGA
registers and RAMs still present), 25 MHz, CL2 model with capture CL-1 and
160/195 refresh, 1 ns/1 ps. Each image reload restarts SDRAM power-up, so
bounds add a start-up allowance of the package power-up plus 1500 cycles (read
from the package, failing closed when absent). Its control `n2l_halt_lint.v`
admitted 199 identities in 398 directives (strict inventory 226 occurrences); the
ROM, G2, literal, vector and host-write consumers below reuse it with exact
membership pinned by `test_rtl_paths.py`. Compiled programs require the
`riscv64-unknown-elf` gcc 13.2.0 with objcopy/nm from PATH, recorded by the
scheduled supervisor.

## Padless full-product boundary

The [ASIC boundary](ASIC.md#closure-and-verification) owns `n2l_asic_core_smoke`,
`n2l_sdram_split_legacy` and `n2l_sdram_split_fast`, full-source closure checks,
boot-image receipts and their exact warning scope. Existing resolved-pin
counterparts remain compatibility coverage; the new smoke does not replace
CPU execution, boot DMA integrity, JTAG injection or warm-reset campaigns.
The [mapped ROM proof](ASIC.md#mapped-rom-contents) separately checks the
exact final mapped cone, all 32,768 initialized bits, every ordered address
pair and clock holds, with structural roundtrip and behavioral mutations.
Its generated artifact inputs use the project helper's explicit CLI and the
existing shared simulator driver rather than a static RTL registry target.
`tools/tests/test_n2l_asic_rom_mapped.py` under the project covers fail-closed
extraction, emission, CLI and owned-process timeout behavior without HDL tools.

## Verification sequence and evidence boundary

1. Check per-file source identities, notices, path-only adaptations, the QSF/
   include closure, disjoint source lists and board parameters.
2. Run the smallest asserted Verilator elaboration of the complete SoC with ROM,
   SDRAM and VGA enabled and external 12.5/25 MHz clocks (vendor PLL is
   native-only); at most two compile jobs and one simulator.
3. Focused behavior: cache hit/miss/refill/eviction/byte stores, I/D visibility
   and fence.i, page-table retry/TLB, atomics, uncached MMIO, posted
   writes/forwarding, refresh and SDRAM phase, VGA raster/text/font and the
   UART-loader handoff.
4. Build ROM/OpenSBI/DTB/Linux/rootfs from pinned inputs and inspect linked
   addresses, the cache-fence handoff and driver/config/initramfs; test host
   full readback and no-G-after-failure separately from the firmware contract.
5. Fresh exact-source Quartus fit, all-corner timing, clock/CDC/RAM and strict
   warning review ([DE2-115](../fpga/DE2-115.md#fit-and-timing)) precede
   physical scheduling.
6. Root alone schedules physical load/boot and the
   [text-memory readout](MAS.md#text-memory-measurement): all 2400 cell values,
   word byte order, extraction offsets, terminal disposition and source/boot
   identity, plus webcam evidence.

Review maps source, scoped simulation and native/physical evidence to these
obligations; Linux boot is composition evidence, not a unit oracle. Unrun
coverage is never labeled PASS.

## CPU and ISA

| Target | Program and oracle | Bounds |
| --- | --- | --- |
| `n2l_canonical_baremetal` | Twelve-word RV32I program at code `0x80000000`, data `0x80001000`, signature `0x80001004` (`0x24`); only the first ADDI becomes `LUI x7,0x80001`. Eleven retirements, poison at code+28 never retires, exactly three memory effects; a JAL guard is the only halt-drain retirement; signature read by held public READ after halt. | 7864 cycles (6500 startup, 128 + 4x200 execution, 220 halt, 200 read, 16 load), seed 85, 120 s |
| `n2l_canonical_m_vectors` | Arithmetic subset of `test_machine_checkpoint::machine_vectors`: 49 boundary pairs from seven operands plus 32 seed-85 random pairs, all eight RV32M functions and MUL to x0; nine batches, 729 M operations, 81 x0 suppressions; full `Machine` observation per retirement. | 149110 cycles, 120 s |
| `n2l_canonical_csr_vectors` | Thirty CSR programs: 18 form/operand (six forms, operands 0/3/31, aliasing), combined counter/WARL, encoded-zero MISA read, six fixed-WARL MISA writes (`misa=0x40141101`), four MPP (MPP=2 legalization); mstatus masks/SD, mtvec bit 1, mepc alignment. Counters come from an independent epoch that starts at zero on a witnessed reset edge, advances mcycle every live clock and minstret on retirement; a half write suppresses only that counter's increment. Each Q102 CSR request's snapshot is tracked by accepted identity through Q103/Q104/Q105 on `ma_ctrl.ready_Q103H` advances (E+3 without holds). Records in `canonical-csr-vectors.json`. | 260480 cycles (per case 6500 + 1500 + 200/line + 220 + 16), 120 s |
| `n2l_canonical_trap_vectors` | 25 images: code `0x80000000`, handler `0x80000200`, modified code `0x80000100`, data `0x80001000`, access probes at unmapped `0x40000000`. Illegal/system/CSR traps, load/store alignment and access faults, branch/JAL/JALR alignment, instruction access fault, ECALL with both MIE states, MEPC/MRET alignment, both FENCE.I encodings (no stale-line eviction claim). | 362700 cycles (`1500 + 200*ceil(words/4)` execution each), 120 s |
| `n2l_canonical_compiled_checkpoint` | Owned `machine_checkpoint.c`/`csr.h`, relocated to `0x80000000` (signature `+0x300`, stack `+0x400`). Compilation is a separate pinned step; the simulation accepts only the hashed binary and compares every PC/instruction, RF, memory, CSR and trap with the ISA model: one cause-11 ECALL, MRET to PC+4, FENCE.I, eight signature words read after halt. | 25144 cycles, 25 MHz, seed 85, 120 s |
| `n2l_linux_extensions` | 25 programs via `linux_extensions_vectors` in [`test_linux_extensions.py`](../../../../src/nand2linux/dv/platform/test_linux_extensions.py): LR/SC and every word AMO bundle with signed/unsigned boundaries, three misaligned/illegal atomic traps, M/S/U delegation, legal WFI, five U-mode and six S-mode TSR/TW/TVM/CSR negatives, Sv32 megapage with load page fault, seven PTE/permission faults; signature `0x600d0060` and exact trap causes; RAM `0x8000_0000`, page tables `0x8000_4c00`. `test_linux_extensions_vectors.py` pins bodies; exactly 25 must execute. | 20000 per program; total = 25 x (bound + allowance) + 8, seed 85, 300 s |

Fixture-only anchors written from the ISA and privileged specifications (not
the model) check all 729 RV32M results, each of the 22 trap images' cause, MTVAL,
MEPC, handler reads and MRET-restored MSTATUS, every MISA read and both FENCE.I
results. `Machine` adds only an opt-in contiguous address policy and bounded
sparse storage (at most 1024 words; no allocation on reads); its default (1 KiB
map) trace is pinned by `src/nand2linux/dv/platform/retained_machine_trace.json`
(SHA-256 pinned; recorded at main `7fd17a1`; regenerating with
`retained_machine_trace.py --write` is a reviewed behavior change).

### Atomic instruction encodings

`n2l_atomic_encoding_vectors` covers atomic rd=x0 and aq/rl bits on the halt
closure. All four aq/rl encodings of LR, SC and AMO: from a stored 7, LR to x0
reserves, SC to x10 writes 9, LR sees 9, SC to x0 writes 11, repeated SC fails
without effect, AMOADD to x0 makes 16, signed MAX with -1 keeps 16, unsigned MAX
gives `0xffffffff`; four words and signature 99 read after halt. Static ELF32 at
`0x80000000`, byte-exact expected instructions. Bounds: 19741 cycles (16 setup,
6500 startup, 12000 execution, 220 halt, 5 x 201 reads), 120 s. Every PC,
encoding, RF, memory, trap/CSR absence and privilege is checked against explicit
golden effects; compilation is a separate authorized step and HDL DV requires
the qualified binary plus SHA256. No coherence or multi-hart claim.

### Bounded CPU arithmetic verification

`n2l_muldiv_fast` (`dv/performance/n2l_cpu_perf_fixture.sv`, 40,000 cycles,
60 s) checks the product `n2l_muldiv` against Python: eight boundary values (512
combinations) plus 256 seed-101 random combinations; high halves, INT_MIN,
overflow, divide by zero, remainder signs; live operands changed during RUN and
DONE; consumption; RUN, SETUP and held-DONE reset; a request held across reset.
Multiply completes after two edges; divider latency is checked exactly from bit
lengths and an independent reuse model (1 reuse/divide-by-zero, 2 zero or
shorter dividend, else 2 + quotient width), including DIV/REM and REM/DIV pairs,
signedness changes and intervening multiplies; power-of-two neighbors cover
every width difference; kill at admission, SETUP, RUN, DONE and fast paths
leaves idle with a fresh exact-latency result. `n2l_irq_core` adds three divide
scenarios: a timer during division traps after the result with no register
effect and re-executes once; an acknowledged halt holds DONE stable; a late
D-TLB miss kills a younger divide, which replays and retires once.
`n2l_cpu_perf_lint.v` names 58 unused platform constants absent from the
CPU-only closure.

`n2l_donut_cpu` compiles two geometry slices (current `sw/demos/donut.c` and the
frozen `donut_baseline.c`), stopping at the render function: 256 ring samples at
tube angles 0, 86, 172 and pose 37, 91 (768 points). Host builds must match all
2400 output bytes; RV32IM execution must produce FNV-1a32 `3c07bae3`. Marker
stores delimit the measured region; counters record cycles, instructions, each
M opcode and wait cycles (two per multiply; division strictly below the former 33
waits). Reports `programs.json`/`donut-cpu.json` hold hashes, compiler identity,
digest, IPC and wall time; convert cycles at the product 12.5 MHz clock only.
Each compile 20 s; 2,000,000 cycles per program, 4,000,000 total, 60 s;
`N2L_RISCV_GCC`, `N2L_RISCV_OBJCOPY`, `CC` and optional `N2L_DONUT_SOURCE` select
tools/sources. `test_perf_lint` pins these closures.

```sh
python3 tools/build/build.py --registry src/nand2linux/cfg/targets.json test n2l_muldiv_fast
python3 tools/build/build.py --registry src/nand2linux/cfg/targets.json test n2l_donut_cpu
```

### Branch prediction

`n2l_branch_predict` (on demand) runs eleven M-mode programs
(`branch_predict_vectors.py`) over the halt closure against `Machine` (extended
only with M-mode satp and effect-free `sfence.vma`) for the
[prediction contract](MAS.md#branch-prediction).

| Case | Exercises |
| --- | --- |
| `loop-back-edge` | Every back edge after the eighth retires the cycle after its branch (zero-bubble timing witness) |
| `direction` | Both direction-mispredict forms |
| `calls-ras-overflow` | Recursion 12 deep (beyond the 8-entry RAS), twice |
| `jalr-target` | `jalr` call alternating between two routines |
| `btb-alias` | Same index, other tag; and a never-taken branch 4 MiB away with the same index and partial tag |
| `smc-fence-i` | Trained branch rewritten to `addi`, then to another target, with `fence.i` and no BTB clear |
| `satp-sfence-loop` | satp writes and `sfence.vma` in a trained loop (no BTB clear) |
| `stale-btb-different-target` | `beq x0, x0, t1` rewritten to `t2`: stale prediction recovered by the Q102H target check |
| `stale-btb-non-transfer` | Same branch rewritten to `addi`: decode refetches the successor |
| `stale-btb-illegal-branch-encoding` | Rewritten to `0x00002063`: exactly one illegal-instruction trap per execution (8 traps) |
| `trap-and-faulting-predicted-target` | BTB trained with an unmapped target, then a stale wrong-path fetch must not trap; plus an `ecall` per iteration (7 traps) |

Mutations (recorded in the PR): BTB disabled fails the timing witness (3-cycle
back edge); ignoring the target check fails `stale-btb-different-target`;
removing the decode refetch trips the predicted-slot assertion. `bpred.*`
counters feed the #221 performance tiers.

### Interrupt acceptance

`n2l_interrupt_take` runs four programs on the halt closure (seed 85, 400000
cycles per program, 1.6M aggregate; Linux `level1`, with `n2l_irq_core`;
`test_interrupt_take_oracle` in `level0`) for the [acceptance rule](MAS.md#interrupt-acceptance).

| Program | Required |
| --- | --- |
| `edges` | Exact (pc, cause) sequence for MSIP stores, MIE/mie enables with MSIP pending, `mip` reads after a CLINT store, MSIP before a faulting load, misaligned store, divide, RAM store, CSR write, AMO and branch, `wfi` with MIE set and clear, UART THRE via PLIC source 1 from IER and PLIC enable stores. Each interrupt lands on the stated instruction (successor of a CSR enable, AMO or `wfi`; first eligible instruction after a CLINT/PLIC store; e8 takes MSI on the dependent branch after its back-to-back store/load; second instruction after a UART store); the faulting instruction faults again after `mret`; store and CSR write performed once. |
| `m_storm` | Machine kernel run twice, interrupts off then a self-re-arming timer (100..163-cycle xorshift deltas) plus testbench MSIP at seeded 60..700-cycle gaps: equal checksums, twice the fault count, >= 8 timer interrupts, MSIP and another cause taken. |
| `s_sv32` | S-mode Sv32 kernel over sixteen 4 KiB pages, delegated load page faults, SSIP raised by the M timer handler, SIE toggles: equal checksums, SSI on the successor of `csrsi sip`, >= 4 SSIs. |
| `plic_uart` | 24 RX bytes at seeded 300..1500-cycle gaps through PLIC source 1 with MIE toggles: every byte in order, no zero claim. |

Every program signs once and counts spurious entries (none allowed).
`interrupt_take_oracle.check_trace` tracks privilege, `mstatus`, `mie`,
`mideleg`, `medeleg` and requires each interrupt to be enabled and deliverable,
the instruction to have no effect and not be lr/sc/AMO or `wfi`, and xRET to
return to it; interrupts must land on loads, stores, mul/div, branches, ALU and
CSR instructions. `interrupt-take.json` records per-trap cycles.

`n2l_irq_core` drives the core on an ideal 64 KiB memory (`n2l_irq_core_fixture`,
cache readiness and lines per cycle, MSIP and registered device-line words):
a timer while a load waits for the cache is accepted at once (no lookup) and the
load re-executes once; an SSI enabled by `csrsi sstatus` is accepted on the next
Q102 load with no walk, after `sret` that load replays, walks and hits, and a
timer during that walk waits; an MSIP or device-line store interrupts the second
instruction after it and `mip` reads wait; MSIP followed by 1, 2 or 8 II1 RAM
stores, a load and its dependent branch takes the only MSI exactly two cycles
after the final load issues; an ALU-stream line is accepted one edge after
sampling; and a combinational-cone check perturbs, between edges, the Q105 load
word, the platform check, cache readiness and both lines in an Sv32
pointer-chasing kernel (timer every 41 cycles): `irq_take` and the fetch redirect
never change, the Q101/Q102 stall changes only with readiness, and each
perturbation must take effect in >= 8 cycles with >= 8 acceptance cycles probed.

### Data-side VIPT and late faults

For the [late verdict, replay and guard](MAS.md#data-side-vipt-and-late-faults):

| Target | Checks |
| --- | --- |
| `n2l_vipt_core` (seed 85, `n2l_irq_core_fixture`) | S-mode Sv32 program with logging handler; exact (pc, cause, mtval) and `sscratch` per trap: synonym store/load; page faults (invalid, read-only, U from S); access faults; misaligned load/store and `jalr` target; `csrw sscratch` behind a faulting load never commits; read-only mapping of MSIP never written; read-sensitive pops equal retired loads (after miss replay, never for misaligned); twelve-page TLB thrash checksum; `sfence.vma` after a PTE update; amoadd and lr/sc on first-touch pages, AMO on read-only (15), misaligned AMO (6), lr on invalid (13); Bare/M amoadd/lr/sc/amoswap to unmapped addresses behind RAM accesses fault on their own address (5/7) and a RAM amoadd behind a faulting load succeeds. Counters equal retired stores, MSIP writes and source loads; the trace passes the interrupt oracle. |
| `n2l_vipt_random` (`VIPT_SEEDS`, default 1..4) | Per seed: 24 virtual pages over six frames (synonyms, random R/W/U/A/D, invalid, reserved W-without-R, access-faulting) and a 160-op S-mode program (all widths, amoadd/amoswap, lr/sc, remaps with `sfence.vma`, `csrw sscratch` behind loads, multiplies, aligned or misaligned); `vipt_random_model` predicts every trap, value and store. |
| `n2l_vipt_ipc` (halt closure) | Per-section cycles (`vipt-ipc.json`): hits, CSR behind load/store, multiply behind load, AMOs, lr/sc, MMIO stores, translated hits, sixteen-page TLB thrash, trapped misaligned loads. |

Mutations (Q103 gate off, replay fault ignored, guard dropped) fail both
functional targets for seeds 1..4 with RTL assertions compiled out; answering a
Bare/M atomic in its capture cycle fails `n2l_vipt_core` and
`cpu_xs_answer_owns_check_port`.

## Caches and translation

### Six-stage and selected-line array verification

`dv/cache/test_selected_cache.py` drives `n2l_cache_pipe_wrap` (no TQ/adapters;
`n2l_selected_cache_lint.v` lists only unused package geometry/request-class
constants) for the [edge contract](MAS.md#pipeline-and-selected-array-edges):
four way sentinels, no data read on a miss, adjacent masked stores and read
forwarding, dirty victim data and refill visibility; it also checks the tag sweep
takes one cycle per set, ways one way-size apart share a set, and at the highest
set a flipped tag or set bit misses without a data read. The common enabled-SDP
oracle checks output hold, independent write enable and OLD_DATA collisions.
`n2l_cache_array_contract` (two 64-row instances, 100-bit tag/128-bit data, seed
85, 1024 clocks, 30 s) checks reset/clear readiness, zero tags, retention,
all-row read/write and same-edge read-first.

### Cache geometry coverage

Cache targets build the product geometries; small profiles override one side's
set width to 6 (64 sets) via the builder `parameters` field. Fixtures export set
and way widths on constant ports and the
[geometry oracle](../../../../src/nand2linux/dv/cache/cache_geometry.py) derives
index, tag, entry layout and `{set, way}` addresses from them.

| Target | Coverage |
| --- | --- |
| `n2l_four_store_misses`, `n2l_tq_forwarding_contract`, `n2l_dcache_mc_composed` | Set the fixture `DCACHE_SET_ADRS_WIDTH` |
| `n2l_pipeline_icache_set_pressure` | Product I geometry: ways+1 congruent lines in forward, reverse and interleaved rounds; every line refills and one refill repeats; each victim matches `TreePlru`; after `fence.i` invalidate every line refills; first refetch costs at most the cold miss + 4 cycles |
| `n2l_pipeline_icache_small` / `_large` / `_8way` / `_64k8` | Same case at 64x4 (4 KiB), 1024x4 (64 KiB, 16 KiB per way), 64x8 (8 KiB), 512x8 (64 KiB) |
| `n2l_pipeline_icache_sequential_stream` | 16 cold consecutive lines: at most two demand lookups, the rest via next-line prefetch |
| `n2l_selected_cache_8way`, `n2l_pipeline_tq_8way` (256x8), `n2l_tq_forwarding_contract_8way` (64x8) | `DCACHE_WAY_WIDTH` 3; way-derived stimulus; an independent MRU model names the dirty victim |
| `n2l_selected_cache_dcache_page_negative` | `DCACHE_SET_ADRS_WIDTH` 9 must die on `g_dcache_way_fits_page` (registered in `cfg/regression.json`) |

`python3 -m unittest src.nand2linux.tools.tests.test_plru_victim_equivalence`
compiles the product victim and touch blocks and compares them with the legacy
prefix recurrence and an independent heap traversal for every MRU value at
WAY_WIDTH 1..4, every touch way and both hit/fill selections; width 5 adds 4096
deterministic states and all 32 touch ways. Open obligations: TQ admission/merge
against an external byte memory at full-cache level, CPU comparisons that keep
binaries and separate admission from hit latency, and directed CPU cases
(Q103/Q104 load dependencies and all bypass sources, CSR counter drain,
special-owner transitions, held fill release, destructive MMIO reads, Decode
flush/fault timing, halt/reset without duplicate retire).

### Eight-line fetch-buffer and admission verification

Owner identities are tracked from public accepted requests and the RAM
`line_req.valid` capture, then matched to responses. Coverage: eight retained
loop lines, a ninth-line LRU victim, current-line protection under hold,
simultaneous fill/use, consumption-only progress, page/RAM limits, promotion
before and on admission, fence in every owed state, reservation before tag
lookup, transfer on miss, exactly-once return and array-effect drain; causal
demand delay is measured from workloads differing only in an admitted
speculative line's delay.

| Target | Checks |
| --- | --- |
| `n2l_pipeline_fetch_ahead` (seed 101, 10000 clocks, 90 s) | Real I adapter/cache/TQ over addressed memory: two one-cycle ahead deliveries without repeated demand; cold extra misses release owner/TQ credit with no MC read; matching demand at Q2, at Q3 MISS and after cancel; page/RAM end, wrong-path redirect, fence during an extra lookup, a normal fill competing with consumed transfers (both slot orders, back to back); transfers stay one-cycle retained hits after a window change |
| `n2l_icache_cancel` | One owed older miss and a cancelled second answer: only the second credit returns; a merged older line keeps its entry and full line; the released credit is reused |
| `n2l_icache_cancel_hit_negative` | Cancelling a real HIT must fail only `icache_tq_cancel_answering_miss` |

These three list the unchanged `n2l_pmon_cache_lint.v` first (warning-free).
`n2l_fetch_negative.py` qualifies the negative only on compile exit 0,
intentional test exit 1 and this invocation's exact file/hierarchy/message with
matching `$stop`, in a fresh directory, rejecting warnings, `$fatal`, timeouts,
stale logs and refusal code 2. The composed dirty-code/fence test keeps an
original speculative owner (tag 6, ahead false) owed at the fence and requires its
terminal full-line write inside the fence-to-sweep window.

### Fixed8+2 retained rank and consumer verification

The line-identity `BufferModel` in
[`pipeline_fetch_retention.py`](../../../../src/nand2linux/dv/performance/pipeline_fetch_retention.py)
keeps an ordered identity list and a FIFO of owed consumed offers, never RTL
ranks: each insertion must pick the first invalid slot or exact LRU victim, and
the redirect probe checks every rank. Oracle negatives reject wrong victims,
tie priority, reordered transfers, cold-as-MRU and missing validity. Ahead
scenarios consume both offers in each order while a normal fill owns insertion;
a warmed third line makes the original prefetch an L1 hit while a consumption is
owed; the newer touch wins after the second transfer; consumed lines survive a
redirect. Small and large set-pressure targets use nine congruent lines with a
one-edge retained reuse before pressure, real refills under pressure, PLRU
checks and full post-fence refill. The [#392 audit](../perf/studies/392.md) maps
retired forwarding witnesses to keepers (80-cycle fill, at most eight ticks).

### G2 directed cache event source gate

**Composed atomic/cache request ownership.** `n2l_g2_composed` (thin
`n2l_g2_composed_fixture`, passive CPU/cache taps; 25 MHz, seed 85, 26500
cycles/120 s) runs one literal RV32IMA image. Cache acceptance is the data-cache
issue AND ready handshake; ordinary requests carry their Q103H PC, atomics the
held Q102H PC. The first cold AMO needs at least one lookup-not-ready cycle, one
start after readiness and one read/write pair (old 7, new 16). Two identical
stores at distinct PCs around a taken `beq zero, zero` (unpredicted, resolving in
Q102H while the D-cache is busy) each accept and retire once; a skipped poison
store never accepts; exactly ten cache transactions; an LR then a store to
another line clears the reservation and SC fails without a write (the clear may
share the LR's retirement edge, never precede it).

**Two-image architectural cold-reset reservation.** `n2l_reset_reservation`
(53000 cycles, 120 s): image 1 retires LUI, ADDI, LR (returns 7) with
`warm_live[0]` showing the reservation; the loader holds cold reset for two
edges with functional reset high, reservation low and zero count/tail; image 2's
first SC (after only LUI/ADDI) returns nonzero with no effect, then LR reads 7,
SC writes 27 once and a load returns 27. Not warm-reset, persistence or coherence
evidence.

**Cache events.** [`test_g2_cache_events.py`](../../../../src/nand2linux/dv/platform/test_g2_cache_events.py),
target `n2l_g2_cache_events` (`canonical_cache_events`, 50000 clocks, 120 s, two
images of at most 25000): the [event oracle](../../../../src/nand2linux/dv/platform/g2_events.py)
rebuilds bank/row/column from read-only SDRAM pin copies; a dirty completion
needs all four beats and masks then PRECHARGE. The
[programs](../../../../src/nand2linux/dv/platform/g2_programs.py) require cold
and warm address-qualified loads with register writes and exact masks
(retire mask 1/3/15), all byte lanes and halfword positions, signed/unsigned
loads; four dirty same-set lines and a fifth allocation with an observed victim's
BL4 data and a same-line external READ before its checked reload; exactly two
UART strobes in order; cold atomic refill, AMO and LR/SC effects; cold root-PTE,
leaf-PTE and data READs in order under MPRV/S. Compilation uses the pinned gcc
with fatal diagnostics in a separate step.

Admission: G2 and ROM inventories equal the 226-subject composition multiset;
source/header digests G2 `372537385f73de4e012ddabab5aba1f33199de8b478fc39a67e750e3c486fb46`,
ROM `7a4c83e8de7e3570303975792023c7e2a8a568eca1c1f39e73a35c0c949bf6db`; control
hash `d8645e1ec8988a743e723db89719ed34f61f0d6b2f88c61b2a15be8d8e1b9ef4`, body
`5169a2a8ba5541d28247aa39bc5c48aeb3fec81955696e2ef23b16632004dfdb`; inventory
results G2 `dec78e624ecc2d39df70de88344c2b98db20cd271230f391fc6a63b0f1932a45`,
ROM `dbe85ca1443cb5233daad8a3977ea5e5a0b2dee9df4e6666f7605eca1b4e2a62` (the
rejected 234-subject ROM result `d6732b6e…` had eight PINCONNECTEMPTY fixed in
source). `n2l_g2_composed` and `n2l_reset_reservation` each list a target-local
control first (`n2l_g2_composed_lint.v`, `n2l_reset_reservation_lint.v`) plus the
shared `dv/input/n2l_jtag_soc_lint.v` after `n2a_jtag_keyboard.sv`
([JTAG SoC warning boundary](../input/DV.md#jtag-soc-warning-boundary)); each
inventory is 169 occurrences / 142 identities (92 UNUSEDPARAM, 45 UNUSEDSIGNAL,
28 BLKSEQ, one CMPCONST, three SYNCASYNCNET), zero after control. The
SYNCASYNCNET rule binds only that fixture's `u_n2l_soc.rst_func_i` (PS/2
asynchronous reset versus `$past(!rst_func_i)` at `n2l_soc.sv:867`); guards are
`test_g2_composed_lint.py` and `test_reset_reservation_lint.py`. The G2 wrapper
gives all 55 unused child outputs typed sinks. G2 does not prove hidden
cache-ready cycles, arbitrary atomic waits, MMU flush cancellation or board read
timing.

### Selective TLB invalidation

`n2l_tlb_inval` (25 MHz, seed 323, 3200 cycles, 60 s) drives one `n2l_tlb`
through `dv/ls/n2l_tlb_inval_fixture.sv` (scalar ports) with
`dv/ls/n2l_tlb_inval_lint.v` first (package constants, `access` helper fields,
TLB `selected[48:29]`) for the [contract](MAS.md#tlb-invalidation):

- **Directed:** `sfence.vma x0, x0` drops global entries; `rs1, x0` drops the
  page or covering megapage (G or not), keeps neighbours, drops nothing for an
  unmapped page; `x0, rs2` and the `satp` write keep exactly the G entries
  (including a global megapage); `rs1, rs2` keeps a covering G entry and drops a
  covering non-G one; the request cycle answers miss and the next hits; a request
  in a fill's cycle wins; 16 distinct pages hit, further fills evict round-robin,
  an invalidated slot refills first.
- **Scoreboard:** a seeded stream of overlapping fills, megapages, G entries,
  every form and same-cycle request/fill pairs, checked every cycle against
  `dv/ls/tlb_model.py` sized from `n2l_pkg::TLB_ENTRIES` (exact replacement, so
  over-invalidation fails).
- **Mutations:** the stream separates the model from no-address-match and
  no-G-filter variants; `python3 -m src.nand2linux.dv.ls.tlb_mutants` rebuilds
  against one-site RTL mutants (address match removed or never true, G filter
  removed, request-cycle mask removed), each of which must fail while the
  unmutated source passes.

`n2l_mmu` assertions cover no walk start or fill and no D-TLB lookup while a
request is pending, no back-to-back requests and both TLBs masked;
`n2l_ctrl_sfence_refetches` checks fences and `satp` writes (not reads) raise the
request. Linux level0/level1 and `n2l_linux_shell` check against Spike.

**MMU cancellation epoch.** `n2l_mmu_epoch` (package, MMU, two TLBs; 25 MHz,
seed 102, 800 cycles, 60 s) starts data walks like a replayed miss
(`replay_walk_req`) and reads the Q103 D-TLB port. At root- and leaf-response
boundaries it applies retry/flush/cold reset (plus redirect for fetch walks);
`flush_fill` invalidates one cycle later, in the stale PTE's decode cycle. Old
and new PTEs are driven on and after the cancel edge; no cancelled translation,
fault or ready may appear, and a reissue with a different leaf PA must observe
both fresh PTE addresses. Held answers survive two cycles of changing data. 36
cases take 746 cycles. Fill-history assertions use `$past(!rst && fill_lands)`.
`dv/memory/n2l_mmu_epoch_lint.v`: 592 directives for 296 subjects (inventory
`77d2c027…`, subjects `d663cc6e…`), guarded by `tools/tests/test_mmu_epoch_lint.py`.

## Pending-store concurrency verification (issue 175)

Targets use seed 175, 25 MHz, 64-set geometry where applicable (256-set before
final acceptance), registry cycle/wall bounds including initialization; tests
print request/address/mask, cycle and the transaction tail; JSON evidence goes
under the runner output; waves are opt-in. Oracles use public records and the
independent byte memory, never TQ internals; early responses compare requested
bytes only, while post-installation readback checks the full word and line. The
ladder is unit, composed memory subsystem, CPU ordering/maintenance, then
bounded Linux; no full-system simulation debugs a unit failure.

| Requirement | Target | Witness |
| --- | --- | --- |
| Four pending store misses | `n2l_four_store_misses` | Responses withheld 512 clocks; four distinct stores admitted and retired within 16 clocks each; warm hit, covered reads and a same-line store at quota before the first fill; a fifth-line demand stalls then returns its data; a fifth distinct store holds Q105 until an older fill installs. 4,000 cycles. |
| Dirty replacement, random bytes | `n2l_dirty_store_pressure` | Four dirty ways, writeback credit withheld, four same-set misses: no writeback for 80 cycles; then four replacements and all bytes checked; 128 seeded masked operations with 1-9 cycle delays against architectural bytes. |
| Fill installation progress | `n2l_tq_forwarding_contract` | Warm store every cycle across a cold fill: one fill write within six cycles; four old fills with credit withheld then 64 cycles of new misses: every old set installs in bound. |
| Early byte / halfword / word | Same | Lane 1 load answered within 8 clocks with fill latency 80; masks 12 and 15 likewise. |
| Coverage and ownership | Same, all TQ targets | All offsets with byte/halfword/word masks, incomplete-coverage negatives, overlapping stores, sequential loads, younger-store isolation, Q2 overlap with fill arrival and install; one fill, no duplicate response; dirty early-answered lines evicted and reloaded. |
| Load mask and extraction | `n2l_load_byte_mask` | Production bus: all legal offsets, signed/unsigned, positioned mask, held metadata, none for stores. |
| Forwarded response held | `n2l_forwarded_hold` | Load answered before the sole fill; Q105 held while inactive younger payloads vary; word preserved through install and consumption (`dcache_foreign_hold_with_lookup`). |
| MC pending-read queue | `n2l_mc_read_queue_5`, `_2` | Capacity/overflow, promotion keeps ID, removal of a retained owner after priority change, replacement on a full-queue removal edge; 500 seeded cycles against an independent list. |
| I adapter ownership | `n2l_icache_mc_owners` | Older prefetch response retained while a new demand stalls with stable ID/address; newer returns first; a stalled bypass across a redirect never serves the new PC. |
| D adapter ownership | `n2l_dcache_fill_owners` | Four stores, an early covered load and a blocking miss with acceptance withheld; five distinct IDs, reverse returns, demand finishes first. |
| Composed cache/MC bytes | `n2l_dcache_mc_composed` | Five live owners with the backend held; no D-cache or MC drain while fills or device work remain; conflicting dirty replacements read back against independent physical bytes. |
| Full WB plus dirty load | `n2l_dcache_mc_full_wb` | DV-only posted-line source fills four MC write entries with the device stalled; a conflicting load makes no progress until release, then five writes, one read, eventual drain. |
| fence.i D-cache clean | `n2l_dcache_fence_clean` | Fence A: four dirty ways, 20 more dirty and 8 clean lines, device stalled with a merge-buffer store miss and four MC entries: 60 busy cycles with nothing issued, fill installs first, sets visited in order, credit stalls, SDRAM receives the four entries plus every dirty line once, every dirty line then hits. Fence B: four re-dirtied ways issue on consecutive cycles; a host read held open by DRAIN is answered once after the last clean (old final-DRAIN admission fails `dcache_tq_clean_alone`). Fence C: one lookup per set, no write. Assertions: no valid/tag/replacement change, owed write-backs <= free entries, nothing else enters, no host read, no fetch reaches memory while busy. |
| Queued MC with SDRAM pins | `n2l_mc_queued_sdram` | Three full-WB responses before initialization without reads; sixteen D5/I2/aux1 groups with promotion; eight live owners, >= 3 refreshes while reads wait, exact read/write counts, pin-oracle timing. |
| MC queued ownership | `n2l_mc_queued_owners` | D5/I2/aux1 with the backend stalled, extra D refused, promotion without replacing the held request, nine exact responses; quiesce lets the held request finish and freezes the rest; `drained` low through the final reply. |
| MC read-class service | `n2l_mc_bounded_read_classes` | Each waiting class served within eight opportunities; 29 reads checked. |
| Partial WB ordering | `n2l_mc_partial_write_order` | Overlay at capture, same-edge younger merge, pop with a younger same-line byte; a later read waits for the in-flight write; two READs, two WRITEs, two responses. |
| Mixed MC classes | `n2l_mc_mixed_classes` | 20 D, 20 I, 20 aux reads and 24 writes: 84 operations, 60 responses, eight-opportunity bounds, at most two consecutive writes while reads wait (two-urgent coverage required). |
| Complete WB forwarding | `n2l_mc_full_writeback_forward` | Per channel a full posted line answers within 12 clocks with acceptance held; a same-edge younger update keeps the old response; one physical write follows. |
| Existing admission | `n2l_dcache_tq_admission` | Q2 admission, fill/merge order and registered request cone. |

### Store-miss cycle/IPC comparison

`dv/performance/store_miss_program.py` defines five images (cold zeroing,
compute between cold stores, store-to-load forwarding, warm-source/cold-dest
copy, resident control); `test_store_miss_program.py` decodes them through
`Machine` at 4, 16 and 32 lines. `n2l_store_miss_soc` (seed 175, 200000 cycles,
600 s) measures from the last setup retirement to the last loop retirement plus
a separate drain interval, halts, requires D-cache and MC drain and reads every
destination word. `python3 -m src.nand2linux.dv.performance.store_miss_compare
BASE.json CANDIDATE.json` replays both streams and requires identical images,
conditions and source hashes (SDRAM package/controller/model, set width 8). The
halt fixture's twelve passive `perf_events` (bit order in
`dv/performance/store_miss_events.py`: fetch wait, data hold, data admission
hold, I queue blocked, D fill blocked, D read miss, D write miss, D refill, D
writeback, MC backpressure, MC read service, pending writes) are sampled with
retirement over `(start, end]`; overlapping events are never summed as stall
cycles. Every kernel's result, including regressions, is reported.

### Pending stores across a precise fault

`n2l_pending_stores_fault` (seed 175, 30000 cycles, 600 s) issues four cold
stores before an illegal instruction; the handler reads all four and a sentinel
a poison store would have hit. The accepted stream is exactly four stores and
five handler loads; the trap must be accepted while a store-line fill is
unreturned; after halt and drain all twenty words of the five lines are read.
Evidence in `store-fault-soc.json`.

### Maintenance, atomics, translation and halt behind pending stores

`n2l_pending_stores_maint` ([program](../../../../src/nand2linux/dv/performance/store_maint_program.py),
[test](../../../../src/nand2linux/dv/performance/test_store_maint_soc.py); seed
175, 30000 cycles) keeps each phase's cold stores and operation in one
instruction line and requires an unreturned fill of that phase's store line
while the operation executes:

| Phase | Operation | Check |
| --- | --- | --- |
| `fence_i` | Stores to two data lines and an executed routine, then `FENCE.I` | Routine returns 77, not 1 |
| `atomic` | Two stores, `AMOADD.W` to a cold line, `LR.W` on a line with an owed fill, `SC.W`, `LW` | AMO old value, LR value, SC success and data |
| `translate` | Stores to data, the new frame and the cached leaf PTE, `SFENCE.VMA`, MPRV (MPP=S) load | New frame's word |
| halt | Three cold stores on the stop loop's line; halt | First coherent host read issued with fills owed returns stored bytes |

All touched words are read again after both drains; `store_maint_program.Oracle`
checks every retirement. Warm reset with a pending fill is the
`n2l_warm_reset_soc_stalls` dirty-eviction phase ([reset DV](../reset/DV.md)).

## Memory controller and SDRAM

### G3 directed SDRAM controller boundary

`n2l_sdram_g3_directed` joins `n2l_sdram_ctrl` to the strict `n2l_sdram_model`
through [`n2l_sdram_g3_fixture.sv`](../../../../src/nand2linux/dv/memory/n2l_sdram_g3_fixture.sv)
(25 MHz, CL2, capture CL-1, refresh 160/195, seed 102, 20,000 cycles, 60 s;
250-cycle per-operation bounds). The [driver](../../../../src/nand2linux/dv/memory/test_sdram_g3.py)
samples request/ready before each rising edge and pins after the device edge;
the [oracle](../../../../src/nand2linux/dv/memory/sdram_g3_oracle.py) uses only
accepted bytes and masks. It requires the 5000-cycle power-up, PRECHARGE ALL,
eight REFRESH, MODE `0x022`, all banks and row/column boundaries, unique four-word
lines, all 16 single-byte masks plus zero/full/alternating (20 of 65,536),
payload capture while busy, one response per read and none per write. From pins
alone it checks the [sequencer](MAS.md#sdram-command-sequencer) spacing: column
commands exactly tRCD after ACT, read PRECHARGE ALL at READ + BL, write PRECHARGE
tWR after the last beat, ACT >= tRP after PRECHARGE, response at
READ + (CL - 1) + BL, chained ACTs 8 (read) and 9 (write) cycles apart, early
refresh only from interval - 32 with no request presented. Continuous demand
needs >= 3 loaded due-idle refresh witnesses; 400 idle cycles catch duplicates.
A shadow [`sdram_board_device.Device(delay=1)`](../../../../src/nand2linux/dv/memory/sdram_board_device.py)
requires the model's read beats on DQ at the same device edges (beat 0 at
n + CL - 1) and DQ released elsewhere outside writes. A probe model instance
(`FATAL_TRUNCATE` 0) checks drive at READ + 1 .. READ + BL, a PRECHARGE at
READ + BL not counted as truncation and one at READ + BL - 1 counted once.

### G3 exact-message lint disposition

[`n2l_sdram_g3_lint.v`](../../../../src/nand2linux/dv/memory/n2l_sdram_g3_lint.v)
is first only in `n2l_sdram_g3_directed`. The current inventory is 344
occurrences / 317 identities / 634 directives (raw rc1 JSON of the preceding
admission `b47e46908e4043ff13fb2f871fe14c7088d6e7f773c1a99862e3deedff73a087`);
the directed run has zero unsuppressed warnings. Subjects: 308 platform
UNUSEDPARAM (CPU/CSR/MMIO/cache/mailbox consumers absent, including the PS/2 PLIC
source, the six warm-reset constants and the ten `N2L_MAILBOX_*` constants); five
SDRAM-package constants `SDRAM_CLOCK_HZ`, `MC_WB_URGENT`, `MC_WB_PTR_W`,
`MC_WB_CNT_W`, `MC_SLOT_TIMEOUT` (metadata or MC policy); helper projection
`access[67:36,31:0]`; 27 BLKSEQ model bookkeeping sites (cycle, burst indexes,
timestamps, bank state, counters; read data stays nonblocking); `index[31:25]`
(halfword index for 64 MiB) and two `offset[0]` backdoor helpers. Verilator
cannot combine `-lines` with `-match`, so guards require exact source hashes.
`test_sdram_g3_lint.py` pins it. A sequencer change re-pins the SDRAM package,
controller, MC, model and boot-owner mux in the direct-G3, MC-G3, board and
loader guards.

### G3 board-profile capture boundary

`n2l_sdram_board_capture` and `n2l_sdram_board_wrong_capture` compose the
unchanged controller with a resolved DQ fixture and the independent Python
device (12.5 MHz/80 ns, refresh 62/97, seed 102, 20,000 cycles, 2 ms, 60 s;
power-up stays 5000 cycles = 400 us at this clock). The first halfword is driven
4 ns after device edge n+CL-1 (alternate schedule n+CL), seven distinct words
follow and `0xdeaddead` poisons outside the burst; each capture offset must match
its schedule and mismatch the other (capture 2 is a negative control). Writes
complete on public idle; geometry, all 16 masks and refresh deadlines are
checked. `n2l_sdram_board_lint.v` holds 315 subjects / 630 directives per top:
the G3 package rules plus model-only `SDRAM_HALF_ADDR_W` (25-bit halfword index,
unused by the 26-bit controller) and the ten mailbox constants; no model,
controller or fixture rule. The preceding raw inventories at
`e7043276157cbf2b1ce3c79ffe6118cce18cd035` share JSON SHA256
`6169c978a34f129973b86cda29c809e6770c34ab39dee62ceb542efb407394d5`.

### Physically timed board-clock capture boundary

`n2l_sdram_phase_contract_25mhz` (`test_sdram_phase.py`, seed 222; two scenarios
of 20,000 cycles, 40,000 total, 8 ms, 240 s) runs the controller in
`n2l_sdram_board_fixture` (capture CL-1, 160/195 at 25 MHz) with the
[board-profile](#g3-board-profile-capture-boundary) device driven at physical
times: the device edge sits at the PLL's c1 shift modulo the period, read by
`n2l_pll_facts` (20000 ps); coincident edges register the ending period's pins.
CL2 beat k is driven 6 ns (tAC) after device edge n+1+k and poisoned 2.5 ns (tOH)
after the next edge ([read capture](MAS.md#sdram-device-clock-and-read-capture)).
The capture target writes and reads back the G3 pattern, geometry and masks,
waits three refresh deadlines and checks refresh, burst and response counts, and
the in-burst read precharge (accepted at READ + BL or later, earlier rejected as
truncation). The negative control forces a whole-period shift (40000 ps on 40 ns,
the #222 failure: beat 0 lost, poison as last beat) and must mismatch.
`src/nand2linux/tools/tests/test_n2l_pll_phase.py` (level 0) pins the PLL rule.

### Composed memory-controller G3 directed boundary

`n2l_mc_g3_directed` composes `n2l_mem_ctrl` with `n2l_sdram_g3_fixture`
(25 MHz profile, seed 102, 20000 cycles, 60 s; waits fail after 400 cycles except
the 5100-cycle initialization; conservative total 19,000). The Python scoreboard
owns admitted posts, one pending read per channel and undrained masked writes,
observes old public values each edge, completes reads on the SDRAM response edge
and writes on ready/idle, holds expected owner and bytes one edge, and rejects
duplicate/missing/misowned responses, rotation violations, mutated held
ownership, wrong data and requests pending over 6000 cycles. Directed phases:
pre-initialization full-line post answers three younger fill/data/fetch reads
from the buffer without device reads and still drains; rotation serves
fill/data/fetch before the next write, and two urgent entries drain at most two
consecutive writes; two younger overlapping word posts during an accepted read
forward newest bytes into it; three refresh stalls keep a held fetch choice
first; a full-line post on a write-acceptance edge replaces or allocates
correctly (never merging into the popped head); the MC-only `mc_reset` with a
refresh-held fetch and buffered post discards exactly the old owner and buffer
(no stale response) before a fresh write/read at the same address.
`n2l_mc_queued_sdram` shares the closure and `n2l_mc_g3_lint.v` (626 directives;
338 occurrences / 312 identities: 310 UNUSEDPARAM, 27 BLKSEQ, one UNUSEDSIGNAL),
guarded by `test_mc_g3_lint.py`.

### Memory-controller write-buffer witness

`n2l_mem_ctrl_witness` (native, compiled once, run five times; 180 s per command)
drives only public `n2l_mem_ctrl` ports. Positive run: posts into all four
entries with `sdram_req_ready` low, never posting while `wr_ready` is low (ready
with at most two entries buffered), FIFO drain with exact line address, merged
mask and enabled bytes, wrap over eight allocations, a same-line merge without
allocation, `writes_pending` tracking, and reset with two entries leaving no
request; it prints one `PASS` for nine posts and six drains. Negative runs
`+WITNESS_SLOT=k` (k 0..3) post a word to `0x8400_0000`, just above RAM; the
`mem_ctrl_addr_in_window` assertion must fire exactly once at the second rising
edge after capture, at the fixture-computed time, with identity `n2l_mem_ctrl.sv`,
scope `<fixture>.dut.mem_ctrl_addr_in_window` and message
`N2A_ASSERT <fixture>.dut.mem_ctrl_addr_in_window.mem_ctrl_addr_in_window failed`
(plus at most its `$stop`, whose line lies inside the macro invocation range);
reaching `PASS` is a false accept. Not covered: reads, arbitration, refresh,
post-reset allocation, overlapping merge, simultaneous allocate/pop. For this
target `n2l_unit_lint.v` also exempts `UNUSEDPARAM` in `n2l_sdram_pkg.sv` only.

### x32 SDRAM interface coverage

The x32 controller uses CL2/BL4, four DQM lanes, bank `[25:24]`, row `[23:12]`
(A12 zero), column `[11:2]`, lane `[1:0]`. The G3 and composed MC pin oracles
check bank boundaries, distinct beat placement, all 16 byte enables and
alternating/full/zero masks; the board-pin device observes four beats with four
masks; phase targets keep their negative controls. Boot-DMA pin, stored-image
digest, queued MC, warm-reset and Linux-shell oracles cover the widened
compositions. The performance monitor derives occupancy beats from
`SDRAM_BURST_BEATS` (part of its source identity).

### 100 MHz controller and IO verification

| Check | Method |
| --- | --- |
| Clocking | Fixtures generate `clk_cpu` and an edge-aligned `clk_mem` (5 ns half period); non-blocking semantics sample pre-edge values at coincident edges. |
| `n2l_sdram_fast_io` | Independent device with -7 bounds in nanoseconds, checking pins at the device acceptance edge: all banks, row/column boundaries and all 16 lanes under load and refresh. |
| `n2l_sdram_fast_crossing` | Registered 4:1 request/credit/hold views, warm intent at optional-refresh age, REINIT, off-edge cold assertion with a READ in flight: safe IO/OE at once, no stale response, CPU-synchronized release and phase startup before new work. |
| `n2l_sdram_crossing_held_view_error` | Second completion at the next fast edge after an aligned hold load (before CPU consumption) must be rejected by both hold view and accumulator; a pulse at the delivery edge may replace the consumed view. |
| `n2l_sdram_crossing_stale_credit` | Peer readiness withdrawn after credit publication: one admission, stable payload, no second credit, one operation after recovery. |
| `n2l_sdram_fast_capture_early`, `_late` | CAPTURE2/CAPTURE4 profiles must read wrong beats. |
| `n2l_sdram_fast_hold_negative` | CAPTURE3 with minimum propagation 1 ns (next beat 0.3 ns before capture) must be rejected. |
| Fault peers | DV-only unowned response and double reinit before delivery must trip exactly `cross_response_owner`/`cross_reinit_overrun`; `n2l_memory_negative.py` accepts only that `$error`/`$stop` pair with successful compile. |
| `n2l_boot_dma_fast_pin` | Full serial manifest, CRC, stored-image readback and release over the pin oracle, including the upper-chip masked tail; earliest transition external 1700 ps + `PAD_MIN_PS` 3100 ps, latest validity 7000 ps + `PAD_MAX_PS` 11000 ps. |
| `n2l_boot_dma_fast_soc` | DMA read/write, first CPU retire, warm reload, late engine readiness, held drain witness; warm host writes only after platform readiness. |
| Power-up | Device oracle checks the 200 us minimum; the legacy programmed profile requires first PRE at 5000 cycles (400 us at 12.5 MHz), the fast profile at 20000 fast cycles. |

The SV device schedules each delayed beat in an automatic task frame (its 12 ns
publication delay exceeds the 10 ns beat; a digital stress, not the fitted
envelope). `sdram_io_window.py` keeps external [1.7, 7.0] ns separate from
pad-to-D [1.4, 4.0] ns, which bounds all 384 transitions of fitted `09de996`
(measured [1.453, 3.594] ns; FF-inclusive [1.565, 3.834] ns). Beat zero is valid
by READ + 28 ns and beat one may change at READ + 30.1 ns; capture is nominal
+30 ns, line transfer +40 ns. Terminal and clock terms are checked separately
(setup terminal <= 0.250 ns, hold terminal >= 0.110 ns, clock corrections
>= -1.010 / +0.190 ns; combined guards 1.260 / -0.300 ns), giving 0.740 / 0.400 ns
margins with no hold multicycle; observed corrections are setup [-1.001, -0.662]
and hold [0.192, 0.281] ns. Max 5 ns would give -0.260 ns setup; max 4 ns leaves
0.406 ns over the measured maximum. The Python campaign rejects early, late,
wrong-beat, short-minimum, wrong-phase and long-maximum captures; at min 1.4 ns
the next transition is 100 ps after nominal capture.

```sh
python3 -B -m src.nand2linux.tools.n2l_sdram_input_budget \
  --dq workdir/n2l-361-gate1/dq-delays.json \
  --timing workdir/n2l-361-gate1/timing-audit.json \
  --measured 09de996ec0263dbd6d13833800181fbca11c34e4 \
  --out workdir/evidence/fitted-input-envelope-proof.json
python3 -B -m unittest src.nand2linux.dv.memory.test_sdram_io_window \
  src.nand2linux.tools.tests.test_sdram_input_budget
setsid --wait timeout --signal=TERM --kill-after=10s 90s python3 -B src/nand2linux/tools/n2l_memory_crossing.py --elaborate --netlist workdir/memory-netlist.json --out workdir/memory-crossings.json
python3 -B -m unittest src.nand2linux.tools.tests.test_memory_crossing src.nand2linux.tools.tests.test_memory_negative src.nand2linux.tools.tests.test_sdram_fast_lint
```

The budget checker visits every pin, transition, corner and check, requires the
13 ns setup and true 3 ns next-beat hold relationships, and rejects missing
transitions, drift, hold relaxation, failures and unconstrained paths. The
structural crossing check lists every product register pair from the flattened
AST, verifies registered request and next-edge sources, request qualification,
aligned hold writes, fast-to-slow sources, CPU-domain MC state and nonempty SDC
collection membership (least-fixed-point taint), and rejects removed qualifiers,
bypasses, a moved MC clock, broadened collections and forbidden exceptions. It
does not replace TimeQuest or post-fit placement reports. Board acceptance is
TimeQuest closure then the stored-image digest and Linux shell on the DE2-115.

### Exact reset/SVA diagnostic admission

`n2l_sdram_fast_lint.v` admits only the SYNCASYNCNET subjects and declaration
paths of the [MAS table](MAS.md#reset-assertion-and-simulation-diagnostic-contract).
Controller/IO/crossing state resets asynchronously and assertions use that reset
in `disable iff`; CPU release is synchronized. Strict inventories are collected
for every affected composition without the control; a controlled compile is a
qualified PASS with its admitted inventory, not a zero-warning PASS. Guards
reject a different subject, path, broadened match or unqualified composition.

## Boot path

### Boot DMA unit and composed tests

| Target | Checks |
| --- | --- |
| `n2l_boot_dma_crc` | CRC32 against `zlib.crc32`; CRC128-N2P against polynomial long division over empty, 9-byte, line and 4 KiB payloads |
| `n2l_boot_dma_manifest` | Admission primitive against `memory_map.yaml`: bases, length boundaries, overlap attempts, entry/DTB substitution, seeded lengths |
| `n2l_boot_dma_write_check` (seed 230) | First/full/final chunks, wrong role/sequence/generation, misalignment, zero/oversized length, short intermediate, wrap, out-of-window |
| `n2l_boot_dma_rx` | Two 4 KiB slots before a credit returns; buffered bytes via the RAM port; corrupted payload never exposed; role mutation with recomputed CRC cannot alias; zero length, third frame without credit and UART error fault |
| `n2l_boot_dma_writer` | All 256 lines of a 4 KiB chunk and a 19-byte tail (`0x0007` mask); commit held until busy/idle and acceptance; corrupted frame stores nothing; SDRAM loss after one line gives `partial_unknown` |
| `n2l_boot_dma_board` | 12.5 MHz board profile through the owner mux and controller into the BL4/CL2 pin device: 4096-byte frame plus 19-byte tail, all 258 lines read back; bad CRC, invalid offset and zero-length header add no write |
| `n2l_boot_dma_scan_board` | Three digests against the Python oracle; a wrong expected digest keeps verification low; manifest change clears it; a later store clears it; 780 lines read |
| `n2l_boot_dma_epoch`, `_epoch_board` | Manifest admission, two outstanding chunks, exact ordering, replacement generation, wrong commits; bad-CRC tail retried with the same sequence; CPU held and mux fault-free every cycle; a replacement manifest over identical bytes has zero commits and a premature scan reads nothing |
| `n2l_boot_dma_manifest_wire` | 86-byte layout, CRC, bad-CRC/wrong-version rejection, gap timeout, UART fault; a corrupt replacement `M` revokes the image |
| `n2l_boot_dma_status_wire`, `_replies_wire`, `_verify_wire`, `_release_wire` | Exact `Q`/`q`, `m`/`a`, `V`/`v` and `G`/`g`/`C` bytes against the host codec; drains held low individually; TX stalls; live inputs changed after snapshots; excess starts, duplicate sequences, unmatched commit/reject, missing drains, bad CRC, wrong generation, missing scan completion; refresh during the token delays release; CPU-owned UART bytes after handoff leave the record unchanged |
| Reply board | `M`, two `W` (one bad CRC), `Q`, `V` through one stream: ordered `m`, ACK, NAK, `q`, 70-byte `v`; failed chunk retried; a stalled reply (accelerated timeout) revokes the epoch |
| `n2l_boot_dma_handoff_board` | `M`, three `W`, `V`, unaligned 16-byte and full 4 KiB `R`, `G`, `C` through the dispatcher and controller; bad request CRC and out-of-range `R` rejected before reads; pinned record and one-way mux transfer |
| `n2l_boot_rom_record` | Final ROM line before/after a verified record; first four rows equal a fresh assembly of `boot_dma_start.S` |
| `n2l_boot_uart_handoff` | `I`/eight-byte identity, `B`/`b`, TX drain and 250-clock quiet before the grant; bit_clks 6 in every state including after a fault; an unexpected byte faults until cold reset |

**Pin-level serial tests** (6/6/6/7-clock bits through the production PHY and
engine, independent pin SDRAM model, 200,000-cycle host test bound):

| Target | Checks |
| --- | --- |
| `n2l_boot_dma_pin` | Two pipelined `W`, `V`, unaligned `R`, `G/g/C`, pinned record and one-way transfer; the earlier-reply queue may be empty while `g` occupies the shifter and release still waits for drain; a later manifest and write yield no engine RX byte, SDRAM access or record change. After the manifest grant the zero-credit and in-flight counts stay frozen on the idle link, then rise while two `W` hold both credits, with zero frame errors. |
| `n2l_boot_dma_pin_full` | Bad-CRC firmware `W` rejected without a store and retried; full 4 KiB kernel chunk; full scan matches the host digest under refresh and backpressure |
| `n2l_boot_dma_pin_mutation` | After verification, an extra CRC-valid `W` is NAKed and a later `G` faults; a `Z` byte faults; no SDRAM command or release |
| `n2l_boot_dma_pin_scan_abort` | A low stop bit after two scan reads faults before the last line with no TX; later `V`/`G`/`C` add nothing; cold reset mid-scan; `G`/`C` before `V` fault with no scan; release only in a fourth epoch whose scan reads every declared line (model recreated each cold reset) |
| `n2l_boot_dma_pin_fault`, `_bad_digest` | Malformed stop bit faults before any access; a wrong expected digest reports the actual digest, denies verification, and `G` faults |
| `n2l_boot_dma_pin_host` | Production Python `Transfer`: one 2 Mbaud rate request before `I` (other rates refused), handoff, manifest, three writes, verification, optional full readback, commit, drained release; wire-byte counts, rate, controller waits, scan duration and elapsed time as separate fields |
| `n2l_boot_dma_pin_cold_500k` | Cold `I` at 25 clocks/bit: sticky `FAILED`, no reply, grant, engine byte, SDRAM line, record or release even after a correct `I` and manifest; after cold reset 2 Mbaud identifies |
| `n2l_boot_dma_pin_terminal` | Deposits admission and commit cursors at kernel sequence 65535 (synthetic; windows allow at most 8,720 chunks); a full kernel `W` is ACKed and read back; `Q` reports next sequence 65536, kernel, offset 4096; a wrapped sequence-0 `W` is NAKed with no write or release |
| `n2l_boot_dma_warm_rearm` | Warm pulse at the safe boundary after release clears the record; 2 Mbaud `I/B` recurs without a host rate change; a different image verifies before a second release; a third re-arm with a false expected digest forbids release although old bytes remain |
| `n2l_boot_dma_warm_incomplete` | Only the firmware chunk after re-arm, then `G`: fault, CPU held, record invalid |
| `n2l_boot_dma_rom`, `_pin_rom` | Synthetic record releases the CPU into the ROM then the firmware entry; the pin variant drives the whole exchange from UART pins, observes no pre-release retirement, then ROM and the exact loaded instruction; a malformed `C` or a byte right after a valid `C` faults before release |
| `n2l_boot_dma_rom_uart` (12.5 MHz, seed 246, 12M cycles, 900 s) | DMA writes pinned OpenSBI `fw_jump.bin` (264680 bytes, `eac2c96b739e8d032789a759a316d3c3104359be5f50a8f23b1c825d944219d6`), a 2 Mbaud DTB (3180 bytes, `9527278e610c6cacdb414b16e7d3af6363b717add64baf875c3a7d18cc317a3a`) from `N2L_DMA_UART_IMAGES` and a one-word kernel loop. The first CPU-owned bytes decode as CR, LF, `O` with divisor six and 500 ns (not 480 ns) bits; after kernel entry, ordered TX/RX at 500 ns/bit, concurrent duplex, the 16-entry RX FIFO boundary and one-byte overflow, receive-timeout IIR/IRQ and clear-on-read, and a bad-control-byte cold epoch that keeps the CPU held. The tracked `dv/other/rom_images/n2l_boot_dma_rom_uart.hex` (SHA256 `c471c69a575aecf8166cc04403cb04ee57e0c994064393c0dc6e5304c2622a8c`) is reproduced by `python3 src/nand2linux/tools/n2l_boot_build.py --output workdir/rom-uart-produced`. |
| 25 MHz twins | `n2l_boot_dma_pin_25mhz` (seed 307): the pin path at `EXACT_2M_QUARTERS` 50, `CLK_SCALE` 2, exact 500 ns host bits and replies sampled at 12.5 clocks, refresh deadline 195/160; `n2l_boot_dma_rx_gap_25m` (seed 306): a 25,000,000-cycle gap faults exactly at one second; `n2l_boot_uart_handoff_25mhz` (seed 305): bit_clks 12 and the 500-clock guard |

**Host side.** `test_n2l_dma_transfer` and `test_n2l_console_dma` check both
20 ms guards on fake clocks (bounded by one poll step) and reject a removed or
1 ms guard; a stray byte in either window reaches the raw log and stops before
the next write; a too-short deadline stops before `B`. `DmaSchedulingTests`
injects 0, 1, 16, 50 or 99 ms native-return delay on reads and sleeps (80
attempts of eight transfers) and checks exact bytes, quiet minima, fixed
deadlines and the one-shot commit; a 25 ms case reproduces the clock/deadline
error only when the 100 ms slack is removed. Late or stray bytes survive in the
log, sessions fail stickily and a second load does no native I/O. The
transaction test checks one 2 Mbaud request before `I`, a 1 ms wait after `b`,
credit-wait and `zero_credit_seconds` accounting per `a` reply, and a 65,536-chunk
sequence space rejecting the 65,537th chunk before UART access. The N2DMA
production profile binds the TUI load plan to the firmware, kernel, 2 Mbaud DTB,
fitted SOF/ROM hashes and rates; changed profiles or images are rejected before
writing. A board record keeps stored-digest/release, Linux prompt/sync, UART
counters and bad-rate recovery as separate observations. Reusing a Quartus fit
needs byte-identical staged inputs and tool version.

### Boot-only SDRAM owner boundary

| Target | Checks |
| --- | --- |
| `n2l_boot_sdram_mux` (12.5 MHz) | Masked line admission, delayed read to DMA only, refresh-busy release wait, CPU-only traffic after release, early release fault, unaligned rejection, cold-reset recovery |
| `n2l_boot_sdram_board` | Mux with the CL-1 controller and pin device: stored lines, masked replacement, readout, refresh, ownership transfer, repeated release pulse |
| `n2l_boot_sdram_board_abort`, `_read_abort` | Cold reset after an accepted write/read: no stale response or release |
| `n2l_boot_dma_soc` | DMA writes and reads an instruction at the RAM base, release, first retirement is that instruction; an MMIO warm request quiesces, re-arms DMA only at the safe boundary and stops retirement; a replacement instruction retires only after a second release; a `RELEASE_WAIT` timeout's sticky fault keeps the CPU held; a warm request offered while a real fetch is pending (after a 1 KiB NOP run so misses continue past `platform_ready`) with the drain witness held low times out pre-commit and leaves SDRAM with the CPU |
| `n2l_boot_dma_core_reset` | Four DMA-loaded instructions store the reset key through CPU MMIO: acceptance, all warm phases, DMA ownership and one new 2 Mbaud `I` answered with the eight-byte identity, zero framing errors |
| `n2l_uart_reset_marker_tail` | 1024-byte mux queue behind the 2 Mbaud PHY: the arming marker and final stop bit leave `UART_TX` before a reset 10 ms after the 16550 drain |

Host reset tests: v4 (2 Mbaud-only SOF) shows both native drains, the 250 ms
re-arm guard and one `I` with no `set_baud`, and is refused unless it names the
selected production SOF (v3 refused for it); v3 (500 kbaud-control fits) switches
to 500 kbaud only after the helper's tty-drained arming marker and keeps
quarantine on missing or extra bytes; the C helper keeps its keyed store behind
the marker, tty drain and a 10 ms tail wait. Default-disabled loader, warm-reset
and board targets remain compatibility gates.

### Cached boot ROM contract

`n2l_boot_rom_contract` (`n2l_unit_lint.v` first) drives `n2l_boot_rom` with
`PLUSARG_INIT=0` and `BOOT_ROM_HEX_NAME="n2l_boot_rom_fixture.hex"`; the tracked
256 x 128 image under `dv/cached/rom_images/` is staged by bare name and
byte-compared. `dv/other/test_boot_rom.py` checks each requester alone (`*_hit`
combinational, capture at E1, `*_late`/`*_late_line` at E2), data > fill > fetch
priority, no hit outside the window and reset flushing a captured request.
`n2l_boot_rom_plusarg` is the positive case owed to the
[common ROM plan](../../common/memory/DV.md#synchronous-rom-contract):
`PLUSARG_INIT=1` with `INIT_PLUSARG_FORMAT` `BOOT_ROM_HEX=%s`; first and last rows
match constants pinned by `test_rtl_paths.py`; without the plusarg the run ends in
the `n2a_rom` time-zero fatal. Its clock is `always #40ns clk <= ~clk`
(non-blocking, so Verilator 5.032 reports no BLKSEQ).

## UART

| Target | Clock, seed, bound | Checks |
| --- | --- | --- |
| `n2l_uart_exact_2m` | 12.5 MHz, 201, 50,000 | FIFO-ready/drain around a TX burst; 16 consecutive 0x55 frames give 159 intervals of 6, 6, 6, 7 with no gap; all 256 bytes at 500 ns from two phases with no frame error; bad stop and short false start raise errors without bytes; divisor 25 and back; 256 unique bytes over four start phases at the four-clock stress rate |
| `n2l_uart_exact_2m_16550` / `_mux` | 202 / 203; 5,000 / 10,000 | Divisor 6 via registers: alternating 62/63-cycle bytes; mux: 64 RX bytes without drops and 250-clock pacing at divisor 25 (six package UNUSEDPARAM messages admitted) |
| `n2l_uart_exact_2m_16550_stream` | 247, 350000 | 5000 printable bytes via LSR/THR polling in order |
| `n2l_uart_exact_2m_phy_stream` | 249, 350000 | 5000 contiguous 0x55 frames: all 50000 transitions, `tx_ready`, drain |
| `n2l_uart_exact_2m_mux_stream` | 248, 350000 | 5000 bytes at 62/63-cycle intervals through the mux: every byte and the drop counter |
| `n2l_uart_exact_2m_phy_duplex_seed` | 67890, 70000 | 1024 host frames while 1024 seeded TX bytes keep the PHY busy (overlap through byte 660), no framing errors (reproduces a physical failure pattern) |
| `n2l_uart_irq_registered` | 12.5 MHz, 245, 5,000 | IRQ rises at the RX acceptance edge and clears at the RBR read edge; `n2l_pipeline_composed` checks PLIC source 1 follows it |
| `n2l_uart_diag` | 25 MHz, 104, 5000/30 s | `+8`/`+12` via both ports: frame/mux pass-through, FIFO-drop increment, stable reads, ignored writes, LSR.OE independence, retained RBR, reset |
| `n2l_uart_tx_sustained` | 25 MHz | 6000 bytes at one per ten bit periods for divisors 0, 1, 2, 25 with an independent 8N1 sampler |
| `n2l_uart_tx_boundaries` | 25 MHz | Empty-FIFO input at stop completion, full-FIFO input/reload rejection, divisor capture across frames, reset at reload |
| `n2l_uart_b6_framing` / `n2l_uart_b5_framing` | 25 MHz, 85, 40000/60 s | Canonical `n2l_uart_phy` at six (five) clocks per bit: all 256 bytes at two phases (falling+1 ns, rising+1 ns), exactly 512 in order, zero frame errors, completion within two clocks of frame end, 12 idle clocks per phase; simulation stress only, never a production baud |
| 25 MHz twins | 301-304, 308 | `n2l_uart_exact_2m_25mhz` (12, 13 intervals, 2000-clock burst, 512 bytes, low stop publishes nothing, bit_clks 50 gives nineteen exact 50-clock intervals, 512-byte duplex); `n2l_uart_exact_2m_16550_25mhz` (125 clocks per character at divisor 6, 501 at 25); `n2l_uart_16550_500k_25mhz` (501 = 10 x 25 x 2 + 1 pop); `n2l_uart_exact_2m_mux_25mhz` (125-clock pacing, 64-byte RX, 500-clock pacing); `n2l_clint_divide` (`mtime` every two clocks; compare 50 ticks ahead fires after about 100 clocks). Removing the 12/13 alternation, CLINT divide or 500-clock guard fails. |
| `n2l_uart_observed_overrun` | 25 MHz, 85, 5000/30 s | `n2l_uart_oe_fixture`: full 16-byte FIFO, both LSR arms, old OE 0/1, same-edge new event, held core readiness, reset priority, unchanged FIFO (inventory 293 package-only subjects, raw `82eaf188…`) |

**B5/B6 static feasibility.** With N the first rising edge sampling the
changed pin (meta N, sync N+1, start recognized N+2): at six clocks per bit
START qualifies at N+5, data bits at N+11, 17, ..., 53 and STOP at N+59, sampling
the pin 139/159 ns into each 240 ns bit for the two phases (101/81 ns margin);
at five clocks START is N+4, data N+9..44 in steps of 5, STOP N+49, sampling
99/119 ns into each 200 ns bit, and STOP completes before the next start at N+52.
An eventual W experiment must still prove positive W-phase OE and no queued G.

**UART diagnostic constants.** The package declares the `+8`/`+12` offsets; nine
exact controls admit only those two `UNUSEDPARAM` messages in `n2l_pkg.sv` for
targets compiling the package without the 16550 (39 memberships; 38 compile the
package, `n2l_pipeline_tq` shares a control without it). Source guards follow
the registered MC response, boot record ROM, registered UART IRQ and diagnostic
words, warm DMA handoff, mux pacing and fixture ports.

**Linux tty diagnostic.** `test_n2l_uart_qual_guest.py` compiles the RV32 helper
for an inherited PTY (the console daemon owns `ttyS0`) and checks eight-byte
credited RX, the final short burst, 32-byte TX, duplex (four bytes per piece,
printable output because VT would turn `ESC Z` into input) and a corrupt input;
output before the next host piece fails; termios is restored.
`test_n2l_uart_qual.py` drives the Session shell framing and TUI command with
seeded expectations: byte counts, the native interleaved response, short/late
faults, a bad ACK stopping the next burst, persistent quarantine, Q admitted at
1500 ms (other operations 500 ms). The physical qualifier's deadlines scale as
`40 s + 40 ms/byte` (guest) and `45 s + 40 ms/byte` (host), so 8 KiB tests
sustained service; a board gate needs three traffic modes, cumulative framing/
overrun counters and a controlled bad-rate recovery.

**N2L1 500000 baud.** The current loader ROM (used by `n2l_loader_new_rom_smoke`,
observed-OE and warm consumers) prints its banner and P at 25 clocks/bit on the
12.5 MHz fixture; the smoke selects B108, verifies P at 115200 and returns via
B25 before W/R/Z/CRC and G. Host tests cover no-switch 500000 loads, explicit
115200, owner startup selection, matched runtime admission, equal-rate reset
attestation and rejection of stale DTB and cross-policy ROM binding. The
`/mailbox-hello` host diagnostic proves one HELLO commit, exact response
identity/epoch/status/capability/hash, cleared STATUS and a checked bridge
release, and forbids replay after commit. Loader closure digest
`04d26eeccc9b5222dd5b9c5bfc0b0cb2638bb7daa8a4f041643a14a5ab493c80` (includes
`n2l_hostbridge_pkg.sv`, `n2l_uart_mux.sv`, `n2l_hostbridge.sv`, `n2l_soc.sv`);
its strict inventory is 221 diagnostics (54 TIMESCALEMOD, 27 BLKSEQ, 44
UNUSEDSIGNAL, 94 UNUSEDPARAM, one CMPCONST, one SYNCASYNCNET), zero with both
controls.

## Cached N2L1 composition

`n2l_loader_smoke` (12.5 MHz SoC, 25 MHz pixel, seed 85, 6,000,000 clocks, 300 s;
at most two compile jobs, one simulator) runs the canonical SoC with caches, ROM
and SDRAM enabled over the pin model (CL-1, 160/195) and a public-port fixture;
[DV provenance](../../../../src/nand2linux/cfg/cached/loader_dv_provenance.json)
binds the 45c donor testbench and model adaptation. The private cwd must hold
the hash-bound `n2l_boot_rom.hex` before launch (no plusarg or shared file).
Checks: banner and P identity, the old-rate B ACK, 32-byte W/R with independent
CRC, bad CRC/length/unknown NAK 1/3/4, 64-byte Z and full R + CRC, G entry with
retired signature, `a1` = DTB and `a0` = hart stores, PHY framing, initialized
SDRAM and no stray replies; per-byte receive 400,000 and post-G 200,000-cycle
limits. R proves CPU-visible bytes, not backing-SDRAM persistence; one written
program becoming executable is not every eviction or coherence case.

### Cached loader input migration

[Issue #393](https://github.com/amichai-bd/nand2anything/issues/393) moves
`cached_loader_smoke` from its historical ROM to the current identity shared with
`new_rom_loader_smoke`: binary 1424 bytes SHA256
`74124649b6e1a5cd5d02f98ff1adced960e0dd7a0a11b0698b7039acf4462c64`, packed ROM
8448 bytes `c471c69a575aecf8166cc04403cb04ee57e0c994064393c0dc6e5304c2622a8c`.
Both tuples are 12.5 MHz / 6M cycles / 300 s / seed 85 with CL2 and capture
CL-1; reset divisor 25, explicit B108/P, then the B25 ACK and W/R/Z/G. The
historical fixture required 8448 bytes SHA256
`7f97b71e2d58dccc295c51a1c1e0bc913bd0057f473a8bc1d10e56f0149c1a77`
(the retired cached-profile `n2l_boot_rom.hex` in
[`quartus_elaboration_warnings.json`](../../../../src/nand2linux/cfg/cached/quartus_elaboration_warnings.json));
the [source manifest](../../../../src/nand2linux/cfg/cached/source_manifest.json)
names donor `45c50549943d6bebe51b252e7c2bd29fd5ade04c`, `boot_loader.c` (6906
bytes, `5f2853ab2762f364242ad007ce2f1789a93554bf20b3e9ac9fbf045cb9a6c70a`) and
`boot_loader_start.S` (1656 bytes,
`6170e9d915ff5b898bc7bdd7b416cbbd7787aadc86241afa53d42923c3caafb4`). That donor
object and ROM are unavailable and its toolchain unknown; the #374 / PR #384
failure stays FAIL. The [declared recipe](../../../tools/build/SPEC.md#execution-and-bounded-calibration)
runs `loader_regression.py` (five commands of 15 s; outer budget 385 s) with
instruction/hash, packing and entry/BSS/stack checks; `cfg/regression.json` owns
tools and inputs. A missing, truncated or modified ROM or binary prevents launch;
a wrong G-signature program must be rejected.

### Loader diagnostics and observed overflow

| Control | Scope |
| --- | --- |
| [`n2l_loader_lint.v`](../../../../src/nand2linux/dv/fpga/n2l_loader_lint.v) | 382 directives for 191 subjects (218 sites: 101 UNUSEDPARAM, 45 TIMESCALEMOD, 44 UNUSEDSIGNAL, 27 BLKSEQ, 1 CMPCONST); [`test_loader_lint.py`](../../../../src/nand2linux/tools/tests/test_loader_lint.py) pins control `5fa84b7d7553f680763980abdc0c8101a86300db50a82f7bcb363c29dc19bfaa` and closure `f8a5a6f18a1fba6a2b270e015206e188de432971f7747ca264ae9bea3f84be27`; result `ecda1947…`, subjects `722f1c15…`. Versus the composition inventory: nine VGA scan signals consumed and one `n2l_uart_phy.sv:20:8` TIMESCALEMOD (clock-edge timing only). |
| `n2l_loader_current_lint.v` | 12 directives for six identities, after the loader control, in `n2l_loader_smoke`, `n2l_loader_new_rom_smoke` and `n2l_loader_r_observed_oe`: four TIMESCALEMOD (CDC bit, PS/2 receiver, `n2l_ps2`, `n2l_warm_reset`), SoC external IRQ bits `[2:1]` replaced by internal sources, and `n2l_loader_fixture.u_n2l_soc.rst_func_i` (PS/2 async reset versus `$past(!rst_func_i)`). Raw `fd973b68115ace91f20854d1ae0825ad7bbd1c63d993e4a73d1935888aa3b798`, subjects `d20acf0b758b202c70d9d06451203bdf4a1269c70c99f7fbb1f9e5cf06bcf1a1`; the integrated closure inventory is 217 subjects (the drain predicate now consumes `write_complete`). |

The smoke does not cover W receive overrun, R/verify overrun, P/B residual RX or
late-verification overrun. Observed-overflow witnesses (12.5 MHz, seed 85, 6M
cycles, 300 s, qualified ROM, unchanged retirement fixture):

| Target | Stimulus and oracle |
| --- | --- |
| `n2l_loader_r_observed_oe` | B25, W of a 32-byte guest, Z1024, R1024; after the R ACK a valid G plus 23 P exceed the 16-entry FIFO. Requires retired `loader_lsr` LBU at `800000a0`/`0007c783` reading `10000005` with OE set (byte intent 1, x15, no double shift), sticky SB at `800000b8`/`40f70023` storing 2 to `80100400`, terminal JAL `800000c0`/`0000006f` with >= 64 park commits and 20000 cycles after park and queued send; only an R prefix may escape; records capped at 100000. |
| `n2l_loader_w_observed_oe` | Four-clock stress via the public protocol (`test_uart_2m` qualifies 256 unique bytes over four phases); header bytes 2000 clocks apart, then 1024 payload bytes, CRC and G+23P continuous. OE must occur in a pinned W payload `rx_byte` call, then sticky store and terminal park. |
| `n2l_loader_late_r_observed_oe` | B25; G+23P queued after 1000 bytes of a 1024-byte R; requires a retired byte load from the last 24 addresses and the R transmit caller at OE. |

`cfg/rom_shell.json` selects the 1424-byte loader (ELF/packing, 257-word BSS
including the sticky byte, unchanged jump/fences reviewed); compile-only
artifacts never replace qualified SOF/ROM identities.
`src/nand2linux/dv/loader_host/loader_host.c` compiles the loader against
scripted MMIO on the host (`-Wall -Wextra -Werror`, 10 s): the clean
P/B/W/R/Z/unknown/G transcript is exact, OE injected at every LSR poll parks
before queued G, and a later clear sample does not clear the latch.

## SoC platform paths

### Halt/resume redirect regression

`n2l_halt_regression` (seed 85, 2,000,000 clocks, 300 s) runs `halt_checks.py`
on the halt fixture: the reviewer's reproducer with its post-edge request
timing; thirteen redirect kinds x zero/one/two instructions after the
triggering store x three request delays (117 variants) compared with an
uninterrupted baseline; no retirement and a frozen count during the seven
acknowledged-halt cycles; the sole `0x600d0060` signature. Three cache programs
add 27 variants (144 total) plus one placement run each: the request is issued
at the falling edge after the instruction before `place` retires, and the
model's public command record must show the expected burst in its window, else
"placement not reached". `miss-load`/`miss-use` read a dedicated data line 256
zero bytes from any code and require its READ while acknowledgement is pending;
`drain` (five stores into one set) requires the fifth line's fill READ and a
WRITE of one of four dirty candidates before release (a WRITE proves initiated
service, not completed drain). Windows are disjoint (`pending` ends at the
acknowledgement sample, `held` at release); `halt_placement.py` has adversarial
tests. Bounds 500/100/200 plus the start-up allowance; the 20-cycle
acknowledgement plus 200 cycles of memory service. The gate covers the
halt-drain redirect port (`n2l_ctrl_redirect_consumes_slot`), not whole-core
behavior. `n2l_halt_lint.v` (224 rule exceptions over 251 diagnostics of the
wider closure; narrowed to the shared 199-identity control) is shared by the
extensions, platform-register, preloaded-shell and frozen `n2l_donut_soc`
(seed 1) targets.

### Unsupported host RAM write boundary

`n2l_host_write_rejection` (halt fixture, 25 MHz, seed 85, 26500 cycles/120 s):
a literal image initializes a word, retires LR and leaves 64 NOPs before SC; the
driver halts after LR with the reservation live. All 16 byte masks (including
zero) return ERROR, each followed by a coherent READ returning 7, with the
reservation live throughout; unmapped READ/WRITE are error controls. After resume
SC retires with result 0 and its store 27 is visible to a hart load and a host
read. RAM READ stays asserted with a stable address until its first response
(admission may be deferred); status and data are captured as a pair pre- and
post-edge; an idle-request edge consumes the final error before release. The
source-binding oracle checks the host map (RAM read-only; CLINT, PLIC, UART,
VGA, warm reset, host window and mailbox separate; PS/2 not admitted) and
rejects widened permissions or missing guards. The control replaces only the
halt target's first control and keeps the JTAG SoC control (400 directives;
227 occurrences / 200 subjects: the cold-reset reservation inventory plus unused
`icache_any_valid` and `dcache_any_valid`). Host-idle consumers (loader, board,
G2, reservation) reuse behavior evidence only under the constraint that the
host request is tied to zero.

**Host-refusal consumer boundaries.** Constant host-RAM write outputs leave the
PS/2 and platform packed bundles without RAM-output scheduling subjects. The
G2, halt/reset, loader and warm-ROM compositions expose the two unused occupancy
observations under exact file/message pairs. The ROM-shell wrapper terminates
all passive halt-fixture outputs in typed sinks (227 occurrences / 200
identities): shared halt forms cover 199 and a two-form ROM-only companion names
`n2l_rom_shell_fixture.u_fixture.u_n2l_soc.rst_func_i`.

### Platform register paths on the canonical SoC

`n2l_platform_registers` (halt closure, seed 85, 300 s) runs
`platform_register_checks` in [`test_linux_platform.py`](../../../../src/nand2linux/dv/platform/test_linux_platform.py):
a four-word program retires exactly `x1 = 7`, `x2 = 16`, `x3 = 23` at
`0x8000_0000/4/8`; halt is acknowledged within 800 ns; ten host operations: an
unmapped read at `0x4000_0000` errors, CLINT `msip` writes 1, reads 1 and clears,
two `mtime` reads 400 ns apart differ by at least 10, a byte `0x5a` to the
16550 scratch register `0x1000_0007` reads back in lane 3, PLIC priority 3 for
source 1 at `0x0c00_0004` reads back. Budget = allowance + 100 + 20 + 10 + 10 x 3
+ 8. Interrupt delivery, claim/complete, FIFO/LSR/IER and `mtimecmp` are outside
it.

### Canonical VGA bus boundary

`n2l_vga_bus_contract` (actual `n2l_bus`, `n2l_vga(SCANOUT_ENABLE=0)`, common
RAMs, `dv/display/n2l_vga_bus_fixture.sv`; 25 MHz, seed 85, 2000 cycles/60 s;
schedule 219 cycles, 101 core reads, 90 writes, 7 held edges, 4 reset edges, 4
host operations) covers first/last words, every lane mask, byte positions,
halfwords, sign extension, control/color masks, read-only/reserved words and
isolation; Q102H rejects outside addresses; host probes of the two adjacent
unmapped words error; host accesses only with the core idle. An accepted TEXT
read holds while three FONT writes are offered with ready low (only the last
lands); a held signed byte read survives changing live inputs; reset clears the
held response but RAM is not rolled back or cleared. `n2l_vga_host_arbitration`
(same fixture) checks core-write priority over a host read, no false completion,
retained host requests and held core responses (`7END` versus `R28|`).
`n2l_vga_bus_lint.v` admits 291 subjects (271 package constants, two access
projections, nine disabled-scanout signals, nine fixture UNOPTFLAT aliases
`vga_req`, `warm_req`, `plic_req`, `clint_req`, `host_warm`, `host_plic`,
`host_clint`, `host_ram`, `host_vga` whose field graph is acyclic), shared with
`n2l_vga_host_arbitration` and `n2l_hostbridge_contention`; raw log
`cc88dbe3c9c34f9351971c4ad52339b48fd7ef0e6c92715d5ca4bb06c2b0f052`; guard
`test_vga_bus_lint.py`.

### Cached VGA RAM contract

`n2l_vga_ram_contract` drives `n2l_vga_ram` with portable backends (seed 85, at
most 256 bus clocks at 12.5 MHz plus a 25 MHz pixel clock, 30 s).
[`n2l_unit_lint.v`](../../../../src/nand2linux/dv/other/n2l_unit_lint.v) is
first and exempts only `UNUSEDPARAM` in `n2l_pkg.sv` and `UNUSEDSIGNAL` for
`'access'[67:36,31:0]` of `mmio_read_data_from_word` (two `-match` wordings:
`Bits of function variable are not used` on 5.052, `Bits of signal are not used`
on 5.032; the twenty other n2l controls exempting this subject state both), each
in relative and slash-bound absolute form. It is first in this target,
`n2l_boot_rom_contract`, `n2l_boot_rom_plusarg`, the MC witness and the nine G5
targets only; `test_rtl_paths.py` pins it. `test_vga_ram.py` keeps an
independent word memory: all 15 nonzero lane masks with same-edge OLD then
merged word, reads every edge, disabled reads holding across address changes and
writes, `rst` high behaving like low, boundary words; the pixel side reads all
four bytes of nineteen words one pixel edge after their address (boundaries,
fifteen single-lane updates, two words written with `rst` high), half of the
sweep with bus traffic and `rst` high, alternating addresses each edge.
Cross-clock collisions belong to the common `common_sdp_ram_dc_*` targets.

### Canonical VGA public-pin scanout (G5)

Nine targets select one testcase each in `src.nand2linux.dv.display.test_vga_scanout`
(seed 85, 25 MHz pixel, 12.5 MHz bus, 2M pixel cycles, 120 s, 80 ms,
`public_depth` 1, 7 ns phase unless 19 ns stated):

| Target | Testcase | Scope |
| --- | --- | --- |
| `n2l_vga_scanout` | `canonical_raster` | Two glyph/raster frames, color `0xe1` |
| `n2l_vga_palette` | `canonical_palette` | Fixed IRGB `0x2d` |
| `n2l_vga_runtime_disabled` | `canonical_runtime_disabled` | Black RGB, running sync |
| `n2l_vga_structural_disabled` | `canonical_structural_disabled` | No scanout; black/high sync over two frame lengths; live MMIO/RAM with enable 1 |
| `n2l_vga_color_before7` / `_color_after19` | `canonical_color_before_7` / `_after_19` | Held color around the boundary |
| `n2l_vga_disable_before19` / `_enable_after7` | `canonical_disable_before_19` / `_enable_after_7` | Runtime disable and re-enable |
| `n2l_vga_reset_reacquire` | `canonical_reset_reacquire` | Reset blanking/defaults, fresh alignment, retained RAM |

The oracle checks 800x525 raster, 640x480 visible, active-low HS 656..751 and
VS 490..491, 80x30 cells, 8x16 glyphs, bit 0 leftmost and fixed IRGB; MMIO
initializes both 4096-byte RAMs; one VSYNC falling edge anchors all checks;
settings are written 1 us before/after frame start (no metastability or atomicity
claim). The closure is the unit control, package, common RAMs, VGA RAM/sync/
engine/device and the scanout fixture; structural disable adds
`n2l_vga_scanout_disabled_fixture.sv` and
[`n2l_vga_disabled_lint.v`](../../../../src/nand2linux/dv/display/n2l_vga_disabled_lint.v)
(283 subjects: 274 package plus nine `n2l_vga.sv` UNUSEDSIGNAL: `scanout_enable`,
`text_char_code`, `font_row`, `pix_rst`, `pixel_x`, `pixel_y`, `raw_hsync`,
`raw_vsync`, `raw_status`). `test_vga_g5_registry.py` rejects changed
top/testcase/closure, budgets, seed or controls.

### Canonical atomic public boundary

`n2l_atomic_boundary` (package, atomic RTL, `dv/memory/n2l_atomic_boundary_fixture.sv`;
25 MHz, seed 85, 2000 cycles/60 s) runs 21 completion cases (ADD, LR, successful
SC, consumed-reservation SC with 0/1/7 DONE-hold edges): every request's command,
address, mask, signedness and data; old value or SC result; an accepted read at E
consumed by MODIFY at E+2 with nothing in between. Reservation cases: clear
between LR/SC, younger LR beating an older clear, reset after LR, and fresh
operations after reset before READ, before WRITE and after an accepted WRITE (two
synchronous reset edges; memory not cleared). `n2l_atomic_boundary_lint.v`: 614
directives for 306 package UNUSEDPARAM and one projection, including the ten
`N2L_MAILBOX_*` constants by name; versus the MMU inventory `SV32_VPN1_MSB/LSB`,
`SV32_PTE_V_BIT`, `SV32_PPN_UNREACHABLE_LSB`, `SV32_VPN0_W` and `TLB_ENTRIES` are
newly unused and `RV_SC_FAILURE_CODE` is used (inventory rc1 297 warnings, raw
`971c7be4…`).

### PS/2 window contracts

`n2a_ps2_rx_contract*`, `n2l_ps2_contract*`, `n2l_ps2_bus_contract` and
`n2l_ps2_soc_fault` are owned by the [input DV plan](../input/DV.md);
`n2l_ps2_soc_fault` shares the halt closure and its control, which must be
re-inventoried before any sharing target runs again.

### Composition source checkpoint

`test_soc_cleanup.py` checks direct SDRAM aliases, logical-zero debug/reset
coercion, source isolation, prohibited backend selectors and packet-package
nonselection; caller compatibility is checked by elaboration and behavior gates.
After strict inventory review, the smallest behavior sequence is loader smoke,
halt regression and platform registers.

## Linux

### Canonical preloaded filesystem shell

`n2l_linux_shell` (halt fixture, 25 MHz, ROM and scan-out off, RAM preloaded under
reset; seed 85, 300,000,000 cycles, 2100 s) runs `shell_checks` with
[`shell_oracle.py`](../../../../src/nand2linux/dv/platform/shell_oracle.py):
ordered boot markers and seven filesystem commands, 13 checkpoints, exact replies
and final prompt, via the SoC console injection ports. `N2L_SHELL_IMAGES` must be
an absolute directory with `manifest.json`, `memory.hex` and `nand2linux.dtb`;
[`shell_image.py`](../../../../src/nand2linux/dv/platform/shell_image.py) checks
exact hashes from [the image contract](../../../../src/nand2linux/cfg/shell_image.json),
clock agreement and DTB compatibility before reset release. The image (assembled
once by [`shell_assemble.py`](../../../../src/nand2linux/dv/platform/shell_assemble.py))
holds the 16-byte reset stub at `0x80000000`, OpenSBI `0x80200000`,
kernel/initramfs `0x80400000` and DTB `0x83ff0000`, with a 25 MHz timer/UART
reference and prescale 16; the board's 12.5 MHz/200 MHz DTB must not be
substituted. Budget basis (base `1a14309`): init-memory free (5636 KiB poisoned
with `0xcc`) at 169,953,000 cycles, first prompt 236,909,000, prompt after the
fourth command 266,258,030 (commands 2.1M-10.4M each), completion expected near
280M. The 2100 s wall bound assumes about 10M cycles per minute. Raw UART text,
marker stamps, manifest and final counts go to `linux-shell.uart.log` and
`linux-shell.json`; a 1000-cycle watchdog applies.

```sh
N2L_SHELL_IMAGES=/absolute/path/to/checked/images N2L_SHELL_VMLINUX=/absolute/path/to/pinned/vmlinux python3 tools/build/build.py test n2l_linux_shell
```

### Canonical ROM-to-Linux shell gate

`n2l_linux_rom_shell` (`n2l_rom_shell_fixture`, ROM enabled throughout; seed 85,
300M cycles and 2100 s provisional) is required in addition to the preloaded
shell and the bit-serial loader smoke. The [ROM contract](../../../../src/nand2linux/cfg/rom_shell.json)
binds the producer ELF, binary and hex (packing, entry, six jump instructions);
the CRC workspace `0x80100000..0x80100400` and stack `0x8010f000..0x80110000`
avoid the payloads; the DTB reserves `0x80000000..0x80001000` as `no-map`. The
runner stages the exact `n2l_boot_rom.hex` and hash-pins it, `N2L_ROM_INPUTS` and
`N2L_SHELL_IMAGES`. With `SIM_FAST_TX=1`, `DIVISOR_PRESCALE=16` and byte-event RX,
after the banner the stimulus sends `B` 13 (ACK, `console_bit_clks=208`) then `G`
with entry `0x80200000` and DTB `0x83ff0000`. The observer requires the first
retirement to be the ROM reset instruction, then consecutive retirement of
`mv t0,a0; mv a1,a1; fence; fence.i; csrr a0,mhartid; jr t0` with `t0` = entry,
`a1` = DTB, `a0` = 0, then OpenSBI (6M-cycle subphase); sampling captures the
record 1 ns before each rising edge and requires the count to advance by exactly
its valid bit. The callback returns the checked prefix length; the full
13-checkpoint transcript stays mandatory; `linux-shell.rom.json` keeps handoff
evidence. Its control is the 199-rule ROM-scoped `n2l_halt_lint.v` body (digests
as in [G2](#g2-directed-cache-event-source-gate)); versus the wider 251/224
inventory, 25 subjects are absent: eight packet-package UNUSEDPARAM and one
TIMESCALEMOD, `RAM_UNWRITTEN_WORD` and `UART_CLKS_PER_BIT`, five `flat_*`
projections and nine `uart_*` packet signals. Remaining groups: 101 UNUSEDPARAM,
53 UNUSEDSIGNAL, 27 BLKSEQ (24 model sequencing, three event observations), 44
TIMESCALEMOD, one CMPCONST (PLIC range at N_SRC=7).

### Sparse memory-fill diagnostic

The shell wrapper also requires `N2L_SHELL_VMLINUX`, the kernel ELF matching the
Image hash. The [contract](../../../../src/nand2linux/cfg/memset_probe.json) pins
the ELF and the 272 bytes of `__memset` at PC `0xc02be020` (file offset
`0x2bf020`). [`memset_probe.py`](../../../../src/nand2linux/dv/platform/memset_probe.py)
searches a window of at most 256 cycles every million cycles (at most 300 probes,
77,100 observations, last window 299,999,743..299,999,999, plus a terminal
snapshot), keeping 16 windows of at most 257 events and 64 probes with discard
counters. Each window starts with unknown registers; only observed public RF
writes establish values; gaps, traps and departures break attribution; an
observed `t0 += 128` records the prior pointer only if known; nothing is
fabricated. The DV-only [`n2l_memset_shadow`](../../../../src/nand2linux/dv/platform/n2l_memset_shadow.sv)
continuously tracks ra, t0, a0-a3 with known bits (reset clears; zero is known)
and records pre-commit entry arguments and post-commit in-range state; the
standalone `n2l_memset_shadow` target (128 cycles, 30 s) drives adversarial
commits. `linux-shell.memset.json` is written on success and failure and never
turns a failed shell into a pass.

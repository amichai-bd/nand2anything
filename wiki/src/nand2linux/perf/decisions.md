# nand2linux performance decisions

This page is the decision log for nand2linux performance and architecture
choices: what the owner decided, why, what it was expected to gain, and what
was measured once it was delivered. Each study that informed a decision has a
page under [studies/](studies/). The [performance roadmap](../performance-roadmap.md)
owns which directions are pursued; the [platform HAS](../platform/HAS.md),
[MAS](../platform/MAS.md) and [DV plan](../platform/DV.md) own the
implemented contracts. An entry records rationale and history; it never
overrides those contracts.

Gains are weighted Linux-boot IPC from the
[performance-analysis regression](HAS.md) unless stated otherwise. "Modeled"
numbers are upper bounds from an offline model; "measured" numbers come from a
committed [performance-history record](../../../perf-history/README.md) or the
cited run. Simulation is never a board result.

## Adding an entry

Add a decision here, with its study page, before the PR that implements or
closes it merges (the rule is in [agent-flow](../../../../.agents/skills/agent-flow/SKILL.md)).
Each entry gives: the question, the decision and its date, who decided, the
expected effect, the measured outcome once known, and links to the issues,
comments and PRs. Keep it short; the study page holds the tables.

## Studies

| Study | Topic | Decisions |
| --- | --- | --- |
| [#235](studies/235.md) | Instruction fetch, prefetch and I-cache capacity | D1, D2 |
| [#304](studies/304.md) | Back-to-back D-cache admission | owner direction on #304 |
| [#306](studies/306.md) | FE_ADMIT, FE_L1 and XLATE_REPLAY split | D4 follow-ups |
| [#308](studies/308.md) | Branch predictor (BTB + RAS) | D3, D4 |
| [#316](studies/316.md) | Translation (TLB reach, flushes, walker) | D5, D7 |
| [#312](studies/312.md) | SDRAM and memory-controller clock domain | D6 |
| [#354](studies/354.md) | Fetch-buffer capacity and registered fetch-ahead | D10 |
| [#371](studies/371.md) | Eight retained vs fixed 8+2 after controller100 / MC25 | D10 |
| [#362](studies/362.md) | Memory controller at 50 MHz (cancelled) | D11 |
| [#392](studies/392.md) | Validation duplication and evidence reuse | D12 |

## D1: fence.i owns I/D coherence; the I-miss D-cache probe is removed (2026-10-06)

- **Question.** Every I-cache miss probed the D-cache for a dirty copy of the
  line before reading SDRAM. The probe cost 6.6% of Long boot cycles
  (`CPI_FE_PROBE`) and hit once in 4.89 M probes.
- **Decision (owner).** Use the RISC-V contract: instruction fetch observes
  earlier stores only after `FENCE.I`. `fence.i` drains pending store fills,
  cleans every dirty D-cache line back to back under write-back credit (write
  back, keep valid), then invalidates the I-cache; an I-cache miss reads SDRAM
  directly. The owner rejected a one-line-at-a-time clean in favor of a
  back-to-back clean that may be back-pressured by the memory controller.
- **Expected.** About +5-6% net of the per-fence cost.
- **Measured.** Part 1 (clean, probe kept) [PR #280](https://github.com/amichai-bd/nand2anything/pull/280):
  -0.22% Fast, the fence cost alone. Part 2 (probe removed)
  [PR #297](https://github.com/amichai-bd/nand2anything/pull/297): **+5.51%** Fast.
- **Links.** [#241](https://github.com/amichai-bd/nand2anything/issues/241),
  [#242](https://github.com/amichai-bd/nand2anything/issues/242); study
  [#235](studies/235.md) (option C4).

## D2: 64 KiB 8-way physically indexed I-cache, tree-PLRU, flop valid bits, LH1 (2026-10-06)

- **Question.** After the probe, the front end was 44% of boot cycles, mostly
  `CPI_FE_MEM`: the kernel and user code footprint far exceeded the 16 KiB
  I-cache. Which front-end change pays most?
- **Decision (owner).** I-cache 64 KiB, 8-way, 16-byte lines, physically
  indexed and tagged, with tree-PLRU replacement and valid bits in flops (a
  one-cycle `fence.i`/reset invalidate). The I and D geometries are decoupled
  in RTL and DV; the D-cache keeps 16 KiB 4-way VIPT. LH1 returns the
  speculative owner credit at line delivery. Delivered as several PRs by one
  crewmate, small verification first. The I-side VIPT goal of #39 is retired
  (advisor call, delegated by the owner): n2l meets 25 MHz and a
  pre-translation lookup gains nothing at a fixed clock. Stream and sectored
  fetch buffers were dropped.
- **Expected.** Modeled +20.4% (64 KiB) plus about +2% (LH1).
- **Measured.** [PR #266](https://github.com/amichai-bd/nand2anything/pull/266)
  **+42.1%** Fast (initramfs +77%). LH1 [PR #267](https://github.com/amichai-bd/nand2anything/pull/267):
  +0.01%, far below its model, because the larger cache left little next-line
  traffic to unblock. Geometry split [PR #255](https://github.com/amichai-bd/nand2anything/pull/255)
  and PLRU/valid bits [PR #262](https://github.com/amichai-bd/nand2anything/pull/262)
  have no behavior change at the old default.
- **Links.** [#235](https://github.com/amichai-bd/nand2anything/issues/235); study [#235](studies/235.md).

## D3: implement a simple branch predictor (2026-10-07)

- **Question.** Every taken branch, jump or return costs exactly 2 redirect
  bubbles (`CPI_REDIRECT_BRANCH` 0.174, the largest core hazard after D1/D2).
- **Decision (owner).** Implement a BTB plus RAS in n2l, gated by an offline
  model before RTL; reuse the nand2doom #264 design where it fits.
- **Links.** [#308](https://github.com/amichai-bd/nand2anything/issues/308); study [#308](studies/308.md).

## D4: branch predictor v1 is the F+D hybrid with a 64-entry BTB (2026-10-07)

- **Question.** Which predictor shape and size (#308 gate 1)?
- **Decision (owner).** A fetch-stage BTB of 64 entries (a parameter; 32 only
  if 25 MHz cannot be met, and only after the owner is told), direct mapped,
  14-bit partial tag, 1- or 2-bit counters, trained at Q104; a decode-stage
  fallback (RAS for returns, `pc + imm` for direct calls and jumps); no static
  backward-taken rule. The BTB is never cleared on `sfence.vma` or `satp`;
  clearing on `fence.i` is optional. Q102 always checks direction, target and
  "predicted taken but not a control transfer", so a prediction never commits
  a wrong path. The owner later rejected #306 option A (D10). Buffer and early same-page
  target lookup candidates need their own approval after the #354 study.
- **Expected.** Modeled **+4.25%** after load-use exposure (BTB32 +3.73%); with
  #306 option A +6.52%, plus the early lookup +7.45%.
- **Measured (PR #311, on top of #307, base `a0ba0fd`).**
  - Fast at `b26a36c`: weighted IPC 0.4312 -> 0.4520 (**+4.82%**), and
    `CPI_REDIRECT_BRANCH` 0.180 -> 0.080. The Fast and Standard record at
    the measured source is in the [performance history](../../../perf-history/README.md).
  - DE2-115 fit at `b26a36c`: 25 MHz at all corners, +5.521 ns at slow 85C,
    +4,161 LE vs #307.
  - Board at `b26a36c`: donut 2.474 FPS (#307: 2.325) and `donut_ipc`
    ipc_milli 517 (#307: 475).
- **Links.** [#308 gate 1](https://github.com/amichai-bd/nand2anything/issues/308#issuecomment-6036348251),
  implementation [PR #311](https://github.com/amichai-bd/nand2anything/pull/311);
  studies [#308](studies/308.md), [#306](studies/306.md).

## D5: permanent study probes, the TLB/page-walk study, and this decision log (2026-10-07)

- **Question.** Studies used scratch counter patches and disposable `workdir/`
  notes, so their breakdowns and decisions were lost after cleanup.
- **Decision (owner).** Proven root-cause breakdowns become permanent,
  simulation-only counters of the performance regression (non-perturbing,
  summing to the measured class). The translation study (TLB misses by cause
  and privilege, `sfence.vma` forms, walk-state time, an offline TLB sweep and
  a kernel `CONFIG_STRICT_KERNEL_RWX=n` A/B) is done that way, with no product
  RTL before an owner-approved fix. This log and the study pages are the
  durable record, the small models are committed under
  [`perf_models/`](../../../../src/nand2linux/tools/perf_models/), and agents
  record decisions and studies before the delivering PR merges.
- **Links.** [#315](https://github.com/amichai-bd/nand2anything/issues/315),
  [#316](https://github.com/amichai-bd/nand2anything/issues/316).

## D7: megapage kernel and selective TLB invalidation (2026-10-07)

- **Question.** Translation is 11% of Fast cycles. #316 found 95% of it in
  supervisor mode and 84% capacity misses of a kernel on 4 KiB leaves, plus
  13-15% lost to whole-TLB flushes by `sfence.vma` with an address.
- **Decision (owner, 2026-10-07).** Approved, both contingent on the #316
  measured A/B: build the pinned kernel with `CONFIG_STRICT_KERNEL_RWX=n` for
  4 MiB megapages ([#322](https://github.com/amichai-bd/nand2anything/issues/322),
  modeled +10.6%), and implement spec-selective TLB invalidation in RTL
  ([#323](https://github.com/amichai-bd/nand2anything/issues/323), modeled
  +1.4%, more with a larger TLB).
- **Measured.** `CONFIG_STRICT_KERNEL_RWX=n` gives no megapages on rv32 Linux
  6.12: `best_map_size()` maps the 32-bit linear map with 4 KiB pages. It is
  not a win (translation CPI -10% from a smaller kernel, no IPC gain claimed)
  and only shrinks the `Image` from 21.5 MB to 5.67 MB. Megapages would need a
  kernel patch; **the owner rejected that path** the same day: n2l runs stock
  Linux and does not patch it to fit the hardware. The owner closed #322 as
  not planned. #323 stands. The stock-software options (TLB size, LRU, walker
  timing) are ranked in the study.
- **Links.** [#316](https://github.com/amichai-bd/nand2anything/issues/316);
  study [#316](studies/316.md).

## D8: selective TLB invalidation design, ASIDLEN = 0 (2026-10-07)

- **Question.** How to implement the selective flush that D7 approved.
  Today every `sfence.vma` and every `satp` access flushes both TLBs, so
  each Linux context switch and page flush also drops the global kernel
  entries.
- **Decision (owner and firstmate, 2026-10-07).** Implement the privileged
  spec's selective forms. **ASIDLEN stays 0**, matching the pinned Spike, so
  the lockstep tracker is unaffected; an ASID allocator would be a separate
  decision. The rules:
  - a `satp` write drops only non-global entries;
  - a `satp` read drops nothing;
  - the request is registered one edge after the fence, with both TLBs
    masked in that cycle (the forwarded `rs1` feeds flops only).

  Contract: [MAS "TLB invalidation"](../platform/MAS.md#tlb-invalidation).
- **Expected.** Modeled +1.3% (#316 offline sweep, 8-entry round-robin
  TLB).
- **Measured.** Fast weighted IPC +0.60% vs `a0ba0fd` (0.4312 → 0.4338):
  - walks -11%;
  - translation CPI 0.263 → 0.242;
  - megapage walks 8025 → 155.

  Record [2026-10-07-pr0328](../../../perf-history/n2l/records/2026-10-07-pr0328.json).
- **Links.** D7; [#323](https://github.com/amichai-bd/nand2anything/issues/323),
  [PR #328](https://github.com/amichai-bd/nand2anything/pull/328); study
  [#316](studies/316.md).

## D9: 16-entry I/D TLBs, round-robin (2026-10-07)

- **Question.** With the flush losses gone (D8), capacity misses dominate
  translation: the 8-entry TLBs evict the kernel's 4 KiB working set, and
  stock rv32 Linux cannot use megapages for it (D7).
- **Decision (owner, 2026-10-07).** Grow each TLB to 16 entries, fully
  associative, round-robin. 32/64 entries and LRU are separate decisions
  once 16's cost is known.
- **Expected.** Modeled +4.5% (#316 sweep, 16 entries round-robin; 32
  entries +7.1%, LRU at most +0.7 points).
- **Measured.** Fast and Standard weighted IPC: the record of
  [PR #340](https://github.com/amichai-bd/nand2anything/pull/340).
  DE2-115 timing and cost: that PR's GATE 1.
- **Links.** [#329](https://github.com/amichai-bd/nand2anything/issues/329),
  [PR #340](https://github.com/amichai-bd/nand2anything/pull/340); study
  [#316](studies/316.md).
## D6: a 100 MHz SDRAM and memory-controller domain with a 32-bit bus (2026-10-07)

- **Question.** Memory-bound CPI is 22% of Fast cycles. The SDRAM device and
  the memory controller run at the 25 MHz core clock with half of the bus.
- **Decision (owner).** Move `n2l_mem_ctrl`, `n2l_sdram_ctrl` and the SDRAM
  I/O to a 100 MHz domain (`clk_mem`, 4x the core clock, same PLL), with the
  32-bit bus, a -3 ns device clock and I/O-element capture. The core, caches,
  TLBs and MMU stay at 25 MHz. The 50 MHz options remain comparison points;
  the MC at 50 MHz is the fallback.
- **Expected.** Simulation, measured in the #312 prototype:
  - +22.0% Fast weighted IPC on main + #307 (0.4312 to 0.5260) for the
    implementable design;
  - +23.1% with an ideal crossing;
  - +22.4% Standard (ideal crossing) on `4bb8734`.

  A standalone Quartus compile closes the 100 MHz MC/controller domain, the
  SDRAM I/O at the board pins and both crossings at all corners (Slow 85 C
  +0.097 ns after correcting DQ hold and scoping request multicycles).
  This is a thin standalone margin; C_io remains the 50 MHz fallback.
- **Measured.** To be added by the implementation PRs.
- **Links.** [#312](https://github.com/amichai-bd/nand2anything/issues/312),
  [study](studies/312.md), [specification](../platform/MAS.md#100-mhz-controller-side-crossing),
  [PR #343](https://github.com/amichai-bd/nand2anything/pull/343).

## D10: preserve the two-cycle I-cache lookup; study the fetch buffer (2026-10-07)

- **Question.** #306 measured a +4.21% IPC attribution bound for shortening
  I-cache lookup. Should that path change, or should buffering hide latency?
- **Decision (owner, 2026-10-07).** Reject #306 option A. Keep the two-cycle
  lookup, cache geometry and 25 MHz core clock; study instruction fetch buffering
  before any RTL. At that decision no candidate implementation was approved.
- **Expected (study bounds).** I-side admission is already II1 and each lookup
  already delivers the whole 128-bit line. Paired demand delivery from two
  parallel 16-byte lookups is a separate resource upgrade (+0.99% bound),
  with negligible gain on top of b16; defer it. Sixteen retained lines plus two
  registered sequential lookahead slots cover 0.05057 CPI / +2.50% IPC;
  adding a registered same-page BTB target slot reaches +2.63%. Eight retained
  plus two ahead reach +1.99%; target alone +0.23%. Recommendation: b16 first,
  conditional on owner approval, direct measurement and joint buffer/BTB fit;
  defer the small target increment. These are optimistic frozen-timing bounds.
- **Measured.** Clean main `7b636f1` (16-entry TLBs) Fast/16k: IPC 0.4819,
  FE_ADMIT 0.07533 CPI, FE_L1 0.09655 CPI. No candidate RTL, synthesis or physical result exists.
- **Links.** [#354](https://github.com/amichai-bd/nand2anything/issues/354),
  study [#354](studies/354.md), superseded option [#306](studies/306.md).

- **Owner follow-up (2026-10-08).** Compare eight retained lines alone with
  fixed 8+2 now, independently of #362. [Study #371](studies/371.md), clean
  delivered main `a75895c` (x32/controller100, MC25), measures baseline IPC
  0.559601 and projects +1.14% retention8 versus +2.22% fixed 8+2; the extra
  ahead mechanism covers 0.01874 CPI. Recommendation: fixed 8+2 for owner
  consideration, retention-only as its implementation A/B control. These
  are frozen-timing bounds, not candidate gains or a post-#362 result; the
  +2.22% ceiling offers little margin over the approximate 2% net gate.
  That comparison did not itself authorize implementation. The #354 pre-x32
  record is unchanged.
- **Current authorization (owner, 2026-10-08).** Implement fixed eight retained
  lines plus two registered sequential ahead slots in
  [#374](https://github.com/amichai-bd/nand2anything/issues/374), with eight
  retention-only as the verification/measurement control. Preserve two-cycle
  lookup, 25 MHz CPU/cache, demand priority and original next-line memory
  prefetch. Extra lookahead is same-page L1-hit-only with one speculative lookup;
  a matching demand promotes before Q3 miss cancellation returns owner/TQ credit.
  No runtime partitions, BTB target-data storage, wider delivery or software
  change. Matched actual-source Fast/Standard and joint buffer/BTB full fit plus
  board evidence are required; below the approximate 2% net target or material
  phase regression returns measured evidence to the owner before acceptance.
  Candidate execution and physical outcomes remain unmeasured.

## D11: cancel the 50 MHz memory controller (2026-10-10)

- **Question.** Step (c) of [D6](#d6-a-100-mhz-sdram-and-memory-controller-domain-with-a-32-bit-bus-2026-10-07):
  with the controller and I/O already at 100 MHz (#361), is moving the MC and
  the boot-DMA owner mux to a 50 MHz `CLOCK_50` domain worth a second clock
  domain?
- **Decision (owner, 2026-10-10).** No. Close #362 and PR #398 unmerged and
  keep the branch `362-n2l-mc50-integration` for reference. The MC stays at
  25 MHz.
- **Expected.** The #312 model put the MC clock at a few points of Fast IPC
  over step (b).
- **Measured.** +2.79% Fast weighted IPC (0.5694 to 0.5853, main `d323791`
  versus `7b3bb73`), which would fall to about +2% with the round-3 request
  register. Three rounds of RTL fixes did not close timing. The best result
  was Slow 85C setup -1.294 ns at `964026d`. Hold, recovery, removal and DQ
  were positive throughout. `CLOCK_50` skew costs about 3.4 ns of each 10 ns
  MC-to-controller path.
- **Links.** [#362](https://github.com/amichai-bd/nand2anything/issues/362),
  [PR #398](https://github.com/amichai-bd/nand2anything/pull/398),
  [study](studies/362.md), [#465](https://github.com/amichai-bd/nand2anything/issues/465).

## D12: preserve contracts while reducing repeated validation (2026-10-11)

- **Question.** Can repeated build/test work and evidence-only Fast reruns be
  removed without claiming less sampling gives equivalent confidence?
- **Decision (firstmate, under owner-authorized acceptance amendment).** Keep
  Fast11/Standard18 unchanged. Consolidate six audited directed targets into two
  named keepers, with transferred timing witnesses and hostile mutations. Permit
  only newly qualified version-3 historical records to advance across verified
  outside-closure changes; legacy records retain strict ancestry. Actual build
  reuse remains same-host and explicitly non-hermetic.
- **Measured.** Selected cold invocation wall fell from 69.758s to 23.689s
  (66.0%) with one adapter/two compiler workers; all three intended behavioral
  mutations failed. Corrected Fast11 passed in 438.801s, so the original WSL
  120/600/900s goals are not achieved and are retired from revised acceptance.
  A one-window actual build-reuse diagnostic passed with zero precompile; it
  provides no full-tier timing or qualified tier receipt.
- **Links.** [#392](https://github.com/amichai-bd/nand2anything/issues/392),
  [PR #538](https://github.com/amichai-bd/nand2anything/pull/538),
  [study and keeper/challenge ledger](studies/392.md).

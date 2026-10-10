# Memory clock domains: CPU25, MC50, controller100

**Status: owner-selected MC50 target of 2026-10-08,
[#362](https://github.com/amichai-bd/nand2anything/issues/362).**

The MC100 study below is historical evidence. Its timing and performance do not
qualify this three-clock target. The bounded MC50 candidate and its release
criteria are specified in [MC50 feasibility](#mc50-feasibility).

It is implemented by the follow-up issues
[listed below](#implementation-issues). Until they land, the current hardware
is described by:

- the implemented clock domains of the [platform HAS](HAS.md);
- the [SDRAM device clock and read capture](MAS.md#sdram-device-clock-and-read-capture)
  and [SDRAM command sequencer](MAS.md#sdram-command-sequencer) sections;
- the [DE2-115 clock table](../fpga/DE2-115.md#board-facts).

Each implementation issue moves its part of this page into those owners.
Issue [#361](https://github.com/amichai-bd/nand2anything/issues/361) implements
only step (b): the MC and boot owner mux remain at 25 MHz and the crossing
is between that mux and the SDRAM controller. Moving the MC and crossing
to the cache boundary is exclusively
[#362](https://github.com/amichai-bd/nand2anything/issues/362).

The target moves `n2l_mem_ctrl` and the boot owner mux into `clk_mc` at
50 MHz. `n2l_sdram_ctrl`, its I/O and the device remain at 100 MHz. It uses
the full 32-bit SDRAM bus of the DE2-115. The CPU, I/D caches with their
transaction queues (TQs), the TLBs, the MMU and every peripheral stay in the
repository's default 25 MHz domain `clk_cpu`.

## MC50 feasibility

The explicit interface clock exception is CPU/cache/TQ25 -> MC/owner50 ->
SDRAM controller/IO100. Both boundaries are synchronous2:1. CPU take and MC
queue enqueue still consume the same old request/credit at their common edge;
there is no extra CPU request period. The one registered MC arbitration stage
now costs20ns. Queue depths, IDs, posted ordering, same-line forwarding and
preinitialization logical admission remain unchanged.

The candidate [`n2l_mc_sdram_crossing`](../../../../src/nand2linux/rtl/ls/n2l_mc_sdram_crossing.sv)
owns one MC50 request register. At an MC edge the MC (or boot owner) hands a
request to it when the register is free, the controller is ready and initialized,
and quiesce is low. The handoff snapshots write, address, data and mask, and
toggles a sequence bit. A handed-off write has left the WB, so later same-line
posts allocate a new entry. The controller takes the snapshot at its next ready
edge and records the sequence it took, so each request is taken exactly once.
A request handed off before quiesce still issues. Every MC50 signal that enters
controller decode therefore leaves an MC50 flop through at most a sequence
compare. The cost is one controller cycle (10 ns) between the MC decision and
the physical command. Aligned idle publication is `ctrl_idle` with no pending
handed-off request. The view published at the handoff edge itself predates the
handoff, so the MC masks idle and drain for one MC cycle after each handoff; a
write therefore cannot complete on stale idle before or after its take.

Hold at a coincident edge: MC50 is clocked from the CLOCK_50 global, which
arrives later than the PLL controller and CPU clocks. An MC50 register
therefore changes after the coincident controller or CPU edge has sampled it,
and the receiver sees the old value. That is the intended protocol: a request
handed off at MC edge t is taken at controller edge t+10. The reverse direction
(the controller's taken sequence into the MC handoff decision) is a controller
-> MC50 path checked by default hold analysis like the existing controller
status paths. If it were sampled one edge early, it would only free the
register at an edge where the controller has already captured the snapshot. Cache and boot
owner drain include the boundary's read/pulse/held engine ownership.
Boundary drain requires no request, read owner, pending response or held response,
and released cold reset. Its backend-empty term is
`held.idle || ctrl_parked_empty`: the existing registered controller100 phase
bits decode `!rst && phase == SDRAM_SAFE_HOLD`. This adds a status port/decode,
not a FF or persistent parked flag; WAIT/REFRESH/REINIT are excluded. Operational
idle publication and write completion retain the exact
`ctrl_idle && !physical_take` meaning. The transient memory_safe permission may
withdraw while application work remains parked-empty; neither age permission
nor its margin changes. Mandatory refresh/REINIT, occupancy gates and CPU
old-value drain publication are independently checked. This controller100-origin
phase/control/drain selector remains strict10ns with no new timing exceptions.

Controller100 response/reinit pulses accumulate until the next aligned
controller edge publishes a held MC50 view. MC consumes the OLD view at its
next edge; publication therefore adds one20ns MC return period, plus up to10ns
alignment wait for an off-phase event. This is new transport state and latency,
not an arbitration stage. Per-channel MC return reservations remain occupied
through this boundary, registered MC late staging, CPU accumulator/held view
and actual CPU delivery. A cleared accumulator does not free capacity. Existing
old-value no-same-edge reservation reuse remains conservative.

The boot mailbox becomes CPU25 -> owner50 and retains its registered request
and sequence/one-owed semantics. Response/reinit/idle/init status comes from the new100 -> 50 view. The
registered controller `memory_safe` is a SEPARATE next10ns control directly to
the MC50 mailbox publication bit; it does not acquire the20ns data-return
period or a data multicycle. The exact source is controller `memory_safe` FF;
its destination is the mailbox `xdom_hold_view.safe` bit, whose update enable
is the CPU-aligned MC phase. Native actual setup>=10ns and minimum hold must
be proved for that registered source/control destination. There is no
unregistered combinatorial safe-offer producer. The inherited
`SAFE_OFFER_MARGIN=10` remains unqualified until an independent full warm
recurrence proves source update, mailbox sample, CPU commit, pending/quiesce
and mandatory refresh under worst alignment and cold abort. It must not be
blindly reused or increased based only on nominal clock ratios. MC50 ownership, reset,
quiesce, pending and epoch controls are separately enumerated; a packed view
never grants all its fields a multicycle. REINIT goes only to the controller;
its reset remains cold-only. No physical acceptance precedes initialized,
engine-ready, valid phase and reset release. Logical queue admission retains
its inherited preinit capacity contract.

### Candidate clock source and reset

The existing PLL already uses all five CycloneIV counters: c0 CPU25, c1
controller100, c2 device100/-3ns, c3 pixel25, c4 DAC25/180degrees. The bounded
board candidate uses the existing `CLOCK_50` primary input (PIN_Y2, period20ns)
on a dedicated global clock for MC50. It does not add a fabric divider, sixth
PLL counter, second PLL or video-clock reassignment. The primary reference
also feeds PLL inclk0. PLL NORMAL/compensateCLK0 and all five outputs stay
unchanged. [Intel's handbook](https://www.intel.com/programmable/technical-pdfs/653974.pdf)
identifies the five counters; the
[TimeQuest manual](https://cdrdv2-public.intel.com/655074/mnl_sdctmq.pdf)
explains derived PLL clocks. Neither establishes this candidate's actual
launch/capture phase, global routing, latency or uncertainty.

Both board asynchronous group statements, including the JTAG-owned replacement,
must include primary `clk_50` in the CPU/controller/device related group and
retain the independent pixel/DAC group. Never create an invented zero-phase
generated MC clock or cut CPU/MC/controller paths asynchronously.

Cold assertion clears phase/pulse/held state asynchronously; the MC queue,
operation and owner register classes remain synchronous reset. Phase validity
is learned from an actual registered slow toggle and blocks acceptance until
prediction is valid. The new phase/crossing candidate uses the shared CPU reset
as an explicit *unqualified candidate reset input*: its extension to raw
CLOCK_50 has not been accepted physically. Every asynchronous MC destination
must meet recovery/removal at the next primary edge, and synchronous reset and
warm-control destinations must meet setup/hold. A phase gate cannot repair a
recovery/removal violation. If direct shared release fails, report the exact
path/corner and reconcile a minimal MC-specific release policy before changing
reset architecture. Controller100 keeps its already specified shared release;
unrelated pixel release stays separately synchronized. Off-edge assertion,
PLL-lock-loss abort and release around coincident edges are independent DV
requirements, not substitutes for STA.

### CPU response-bank ownership

The cache crossing's existing 421 response bits (three valid bits, three
128-bit lines, two three-bit IDs and a 28-bit fill address) are registered on
CPU25. The 44 credit/status/PMON bits are also registered on CPU25, so CPU
consumers start from a CPU25 flop. Pending responses and events still
accumulate on MC50. Both banks retain `mem_last ||
functional_reset` enable, asynchronous cold-zero reset and their original
pre-edge D selection. There is no second response bank or transport stage.
The CPU response bank also uses asynchronous priority for the CPU-registered
functional reset. It therefore supplies immediate public zero after assertion
settles without a redundant combinational response mask. The 44 status bits
retain their cold-only asynchronous reset and immediate public reset mask.
At a common edge CPU consumers sample the old response while the response
bank publishes the next pending/live record; the MC clears pending and samples
old delivery. Publication and consumption keep their existing CPU-cycle latency.

`functional_reset` is a CPU-registered level held through an observed CPU edge:
the SoC supplies `functional_control_q`, and the direct crossing fixture ties
it low. During functional reset public response is zero through its existing
FF reset priority; public status/request/delivery retain their reset masks.
the response bank clears before registered reset deassertion becomes visible.
A short off-CPU pulse is not a valid functional-reset producer. Cold assertion
still aborts immediately, independently of clock edges.

MC50 pending/live payload -> CPU25 response capture, its enable/reset paths,
including all 421 functional-reset recovery/removal paths,
and CPU25 response-valid -> MC50 return-reservation feedback require default
related-clock setup and hold. Physical skew must not let newly published valid
clear a reservation at the same common edge: delivery uses the old response,
and arbitration cannot reuse that channel on the delivery edge. Returned data
may also affect request selectors; their MC destinations retain default related
timing. CPU25 response -> CPU25 cache/branch/TQ paths use the real CPU period.
Status/control and controller100-origin mixed selectors keep their own strict
next-edge budgets; no multicycle/false-path exception is added for either bank.

### Exact timing classes and go/no-go

| Source -> destination | Enabled sampling contract | Candidate setup/hold class |
| --- | --- | --- |
| CPU25 registered producer -> aligned MC50 enqueue | Same edge as TQ takes OLD advertised ready |Default related-edge setup/hold; no request multicycle |
| MC50 CPU-aligned held-view request selector -> CPU-aligned MC50 enqueue | Both update/sample only common CPU edges |Default related-edge setup/hold; no view multicycle |
| CPU25 response and status banks -> CPU25 consumer | Consume old publication at the common edge |40ns CPU-to-CPU; MC50 view logic -> CPU25 bank keeps default related-edge timing, no multicycle |
| MC50/owner request cone -> MC50 request register | Handoff at an MC edge |20ns MC50-to-MC50 |
| MC50 request register -> controller100 take and operation capture | Next ready controller edge after handoff |Default10ns from MC50 flops (sequence compare only); no multicycle |
| Controller100 MC-aligned response/status bits -> MC50 consumer | Consume old aligned publication |Default related-edge setup/hold; no response/status multicycle |
| Registered memory_safe, phase, reset, ownership, quiesce, pending, epoch and functional controls | Actual next destination edge |Default next-edge timing: MC50-only sources may have20ns; every controller100-origin/mixed cone remains10ns, including MC50 destinations; no multicycle/false path |
| Controller/IO register -> controller/IO register | Every100MHz edge |10ns, existing profile |
| SDRAM DQ/device paths | Existing100MHz next-beat relationship |Unchanged PAD[1.4,4.0] decomposition, no DQ hold relaxation |

The first decisive DV fixture combines real MC/crossing RTL with independently
observed25/50/100 clocks. Check pre-edge CPU take versus MC enqueue, MC take
versus physical controller take, a return immediately before/at/after MC
alignment, immutable accepted data, conservative credits, no duplicate or
missing event, held WRITE growth, read-owner and reset abort. Wrong-phase,
missed-return and premature acceptance negatives must fail the independent
checker. The controller pin-model focused test follows this abstract-boundary
check; real boot/warm/host/performance consumers are subsequent gates.

Structural go/no-go reconstructs the actual three-clock register-bit pairs,
source selectors, capture enables and every reset path. The archived MC100
3212-pair diagnostic cannot qualify MC50. Each unpacked element and each
memory port requires its own identity; an analyzer must reject a report that
silently retains only the last capture process for a shared declaration.
Constant loop expansion must prove its initializer, termination and step,
preserve branch selectors, and distinguish scoped function returns from
outer-loop exits. Dynamic indexed writes require their actual guarding
predicates; an out-of-range selector must not be silently discarded to
produce a passing inventory.
The native source list, including generated QSF entries, must resolve to the
exact candidate RTL, headers, vendor inputs and SDC recorded in its manifest.
Staged hashes alone do not establish which sources a frontend consumes.
Native timing must show actual
primary/PLL edge relationships and global MC routing, positive setup/hold and
recovery/removal at all corners, no unclassified pair, no new unconstrained
path and unchanged pin envelope. Full fit is separately delegated by the
firstmate against exact reviewed source/resources. A substantially larger
transport/state or arbitration redesign is a no-go for this bounded candidate
until firstmate reconciliation; simulation PASS is not physical GO.

## Historical MC100 architecture and study

The following sections preserve the previous100MHz target's derivation and
measured study identities. They do not override the controlling MC50 contract
above or claim50MHz gain/latency/clock qualification.

## Interface need

[AGENTS.md](../../../../AGENTS.md#non-negotiable-technical-choices) allows a
clock other than 25 MHz only for an explicit interface need. The need is the
SDRAM device interface:

- The IS42S16320D's latencies are fixed in nanoseconds. A 16-byte line is a
  fixed number of bus beats.
- In the historical 25 MHz x16 study base, a line read cost12 `clk_cpu` cycles in the controller:
  - 3 cycles of take, ACTIVATE and tRCD;
  - 1 cycle of CAS;
  - 8 cycles of x16 data beats.
- In that study base, MC queueing and the late return added3.5 cycles for a fetch and19.4 cycles
  for a D-fill (mean).
- Memory-bound CPI (`FE_MEM` + `DCACHE_MISS` + `STORE_QUOTA` + `XLATE_DWALK`)
  is 0.542 of 2.445 on the Fast tier. CPU-visible fetch and D-miss stalls
  spend 69-73% of their cycles in SDRAM service ([evidence](#evidence)).

Only that device-bound part, and the controller logic that sequences it, run
faster. The CPU and cache clock stays at 25 MHz, so the rule's purpose (no
clock pressure on the core as an optimization) is kept.

## Domains

| Domain | Clock | Contents |
| --- | --- | --- |
| `clk_cpu` | 25 MHz | CPU, MMU/TLB, I/D caches and TQs, `n2l_bus`, CLINT, PLIC, UART, PS/2, VGA registers, boot ROM, warm-reset supervisor, boot-DMA receiver |
| `clk_mem` | 100 MHz, exactly 4x `clk_cpu`, rising edges aligned | `n2l_mem_ctrl` (read queues, write buffer, forwarding, arbiter, late registers), `n2l_sdram_ctrl`, the SDRAM PHY (I/O-element registers), the fast side of the crossing, the boot-DMA SDRAM owner mux |
| `sdram_clk` (the `DRAM_CLK` pin) | 100 MHz, leading `clk_mem` (nominal -3 ns) | The two IS42S16320D parts |
| Pixel, DAC | 25 MHz | Unchanged, asynchronous to both |

- The domain boundary is the cache-to-MC interface, the
  [n2l_ram port contract](MAS.md#memory-queues-and-line-completion):
  - the fetch, data and fill line-read channels with their IDs, demand and
    promote sidebands;
  - the posted word and line writes;
  - the late responses with lines, IDs and fill address;
  - the credit levels `*_req_ready`, `wr_ready` and `wr_free`;
  - the status levels `writes_pending` and `drained`.
- The boot-DMA owner joins the MC in `clk_mem` at the same kind of boundary:
  its request record and response.
- The phase indicator, reset release and warm-reset control levels also cross,
  with the single-cycle timing specified below. No other signal crosses.

## Clocks and PLL

- `n2l_de2_115_pll` (Cyclone IV E `altpll`, 50 MHz board oscillator)
  generates:

  | Output | Frequency | Phase | Use |
  | --- | --- | --- | --- |
  | c0 | 25 MHz | 0 | `clk_cpu` |
  | c1 | 100 MHz | 0 | `clk_mem`: every rising edge of c0 is a rising edge of c1 |
  | c2 | 100 MHz | nominal -3000 ps | `DRAM_CLK` pin |
  | c3, c4 | 25 MHz | 0 / 180 degrees | Pixel and DAC clocks (unchanged) |

- The c2 shift is a picosecond `altpll` parameter quantized by the VCO. The
  value that closes the [I/O analysis](#sdc) is the specified value, and
  `n2l_pll_facts.py` pins it:
  - c1 = 4 x c0 with zero shift;
  - c2 = c1's frequency with the documented shift.
- c0 and c1 come from one VCO, so they are synchronous with a fixed edge
  relationship. TimeQuest analyzes every path between them. They are never
  in an asynchronous clock group.

## Crossing rules

The crossing is a synchronous 4:1 crossing. There are no synchronizers and no
asynchronous FIFOs. Review and the [DV plan](#dv-plan) check these structural
rules:

1. **Phase indicator.** One `clk_mem` signal, `mem_last`, is high in the
   fourth (last) `clk_mem` cycle of each `clk_cpu` period. It is derived from:
   - a `clk_cpu` toggle register, sampled at the next `clk_mem` edge (10 ns);
   - its `clk_mem` copy (the two differ only in the first fast cycle after a
     slow edge);
   - a 2-bit `clk_mem` counter restarted there.

   `mem_last` itself is a register, loaded one cycle ahead from that counter,
   with fan-out duplication, because it gates every slow-to-fast valid. No
   clock is used as data.
2. **Slow to fast.** Every request valid, posted-write enable and pulse from
   `clk_cpu` acts in `clk_mem` only when `mem_last` is high. The MC therefore
   accepts at most once per `clk_cpu` cycle, at the edge where the TQ side
   samples the outcome. The launch leaves of each payload, valid and selector cone are CPU
   registers or constants, or explicitly inventoried aligned fast hold-view
   bits. The latter update functionally only at the aligned slow edge and
   remain stable for the full slow period. Both TQ and MC consume the same
   pre-edge request and old published credit; no request mailbox period is
   added. Simulation-only host/halt and boot-fixture warm-command ports use an
   explicit virtual CPU producer: Python launches the complete fields at the
   defined settled phase just after a CPU rising edge and holds them for a full
   CPU period. These external AST leaves remain labelled virtual; they are not
   physical register endpoints for SDC. Asynchronous cold-abort seeding is a
   separate exception. Raw fast state is forbidden in these cones.
3. **Fast to slow, responses.** Pending/live `fetch/data/fill_late` with
   line, ID and fill address publish into the CPU-clocked response bank at the
   same aligned edge (PRE `mem_last`). CPU consumers see the old record at
   publication and consume the new record one CPU edge later. Boot-DMA and
   reinit responses retain their separately owned aligned fast hold registers;
   their clock ownership does not change with the cache response bank.
   [CPU response-bank ownership](#cpu-response-bank-ownership) defines actual
   register clocks and default timing; aligned enables alone grant no exception.

   A second pulse on one channel before delivery is an error, checked by an
   assertion. One-operation SDRAM sequencing does not bound full-line
   write-buffer forwarding in the MC. Every response producer reserves its
   channel's return capacity before an irreversible read presentation, grant
   or forwarded queue removal. Device reads and forwarding share that
   reservation. It remains occupied through registered late staging, the
   pending accumulator and the undelivered aligned hold until CPU delivery.
   Clearing the accumulator or transferring it to the hold does not release
   capacity. Old-value sampling conservatively forbids reuse on the delivery
   edge itself; the next fast cycle may reuse it. A busy read return channel
   does not block writes or another independently available channel. A
   presented stalled SDRAM request retains its operation kind, address and ID.
   Before a WRITE handshake, legally accepted same-line posted merges may grow
   the live WB-head mask and replace their selected bytes. At controller
   acceptance the exact pre-edge payload is captured and becomes immutable.
   A simultaneous accept/post excludes the popped entry from merge search,
   leaving the new update queued separately. Held READ identity and captured
   write/read-response state remain immutable; no snapshot stage is added.
4. **Fast to slow, credits and levels.** `*_req_ready`, `wr_ready`, `wr_free`,
   `writes_pending`, `drained`, `idle` and `initialized` are presented from
   `clk_mem` registers that load only at the aligned edge.
   - Every credit is computed conservatively for the one-slow-cycle staleness
     of its registered view. A credit may assume the slot that the current
     slow cycle's request could consume. This is the existing `wr_ready` rule
     ("takes a write next cycle and the one after"), extended to the read
     queues.
   - Credits may only be released between aligned edges, never taken: takes
     are slow-qualified, and frees are fast.
5. **PMON events.** The MC's event vector is OR-accumulated over the four
   fast cycles of a slow cycle and registered at the aligned edge. Two pulses
   of one event in one slow cycle count once. PMON accepts this; the
   simulation monitors keep exact counts.
6. **Forbidden:**
   - a combinational path from a `clk_mem` register into `clk_cpu` logic, or
     from `clk_cpu` logic into a `clk_mem` register that is not qualified by
     `mem_last`, except the separately timed next-edge controls below;
   - a `clk_cpu` signal used in `clk_mem` without a registered source;
   - clock gating or fabric-derived clocks;
   - a two-flop synchronizer or async FIFO across this boundary. They are not
     needed, and they would add 2-3 fast cycles each way; the `x4`
     sensitivity in the evidence bounds that cost.

The phase toggle and counter, reset release, and the registered warm-reset
levels `quiesce` and `commit_pending` are next-edge controls. They are not
`mem_last`-qualified: their slow-to-fast paths retain the 10 ns check, with
no multicycle exception. These controls are the explicit exceptions to
rule 6; request and payload registers still obey rule 2.

## Reset sequencing

- `rst` is the PLL-locked button reset from `n2l_reset_sync`, as today.
  It asserts asynchronously and releases synchronously at a `clk_cpu` edge.
  Both domains see assertion immediately; it does not change only at aligned
  edges during assertion.
- `clk_mem` uses the same synchronizer output. Release is timed as a
  next-edge recovery path at 10 ns, without a slow-to-fast multicycle.
  No second synchronizer is needed between the PLL-related clocks.
- The phase-indicator toggle and counter reset with it. `mem_last` is valid
  from the first slow edge after release.
- SDRAM power-up, the initialization chain, refresh and warm REINIT run
  entirely in `clk_mem`.
- The [warm-reset](../reset/MAS.md) supervisor stays in `clk_cpu`:
  - `reset_commit` is slow-to-fast qualified;
  - `quiesce` and `commit_pending` are registered next-edge levels, timed
    at 10 ns without `mem_last` qualification;
  - `memory_safe` and `engine_ready` are registered levels;
  - `reinit_done` is a held pulse.
- The registered recurrences hold in `clk_mem` cycles for the engine. The
  offer margin becomes `age + 2 + 2 * 4 < R`, which covers the offer's
  registered view and the commit's slow-cycle qualification.
- The drain and safe bounds (`WARM_T_*`, `WARM_N_REFRESH`) are recomputed from
  `clk_mem` timing divided by 4, rounded up, and the reset DV plan reruns
  with them.

## Device timing

- `n2l_sdram_pkg` keeps one cycle-count profile, derived as `ceil(t / 10 ns)`
  from the IS42S16320D -7 bounds.
- The bounds below are the conservative values the study used. The SDRAM
  implementation issue confirms them against the datasheet.

| Parameter | Device bound | 25 MHz today | 100 MHz target |
| --- | --- | --- | --- |
| CL | 2 (-7 at tCK >= 10 ns) | 2 | 2 |
| tRCD | 15 ns (-7); 20 ns conservative profile | 2 | 2 |
| tRP | 15 ns (-7); 20 ns conservative profile | 2 | 2 |
| tRC (ACT/REF to ACT/REF) | 60 ns (-7); 70 ns conservative profile | 3 | 7 |
| tRAS | 37 ns (-7) | met by the sequence | met: READ at ACT + 2, PRECHARGE at READ + 4 = ACT + 6 |
| tWR | 14 ns (-7); 2 tCK conservative profile | 2 | 2 |
| tMRD | 2 tCK | 2 | 2 |
| Burst | 16-byte line | BL4 x32 (#239) | BL4 x32 |
| Power-up wait | 200 us | 5000 | 20000 |
| Refresh interval / deadline | 8192 rows / 64 ms (7.8125 us) | 160 / 195 | 640 / 781 |
| Early-refresh margin | | 32 | 128 |

- The sequencer phase count widens to 16 bits and the refresh age to 11 bits.
- The registered read timeline separates physical launch from acceptance and
  input capture from line transfer. The provisional study labels assumed
  take-relative READ3, which gives IO6..9 and line7..10 with CL+1. The product's
  next-state output register actually launches ACT on the qualified controller
  take edge and READ two fast edges later. From that actual take, IO captures
  are5..8 and line transfers6..9. These labels describe different origins;
  they do not authorize an earlier physical capture.
  With physical READ launch C0, the device accepts at +7 ns and IO capture
  remains +30/+40/+50/+60 ns, followed by line transfer at +40/+50/+60/+70 ns.
  The former response9/four-CPU-cycle claim is superseded by actual registered
  response and hold sampling in the [owning MAS timeline](MAS.md#100-mhz-controller-side-crossing).
  A no-refresh pin trace proves five CPU cycles from the slow mailbox
  acceptance to its held response delivery in step(b), where MC remains slow.
  Historical study latency and IPC retain their original source identities.
- A write gives ACT 1, WRITE 3, beats 3..6 and PRECHARGE 8, with the next ACT
  at 10.

## 32-bit bus

- Both IS42S16320D parts and all four DQM lanes are used by #239
  ([board facts](../fpga/DE2-115.md#board-facts)).
- With 32 bits, a line is BL4. The mode register's BL field becomes 4
  (`13'h022`). `DQM[3:0]` are per beat, from the line mask (beat b covers
  bytes 4b..4b+3).
- The map stays 64 MB; 128 MB exposure is a separate decision. The column
  becomes word-addressed: bank `[25:24]`, row `[23:12]` (A12=0), column `[11:2]`,
  preserving the implemented #239 placement rather than the provisional split. The closed-row policy makes the mapping
  timing-neutral.
- The DV model keeps halfword storage behind the x32 beat, so the image and
  snapshot backdoor is unchanged.
- The boot-DMA writer and the stored-image verification issue line operations
  only. They are width-independent above the controller, and their status
  wait counters (`write_wait_cycles`, `scan_cycles`) stay in 12.5 MHz units
  ([platform HAS](HAS.md)).

## I/O timing

- Today's capture does not scale. DQ is sampled by the controller edge half a
  period after the 180-degree device clock edge. n2d measured that path on
  the same DE2-115 pins and SDC budget
  ([n2d timing baseline](../../nand2doom/fpga/MAS.md#timing-baseline-and-50-mhz-analysis),
  #310):
  - DQ lands 12.3-14.4 ns after launch;
  - that limits the system to about 35-40 MHz.
- The target uses the board's standard 100 MHz scheme:
  - **Device clock:** c2 at 100 MHz, leading `clk_mem` by the TimeQuest-chosen
    shift (nominal -3 ns). The command launched by a `clk_mem` edge reaches
    the device before the device's next edge, about 7 ns later.
  - **Outputs:** commands, address, BA, DQM and write data leave from
    I/O-element output registers (`FAST_OUTPUT_REGISTER`, and
    `FAST_OUTPUT_ENABLE_REGISTER` for DQ). They are loaded from next-state
    decode, so no cycle is added.
  - **Read capture:** I/O-element input registers (`FAST_INPUT_REGISTER`)
    latch beat k at the `clk_mem` edge 13 ns after the device edge that
    launched it. The latched beat moves into the line register on the next
    edge, which is the +1 cycle of the target's timeline.
  - The read capture offset is therefore CL + 1 `clk_mem` cycles after the
    READ command. The simulation pin model and the
    [physically timed capture targets](DV.md#physically-timed-board-clock-capture-boundary)
    place the device edge 3 ns ahead of `clk_mem` to match.
- Capture at +30 ns also needs the **next beat's minimum hold**. The -7
  datasheet gives tAC max 5.4 ns (the 6 ns access budget is conservative)
  and tOH min 2.7 ns. Beat one launches at +27 ns. With the documented
  external minimum 1.7 ns and outward pad-to-D minimum 1.4 ns, its earliest
  transition is+30.1 ns. External maximum 7 ns plus pad maximum 4 ns gives
  latest beat-zero arrival+28 ns. These bounds cover fitted `09de996` pad-to-D
  extrema [1.453,3.594] ns; the former assumed [2,5] ns budget is superseded.
  Terminal FF and clock/skew/uncertainty terms remain separate, as derived in
  the [owning MAS](MAS.md#sdram-device-clock-and-read-capture): conservative
  setup/hold margins 0.740/0.400 ns; actual unrelaxed DQ hold minimum +0.457 ns.
  Future fits must establish these bounds and retain v9's next-beat+3 ns
  hold relationship, with no DQ hold multicycle. See the
  [ISSI datasheet](https://www.issi.com/WW/pdf/42-45R-S_86400D-16320D-32160D.pdf).
- A board bench check repeats the #222 stored-image digest verification
  before the target is accepted.
- **Common contract:** the I/O scheme (phase-shifted device clock, I/O
  registers, full-cycle capture) is project-neutral. n2d's 50 MHz work
  ([#77](https://github.com/amichai-bd/nand2anything/issues/77), item 1) needs
  the same board contract on the same pins. It is the candidate for a
  `src/common/` SDRAM PHY once a second consumer exists.

## Timing closure: what must close at 10 ns

| Path class | Budget | Requirement |
| --- | --- | --- |
| `clk_mem` register to register | 10 ns | Every MC and SDRAM-controller path, with the five MC changes below |
| SDRAM sequencer next-state and command decode into I/O output registers | 10 ns | Commands decoded from next state; the 128-to-32-bit write-beat mux selected by a registered beat index |
| I/O input register to line register | 10 ns | Beat placement by a registered beat index (a 4-way demultiplexer) |
| `clk_cpu` to `clk_mem` (TQ request registers into the MC's queue inputs) | 40 ns (multicycle) | Valid only through `mem_last` qualification; payload registered in `clk_cpu` |
| Phase toggle/counter, reset release, `quiesce` and `commit_pending` | 10 ns (single-cycle; recovery for reset release) | Registered next-edge controls, excluded from request multicycles |
| `clk_mem` hold and credit registers to `clk_cpu` | 40 ns (multicycle) | Registers that load only in the `mem_last` cycle; the TQ-side logic may use them directly |
| `DRAM_*` outputs to the device | Device edge 7 ns after launch | I/O output registers; SDC output budget (-max 2.5 / -min -1.8 ns) |
| `DRAM_DQ` to the I/O input register | 13 ns (launch at -3 ns, latch one cycle after the next edge) | SDC input budget (-max 7.0 / -min 1.7 ns) |

Nothing in `clk_cpu` changes budget: the CPU, caches and TQs keep 40 ns.

The MC as it is today does not close at 10 ns. Its accept cone is about 14.6 ns:

- the write-buffer count and the queue counts;
- the rotating class scan;
- the SDRAM request and accept;
- the take, which compacts the read queue.

It closes at 10 ns with five local changes, measured in the study compile below:

1. **Registered queue removal.** A read-queue take is applied one cycle after
   the grant. The taken candidate is hidden for that cycle; the MC is busy
   with that operation anyway.
2. **Registered candidate.** Each read queue selects its candidate (the
   demand-versus-store choice) from its next state and registers it. This
   adds no latency.
3. **Registered arbitration.** The rotating class scan is registered and
   re-validated each cycle against the current pending classes. It costs one
   `clk_mem` cycle from a newly pending class to its grant: -0.1% Fast IPC
   (`D100_io_p1`). A second pipeline stage would cost 1.7 points
   (`D100_io_p2`), so the MC's pipelining budget is exactly one cycle.
4. **Registered forwarding.** The write-buffer full-line forward check (four
   28-bit tag compares) is registered. It is re-validated by the registered
   address and the entry's live, full state. A forward missed in its first
   cycle falls back to a device read, whose response the write buffer
   merges.
5. **Registered phase indicator.** `mem_last` is a register predicted one
   cycle ahead, with fan-out duplication. It gates every slow-to-fast valid.

### Study compile (Quartus 25.1 Std, EP4CE115F29C7)

- The standalone project `n2l_study312_top` (branch `312-study-sdram-mc-clock`,
  `src/nand2linux/fpga/study312/`) contains:
  - the MC and the SDRAM controller in `clk_mem`;
  - the 4:1 crossing with the aligned-edge view registers;
  - `clk_cpu` registers standing in for the TQ side, as virtual pins;
  - every DRAM pin at its DE2-115 location (`DRAM_DQ[31:16]` from the
    Terasic pin table);
  - this page's SDC.
- It ran synthesis, fit and STA only, on WSL, at fitter seed 1, with the
  product's `AGGRESSIVE PERFORMANCE` mode.
- The PLL achieved c1 100 MHz at 0 ps and c2 100 MHz at **-3000 ps**
  (-108 degrees, 250 ps steps).

Worst setup slack (ns) at Slow 1200 mV 85 C, per fix step:

| Step | `clk_mem` (Fmax) | SDRAM I/O | `clk_cpu` | LEs |
| --- | --- | --- | --- | --- |
| v1: as-is MC and controller; command/address I/O registers; unregistered fast-to-slow paths | -4.751 (67.8 MHz) | -2.677 | -1.534 | 4,811 |
| v2: + change 1; DQ out/OE/in I/O registers; aligned-edge views | -1.680 (85.6 MHz) | see note | +37.4 | 5,433 |
| v3: + change 3 | -0.722 (93.3 MHz) | see note | +37.0 | 5,706 |
| v4: + change 2 | -0.696 (93.5 MHz) | see note | +37.3 | 5,485 |
| v5: + change 4 | -0.033 (99.7 MHz) | see note | +38.0 | 5,589 |
| v6: + change 5 | +0.319 (103.3 MHz) | see note | +37.7 | 5,594 |
| v8: all DE2-115 pins placed, before SDC corrections | +0.405 (104.2 MHz) | +1.562 | +37.8 | 5,595 |
| **v9: corrected DQ hold and scoped request multicycles** | **+0.097 (100.98 MHz)** | **+1.575** | **+36.963** | **5,686** |

Note: until the final step, `DRAM_DQ[31:16]` had no location in the study
project. One fitter-placed upper-DQ pin per fit missed by about 0.33 ns; every
board-assigned pin passed at +1.56 ns or better.

The v8 constraints incorrectly relaxed DQ hold and all slow-to-fast controls.
Only v9 is the final feasibility result: it removes the DQ hold multicycle
and scopes request multicycles to the qualified source registers.

Final result (v9), worst slack (ns) per path class and corner:

| Path class | Slow 85 C setup / hold | Slow 0 C setup / hold | Fast 0 C setup / hold |
| --- | --- | --- | --- |
| `clk_mem` clock setup / register hold (setup includes DQ input) | +0.097 / +0.383 | +0.866 / +0.336 | +2.894 / +0.173 |
| SDRAM outputs (to `sdram_clk`) | +1.575 / +3.065 | +1.941 / +2.796 | +2.853 / +2.159 |
| DQ read capture (from `sdram_clk`, -3000 ps) | +1.202 / +2.052 | +1.719 / +1.633 | +2.894 / +0.445 |
| `clk_cpu` to `clk_mem` (qualified requests at 40 ns; next-edge controls at 10 ns) | +1.240 / +0.613 | +1.971 / +0.579 | +5.490 / +0.242 |
| `clk_mem` views to `clk_cpu` (40 ns multicycle) | +36.963 / +0.446 | +37.187 / +0.411 | +38.334 / +0.165 |

- Resources (v9): 5,686 LEs and 3,426 registers (5% of the EP4CE115), 0 M9K.
  The compile takes about 2 minutes.
- **Optimization options.** The result is identical with and without
  explicit physical-synthesis assignments (Quartus `PHYSICAL_SYNTHESIS_*`). The
  target needs only the `AGGRESSIVE PERFORMANCE` mode that
  `n2l_de2_115.qsf` already sets design-wide. So it adds no compile-time cost
  and no new optimization effect on the core's 25 MHz paths.

### Remaining risk and fallback

- **Feasibility.** 100 MHz remains feasible in this standalone study: every
  corrected setup and hold check is positive. This is not full-design or
  physical acceptance.
- **Margin.** The +0.097 ns Slow 85 C margin (under 1%) was reached in a standalone
  project. In the full design, placement contention with the core, caches and
  VGA may consume this thin margin. The 50 MHz C_io fallback stays available. The MC implementation issue closes it in the full
  compile; additional local pipelining is limited by the one-cycle budget
  above.
- **Fallback.** Configuration C_io is the MC and controller at 50 MHz with
  the same I/O scheme. The as-is MC closes there (Fmax 67.8 MHz).
  - It gives +17.7% Fast IPC with an ideal crossing.
  - With registered crossing views it falls between that and +15.0% (C_x4).
  - The implementable 100 MHz target gives +20.3% on the same base.
- **Bench proof.** The `DRAM_CLK` phase and the I/O budget are proven by
  TimeQuest here, and by the bench stored-image digest check in the PHY
  implementation issue. Simulation does not prove them.

## SDC

```text
create_clock -name clk_50 -period 20.000 [get_ports {CLOCK_50}]
derive_pll_clocks
derive_clock_uncertainty
create_generated_clock -name sdram_clk -source [get_pins {*pll1|clk[2]}] [get_ports {DRAM_CLK}]
# IS42S16320D -7 budget of n2l_de2_115.sdc, against the shifted device clock
set_output_delay -clock sdram_clk -max 2.5  [DRAM outputs]
set_output_delay -clock sdram_clk -min -1.8 [DRAM outputs]
set_input_delay  -clock sdram_clk -max 7.0  [get_ports {DRAM_DQ[*]}]
set_input_delay  -clock sdram_clk -min 1.7  [get_ports {DRAM_DQ[*]}]
# Read capture one full cycle after the next clk_mem edge
set captures [get_registers {*u_n2l_sdram_ctrl*g_fast_io*dq_input_q*}]
set_multicycle_path -setup -end 2 -from [get_clocks sdram_clk] -to $captures
# No DQ hold multicycle: DQ changes every 10 ns. Check against the next
# beat (+7 ns launch, +10 ns capture): the true +3 ns hold relationship.
# Step(c): each collection below names inventoried REAL source/destination
# register bits. These symbols are schematic; the owning board SDC must bind
# each pair, reject missing live endpoints, and reconcile optimized constants.
# Qualified CPU launch -> aligned-qualified fast capture, or separately proved
# aligned fast-held launch -> aligned-qualified fast capture:
set_multicycle_path -setup -end 4 -from $pair_source_bits -to $pair_destination_bits
set_multicycle_path -hold  -end 3 -from $pair_source_bits -to $pair_destination_bits
# Aligned held response/credit launch -> its inventoried CPU consumer bits:
set_multicycle_path -setup -start 4 -from $held_source_bits -to $cpu_destination_bits
set_multicycle_path -hold  -start 3 -from $held_source_bits -to $cpu_destination_bits
# Reset release, recovery/removal, quiesce, pending, epoch, ownership and phase
# controls keep their next 10 ns edge; no source/destination clock wildcard.
```

- `clk_cpu`, `clk_mem` and `sdram_clk` form one synchronous group. The pixel
  and DAC clocks stay asynchronous to it.
- Step(c) maps the cache-to-MC producer cones and the separate boot-DMA
  mailbox to actual register pairs. The step(b) controller-mailbox collection
  cannot stand in for that inventory after moving the boundary. Every selector,
  decode and valid dependency is included; next-edge controls are excluded
  from request exceptions and retain their single-cycle checks.
- An aligned hold-view bit that feeds an aligned-qualified fast destination
  through a request selector is a separate related-clock register-pair class.
  Its launch and capture enables and old-value semantics must be proved before
  applying setup/end4 and hold/end3 to those exact source/destination bits.
  No clock wildcard or whole packed-view exception is permitted. Other paths
  from that source retain their own timing; reset, quiesce, pending, epoch,
  ownership and phase next-edge controls retain 10 ns.
- Fast-to-slow exceptions name exact aligned response/credit source bits and
  their actual CPU consumer bits. Packed held-view ownership, reset and drain
  controls do not inherit that exception. Every other path keeps its own
  next-edge contract; sharing a source register does not share an exception.
- Release criteria, at all three corners:
  - zero negative setup and hold slack for `clk_cpu`, `clk_mem` and
    `sdram_clk`;
  - zero negative slack on the clock-transfer report;
  - no new unconstrained paths.

## DV plan

| Check | Method |
| --- | --- |
| Integer-ratio clocking under Verilator | The fixture generates `clk_cpu` and an edge-aligned `clk_mem` (half period 5 ns, initial phase chosen so rising edges coincide). All registers use non-blocking semantics, so coincident edges sample pre-edge values as in hardware. |
| Neutral harness | At ratio 1 with today's profile, the composition is bit-identical to the single-clock SoC on the Fast tier: every phase's cycles and every histogram. |
| Crossing protocol assertions | One `mem_last`-qualified acceptance per slow cycle per channel; no hold overrun; hold payload stable while pending; credit views never grant a slot the fast side cannot take; no response without an accepted request |
| Structural CDC rules | Not provable by Verilator: Verilator shows behavior at an ideal edge relationship only. Covered by a lint/netlist script that lists every `clk_mem`/`clk_cpu` register pair and fails on a crossing whose source is not a hold/credit register or whose destination is not `mem_last`-qualified, except an explicitly listed next-edge control (phase toggle/counter, reset release, `quiesce`, `commit_pending`). The script verifies those controls have registered sources and no multicycle exception; reset release keeps its recovery check. It checks the SDC request-source collection against the qualified paths. Also covered by the TimeQuest clock-transfer and unconstrained-path reports, and by Quartus reporting no asynchronous transfer between the two clocks. |
| Controller | The `n2l_sdram_ctrl` spacing assertions at the 10 ns profile; the pin model's protocol checks with clock-scaled power-up and refresh and an independent ns-derived tRC bound; G3 directed tests at BL4 with all four byte lanes; the read capture at CL + 1 with the device edge 3 ns ahead |
| Refresh | Deadline assertion at 781 `clk_mem` cycles; refresh never starved by back-to-back operations |
| Warm reset | The reset DV plan's REINIT, safe-offer and injected-stall tests with the 4:1 crossing |
| Boot path | Boot-DMA load and stored-image verification at x32 through the crossing |
| Performance | Fast tier against the single-domain base; Standard for each implementation step. The perf monitor counts SDRAM pins on `clk_mem`; MC events remain on `clk_cpu` in step(b), as do latency histograms. |
| Board | TimeQuest closure at the release criteria, then the stored-image digest and the Linux shell boot on the DE2-115 |

## Evidence

Simulation evidence comes from the Verilator prototype (study branches
`312-study-sdram-mc-clock` and `312-study-sdram-mc-clock-main`). It uses the
[performance regression](../perf/HAS.md) at seed 221 over the #221 calibration
snapshots, weighted like `n2l_perf.py`. At default parameters the prototype is
bit-identical to `main` on both bases. The [study page](../perf/studies/312.md)
holds every configuration, the attribution tables and the run identities.

| Tier, base | Base IPC | Target (ideal crossing) | Implementable target |
| --- | --- | --- | --- |
| Fast, main `4bb8734` | 0.4090 | 0.4991 (+22.0%) | 0.4920 (+20.3%) |
| Fast, main + #307 `3817727` | 0.4312 | 0.5310 (+23.1%) | 0.5260 (+22.0%) |
| Standard, main `4bb8734` | 0.4093 | 0.5009 (+22.4%) | not run |

- The implementable target has the aligned-edge response views and the
  one-cycle MC arbitration stage.
- Mean fetch and fill line latency fall from 15.6 and 31.5 `clk_cpu` cycles
  (38.7 for fills on main + #307) to 3.1 (ideal) and 4.1 (implementable).

## Implementation issues

Created when #312 merges, each one bounded outcome:

1. **(a) [#239](https://github.com/amichai-bd/nand2anything/issues/239) 32-bit SDRAM bus at 25 MHz.** x32 controller and pin model, DQM[3:0], BL4, the address split, board pins, boot path. Measured alone (configuration A): +8.0% Fast IPC.
2. **(b) [#361](https://github.com/amichai-bd/nand2anything/issues/361) 100 MHz SDRAM controller and PHY.**
   - PLL c1/c2;
   - phase-shifted `DRAM_CLK` and I/O registers;
   - the 10 ns profile and wider counters;
   - the controller-side crossing at the MC interface (the MC stays at 25 MHz in this step);
   - SDC, `n2l_pll_facts.py`, warm-reset re-derivation;
   - Quartus closure and the bench capture check.

   Measured as S100_io: +17.7% Fast IPC with an ideal crossing.
3. **(c) [#362](https://github.com/amichai-bd/nand2anything/issues/362) MC50 with controller/IO100.**
   - move `n2l_mem_ctrl` and the boot owner mux into primary-clock MC50,
     preserving controller/IO100 and qualifying both related2:1 boundaries;
   - move the crossing to the cache-to-MC boundary with the registered holds and credits above;
   - the five MC timing changes of [Timing closure](#timing-closure-what-must-close-at-10-ns);
   - bounded [MC50 feasibility](#mc50-feasibility), then exact-source full
     closure and board acceptance. The historical MC+controller50 fallback is
     a different configuration and is not this target.

   Historical MC100 was measured as D100_io_real: +20.3% Fast IPC on
   `4bb8734`, +22.0% on main + #307. MC50/controller100 is not yet measured.
4. **(d) Cheap memory wins independent of the clock ([#236](https://github.com/amichai-bd/nand2anything/issues/236)).**
   - open-row: 55% of ACTIVATEs reopen the bank's previous row;
   - requested-word-first.

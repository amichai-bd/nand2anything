# Reset decomposition requirements

The controlling #362 target is CPU/cache/TQ25, MC/owner50 and controller/IO100.
The [MC50 feasibility contract](../platform/memory-clock-domain.md#mc50-feasibility)
separately qualifies the primary-reference MC clock/reset and both boundaries;
MC100 development evidence does not establish this target.
An always-running supervisor, outside its own functional reset, accepts one
validated register transaction, blocks new requests, waits for the agreed memory
safe boundary, asserts functional reset, then synchronously releases each domain
and waits for memory initialization. It only admits a new request after complete
boot readiness. A finite quiesce or initialization timeout enters a sticky fault;
release/retry requires an explicit recovery contract, not an implicit loop.

The integrated RTL sequencer and MMIO decoder implement the candidate below.
The independent model treats safe/reset-released/memory-ready as observable
inputs; these remain obligations to prove on the composed controller. Source
integration does not establish RTL execution, finite drain bounds or physical
acceptance; those are separate gates.

## Registered refresh-boundary model contract

[RefreshBoundaryModel](../../../../src/nand2linux/dv/reset/refresh_boundary_model.py)
is a companion requirements model, not reset RTL. It starts only after the
unproven upstream drain has established SAFE_HOLD and stops at REINIT entry.
The existing lifecycle/epoch model is unchanged. This contract supplies neither
`host_inflight` nor `epoch_blocked`, a reinitialization implementation, or a
whole-SoC timeout bound.

All quantities below are values visible during cycle `t`; right-hand sides use
pre-edge values. Let `R = REFRESH_DEADLINE - (tRC + 2)`. An offer is permission
for the specified registered handshake, not a claim that the engine is currently
in the same state that generated that offer.

| Registered value | Update at the next edge |
| --- | --- |
| `memory_safe(t+1)` | `phase(t)==SAFE_HOLD && commit_pending(t) && age(t)+2<R && !consumed(t) && !reset_commit(t)` |
| `reset_commit(t+1)` | `memory_safe(t) && commit_pending(t) && !consumed(t) && !reset_commit(t)` |
| `age(t+1)` | Zero on a REFRESH command; otherwise advances while modelling SAFE_HOLD/WAIT, including every refresh wait cycle. |

SAFE_HOLD priority is a legal registered commit, mandatory refresh at `age>=R`,
optional refresh at `age>=REFRESH_INTERVAL && !commit_pending`, otherwise hold.
The engine consumes commit once, only in SAFE_HOLD below the mandatory-refresh
threshold, and enters REINIT. A commit in WAIT/REINIT or overlapping mandatory
refresh is a protocol error, never queued or silently tolerated.

The sampled pending term in **both** equations is essential. Optional refresh
with pending low must not register a safe offer that a newly asserted pending
could consume in WAIT. Dropping pending before supervisor acceptance withdraws
the offer; reassertion requires a fresh pending-qualified sample after any wait.
After `reset_commit` has been registered, dropping pending does **not** cancel
that one engine edge. It cannot re-enable optional refresh ahead of the accepted
commit. This is an irrevocable handshake acceptance boundary, not a resolved
bus-store retirement or whole-system failure/cancellation contract.

With pending held, last safe evaluated age is `R-3`: the offer appears at age
`R-2`, commit appears at age `R-1`, and REINIT follows. First unsafe evaluated
age is `R-2`. Mandatory refresh clears age at its command edge, not again when
the wait finishes; SAFE_HOLD resumes with age `tRC`, and a new offer can appear
one edge later. The 25MHz simulation and existing 12.5MHz board timing profiles
are tested separately; neither changes clock selection or grants a reset.

## Warm-reset supervisor block

[`n2l_warm_reset`](../../../../src/nand2linux/rtl/other/n2l_warm_reset.sv)
refines the sequencer above into six registered phases. Every output is a
pure function of the registered phase; the sequence is in the SoC clock
domain and the cold-reset domain only. `rst_warm` is a synchronous level; the
integration owner passes it through one `n2l_reset_sync`/`n2a_reset_sync`
per unrelated consumer clock (SoC, pixel) and never into the PLL or reference
reset. CPU25 and memory100 are the specific related-clock exception owned by
the [memory-domain reset contract](../platform/memory-clock-domain.md#reset-sequencing)
and [board clock table](../fpga/DE2-115.md#board-facts): they share the
CPU-synchronized cold reset, with no second CPU-to-memory synchronizer.
Every memory cold-release recovery/removal path and registered CPU warm,
quiesce, pending, epoch and functional-reset setup/hold path retains its next
10 ns edge check. MC/queue/owner-mux registers retain synchronous reset;
crossing/phase/controller/IO registers retain asynchronous cold abort.
The existing CPU25 cache-crossing response bank is the narrow functional-reset
exception: its 421 FFs asynchronously clear on the registered functional level,
which remains asserted through an observed CPU edge. This preserves immediate
public zero and ordinary publication latency. All new warm recovery/removal
paths and old-response CPU-to-MC hold paths remain explicitly timed; the 44
MC status bits and MC queue/owner reset classes are unchanged.
The controller and IO receive cold reset only and warm REINIT. Boot ownership
returns through an aligned stable view before CPU reset release; the DMA
crossing and owner mux cannot be held in reset by CPU boot hold.

| Phase | STATUS[3:0] | Entered by | Exits | Outputs high |
| --- | --- | --- | --- | --- |
| READY | 0 | cold reset, RELEASE_WAIT with `cold_ready` | accepted REQUEST | none (`STATUS[6]` = `cold_ready`) |
| QUIESCE | 1 | acceptance | `producers_stopped`; bound `QUIESCE_BOUND_CYCLES` | `quiesce_req` |
| SAFE_WAIT | 2 | drain complete | registered `reset_commit`; bound `SAFE_BOUND_CYCLES` | `quiesce_req`, `mem_quiesce`, `commit_pending` (low in the commit cycle) |
| RESET_HOLD | 3 | commit visible | `>= RESET_PULSE_CYCLES` cycles and `reinit_done` seen; bound `REINIT_BOUND_CYCLES` | `quiesce_req`, `rst_warm`, `epoch_blocked` |
| RELEASE_WAIT | 4 | pulse and REINIT done | `cold_ready`; bound `READY_BOUND_CYCLES` | `quiesce_req`, `epoch_blocked` (producers stay stopped and the old epoch quarantined until readiness) |
| FAULT | 15 | any bound expiry | cold reset only | `quiesce_req`, `warm_failed`; `mem_quiesce`/`rst_warm` hold the level they had at expiry; `epoch_blocked` held only for a fault at or after the commit |

STATUS: `[3:0]` phase, `[4]` busy, `[5]` fault, `[6]` a request would be
accepted now, `[7]` `rst_warm` level, `[31:8]` zero.

Timing (`t` is the cycle whose inputs are sampled): the accepted write is in
Q103H with `ready_Q103H` in cycle `t`; QUIESCE and `quiesce_req` are visible
from `t+1` while the bus DONE reply of that write is in Q104H, so the reply
is neither delayed nor suppressed. `reset_commit(t+1) = memory_safe(t) &&
commit_pending(t) && !reset_commit(t)`: exactly the supervisor equation of the
refresh-boundary contract, so the commit is a one-cycle pulse that follows a
sampled, pending-qualified offer. RESET_HOLD and `rst_warm` begin the cycle
after the commit cycle, so `rst_warm` never overlaps `reset_commit`. The cycle
in which RELEASE_WAIT samples `cold_ready` still reports STATUS[6] = 0 and
refuses a request; READY and acceptance begin the following cycle (a
one-cycle bubble).

Bound rule: an exit condition sampled in the BOUND-th cycle of a phase still
exits; without it the phase enters FAULT at that edge. In SAFE_WAIT the exit
condition is the registered commit, so an offer must be sampled by cycle
BOUND-1; an offer first sampled in the BOUND-th cycle faults and is never
committed late. Expiry latches FAULT (sticky), keeps `quiesce_req` asserted,
never asserts `reset_commit` and never retries; the cold reset is the only
recovery. `RESET_PULSE_CYCLES` must be at least 2 (two-stage synchroniser),
`REINIT_BOUND_CYCLES` at least the pulse, and `SAFE_BOUND_CYCLES` at least 3:
against the registered engine recurrence (`commit_pending(t)` ->
`memory_safe(t+1)` -> `reset_commit(t+2)`) the commit is first visible in the
third SAFE_WAIT cycle, so bound 1 can never commit and bound 2 always faults
(elaboration checks).

### Bounds

Every bound is a parameter; the module defaults (2048 / 256 / 16 / 8192 / 8192)
only let the block elaborate standalone and the DV fixture uses 8 / 8 / 4 /
16 / 16. `n2l_soc` derives the composed values as `localparam`s from the
pinned constants and its refresh/capture parameters. The supervisor remains in CPU cycles. MC and controller fast work is rounded
up to CPU cycles,
with registered crossing and handoff allowance; the offer itself uses the
fast age and `age+2+2*4<R` margin. `derive_bounds(FAST_PROFILE)` independently
checks the 4:1 composition. Legacy DV watchdog profiles retain the historical
BL8 conservative envelope, exceeding the implemented #239 BL4 bounds;
they do not describe the current geometry or engine service time.

| Term | Legacy25 x32 | Legacy12.5 x32 | Controller100 / CPU25 |
| --- | --- | --- | --- |
| `T_read`, `T_write` (engine cycles) | 12,13 | 12,13 | 14,13 |
| `T_op` (CPU cycles) | 15 | 15 | `ceil(max(14,13)/4)+5 = 9` |
| `N_read`, `N_write` | 29,21 | 29,21 | 29,21 |
| `T_ops` | 750 | 750 | 450 |
| `T_refresh` (CPU cycles) | 4 | 4 | `ceil((1+7)/4) = 2` |
| `I`, `D` (CPU interval/deadline) | 160,195 | 62,97 | 160,196 |
| `N_refresh = ceil((2I+T_ops+D)/(I-T_refresh))` | 9 | 17 | 7 |
| `T_drain` | 786 | 818 | 464 |
| `QUIESCE_BOUND = 2*T_drain` | 1572 | 1636 | 928 |
| `SAFE_BOUND = 2*(T_op+2*T_refresh+4)` | 54 | 54 | 34 |
| `RESET_PULSE` | 16 | 16 | 16 |
| `T_reinit` (CPU cycles) | 38 | 38 | `ceil(70/4)+2 = 20` |
| `REINIT_BOUND = 2*(T_reinit+16)` | 108 | 108 | 72 |
| `READY_BOUND = 2*(D-cache sets+8)` | 528 | 528 | 528 |

The fast operation allowance is recomputed as the rounded engine bound plus
five conservative CPU handoff cycles covering the one-fast-stage arbitration,
registered late completion, aligned held delivery and drain/status publication.
There is no added cache request-registration period. Keeping this conservative
reserve preserves the existing finite drain/watchdog envelope.
Quiesce/pending and commit intent have explicit registered CPU sources and
retain 10 ns paths. Commit consumption is aligned; dropping pending at the
slow decision edge does not cancel the commit's effective pending intent.
Only the aligned hold supplies safe/ready/REINIT to the supervisor. A cold
assertion aborts mailbox/IO activity asynchronously; synchronized release
restores phase before work. Warm reset never asserts that cold boundary.
The exact reset/SVA diagnostic disposition is owned by
[platform MAS](../platform/MAS.md#reset-assertion-and-simulation-diagnostic-contract).

The MC read allowance explicitly counts five pending D fills, two I fetches
and one auxiliary slot. Active and returned cache reads retain their cache
owners until installation; the auxiliary slot remains owned through response
capture. The sum deliberately counts queued cache work conservatively in both
the TQ and MC allowances, rather than assuming their capacities are all
independently reachable.

These are estimates of the enumerated capacities, not proven limits: the
per-term reachability, the MC handoff cost and the walk/atomic sequencing
remain to be validated by injected-stall tests on the composed target
(reset DV). The strict boundary stays: an offer first sampled in the
BOUND-th SAFE_WAIT cycle faults and is never committed.

### Integration

`n2l_soc` composes the block as follows (every line is additive to the
canonical modules; the map constants come from the shared memory map).

| Block port | Binding |
| --- | --- |
| `req_Q103H`/`rd_word_Q104H`, `host_req`/`host_rd_word` | the sixth `n2l_bus` window: `core_warm_reset_Q103H`/`host_warm_reset` decoded with `mem_addr_in_region(addr, N2L_N2L_WARM_RESET_BASE_ADDR, N2L_N2L_WARM_RESET_SIZE_BYTES)`; `data_access_fault_Q102H` excludes the window; the window-overlap assertion covers it |
| `rst_cold` | the SoC `rst` (board: `u_n2l_reset_sync_soc`), never `rst_warm` |
| `quiesce_req` | `n2l_cpu.debug_halt_req` OR term; `n2l_bus.quiesce` (every host request answers ERROR and is forwarded nowhere) |
| `producers_stopped` | `debug_halt_ack && icache.drained && dcache.drained && mc.drained && !bus.host_inflight` (`host_inflight` counts admitted work only: a host poll refused while quiesced answers ERROR and never delays the drain, `n2l_bus_host_inflight_is_admitted`). `dcache.drained` requires no busy work, all eight D TQ entries free, no probe/host/fill pending, no Q2 issue or fill install, no Q3 read response or write completion, and no outgoing dirty eviction; `icache.drained` requires both lifetime owners free, TQ idle, no Q2/Q3 request or response, no held memory offer, no bypass response owed, no new demand/prefetch issue and no fence.i sweep; `mc.drained = !wb_nonempty && !inflight && !held && !late_valid && all read queues empty`; `bus.host_inflight = request presented or reply pending`. `n2l_soc_warm_stop_no_admission` asserts no same-edge cache request |
| `mem_quiesce` | `n2l_sdram_ctrl.mem_quiesce` (park from IDLE only into SAFE_HOLD) and `n2l_mem_ctrl.quiesce` (no new arbitration; a held decision completes) |
| `commit_pending`, `memory_safe`, `reset_commit`, `reinit_done` | the engine's registered offer `memory_safe(t+1) = SAFE_HOLD(t) && pending(t) && age(t)+2 < R && !reset_commit(t)`, `R = REFRESH_DEADLINE - (tRC+2)`; SAFE_HOLD priority commit > mandatory refresh (`age >= R`) > optional refresh (`age >= INTERVAL && !pending`) > hold; the commit starts REINIT = the cold chain from PRECHARGE ALL (tRP, eight REFRESH/tRC, MODE, tMRD) with `initialized` low from the commit until MODE (it rises at MODE entry, before the tMRD wait) and CKE/CS# ownership kept; `reinit_done` pulses when the tMRD wait returns to IDLE. `sdram_commit_only_parked`, `sdram_commit_with_refresh`, `sdram_safe_offer_invariant`, `sdram_mandatory_refresh_not_deferred`, `sdram_response_during_reinit`, `sdram_request_accepted_parked` assert it |
| `rst_warm` | `rst_func = rst \|\| rst_warm \|\| boot_hold`, where `boot_hold = BOOT_DMA_ENABLE && !boot_cpu_run` keeps the functional domain reset until a verified boot-DMA release ([boot-only SDRAM ownership](../platform/MAS.md#boot-only-sdram-ownership); constant 0 in the non-DMA profile), resets core, caches (MMU/TLB, atomic unit inside), boot ROM, bus, CLINT, PLIC, UART16550, VGA bus side (its pixel side follows through the two-flop `pix_rst`), and the memory controller (`sdram_rst_func = sdram_rst \|\| rst_warm \|\| boot_hold`); the board top resets the console PHY with the exported `rst_func`. The SDRAM command engine keeps its unchanged `.rst (sdram_rst)` binding (cold only): it is never reset mid-burst and never lowers CKE (a source binding, not an assertion) |
| `epoch_blocked` | gates `sdram_req_valid` into the engine and `sdram_resp_valid` into the controller from the commit through readiness. Composed proof: at the commit the controller is empty and the engine parked (`n2l_soc_warm_commit_when_empty`), so no old operation or response exists; the controller is then reset and the core stays halted (`quiesce_req`) through RELEASE_WAIT. The non-DMA caches sweep tags then; DMA-enabled caches remain held until the next verified CPU release. Neither permits a new-epoch CPU transaction (`n2l_soc_warm_epoch_quiet`); the drain before the commit is never masked |
| `cold_ready` | In the non-DMA profile, `platform_ready = icache.init_done && dcache.init_done && engine_ready`. After a DMA-enabled warm reset returns SDRAM to the boot owner, held CPU caches cannot complete their sweeps until the next verified release, so the supervisor waits for `engine_ready` alone while CPU ownership is low. Once the CPU is released, both cache sweeps remain required. `engine_ready` is the engine's first IDLE after a cold or warm initialisation (never `initialized` alone) |
| bounds | the `WARM_*` `localparam`s of `n2l_soc` (table above) |

For the [MC50 boundary](../platform/MAS.md#mc50-target-boundary-and-safety-control),
`mc.drained` also includes engine request/read/pending/held occupancy. Backend
empty admits operational held IDLE or `parked_empty`, decoded ONLY from the
existing registered controller phase being SAFE_HOLD with cold reset released.
The separate memory_safe offer may withdraw while still parked. This changes only drain; operational idle/write completion
remain unchanged. The parked-empty output is false in WAIT/REFRESH/REINIT; it never uses a bare
parked flag or changes transient offer permission/margin. All controller100-origin
phase/decode/selector/control paths retain strict10ns without exceptions.
The canonical pre-commit drain assertion remains enabled and unmodified.

The cache completion boundary includes pipeline residue, not only queue
occupancy. A D-cache TQ entry becomes free when its fill is selected in Q1;
the final fill-pending count clears at Q2 tag installation. The resulting Q3
read response or write completion and dirty-victim post are still admitted
work. `dcache.drained` stays low through that Q3 event. In the posting cycle
`mc.drained` can still be high because its queue state predates the capture;
the cache prevents `producers_stopped` until the MC captures the post. The MC
then prevents stop until the queued write completes. These drain terms do
not change cache lookup busy/ready, suppress posted writes, or halt MC
arbitration early. `dcache_drained_no_admission` additionally checks the
cache's own outgoing read/fill/word/line-write boundary.

The PS/2 receiver, FIFO, interrupt enable and response state also take
`rst_func`: the peripheral and its bus response slot reset together. The warm
supervisor remains on cold reset only. Source binding tests check this split;
composed reset simulation and physical keyboard acceptance remain pending.

The engine's `SDRAM_SAFE_HOLD` phase and the `parked`/`ready`/`reinit` state
bits are the only package changes. Every wait is bounded by the block; the
engine itself never waits on the supervisor (a dropped `mem_quiesce` without
a commit returns it to IDLE).

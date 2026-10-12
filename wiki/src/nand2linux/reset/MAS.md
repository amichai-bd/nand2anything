# Reset decomposition

An always-running supervisor, outside its own functional reset, accepts one
validated register transaction, blocks new requests, waits for the memory safe
boundary, asserts functional reset, releases each domain synchronously and
waits for memory initialization. It admits a new request only after complete
boot readiness. A finite quiesce or initialization timeout enters a sticky
fault; recovery requires an explicit contract, never an implicit retry. The
[requirements](HAS.md) and [verification](DV.md) are separate pages.

## Registered refresh-boundary model contract

[RefreshBoundaryModel](../../../../src/nand2linux/dv/reset/refresh_boundary_model.py)
is a requirements model, not RTL. It starts once the upstream drain has
established SAFE_HOLD and stops at REINIT entry; it supplies no `host_inflight`,
`epoch_blocked`, reinitialization or whole-SoC timeout. Values are those visible
in cycle `t`; right-hand sides use pre-edge values. `R = REFRESH_DEADLINE -
(tRC + 2)`. An offer permits the registered handshake; it does not claim the
engine is still in the state that generated it.

| Registered value | Next-edge update |
| --- | --- |
| `memory_safe(t+1)` | `phase(t)==SAFE_HOLD && commit_pending(t) && age(t)+2<R && !consumed(t) && !reset_commit(t)` |
| `reset_commit(t+1)` | `memory_safe(t) && commit_pending(t) && !consumed(t) && !reset_commit(t)` |
| `age(t+1)` | Zero on a REFRESH command; otherwise advances in SAFE_HOLD/WAIT, including refresh waits |

SAFE_HOLD priority: legal registered commit, then mandatory refresh at
`age>=R`, then optional refresh at `age>=REFRESH_INTERVAL && !commit_pending`,
else hold. The engine consumes a commit once, only in SAFE_HOLD below the
mandatory threshold, and enters REINIT. A commit in WAIT/REINIT or overlapping
mandatory refresh is a protocol error, never queued or tolerated.

The sampled pending term in **both** equations is essential: optional refresh
with pending low must not register an offer that a newly raised pending could
consume in WAIT. Dropping pending before acceptance withdraws the offer;
reassertion needs a fresh pending-qualified sample. Once `reset_commit` is
registered, dropping pending does **not** cancel that engine edge or re-enable
optional refresh ahead of it. With pending held, the last safe evaluated age is
`R-3` (offer at `R-2`, commit at `R-1`, then REINIT); the first unsafe is `R-2`.
Mandatory refresh clears age at its command edge; SAFE_HOLD resumes with age
`tRC`, and a new offer can appear one edge later.

## Warm-reset supervisor block

[`n2l_warm_reset`](../../../../src/nand2linux/rtl/other/n2l_warm_reset.sv)
has six registered phases; every output is a function of the phase. It runs in
the SoC clock and cold-reset domain only. `rst_warm` is a synchronous level that
integration passes through one `n2l_reset_sync`/`n2a_reset_sync` per consumer
clock (SoC, pixel), never into the PLL or reference reset.

| Phase | STATUS[3:0] | Entered by | Exits | Outputs high |
| --- | --- | --- | --- | --- |
| READY | 0 | cold reset; RELEASE_WAIT with `cold_ready` | accepted REQUEST | none (STATUS[6] = `cold_ready`) |
| QUIESCE | 1 | acceptance | `producers_stopped`; bound `QUIESCE_BOUND_CYCLES` | `quiesce_req` |
| SAFE_WAIT | 2 | drain complete | registered `reset_commit`; bound `SAFE_BOUND_CYCLES` | `quiesce_req`, `mem_quiesce`, `commit_pending` (low in the commit cycle) |
| RESET_HOLD | 3 | commit visible | `>= RESET_PULSE_CYCLES` and `reinit_done` seen; bound `REINIT_BOUND_CYCLES` | `quiesce_req`, `rst_warm`, `epoch_blocked` |
| RELEASE_WAIT | 4 | pulse and REINIT done | `cold_ready`; bound `READY_BOUND_CYCLES` | `quiesce_req`, `epoch_blocked` |
| FAULT | 15 | any bound expiry | cold reset only | `quiesce_req`, `warm_failed`; `mem_quiesce`/`rst_warm` hold their level at expiry; `epoch_blocked` only for a fault at or after the commit |

**Timing.** The accepted write is in Q103H with `ready_Q103H` in cycle `t`;
QUIESCE and `quiesce_req` appear from `t+1` while the write's DONE is in Q104H,
undelayed. `reset_commit(t+1) = memory_safe(t) && commit_pending(t) &&
!reset_commit(t)`, the supervisor equation above, so the commit is a one-cycle
pulse after a sampled pending-qualified offer. RESET_HOLD and `rst_warm` begin
the cycle after the commit, never overlapping it. The cycle RELEASE_WAIT samples
`cold_ready` still reports STATUS[6] = 0; READY begins the next cycle.

**Bounds.** An exit condition sampled in a phase's BOUND-th cycle still exits;
otherwise the phase faults at that edge. In SAFE_WAIT the exit is the
registered commit, so the offer must be sampled by cycle BOUND-1 and is never
committed late. Expiry latches FAULT, keeps `quiesce_req`, never asserts
`reset_commit` and never retries. Elaboration checks: `RESET_PULSE_CYCLES >= 2`
(two-stage synchronizer), `REINIT_BOUND_CYCLES >=` the pulse, and
`SAFE_BOUND_CYCLES >= 3` (the commit is first visible in the third SAFE_WAIT
cycle: bound 1 never commits, bound 2 always faults).

### Bounds

Every bound is a parameter. Module defaults (2048 / 256 / 16 / 8192 / 8192)
only allow standalone elaboration; the DV fixture uses 8 / 8 / 4 / 16 / 16.
`n2l_soc` derives the composed values as `localparam`s from the pinned
constants. The MC and supervisor count CPU cycles; controller work is rounded up
to CPU cycles with registered crossing and handoff allowance, and the offer uses
the fast age with `age+2+2*4<R`. `derive_bounds(FAST_PROFILE)` independently
checks the 4:1 composition. Legacy DV watchdog profiles keep the conservative
BL8 envelope, larger than the implemented BL4 bounds.

| Term | Legacy25 x32 | Legacy12.5 x32 | Controller100 / CPU25 |
| --- | --- | --- | --- |
| `T_read`, `T_write` (engine cycles) | 12, 13 | 12, 13 | 14, 13 |
| `T_op` (CPU cycles) | 15 | 15 | `ceil(max(14,13)/4)+5 = 9` |
| `N_read`, `N_write` | 29, 21 | 29, 21 | 29, 21 |
| `T_ops` | 750 | 750 | 450 |
| `T_refresh` (CPU cycles) | 4 | 4 | `ceil((1+7)/4) = 2` |
| `I`, `D` (CPU interval/deadline) | 160, 195 | 62, 97 | 160, 196 |
| `N_refresh = ceil((2I+T_ops+D)/(I-T_refresh))` | 9 | 17 | 7 |
| `T_drain` | 786 | 818 | 464 |
| `QUIESCE_BOUND = 2*T_drain` | 1572 | 1636 | 928 |
| `SAFE_BOUND = 2*(T_op+2*T_refresh+4)` | 54 | 54 | 34 |
| `RESET_PULSE` | 16 | 16 | 16 |
| `T_reinit` (CPU cycles) | 38 | 38 | `ceil(70/4)+2 = 20` |
| `REINIT_BOUND = 2*(T_reinit+16)` | 108 | 108 | 72 |
| `READY_BOUND = 2*(D-cache sets+8)` | 528 | 528 | 528 |

The fast operation allowance includes one slow request-registration period,
aligned held delivery, MC completion and a handoff reserve. Quiesce, pending and
commit intent have registered CPU sources and keep 10 ns paths; commit
consumption is aligned, and dropping pending at the slow decision edge does not
cancel the commit's effective pending intent. Only the aligned hold supplies
safe/ready/REINIT to the supervisor. Cold assertion aborts mailbox/IO activity
asynchronously; warm reset never asserts that cold boundary. The reset/SVA
diagnostic disposition is owned by the
[platform MAS](../platform/MAS.md#reset-assertion-and-simulation-diagnostic-contract).

The MC read allowance counts five pending D fills, two I fetches and one
auxiliary slot; queued cache work is counted in both the TQ and MC allowances
rather than assuming independent reachability. These are estimates of the
enumerated capacities, not proven limits; per-term reachability, MC handoff cost
and walk/atomic sequencing are validated by injected-stall tests on the composed
target ([DV](DV.md#injected-stalls-and-composed-stall-cases)).

### Integration

`n2l_soc` composes the block additively; map constants come from the shared map.

| Block port | Binding |
| --- | --- |
| `req_Q103H`/`rd_word_Q104H`, `host_req`/`host_rd_word` | Sixth `n2l_bus` window: `core_warm_reset_Q103H`/`host_warm_reset` decoded with `mem_addr_in_region(addr, N2L_N2L_WARM_RESET_BASE_ADDR, N2L_N2L_WARM_RESET_SIZE_BYTES)`; `data_access_fault_Q102H` excludes it; the window-overlap assertion covers it. |
| `rst_cold` | SoC `rst` (board: `u_n2l_reset_sync_soc`), never `rst_warm`. |
| `quiesce_req` | `n2l_cpu.debug_halt_req` OR term; `n2l_bus.quiesce` (every host request answers ERROR, forwarded nowhere). |
| `producers_stopped` | `debug_halt_ack && icache.drained && dcache.drained && mc.drained && !bus.host_inflight`. `host_inflight` counts admitted work only (`n2l_bus_host_inflight_is_admitted`). `dcache.drained`: no busy work, all eight D TQ entries free, no probe/host/fill pending, no Q2 issue or fill install, no Q3 read response or write completion, no outgoing dirty eviction. `icache.drained`: both lifetime owners free, TQ idle, no Q2/Q3 request or response, no held memory offer, no bypass response owed, no new demand/prefetch issue, no fence.i sweep. `mc.drained = !wb_nonempty && !inflight && !held && !late_valid && all read queues empty`. `n2l_soc_warm_stop_no_admission` asserts no same-edge cache request. |
| `mem_quiesce` | `n2l_sdram_ctrl.mem_quiesce` (park from IDLE into SAFE_HOLD) and `n2l_mem_ctrl.quiesce` (no new arbitration; a held decision completes). |
| `commit_pending`, `memory_safe`, `reset_commit`, `reinit_done` | The engine's registered offer and SAFE_HOLD priority above. The commit starts REINIT = the cold chain from PRECHARGE ALL (tRP, eight REFRESH/tRC, MODE, tMRD); `initialized` is low from the commit until MODE entry; CKE/CS# ownership is kept; `reinit_done` pulses when the tMRD wait returns to IDLE. Asserted by `sdram_commit_only_parked`, `sdram_commit_with_refresh`, `sdram_safe_offer_invariant`, `sdram_mandatory_refresh_not_deferred`, `sdram_response_during_reinit`, `sdram_request_accepted_parked`. |
| `rst_warm` | `rst_func = rst \|\| rst_warm \|\| boot_hold`, `boot_hold = BOOT_DMA_ENABLE && !boot_cpu_run` ([boot-only SDRAM ownership](../platform/MAS.md#boot-only-sdram-ownership); 0 without DMA). Resets core, caches (MMU/TLB, atomic unit), boot ROM, bus, CLINT, PLIC, UART16550, VGA bus side (pixel side through two-flop `pix_rst`), PS/2 receiver/FIFO/IRQ enable/response, and the MC (`sdram_rst_func = sdram_rst \|\| rst_warm \|\| boot_hold`); the board resets the console PHY with `rst_func`. The command engine keeps `.rst(sdram_rst)` (cold only): never reset mid-burst, never lowers CKE. |
| `epoch_blocked` | Gates `sdram_req_valid` into the engine and `sdram_resp_valid` into the MC from commit through readiness. At the commit the MC is empty and the engine parked (`n2l_soc_warm_commit_when_empty`); the MC is then reset and the core stays halted through RELEASE_WAIT (`n2l_soc_warm_epoch_quiet`). The pre-commit drain is never masked. |
| `cold_ready` | Non-DMA: `platform_ready = icache.init_done && dcache.init_done && engine_ready`. DMA-enabled with CPU ownership low: `engine_ready` alone; both sweeps are required again once the CPU is released. `engine_ready` is the first IDLE after a cold or warm initialization, never `initialized` alone. |
| bounds | `WARM_*` `localparam`s of `n2l_soc` (table above). |

The cache completion boundary includes pipeline residue. A D TQ entry frees
when its fill is selected in Q1 and the fill-pending count clears at Q2 tag
installation, but the resulting Q3 response or completion and dirty-victim post
are still admitted work, so `dcache.drained` stays low through that Q3 event.
In the posting cycle `mc.drained` may still be high; the cache holds
`producers_stopped` low until the MC captures the post, and the MC then holds
it until the write completes. These terms change no cache busy/ready, posted
write or MC arbitration; `dcache_drained_no_admission` checks the cache's own
outgoing boundary. The PS/2 peripheral and its response slot reset together;
source binding tests check the split, while composed reset simulation and
physical keyboard acceptance remain pending. The engine's `SDRAM_SAFE_HOLD`
phase and `parked`/`ready`/`reinit` bits are the only package changes; the
engine never waits on the supervisor (dropping `mem_quiesce` without a commit
returns it to IDLE).

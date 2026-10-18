# Whole-SoC warm reset requirements

Warm reset restarts execution at the boot ROM in a new epoch while FPGA
configuration, CFM and PLL keep running. In the DMA-enabled profile the CPU
instead stays held until a fresh image is loaded, verified and released, and
then starts in the boot ROM. A debug PC restart does not satisfy this
contract. The [MAS](MAS.md) owns the sequencer, bounds and integration; the
[DV plan](DV.md#executed-evidence-and-qualification-boundary) owns executed
evidence, including one qualified physical
[Linux-to-ROM request](DV.md#physical-linux-to-rom-observation). Neither
qualifies arbitrary loaded images or later sources.

## Requirements

### Separate bench execution epoch

The common UART loader's [Entry contract](../platform/HAS.md#common-endpoint-loader-hold)
uses an SDRAM-preserving bench epoch, not this whole-SoC warm-reset command.
The N2B1 ROM selector survives only its own bench functional reset; cold and
warm reset clear it. The ROM record contains magic `0x3142324e`, format word
1, entry `0x80200000` and DTB `0x83ff0000`. The dedicated
`boot_bench_start.S` stub validates its distinct magic and sets `a0=mhartid`
and `a1=DTB`. It never reads a fabricated DMA verification status or generation.

The bench functional pulse resets CPU pipeline, CSR/MMU/TLB and reservation,
cache state, bus response tags, MC bookkeeping, interrupts/timers, UART,
host bridge and VGA control state using their existing functional reset.
Inferred text/font RAM contents retain their existing reset semantics.
The UART endpoint, selected PHY, bench sequencer and record selector remain
outside that pulse. The SDRAM engine and controller-side crossing remain in
the cold-reset domain and continue refresh; neither is reset to discard an
unconsumed response.

Before parking, the composed drain predicate requires cache and MC drain,
no host transaction, no ROM request slot or MC fetch/fill count, no offered
controller request, and no crossing completion or response. The crossing's
`drained` output requires an empty slow request mailbox, an aligned fast
observation without active/request/completion/response state, and empty slow
done/response views. Engine idle alone cannot authorize reset. The existing
SAFE_HOLD offer then proves the command-safe boundary; bench never asserts
the SDRAM reset-commit signal. Pixel reset is acknowledged from the actual
VGA pixel-domain reset through a return synchronizer. The sequencer waits
for assertion, deassertion and cache initialization. It drops quiesce while
still blocking admission, waits for engine readiness and empty crossings,
and only then grants the new bench execution epoch. All waits are bounded
and failure retains halt until cold/warm reset.

| Area | Requirement |
| --- | --- |
| Supervisor | Survives the reset it requests; external cold reset keeps priority. No preservation of SDRAM or dirty cache contents. |
| Register | Read-only CAPABILITY identifies this exact contract. REQUEST must match the complete key, aligned address and full-word lane mask. Reads and malformed, partial, reserved or capability-less writes have no reset effect. An accepted request triggers once; a held stalled request is one acceptance. Counters and reset reasons are not added without semantics. |
| Cold priority | Cold reset wins over acceptance, quiesce, release and faults; no request is accepted while it is asserted. Each assertion begins one verification epoch (held reset does not advance it again). After deassertion, functional release and memory initialization precede new work. Epochs are oracle identities, not hardware state. |
| Completion | One cycle after bus DONE proves neither CPU store retirement nor UART shift completion. Pending UART output may be truncated unless a drain contract is added. Memory needs bounded quiescence or a timing-model proof of safe cancel/reinitialization, even without persistence. |
| Domains | CPU pipeline, cache valid/dirty and outstanding work, MMU/TLB, atomic reservation, bus tags/responses, timer/interrupt state, UART, text/font/control display state and SDRAM controller reach documented boot states. No prior-epoch completion reaches new execution. Memory reaches a command-safe cancellation boundary and reinitializes before new access. A finite bound and fail-closed behavior apply when quiescence cannot be established; a partial reset is never silently released. |
| Release | Assertion covers every functional domain; release synchronizes separately to each running clock. The PLL is never gated or reset as a shortcut. The boot ROM stays available while external memory initializes. Exact reset values are owned by the canonical modules. |
| Consumer | The [host/software consumer](../../../tools/n2l-console/SPEC.md#once-only-warm-reset-consumer) requires explicit confirmation, a separately reviewed deployment and helper, matched capability, one store, durable UNKNOWN state and bounded fresh ROM identification. No automatic retry, generic poke, PC-only fallback or hung-CPU out-of-band reset. |

## Warm-reset supervisor block

[`n2l_warm_reset`](../../../../src/nand2linux/rtl/other/n2l_warm_reset.sv)
implements the registers and sequencer. `n2l_soc` instantiates it on the
`N2L_N2L_WARM_RESET` window that `n2l_bus` decodes from
`N2L_N2L_WARM_RESET_BASE_ADDR`/`N2L_N2L_WARM_RESET_SIZE_BYTES` and the
`N2L_WARM_RESET_{CAPABILITY,STATUS,REQUEST}_OFFSET` constants, all supplied by
the shared map (`src/nand2linux/cfg/memory_map.yaml` region `n2l_warm_reset`).
The SoC exports `rst_func` (also resetting the board console PHY), `warm_busy`,
`warm_failed` and `platform_ready`. In the non-DMA profile readiness requires
both cache tag sweeps and the SDRAM engine in IDLE after initialization. In the
DMA-enabled profile, while CPU ownership is low, engine IDLE alone completes the
release wait and the cache sweeps follow the next verified CPU release. No LED,
counter or reset reason is exposed.

### External interface

| Port | Dir | Meaning |
| --- | --- | --- |
| `clk`, `rst_cold` | in | SoC clock; cold reset only (KEY0 / PLL-lock loss). Never reset by its own `rst_warm`. |
| `ready_Q103H`, `req_Q103H`, `host_req` | in | `n2l_bus` device-window contract (window-local word index, positioned lanes), as for CLINT/PLIC/VGA. |
| `rd_word_Q104H`, `host_rd_word` | out | Core word in Q104H (registered under `ready_Q103H`); host word the next cycle. |
| `cold_ready` | in | Memory initialized and both cache tag sweeps done; a request is refused (not latched) while low. |
| `quiesce_req` | out | Stop admission at every producer from acceptance through readiness (ORed into `debug_halt_req`; host refusal in `n2l_bus`). |
| `producers_stopped` | in | No admitted work anywhere ([integration](MAS.md#integration)). |
| `mem_quiesce`, `commit_pending`, `memory_safe`, `reset_commit` | out/out/in/out | Registered SAFE_HOLD handshake ([recurrence](MAS.md#registered-refresh-boundary-model-contract)). |
| `rst_warm`, `epoch_blocked` | out | Functional reset level; old-epoch quarantine from commit through readiness, never during the pre-commit drain. |
| `reinit_done` | in | SDRAM REINIT finished (level or pulse, sampled at least once). |
| `warm_failed`, `warm_busy` | out | Sticky fail-closed latch; sequence in progress. |

### Register block

Base `0x2000_0100`, size `0x100`, decoded by `n2l_bus`. Every other word reads
zero and ignores writes; no read has a side effect.

| Offset | Register | Access | Contract |
| --- | --- | --- | --- |
| `+0x00` | CAPABILITY | RO | `0x5752_0100`: the implemented source contract, not qualification of a loaded image |
| `+0x04` | STATUS | RO | `[3:0]` phase, `[4]` busy, `[5]` fault, `[6]` a request would be accepted now, `[7]` `rst_warm`, `[31:8]` zero |
| `+0x08` | REQUEST | WO | Accepted only as a full-word write (strobe `0xf`) of key `0x5741_524d` (`WARM`) while STATUS[6] is set |

Any other width, mask, value or word, a read, a stalled request, or a request
while busy, faulted or not cold-ready is ignored; a held or repeated request
is one acceptance. Both bus arms are accepted under the same guard; the board
drives the host port with zero. Polling STATUS or CAPABILITY never delays or
alters a sequence: the core arm is halted from acceptance and the host arm is
refused (ERROR, nothing forwarded) while admission is stopped; refused polls
are not in-flight work. STATUS[6] is low while any cache tag sweep runs,
including the I-cache sweep a `fence.i` restarts (one cycle per set,
[cache geometry](../platform/MAS.md#cache-geometry)), so a REQUEST then is
ignored. This is hardware admission, not a retry rule: the once-only consumer
checks readiness before its single store, never repeats after possible
delivery, and completes only on fresh ROM observation.

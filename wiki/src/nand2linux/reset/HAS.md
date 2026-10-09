# Whole-SoC warm reset requirements

The controlling #362 target is CPU/cache/TQ25, MC/owner50 and controller/IO100.
The [MC50 feasibility contract](../platform/memory-clock-domain.md#mc50-feasibility)
separately qualifies the primary-reference MC clock/reset and both boundaries;
MC100 development evidence does not establish this target.
The canonical platform implements the supervisor; scoped composed execution is
recorded in the [DV evidence](DV.md#executed-evidence-and-qualification-boundary).
Its exact qualified deployment has completed one physical Linux-to-ROM request
and a separate controlled load/readback/GO with checked Linux boot. Neither
observation attributes recorded simulation/native results to other sources or
qualifies arbitrary loaded images.
Warm reset MUST restart at the boot ROM with a new execution epoch, leaving FPGA
configuration, CFM and PLL running. In the DMA-enabled profile the CPU instead
remains held until a fresh image is loaded, verified and released; its next
execution starts in the boot ROM. Debug PC restart does not satisfy this
contract. The supervisor MUST survive the reset it requests. External cold reset
retains priority. No preservation of SDRAM or dirty cache contents is promised.

Register requirements: read-only capability identifies
this precise implemented contract. A REQUEST transaction must match the complete
key, aligned address and full-word lane mask. Reads, malformed/partial/reserved
writes and unavailable capability must have no reset side effect. An accepted
request triggers once; holding a stalled request does not duplicate acceptance.
The implemented window is capability/status/request at relative offsets
0/4/8 within 0x20000100 size 0x100. REQUEST requires full-word strobe 0xf and the
exact key 0x5741524d (WARM).
The tracked map, decoder and capability encoding are the integrated contract;
live use requires exact deployment/consumer qualification, not just matching
register addresses. Counters and reset reasons are not
required and must not be added without semantics. The lifecycle model uses
validated transaction facts while the composed tests exercise the bus decoder.

External cold reset wins over request acceptance, quiesce, release and faults.
No request may be accepted while it is asserted. Each cold-reset assertion begins
a new verification epoch; held reset does not repeatedly advance that epoch.
After deassertion, functional release and memory initialization are still required
before accepting work. Verification epochs are unbounded oracle identities, not
a proposed hardware counter or guest-visible status register.

One cycle after bus DONE does not prove CPU store retirement or UART shift
completion. Neither is assumed. Pending UART output may be truncated unless an
explicit drain contract is added. Whole-controller reset and discarded RAM do
not prove SDRAM electrical/protocol safety: bounded quiescence or a timing-model
proof of safe cancel/reinitialization is required even without persistence.

Reset domain requirements: CPU pipeline, cache valid/dirty and outstanding work,
MMU/TLB, atomic reservation, bus tags/responses, timer/interrupt state, UART,
text/font/control display state and SDRAM controller must enter documented boot
states. Prior-epoch completions must not reach new execution. Memory must reach
a command-safe cancellation boundary and reinitialize before new access. The
integration owner must specify the finite bound and fail-closed behavior if
quiescence cannot be established. Do not silently release a partial reset.

Assertion must cover every functional domain; release must synchronize separately
to each unrelated running clock. The PLL-related CPU25 and controller100 clocks
share the CPU-synchronized cold reset under the explicit
[memory-domain reset contract](../platform/memory-clock-domain.md#reset-sequencing)
and [board clock table](../fpga/DE2-115.md#board-facts). There is no second
CPU-to-memory synchronizer. Cold release retains the next 10 ns recovery/removal
check; registered CPU warm, epoch and functional-reset controls retain next-edge
setup/hold checks. The raw primary-reference MC50 release is a separate feasibility qualification;
the PLL-output exception does not automatically cover it. Pixel release still
uses its separate synchronizer.
Do not gate or reset PLL as a shortcut. Boot ROM must remain
available while external memory initializes. Exact domain state/reset values are
owned by the canonical modules; integration must enumerate and prove them.

The source-level [host/software consumer](../../../tools/n2l-console/SPEC.md#once-only-warm-reset-consumer)
requires explicit confirmation, a separately reviewed loaded deployment and helper,
matched capability, one store, durable UNKNOWN state and bounded fresh ROM
identification. No reset-capable deployment is supplied by that source slice.
No automatic retry, generic poke, PC-only fallback or hung-CPU out-of-band reset
is permitted. The [physical evidence boundary](DV.md#physical-linux-to-rom-observation)
records the qualified single operation, not authority for another request.

## Warm-reset supervisor block

[`n2l_warm_reset`](../../../../src/nand2linux/rtl/other/n2l_warm_reset.sv) is
the RTL implementation of the register block and the sequencer above. `n2l_soc`
instantiates it on the `N2L_N2L_WARM_RESET` window that `n2l_bus` decodes from the
package constants `N2L_N2L_WARM_RESET_BASE_ADDR`/`N2L_N2L_WARM_RESET_SIZE_BYTES` and the
`N2L_WARM_RESET_{CAPABILITY,STATUS,REQUEST}_OFFSET` register offsets; those
constants and the `n2l_warm_reset` region/register entries of
`src/nand2linux/cfg/memory_map.yaml` are supplied by the integrated shared map.
The composition (split reset tree, engine park/REINIT,
epoch quarantine, readiness) is described in the [MAS](MAS.md#integration).
Scoped Verilator execution is recorded in the [DV plan](DV.md); this interface
description does not substitute for those records or establish a loaded image.

The SoC exports `rst_func` (the functional reset the board console PHY takes),
`warm_busy`, `warm_failed` and `platform_ready`. In the non-DMA profile,
readiness requires both cache tag sweeps and the SDRAM engine in IDLE after
initialization. In DMA-enabled mode while CPU ownership is low, the engine's
IDLE readiness completes the supervisor's release wait; cache tag sweeps
follow the next verified CPU release. No LED, counter or reset reason is exposed.

### External interface

| Port | Direction | Meaning |
| --- | --- | --- |
| `clk`, `rst_cold` | in | SoC clock; the cold reset only (KEY0 / PLL-lock loss). The block is never reset by its own `rst_warm`. |
| `ready_Q103H`, `req_Q103H`, `host_req` | in | The `n2l_bus` device-window contract (window-local word index, positioned lanes), as for the CLINT/PLIC/VGA. |
| `rd_word_Q104H`, `host_rd_word` | out | Core word answered in Q104H (registered under `ready_Q103H`); host word answered the next cycle. |
| `cold_ready` | in | Memory initialised and both cache tag sweeps done. A request is refused (not latched) while low. |
| `quiesce_req` | out | Stop admission at every producer from acceptance through readiness (OR into `debug_halt_req`, host-arm refusal in `n2l_bus`); the core stays halted through the release wait so no producer runs before readiness. |
| `producers_stopped` | in | No admitted work remains anywhere (the enumerated AND term of the MAS). |
| `mem_quiesce`, `commit_pending`, `memory_safe`, `reset_commit` | out/out/in/out | The registered SAFE_HOLD handshake of the [MAS recurrence](MAS.md#registered-refresh-boundary-model-contract). |
| `rst_warm`, `epoch_blocked` | out | Functional reset level for every warm-reset consumer; the old-epoch quarantine from the commit through complete functional release (readiness), never during the pre-commit drain. |
| `reinit_done` | in | SDRAM command engine finished REINIT (level or pulse, sampled at least once). |
| `warm_failed`, `warm_busy` | out | Sticky fail-closed latch; sequence in progress. |

### Register block

Relative offsets inside the selected design reservation (base `0x2000_0100`,
size `0x100`; decoded by `n2l_bus`): `+0x00 CAPABILITY` read-only
constant, `+0x04 STATUS` read-only, `+0x08 REQUEST` write-only. Every other
word reads zero and ignores writes. No read has a side effect. `REQUEST` is
accepted only as a full-word write (all four positioned lanes) of the exact key
`0x5741_524d` while STATUS reports ready; any other width, lane mask, value,
word, a read, a stalled request or a request while busy, faulted or not
cold-ready is ignored. A held or repeated request is one acceptance. Both bus
arms (core and host) are accepted under the same guard; the board top drives
the host port with zero.

`CAPABILITY = 0x5752_0100` and the STATUS bit layout of the MAS describe the
implemented source contract, not qualification of any presently loaded image;
no counter and no reset reason is exposed.

Polling STATUS or CAPABILITY during a warm reset is permitted and never delays
or alters the sequence: the core arm is halted from acceptance, and the host
arm is refused (bus ERROR reply, nothing forwarded) while admission is stopped;
refused polls do not count as in-flight work. STATUS[6] (accepting) is low
whenever a cache tag sweep is running, including the I-cache sweep a `fence.i`
restarts (one cycle per set: 256 sets on the DE2-115;
[cache geometry](../platform/MAS.md#cache-geometry)): a REQUEST written in that window
is ignored. This describes hardware admission, not a safe retry rule: the
once-only Linux/host consumer checks readiness before its one store and must not
repeat after possible delivery. It cannot rely on a subsequent CPU STATUS read
because the core may already be halted. Only its fresh ROM observation completes
the host transition; uncertainty requires a separately authorized recovery.

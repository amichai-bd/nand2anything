# Warm reset verification

Verifies the [requirements](HAS.md) and [decomposition](MAS.md). Every gate
uses public ports or passive taps; nothing forces product state. Strict
uncontrolled Verilator inventories (rc1) are inventory evidence, never lint or
behavior PASS; changed covered sources need fresh inventory and review. Diagnostic counts are
as recorded at admission ([conventions](../platform/DV.md#conventions)).

<!-- wiki-budget: one map of every warm-reset gate, its oracle, bounds and recorded evidence identities -->

## Executed evidence and qualification boundary

Results establish execution of the sources they ran on, not of later sources;
recorded failures stay recorded.

| Gate | PASS result SHA256 |
| --- | --- |
| Supervisor contract, 242 cycles / five requests | `109525ad7b85fd7523aefe17321b408bbd9155c8e72f3ed9ef1c954b4d34f83f` |
| Composed SoC reset | `bf8addaebcaaa638c486fe99bace3b12144a30b1fa40b7b86403f0dc4532b923` |
| Four dirty-eviction/LRSC/UART/Sv32 stalls | `edffd6863306bb32cf258c6673655b24556e0dc9ce75040e5e8a87349975aa6b` |
| SDRAM engine 25 MHz | `9c5738edbc5097ef5d9f8dab44925640252462b1db580b3b397567c91c804ef8` |
| SDRAM engine 12.5 MHz board profile | `3184724abcd91721e3023e2df79d82fd72cfb24e69d061c1ac24f0f9cb60882c` |
| Active consumers / response overlap | `8993f51e2789a63a67ab2d221360b6f1966b86dcac770430eafa3bddfb747163` |
| Active consumers / refresh coincidence | `7fbe39cc656b29d24d4a94891f95c5a70587df23550e6ca0a875eabdee116a68` |
| Reset synchronizer | `329926dc3bbb99f3507079a8938f4afbd4da0e81f818e5e8394ca51c3b55803a` |
| Software/MMIO to ROM, two resets / three banner-P epochs | `4f9b0c319d6561e699c80a6052acfae9b1d66dc53e9c25d2d433f4680b146224` |

The consumer03 executions include nondefault active display, response/refresh
coincidences and two pixel phases; consumer01/02 failures remain recorded.
These finite digital witnesses do not prove arbitrary races, analog
reset/PLL/electrical behavior or RAM persistence.

The native build produced SOF
`aa76a7370da44b73b276d4be9dd639783b3dd74950fab0d14a479f83e5e4325d`; its
fit-verdict PASS is `a135ca4dead75ce2a58ea88817d9a04cb669c202a39406ee258ed3dca3eb1113`.
Original run `eeea1f7c44c71040502c80b322f5c53cff072a0a938343bc76b8ef1b7f4ecbd4`
and replay `431cde8bf596c2f5543cd458c00fcdfb27d23b363caaa7786e4069a1ddb9a8ff`
remain FAIL. Reviewed synthesis-excluded assertion and tied-off host-path
differences permit attribution to that exact artifact only.

### Physical Linux-to-ROM observation

One reviewed operation used the aa76 SOF, deployment
`533efbeffc6d90bebbf2793cd5227861cdb0edab4bea7df7090f60ab493906e8` and helper
`b973c85bb22dfffba24fe64424233c5a4aae7ee16878ad28dd1743bcc85460a5`. Fresh Linux
sync/helper hash and CAP `57520100`/STATUS `00000040` checks preceded quiet
observation and durable UNKNOWN. One 20-byte helper request was followed by the
complete ROM banner, a quiet boundary and one P with exact ACK/`N2L1`. Elapsed
8.784232 s aggregate, 0.909436 s intent-to-complete, within the 45/2/10 s
bounds; no retry, programming, power cycle or baud change.

| Reset-only prefix | Bytes | SHA256 |
| --- | ---: | --- |
| Events | 9403 | `975e4c1f1f25f429b2b091090bafcb66d814767848ca22f2e75af32070cc798d` |
| RX | 2140 | `4857738a7b032da23d41a73312b57c1862407640e36032cb51716fd8bdbb4344` |
| TX | 1030 | `5610ef3e57abc88982df052f8ca53ca35efbabf38da7476903644eb5445737e2` |

This proves one software-requested return to the ROM, not graceful shutdown,
CFM identity or persistence, and authorizes no further request.

### Controlled post-reset Linux boot

The same tools and aa76 deployment then completed one confirmed load and
separate GO under profile
`ff9b1baf845bc16dcf6abfefa4d80fa3d3270f34b7c2673f0c87d5eb382c91a1`, with no
intervening reset, programming, fallback, retry or relay. LOAD verified
21,764,668 bytes in 709.775111946 s; GO re-verified them in 527.564852167 s
before its one G. OpenSBI 1.3.1/Linux 6.12.109 reached a fresh prompt and post-G
sync in 28.528251063 s (bound 120 s).

| Post-boot prefix | Bytes | SHA256 |
| --- | ---: | --- |
| Events | 18289114 | `d91146eb9273d6482479f98485d13b4218dec0937898fd808101c3ff2de68fdc` |
| RX | 43601669 | `54032abffb05ec08a4a74fbc0f1ef72503614e3d67da5a35aad8de2f53601a9f` |
| TX | 5194317 | `19d0e3d19501db4fa787e8e8f0e3724752b98feee850e574a1fed6f6c887c0fa` |

The boot suffix begins at RX 43594890 and includes the 12.5 MHz timer, VGA
80x30, UART and PS/2 driver registration, init and the checked shell. One NUL in
OpenSBI artwork and the devtmpfs `Resource busy` diagnostic are retained; no
panic, but no warning-free claim. No keyboard was connected; readback is
CPU/cache-visible, not backing-SDRAM persistence; no relay/Files/input/
performance or shutdown acceptance follows.

## Warm-reset supervisor block

### Separate bench execution epoch

The [platform DV](../platform/DV.md) owns common endpoint integration.
`n2l_uart_mem_epoch` drives public handshake inputs independently: accepted
response bytes precede physical TX drain; outstanding transactions delay
quiesce; a deferred command-safe offer delays functional reset; pixel reset
assertion and release and cache initialization delay exit. Quiesce must drop
while admission remains blocked, before engine readiness permits execution.
Identify, a rejected Release and response overrun cancel Entry. A timed-out
physical drain remains failed and held after late readiness arrives.

These block checks do not establish the composed CDC drain predicate or
physical UART timing. `n2l_uart_mem_soc` must establish cold Identify/Hold/load,
readback and first execution through N2B1 without legacy DMA verification.
Original DMA/N2L1 and warm-reset targets remain compatibility obligations;
their prior recorded results do not qualify the new bench epoch.

The reset composition source guard includes bench functional reset and the
explicit bench-preboot/record exclusion of legacy DMA hold. Negative mutations
reject substituting Hold for reset, removing either exclusion, resetting the
warm supervisor functionally, or leaving PS/2 on cold reset alone. These source
checks supplement the executable reset-domain and epoch tests.

`n2l_sdram_bench_drain` uses the real 25:100 MHz crossing and timed SDRAM
pin oracle. Withdrawn peer readiness leaves one accepted mailbox request
pending while the engine is idle: `crossing_drained` must remain false.
A read response held for CPU delivery must also keep it false. After actual
delivery the test parks on a physical refresh boundary, waits for SAFE_HOLD,
drops quiesce before readiness and reads back preserved data without any
reset commit or reinitialization completion. The independent endpoint epoch
test supplies the missing/late pixel and cache acknowledgment cases.

### Model suite

The [refresh-boundary tests](../../../../src/nand2linux/dv/reset/test_refresh_boundary.py)
exercise the [recurrence](MAS.md#registered-refresh-boundary-model-contract):
optional refresh then pending rise, offer withdrawal/reassertion, pending drop
after commit acceptance, last-safe/first-unsafe ages, mandatory refresh,
wait-age progression and once-only consumption. Illegal commits raise.
Exhaustive six-cycle pending patterns cover every initial age 0..195 and 0..97
for both timing profiles, with an independent two-cycle grant/acceptance check.

[`warm_reset_block_model.py`](../../../../src/nand2linux/dv/reset/warm_reset_block_model.py)
is the cycle model of the block's ports; [`test_warm_reset_block.py`](../../../../src/nand2linux/dv/reset/test_warm_reset_block.py)
covers both-arm reads of every window word, every single-field request
deviation and lane mask, held and busy requests, STATUS bits, phase outputs,
one-shot commit, pulse/REINIT ordering both ways, repeated epochs, exit exactly
on each bound and fault one cycle later, the late SAFE_WAIT offer, sticky FAULT
from every phase, cold-reset priority (including held), composition with
`RefreshBoundaryModel` for every initial age of both profiles, refinement of
`ResetModel`, exhaustive three-cycle input patterns, epoch quarantine, readiness,
the SAFE_WAIT minimum bound (2 faults, 3 commits) and bound derivation (the
closed-form drain bound exceeds the exact fixed point 731/763 by at most two
refreshes). The lifecycle model rejects invalid requests, enforces finite
waits, hides old-epoch completions and refuses duplicates while busy/faulted; it
is not RTL proof. The whole suite (36 tests):

```sh
timeout 10s python3 -B -Werror -m unittest discover -s src/nand2linux/dv/reset -v
```

### RTL targets

| Target | Composition | Bounds | Checks |
| --- | --- | --- | --- |
| `n2l_warm_reset_contract` | Package, block, [`n2l_warm_reset_fixture`](../../../../src/nand2linux/dv/reset/n2l_warm_reset_fixture.sv) (bounds 8/8/4/16/16 on ports), [`test_warm_reset_rtl.py`](../../../../src/nand2linux/dv/reset/test_warm_reset_rtl.py) | Seed 88, 12.5 MHz, 1024 cycles, 60 s | Every output compared with the model at every rising edge (inputs at falling edges): reads, deviations, held request, nominal sequence with stub engine, late offer, and the injected stalls below |
| `n2l_warm_reset_soc` | `n2l_halt_fixture` over the pin-level SDRAM model, [`test_warm_reset_soc.py`](../../../../src/nand2linux/dv/reset/test_warm_reset_soc.py) | Seed 88, 25 MHz, 600 s; `max_cycles` 24933 = `startup + 2 x (warm bounds + startup) + 23 host calls x 3 + load`, asserted | Cold readiness; capability/status on the host arm; wrong key, partial lanes, wrong word/offset leave STATUS untouched; two accepted requests with `warm_busy`, `rst_func` held for the pulse, CKE never lowered, no fault, readiness, STATUS accepting and retirement from the reset vector; STATUS polls during quiesce get ERROR and the commit still happens |
| `n2l_sdram_warm_engine` | Product `n2l_sdram_ctrl` in [`n2l_sdram_warm_fixture`](../../../../src/nand2linux/dv/reset/n2l_sdram_warm_fixture.sv), [`test_sdram_warm_engine.py`](../../../../src/nand2linux/dv/reset/test_sdram_warm_engine.py) decoding CS#/RAS#/CAS#/WE#/A10/mode/CKE every cycle | 160/195 profile; `max_cycles = POWERUP + 64 + (DEADLINE+8) + 3 x (3 x DEADLINE + 88 + DEADLINE + 8)`, asserted | Park from IDLE; offer within the SAFE bound and only at age <= R-2; one-cycle commit never on a REFRESH edge or at age >= R; REINIT PRECHARGE ALL / eight REFRESH / MODE with CKE high; `initialized` low until MODE; one `reinit_done`; `engine_ready`; `refresh_count` unchanged by INIT_REFRESH; coincidence case (no REFRESH in [INTERVAL, R), one mandatory refresh before the commit with the offer withdrawn); park release without commit returns to IDLE |
| `n2l_warm_reset_soc_stalls` | Halt closure, [`test_warm_reset_soc_stalls.py`](../../../../src/nand2linux/dv/reset/test_warm_reset_soc_stalls.py), [`stall_programs.py`](../../../../src/nand2linux/dv/reset/stall_programs.py) | `max_cycles` 66428 summed, asserted; phase search 400/300/300/600 per program | Below |
| `n2l_warm_reset_soc_fast`, `n2l_warm_reset_soc_stalls_fast` | Controller100/CPU25 composition | `test_warm_integration_budgets` binds watchdogs to `FAST_PROFILE` | Supervisor completion, dirty drain, LR/SC, UART and Sv32 traffic; the CKE witness is strict from the first cold CKE rise until the next cold assertion |

**Engine sampling.** An offer first observed after edge N stays pending
through supervisor acceptance at N+1; the test presents the commit for
consumption at N+2, never combinationally. Stimulus changes after the host
rising edge and settles before the host falling edge (the DRAM_CLK rising
edge); the oracle captures command/address/bank/initialized/done at that device
edge and checks counters on the next host rising edge. Parked periodic refresh
issues REFRESH directly in the SAFE_HOLD cycle (mandatory age, or optional
interval without pending), counted once on the following edge; INIT_REFRESH
commands are never counted. The deferral case raises pending at INTERVAL-1 and
checks the no-refresh span. `test_engine_sample_timing.py` rejects early commit,
missing pending/offer, lost or fabricated first-command samples, late drives and
counter misattribution.

### Injected stalls and composed stall cases

On `n2l_warm_reset_contract` (public handshake ports): hung drain (QUIESCE
bound, FAULT, `rst_warm` never asserted), offer first sampled in the BOUND-th
SAFE_WAIT cycle (FAULT, no late commit), REINIT never completing (RESET_HOLD
bound, FAULT with `rst_warm` and quarantine held, no re-admission), readiness
never returning (RELEASE_WAIT bound, FAULT, admission stopped, quarantine held,
`rst_warm` released), and cold-reset recovery from each. The halt fixture has
no injection hook, so these are not repeated on the composed SoC.

`n2l_warm_reset_soc_stalls` loads each program under reset (dirty-eviction
store stream; `lr.w`/`sc.w` loop with a live reservation; 16550 THR writes;
S-mode loads with `sfence.vma` forcing Sv32 walks; encodings checked by
[`test_rv32_words.py`](../../../../src/nand2linux/dv/reset/test_rv32_words.py))
and searches for its phase; absence fails. Fixture `warm_live` bits witness an
unreturned D fill owner (3), a queued MC writeback (2), an active walker (1) and
a live LR reservation (0); the dirty phase requires bits 3 and 2 together
(bindings in `test_warm_stall_fixture.py`). At a falling edge after device
sampling the test drives one keyed host request 1 ns later; the fixture
snapshots `request_accept`, live state and `model_writes` at the next rising
edge before NBA. Acceptance must advance exactly once with the phase still
live, or the case fails without retry. Then: no fault, busy, reset held for the
pulse, CKE high, readiness, STATUS accepting; LR reservation and walker clear
under functional reset; the latched first retirement after reset is the exact
reset PC and first word with no trap; the dirty case needs at least one model
write strictly between acceptance and functional reset. UART is observed on the
16550 byte interface only (no serial PHY). `test_stall_observation.py` and
source adversaries reject wrong edges, late baselines and overwritten first
retirement.

**Posted dirty-victim completion witness.** `warm_drain_sample` (latched
pre-NBA at the host rising edge) carries bits 0..16: supervisor busy, producers
stopped, D-cache drained, MC drained, Q3 fill install, Q2 and Q3 issue, Q3 read
response, Q3 write completion, cache eviction, MC line-write input, fetch, data
and fill requests, word write, functional reset, cold reset; plus cache
eviction and MC line-write 32-bit counters. The next sample must advance each
counter once per preceding input event (modulo 2^32) unless functional reset
cleared it. `drain_observation.py` rejects a drained cache with Q2/Q3 residue,
a stopped producer with same-edge admission and missing/double/early counter
advances; the dirty case must witness a Q3 fill with its same-edge final
eviction during the drain, plus a device write delta between acceptance and
functional reset. `no_retire_in_reset` and `reset_clears_retire_evidence`
(never disabled by reset) require no retirement offer, zero count and tail at
the sample after any reset edge. The halt fixture covers 25 MHz only.

### Warm SoC diagnostic admission

`halted_only_when_requested` holds during warm activity: halted implies
external halt OR public `warm_busy` (the same registered-phase predicate as
quiesce); `test_halt_fixture_warm_request.py` guards the binding. Only
`n2l_warm_reset_soc` and `n2l_warm_reset_soc_stalls` add
`dv/reset/n2l_warm_soc_lint.v` after the unchanged halt control (50 HDL files,
headers, top, 25 MHz and seed 88 bound by `test_warm_soc_admission.py`). The
strict inventory has 225 occurrences, a subset of the shared 226-subject
inventory; the companion holds exactly 12 file/full-message directives, now
only the `SYNCASYNCNET` subject for `n2l_halt_fixture.u_n2l_soc.rst_func_i`:
PS/2 uses it as asynchronous reset, and the synchronous site is solely
`$past(!rst_func_i)` in the UART epoch-history SVA. `rst_func_i = rst ||
warm_rst`; board cold reset comes from the two-flop release synchronizer
(`!KEY[0] || !pll_locked`). This is not reset-recovery, skew or physical proof.
Mutation tests reject different messages/files/rules, reordered controls and
admission into other targets; the 398 halt directives are byte-identical.

## Serial and consumer gates

Both use the loader/SoC/real UART PHY/pin-level SDRAM composition at 12.5 MHz
(`CLK_SCALE` 1), pixel 25 MHz, refresh 62/97, model CL2. This is not physical
SDRAM, PLL or reset-pin timing. The loader fixture's PHY reset follows the
SoC's exported `rst_func`, matching the board.

### Serial ROM restart discriminator

`n2l_warm_rom_handshake` (`n2l_warm_rom_fixture`; seed 88, 6M cycles/300 s)
binds the qualified ROM hex/binary and builds no firmware. Passive observations
sample supervisor acceptance (cold-reset-only count) and the first Q104
retirement (latched once per functional reset). After cold banner, P and
capability/status reads, a wrong-key W ACKs normally without reset; a malformed
RX frame makes the PHY error count nonzero; the valid W REQUEST sends only
header/key and holds RX idle, so reset interrupts that command (no CRC or
rollback claim). A second epoch loads a guest that polls READY, writes THR with
SB (lane 0, mask 1), waits 32 NOPs and writes REQUEST with SW (mask 15); host
adversaries reject SW/mask-15 THR writes and other masks/addresses. PHY
`tx_busy` must be high at acceptance and at the first functional-reset edge;
the 8N1 decoder may abort a frame only on observed reset; reset must clear PHY
busy/valid/error and idle TX; a new banner and P must follow each reset. The
observer enforces the derived phase bounds, the 16-cycle minimum pulse, CKE
high, no fault, readiness and the exact first post-reset ROM instruction.

`n2l_warm_rom_lint.v` admits exactly the 191 subjects (218 occurrences) of its
strict inventory in 270 directives, with all 51 ordered HDL sources and both
headers bound. Relative to the 217-subject loader inventory the reset subject
moves to `n2l_warm_rom_fixture.u_loader.u_n2l_soc.rst_func_i` (same PS/2 async
and UART-assertion sync consumers) and the fixture projection
`retire_Q104H[112:35,33:0]` (CSR metadata, cause, privilege) appears; trap bit
34, PC/instruction and memory/RF ports stay connected.

### Seeded consumer and coincidence discriminator

`n2l_warm_consumers_response` (pixel offset 1 ns) and
`n2l_warm_consumers_refresh` (21 ns) run the same full scenario; each is
320599 cycles, seed 88, 120 s, and the serial campaign is 641198 cycles/240 s
with BOTH required (one full scenario took about 100.9 s, so they cannot share
one 120 s target). The loader fixture's `DV_CONSUMER_PORTS` defaults disabled;
only this wrapper opts in.

Setup: a real W of four bytes to PS2 CONTROL; debug halt; a real Set 2 frame
fills the PS/2 FIFO (source 2); real UART RX fills its FIFO (source 1); host
MMIO seeds CLINT software/timer state, PLIC priorities, enables and thresholds,
claims source 2 (source 1 stays pending), and writes VGA control, color and a
text word. Pixel settings must have frame-latched the nondefault color and
raster counters must advance. Legal five-bit LCR timing makes the 16550 outrun
the 8N1 shifter so PHY and UART queues are nonempty and the shifter busy at
REQUEST acceptance (queued-reset stress, not five-bit board support). The
response case accepts REQUEST while an earlier host read's DONE/data is live
(placed on the observed console-to-PHY offer edge); the refresh case needs a
physical REFRESH on the preceding device edge. The refresh case calibrates
write-to-offer latency with one byte, measures cadence from three REFRESH
commands, and places the burst `-(write_to_offer + 10 * bit_clks + 1) modulo
refresh_period` edges after the last REFRESH, with no retry.

At each functional-reset edge, UART queues/PHY, PS/2 enable/FIFO/diagnostics/
response, CLINT, PLIC claim/config/pending and VGA registers must equal their
boot defaults; the pixel checker verifies the two-flop reset recurrence and
two-edge release at both offsets. Afterwards MMIO reads defaults, the text word
survives, fresh UART TX/RX succeeds, CKE stays high and the fault stays clear.
Cold deassertion is driven 2 ns after the host falling edge. Each case owns and
stops its clock drivers; cleanup cannot suppress the original failure.

Per-case budget: 6500 cold-start clocks, 32768 initial-ROM allowance (first
banner byte only; the CRC init alone is 256*(2+8*7+4) = 15872 instructions, and
recorded evidence decodes the first byte at 29694, deadline 38888), 16384 per
response, 39 ROM frames at 1080 clocks, 128 host operations at 3 clocks, two
PS/2 frames at 32-clock half-periods, five UART frames, two-frame PHY queue
search, two 97-clock refresh searches, 512 halt clocks, the model warm phase sum
and 210003 clocks for one 800x525 raster plus CDC/latch alignment. Startup
diagnostics (first retirement, reset-vector retirement, first decoded frame, at
most 32 checkpoints at 2048-cycle spacing) are saved on failure. No extension
or retry is authorized.

[`test_warm_consumers_oracle.py`](../../../../src/nand2linux/dv/reset/test_warm_consumers_oracle.py)
runs the actual byte-wait helper: from platform-ready 5040 the plain deadline is
22504 (16384 + 1080 after start) and the first-byte deadline 38888; the
recorded first byte at 29694 fails the plain deadline and passes the startup
one; arrivals at 38888, 38889 and 40000 fail; `ROM_STARTUP_WORK` is 32768; the
allowance never carries into the second byte (a late second byte fails). It
also checks the startup diagnostics: at most 32 checkpoints and a first-ROM
retirement and first decoded frame that later events cannot overwrite.

`n2l_warm_consumers_lint.v` (first in both targets) covers exactly 193
full-message identities (220 occurrences) in 386 path forms; it matches the
warm-ROM inventory except the top prefix of `u_loader.u_n2l_soc.rst_func_i`.
The two cache-occupancy outputs are unconsumed because unsupported host writes
are always rejected. Host adversaries reject altered sources, scope, budgets,
directives and hierarchy.

## Board reset synchronizer unit boundary

`n2l_reset_sync_contract` tests [`n2l_reset_sync`](../../../../src/nand2linux/rtl/other/n2l_reset_sync.sv)
through `clk`, `async_reset` and `rst` only: assertion is asynchronous; after
deassertion `rst` stays high through the first rising edge and falls on the
second; reassertion restarts the qualification. The
[test](../../../../src/nand2linux/dv/reset/test_reset_sync.py) drives 25 MHz,
off-edge assertion/deassertion, two complete releases and one interrupted
release (seed 102, 10 cycles/400 ns, 60 s cap; schedule ends at 361 ns).
Recorded: 31 public samples, XML 1/0/0/0, no diagnostics. Run
`python3 tools/build/build.py test n2l_reset_sync_contract`. Pixel release is
covered by the consumer gates; PLL phase stays native-only. The
`clock-reset-002` XML copy hashes
`27dbe4489dee6f34474b3fc31c514009c6c2650985abf0ad434d620a0aea245f`, not the
listed `1b9f2896fe464b0d66e90fc689e5a3d1c557ddd42175e0219517a1a1202f3521`;
neither is used as proof.

## Once-only Linux/host consumer source boundary

`src/nand2linux/tools/tests/test_console_reset.py` compiles the C helper with
fake MMIO: every single-bit wrong capability/status, read-only check, one aligned
REQUEST write and key. Host fakes exercise Session ownership, paced writes, raw
receive logging and the durable guest guard: every uncertain request-byte
boundary, cancellation/restart, quiet-RX refusal, wrong/missing/prequeued ROM
bytes, late reads/writes, persistence and completion failure must prevent replay.
For DMA v3/v4 the guest stores nothing before an exact nonce-matched commit line;
the host persists the nonce before dispatch, requires the arming marker, sends
one commit at 2 Mbaud, drains TX and proves fresh loader identity with one `I`
(v4: 2 Mbaud, no rate change; v3: after a change to 500000). The source consumer
supports equal attested 500000 rates (v2 profiles) and explicit 115200 (v1),
rejecting mixed rates, and has no supplied reset-capable deployment; the
[console SPEC](../../../tools/n2l-console/SPEC.md#once-only-warm-reset-consumer)
owns its bound. These checks prove no RV32 code generation, `/dev/mem`
permissions, HDL or physical reset.

## Controller100 / CPU25 acceptance

The supervisor and MC stay in the CPU domain. The timed pin campaign exercises a
commit from the old slow sampled safe view with pending intent effective through
aligned consumption (including ages at and above the optional interval), eight
REFRESH commands and MODE, one held reinit completion and memory readback.
Composed boot-DMA tests add warm reload and injected late readiness/drain
faults. The controller crossing campaign checks off-edge cold assertion, safe
IO/OE and no stale completion during release. The reset/SVA admission is owned
by [platform DV](../platform/DV.md#exact-resetsva-diagnostic-admission).

Remaining obligations: public-port requests during cache miss, dirty writeback,
LR/SC, TLB walk, bus response, UART traffic, display update and SDRAM refresh
with full boot-state restoration, no stale response, finite release in all clock
phases and no PLL/configuration reset; a PC-only implementation must fail. Quartus
and physical one-shot reset/boot checks are separate root-authorized gates.

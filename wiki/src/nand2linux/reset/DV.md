# Warm reset verification obligations

## Executed evidence and qualification boundary

The following recorded results establish scoped execution of the sources they
ran on, not runs of any later source. Result hashes below identify immutable
records; recorded failures are not erased.

| Gate | PASS result SHA256 |
| --- | --- |
| Supervisor contract,242 cycles/five requests | `109525ad7b85fd7523aefe17321b408bbd9155c8e72f3ed9ef1c954b4d34f83f` |
| Composed SoC reset | `bf8addaebcaaa638c486fe99bace3b12144a30b1fa40b7b86403f0dc4532b923` |
| Four dirty-eviction/LRSC/UART/Sv32 stalls | `edffd6863306bb32cf258c6673655b24556e0dc9ce75040e5e8a87349975aa6b` |
| SDRAM engine25MHz | `9c5738edbc5097ef5d9f8dab44925640252462b1db580b3b397567c91c804ef8` |
| SDRAM engine12.5MHz board profile | `3184724abcd91721e3023e2df79d82fd72cfb24e69d061c1ac24f0f9cb60882c` |
| Active consumers/response overlap | `8993f51e2789a63a67ab2d221360b6f1966b86dcac770430eafa3bddfb747163` |
| Active consumers/refresh coincidence | `7fbe39cc656b29d24d4a94891f95c5a70587df23550e6ca0a875eabdee116a68` |
| Current reset synchronizer | `329926dc3bbb99f3507079a8938f4afbd4da0e81f818e5e8394ca51c3b55803a` |
| Software/MMIO→ROM, two resets/three banner-P epochs | `4f9b0c319d6561e699c80a6052acfae9b1d66dc53e9c25d2d433f4680b146224` |

The consumer03 executions include nondefault active display, response/refresh
coincidences and two pixel phases; the consumer01/02 failures remain recorded.
The clock-reset002 XML-copy discrepancy below is unresolved; it is
not used as the synchronizer proof. These finite digital witnesses do
not prove arbitrary races, analog reset/PLL/electrical behavior or RAM persistence.

The native build produced SOF
`aa76a7370da44b73b276d4be9dd639783b3dd74950fab0d14a479f83e5e4325d`.
Compile/STA completed; independent exact-artifact RAM/clocks/corners/diagnostic
qualification is the separate fit-verdict PASS
`a135ca4dead75ce2a58ea88817d9a04cb669c202a39406ee258ed3dca3eb1113`.
Original run `eeea1f7c44c71040502c80b322f5c53cff072a0a938343bc76b8ef1b7f4ecbd4`
and replay `431cde8bf596c2f5543cd458c00fcdfb27d23b363caaa7786e4069a1ddb9a8ff`
both remain FAIL. Reviewed synthesis-excluded assertion and tied-off host-path
source-cone differences permit only that exact board artifact's attribution,
not a new fit or blanket current-head equivalence.

### Physical Linux-to-ROM observation

One independently reviewed operation used the aa76 SOF above, deployment
`533efbeffc6d90bebbf2793cd5227861cdb0edab4bea7df7090f60ab493906e8`, and helper
`b973c85bb22dfffba24fe64424233c5a4aae7ee16878ad28dd1743bcc85460a5`.
Fresh Linux sync/helper hash and CAP57520100/STATUS00000040 checks preceded
quiet observation and durable UNKNOWN. Exactly one20-byte helper request was
followed by the fresh complete ROM banner, a separate quiet boundary and one P;
exact ACK/N2L1 completed handback. Aggregate elapsed8.784232s, intent-to-complete
0.909436s, within the reviewed45/2/10s bounds. No retry, programming, power cycle
or baud change occurred during the operation.

| Immutable reset-only prefix | Bytes | SHA256 |
| --- | ---: | --- |
| Events | 9403 | `975e4c1f1f25f429b2b091090bafcb66d814767848ca22f2e75af32070cc798d` |
| RX | 2140 | `4857738a7b032da23d41a73312b57c1862407640e36032cb51716fd8bdbb4344` |
| TX | 1030 | `5610ef3e57abc88982df052f8ca53ca35efbabf38da7476903644eb5445737e2` |

This proves one physical software-requested return to the existing ROM, not
graceful Linux shutdown, CFM identity or data persistence. The separate post-reset
boot below supplies a distinct observation; neither operation authorizes another
request or replaces final exact-head aggregate review.

### Controlled post-reset Linux boot

The same host tools and aa76 SRAM deployment then completed one explicitly
confirmed load and separate GO under profile
`ff9b1baf845bc16dcf6abfefa4d80fa3d3270f34b7c2673f0c87d5eb382c91a1`.
No intervening reset, programming, fallback, retry or relay operation occurred.
LOAD verified21,764,668bytes in709.775111946s; GO separately verified the same
21,764,668bytes in527.564852167s without writes before its one G. The subsequent
OpenSBI1.3.1/Linux6.12.109 boot reached a fresh prompt and exact post-G Linux
sync in 28.528251063s, within 120s. This is actual execution with its
separately reviewed loader binding, not execution of any later source.

| Immutable post-boot prefix | Bytes | SHA256 |
| --- | ---: | --- |
| Events | 18289114 | `d91146eb9273d6482479f98485d13b4218dec0937898fd808101c3ff2de68fdc` |
| RX | 43601669 | `54032abffb05ec08a4a74fbc0f1ef72503614e3d67da5a35aad8de2f53601a9f` |
| TX | 5194317 | `19d0e3d19501db4fa787e8e8f0e3724752b98feee850e574a1fed6f6c887c0fa` |

The actual boot suffix begins at RX43594890, after loader payload/readback,
and includes the12.5MHz timer, VGA80x30, UART and PS/2 driver registration,
init and checked shell. One NUL in OpenSBI artwork and the devtmpfs Resource
busy diagnostic remain retained; no panic was observed, but no blanket
warning-free boot is claimed. No physical keyboard was connected, so driver
registration is not keyboard→VT proof. Readback is CPU/cache-visible, not
backing-SDRAM persistence. This post-reset boot does not establish
relay/Files/input/performance acceptance or graceful Linux shutdown.

## Once-only Linux/host consumer source boundary

`src/nand2linux/tools/tests/test_console_reset.py` includes the actual C helper
with fake MMIO, checking all single-bit wrong-capability/status cases, read-only
check, and one aligned REQUEST write/key. Host fakes exercise actual Session
operation ownership, paced writes, raw receive logging and durable guest guard:
every uncertain request-byte boundary, cancellation/restart, quiet-RX refusal,
wrong/missing/prequeued ROM bytes, late reads/writes, persistence failure and
post-observation completion failure must prevent replay or usable Linux state.
For DMA v3 and v4, the guest must not store before an exact nonce-matched commit line;
wrong, stale, missing, or late input and tty failures must leave zero stores.
The host must persist the one-time nonce before dispatch, require its exact
arming marker, send one commit at 2 Mbaud, drain TX and prove fresh loader
identity with one `I`: at 2 Mbaud with no rate change for v4 (the 2 Mbaud-only
DMA SOF), after a change to 500000 for v3. No marker or uncertain commit may be retried.
The strict shell echo/status/prompt parser is exercised before dispatch.

The source consumer supports equal attested500000 Linux/ROM rates through
v2 deployment profiles and explicit 115200 through v1. Tests reject
mixed rates and mismatched actual owner rates before any request. It requires
a completed explicit relay
handback, and has no supplied reset-capable deployment. Its finite bound is owned
by the [console specification](../../../tools/n2l-console/SPEC.md#once-only-warm-reset-consumer).
These host checks do not establish RV32 code generation, `/dev/mem` permissions,
integrated HDL, native image identity or physical reset. Those require separate
qualification.

## Board reset synchronizer unit boundary

`n2l_reset_sync_contract` directly tests the current product
[`n2l_reset_sync`](../../../../src/nand2linux/rtl/other/n2l_reset_sync.sv)
through only `clk`, `async_reset`, and `rst`. Assertion is asynchronous;
after deassertion, `rst` remains asserted through the first rising edge and
deasserts on the second. Assertion wins without waiting for a clock edge;
reassertion during release restarts the full two-edge qualification.

The [public-port test](../../../../src/nand2linux/dv/reset/test_reset_sync.py)
drives a 25 MHz clock, off-edge assertions/deassertions, two complete release
epochs and one interrupted release, with pre-edge and stable-state samples.
All observations are mandatory, including assertion before the next clock,
first-edge hold, exact second-edge release and final stable low. Seed102,
10 cycles (400ns), and a 60-second build/test wall cap are fixed. The actual
schedule completes in361ns; it neither inspects nor forces internal flops.

Run through `python3 tools/build/build.py test n2l_reset_sync_contract`.
No warning waiver, retained PLL wrapper, analog metastability, physical
recovery/removal or whole-SoC reset claim is implied. The recorded
qualification: 31 public samples/361ns, seed102, two completed releases and
one interrupted release, XML1/0/0/0 and no diagnostics/owned leftovers.
This supplies the remaining digital ref/SoC synchronizer qualification;
the existing warm-consumer phase-offset gates separately supply pixel release,
and vendor clock phase retains its existing native-only disposition.

The `clock-reset-002` XML-copy provenance is unresolved: the recorded copy
hashes `27dbe4489dee6f34474b3fc31c514009c6c2650985abf0ad434d620a0aea245f`,
not the listed `1b9f2896fe464b0d66e90fc689e5a3d1c557ddd42175e0219517a1a1202f3521`.
Neither is used to claim the synchronizer execution.

## Warm-consumer diagnostic boundary

Only `n2l_warm_consumers_response` and `n2l_warm_consumers_refresh` admit
`n2l_warm_consumers_lint.v`, first in their identical ordered source lists.
Its 386 relative/absolute path forms cover exactly 193
full-message identities (220 observed occurrences), not diagnostic categories
in general. The source/header closure, complete target metadata, control bytes,
membership, budgets and hierarchy are independently guarded. Source changes
invalidate this admission; uncontrolled warning exits remain inventory failures.

The subjects match the warm-ROM composition's current inventory except for
the exact top prefix of `u_loader.u_n2l_soc.rst_func_i`. The reported async use
is the PS/2 state storage; the synchronous use is the UART epoch-history
assertion `$past(!rst_func_i)`. Both retain the same functional reset and clock
bindings. This is not a reset-domain crossing waiver, nor permission to hide a
different net or disable the assertion. Shared product/header bytes are equal;
the reviewed consumer-port fixture and passive wrapper have no new diagnostic
subjects. Clocked RTL without simulation delays accounts for timescale messages;
bounded projection/package/constant-comparison subjects retain their existing
owning rationale. Blocking assignments belong only to the simulation SDRAM
model. The two cache-occupancy outputs have no consumer because unsupported host
writes are rejected unconditionally; every functional cache consumer is
connected.

Host adversaries reject altered sources/headers, target scope or budgets,
missing/duplicate/broadened directives and changed reset hierarchy. No runtime
oracle, product logic, phase schedule or physical qualification follows from
these controls. Both runtime cases still require the continuous reset/consumer
oracle under separate120-second,320599-cycle,seed88 target budgets. The serial
campaign is bounded240 seconds/641198 cycles and requires BOTH targets PASS.

## Seeded consumer and coincidence discriminator

The two `n2l_warm_consumers_*` targets have scoped execution recorded above,
not a claim of arbitrary current-head acceptance. They reuse the real loader/SoC/UART PHY/SDRAM-pin composition
at SoC12.5MHz, pixel25MHz, refresh62/97 and simulation CL2. The loader fixture's
`DV_CONSUMER_PORTS` defaults disabled: only this wrapper opts into existing
host/debug/PS2 inputs. Passive DV taps observe actual consumer storage; they
cannot seed it, force responses, or change product arbitration/reset policy.
Existing warm-ROM inputs are explicitly tied inactive. Changed fixture hashes
require fresh diagnostic qualification; old control guards are not repinned
by this source checkpoint.

The unchanged qualified ROM receives a real W of four bytes to PS2 CONTROL.
After its CRC ACK, debug halt prevents software from draining the seeded state.
A real Set2 frame fills the enabled PS2 FIFO and raises source2. Real UART RX
fills its FIFO and raises source1. Public host MMIO seeds CLINT software/timer
interrupt state, PLIC priorities and both context enables/thresholds; claiming
source2 leaves a nonzero claim and independently pending source1. VGA control,
color and a text word are written/read through MMIO. Pixel-domain settings
must have synchronized and actually frame-latched the nondefault color. The
test waits for a real frame origin before queuing TX; both synchronized and
active settings must be nondefault at REQUEST acceptance. Raster counters
must advance. Merely setting bus registers while active settings still equal
their reset value is not accepted as display-reset coverage.

For nonvacuous TX queues, legal five-bit LCR timing makes the byte-interface
16550 producer faster than the fixed physical8N1 shifter. This deliberately
fills the real PHY queue as well as the UART queue; it is queued-reset stress,
not a claim that the board supports physical five-bit frames. Actual queue
counts and shifter busy must be nonzero at REQUEST acceptance, not merely
after setup. Missing setup or coincidence is failure, never coverage.

Two cases use pixel offsets1ns and21ns. One accepts REQUEST while an earlier
host read's registered DONE/data remains live; the other requires an actual
SDRAM REFRESH command on the immediately preceding device edge. Raw command
pins are sampled on host falling/DRAM rising; host offers are sampled before
their consuming rise and compared with post-edge acceptance count/state.
The host interface has no ready backpressure: this is a prior one-cycle
response overlap, **not** a fabricated held-host response. The held core
Q104 response is separate evidence.

At each edge consuming functional reset, UART queues/PHY state, PS2 enable,
FIFO/diagnostics/response, CLINT state, PLIC claim/config/pending and VGA
registers must match their owning boot defaults. The pixel checker separately
uses old-value two-flop reset recurrence and the actual pixel clock. It checks
raster counters and all three settings stages on reset and exact two-edge
release at both offsets. After release public MMIO readback checks defaults;
the text word must remain intact (there is no text/font RAM zero promise).
Fresh real UART TX and RX succeed without any intervening stale byte. CKE
stays high, fault remains clear, and independently derived phase bounds and
the minimum reset pulse remain mandatory. CPU halt stays asserted: ROM restart
and first retirement belong to the separate serial-ROM gate, not this one.

The finite budget is two320599-cycle cases,641198 total, seed88/120s each and
240s for the serial campaign. Each case
accounts for6500 cold-start clocks,32768 separately bounded initial-ROM work
clocks,16384 unchanged per-response work allowance,39 physical
ROM protocol frames at1080 clocks,128 host operations at three clocks, two
11-bit PS2 frames with32-clock half-periods, five additional UART frames,
two-frame PHY queue search, two97-clock refresh search intervals,512 halt
clocks and the model-derived warm phase sum. A further210003 SoC clocks cover
one800x525 raster at two pixel edges per SoC clock, four pixel edges for CDC,
frame-latch and phase alignment, plus one host observation edge. Real frame
commit is still required; the allowance does not substitute a delay for it.
These are additive allowances,
not timing assumptions used as witnesses; late phases fail the whole bound.
The initial-ROM allowance applies only to the first cold-banner byte after
platform-ready; every later byte keeps the16384+1080-clock response deadline.
The32768 value is a qualification allowance, not a proven worst-case RTL bound:
the exact binary CRC initialization alone executes256*(2+8*7+4)=15872
instructions, before counting257 BSS word clears, prologue/UART setup and
branch/cache/refresh waits. Recorded same-ROM evidence decodes its first byte
at 29694; platform-ready 5040 plus a plain 16384+1080 deadline would end at 22504,
before that known-good schedule. The first-byte deadline for that schedule
is 38888. A late byte, wrong byte or subsequent byte exceeding its original
deadline still fails; neither the wall ceiling nor positive witnesses relax.

Each case saves bounded startup diagnostics even on failure: first retirement,
first reset-vector retirement, first fully decoded physical frame, latest
retirement count/PC/reset/ready/TX state and at most32 checkpoints at2048-cycle
spacing until the first byte. These records explain progress; they are not a
replacement for the continuously checked wire, reset or consumer oracle.
Host tests run the actual byte-wait helper against the known29694 arrival,
reject a 22504 budget and arrivals at/beyond38888, and verify that the
startup allowance never carries into the second byte. No timeout extension or
automatic retry is authorized if120 seconds per scenario proves insufficient.

Each registry target selects one fixed testcase calling the same complete
scenario implementation: response with pixel offset1ns and refresh with21ns.
Both retain the full startup, nondefault active VGA frame, seeded queues,
coincidence, reset/default/readback and fresh-UART checks. Neither is a reduced
case. A combined target would need more than the 120 s allowance. One
observed full response scenario required about100.9s of simulation execution;
therefore two full cases cannot responsibly be scheduled under that combined
wall cap. Separate exact-closure targets expose rather than hide the total
budget and preserve the requirement that both scenarios pass.

Cold-reset deassertion is driven two ns after the host falling edge, avoiding
the pixel rising edges at modulo40ns phases21ns and1ns for the two offsets.
It reaches the same following host edge. The exact two-stage pixel recurrence
is unchanged; no tolerance for an ambiguous sampled reset is permitted.
Each case owns both actual Clock drivers and explicitly stops them before the
next case. Cancellation cleanup contains no await and cannot suppress the
original failure; the normal inter-case settling delay occurs only after the
finally block. Host tests cover both release phases, stopped child clocks,
cancellation before the offset starts, no overlapping drivers between cases
and cancellation propagation. Any pixel mismatch saves its exact pre/post
pair before re-raising the assertion.
The host tests reject empty seeded consumers, stale reset defaults, absent
physical refresh, missing prior host reply, duplicate acceptance and wrong
pixel reset/settings recurrence. They exercise the actual pre/post sampling
helpers with values changing across the consuming edge. They do not replace
uncontrolled strict inventory and an independently admitted behavior run.

## Serial ROM restart discriminator

`n2l_warm_rom_handshake` is a separately admitted, executed composed gate
over the existing loader/SoC/real UART PHY/pin-level SDRAM model. It uses
`n2l_warm_rom_fixture` to select the explicit 12.5 MHz-unit SoC clock
(`CLK_SCALE` 1), pixel25MHz and refresh62/97 profile. Model capture remains CL2; this is not
physical SDRAM CL1 or PLL/reset-pin timing proof. Existing loader targets retain
their prior default refresh160/195 and SOC_CLK_HZ parameter values; they are
not retrospectively relabeled board-profile executions.

The loader fixture connects its PHY reset to the SoC's exported `rst_func`,
matching `n2l_de2_115`, not only the external cold reset. This is a DV wiring
correction, not a product reset change. Passive public observations sample actual
supervisor acceptance and the first architectural Q104 offer at their consuming
edge. Acceptance count is cold-reset-only; retirement count and first-record
latch reset on functional reset. The first record is captured exactly once and
cannot be overwritten by a later reset-vector visit. Software observes only
the unchanged capability/status/request contract, not these DV counters.

The test binds the already-qualified ROM hex/binary and its initial instruction;
it builds no firmware. After cold banner, P identity and capability/status reads,
a complete wrong-key W must ACK normally without accepting reset. One malformed
real RX frame must first make PHY error count nonzero. The valid W REQUEST sends
only header/key payload, then holds RX idle: the ROM stores before requesting
CRC, so reset deliberately interrupts that command. No speculative CRC tail is
sent and no CRC/rollback acceptance is claimed for the interrupted W.

A second epoch loads a small literal guest program through the existing W/G
protocol. It polls READY, writes UART THR with SB (only lane0, mask1), waits32
NOPs, then writes REQUEST with SW (all lanes, mask15). A word-wide THR write
would also overwrite IER/FCR/LCR and can clear the byte just enqueued; actual
retirement checks reject that width rather than assuming every THR-address
store starts transmission. Host adversaries reject the old SW opcode/mask15,
other adjacent-lane masks and wrong address/data/PC; the32NOP placement remains
exact.
NOP duration is stimulus, not evidence: actual public PHY `tx_busy` must be high
both at request acceptance and at the first edge consuming functional reset.
The cycle-sampled 8N1 decoder may abort a partial TX frame only on an observed
reset; otherwise malformed framing fails. Reset must clear PHY busy/valid/error
state and make TX idle at the consuming edge. A new complete banner and P
identity must succeed after each reset at the restored divisor. This proves
active-shifter truncation and exercised RX-error reset, not arbitrary nonempty
FIFO patterns or physical UART voltage/timing.

The observer runs before REQUEST, compares pre-edge offers against post-edge
count/latch results, enforces the independently derived warm phase bounds and
minimum16-cycle pulse, requires CKE stay high/no fault/readiness, and identifies
the actual first post-reset ROM instruction. Missing live TX, acceptance, pulse,
first retirement or protocol phase is a failure, never a skipped case. Seed88,
6M-cycle/300s whole-case ceiling; no implicit retry. Host adversaries reject
wrong first PC/instruction, delayed or overwritten first latch, short pulse,
missing epoch, duplicate acceptance, uncleared PHY state, vacuous RX/TX setup,
and wire-frame truncation without reset. The actual sampling coroutine is
checked with pre/post values that differ across the consuming edge.

The uncontrolled strict inventory contains218 warning occurrences/191 unique
category/file/full-message subjects. Its rc1 remains inventory evidence, not
lint or behavior acceptance. `n2l_warm_rom_lint.v` admits only those191 subjects
through382 relative/slash-bounded absolute-path directives for this target.
(#301 pruned every rule pair that no longer matches a diagnostic of this target:
`TIMESCALEMOD`, now that it sets its timescale, and subjects that no longer exist;
the control now holds 270 directives.)
Compared with the prior217-subject loader inventory,216 occurrences are exact
matches; the reset subject changes hierarchy and one fixture projection appears:

- The fixture's `retire_Q104H[112:35,33:0]` is CSR metadata plus trap cause and
  privilege, not required first-retirement identity or memory/RF information.
  Trap bit34, PC/instruction and the existing memory/RF public ports remain
  connected. This exact projection disposition does not permit unused first
  record fields or deletion of those observations.
- `n2l_warm_rom_fixture.u_loader.u_n2l_soc.rst_func_i` has the same reported
  asynchronous consumer in PS2 reset and synchronous consumer solely in the
  UART source assertion's `$past(!rst_func_i)`. The reset is not functional
  synchronous data there. The wrapper changes hierarchy, not product reset
  wiring or assertion semantics. Actual PHY reset now follows the board's
  exported functional reset; this disposition does not prove physical reset
  release timing or permit an arbitrary reset-domain crossing.
- The216 unchanged occurrences retain the owning loader/platform rationale:
  unused package definitions and documented packed projections, module
  timescales without delayed behavior, blocking assignments in the portable
  pin model's procedural bookkeeping, and the PLIC assertion's bounded-ID
  comparison. No controller, model behavior, assertion or product source is
  changed to silence diagnostics; no warning-class waiver is admitted.

The guard binds all51 ordered HDL sources and both macro headers, the exact
control body, sole target membership, top/profile/seed/budget/test identity.
Adversaries reject every source/header drift, other hierarchy/range/message,
broadened path/category, missing/duplicate controls and target/budget changes.
Independent disposition review and actual behavior execution remain required.
Existing loader control guards
remain fail-closed for the changed fixture; their source pins are not renewed
from old results. Whole warm-reset acceptance requires independent aggregate review and authorized
physical acceptance; the executed gate is attributed only to its tabled source.

The independent Python model rejects invalid requests, enforces finite waits,
keeps old epoch completions inaccessible and refuses duplicate requests while
busy/faulted. It is not RTL/reset proof. Model time bounds are supplied by a test;
they do not assign implementation timing.

Adverse model vectors cover held/repeated requests, hung quiescence and late-safe
rejection, completion exactly at the wait bound, repeated warm epochs, and cold
reset priority from every phase including fault. Held cold reset advances the
oracle epoch only once; stale completions remain invisible after initialization.

Asserted public-port verification must request reset during cache miss, dirty
writeback, LR/SC, TLB walk, bus response, UART traffic, display update and SDRAM
refresh. Verify full boot-state restoration, no stale response, finite release in
all clock phases and no PLL/configuration reset. A PC-only implementation must
fail these tests. Quartus and physical one-shot reset/boot checks remain separate
root-authorized gates; no build or device work is granted here.

The companion [registered refresh-boundary tests](../../../../src/nand2linux/dv/reset/test_refresh_boundary.py)
exercise the [MAS recurrence](MAS.md#registered-refresh-boundary-model-contract)
without replacing the approved lifecycle model. Directed cases cover optional
refresh followed by pending rise, offer withdrawal/reassertion, pending drop
after irreversible commit acceptance, last-safe/first-unsafe ages, mandatory
refresh, wait-age progression and once-only consumption. Illegal commits still
raise; no assertion is waived. Exhaustive six-cycle pending patterns cover every
initial age0..195 and0..97 for the two source-handoff timing profiles, with an
independent temporal check of the two-cycle grant/acceptance history.

Run the complete bounded model-only suite with:

```sh
timeout 10s python3 -B -Werror -m unittest discover -s src/nand2linux/dv/reset -v
```

These tests establish only this explicit model contract. Upstream drain capacity,
host pending ownership, old-response exclusion, REINIT timing, release consumers
and the full implementation deadline are separate obligations. An unguarded
safe-offer recurrence is not usable as a safety proof. Model changes
alone are not implementation repair or proof; the separate executed RTL gates
above provide their own bounded witnesses.

## Warm-reset supervisor block

[`warm_reset_block_model.py`](../../../../src/nand2linux/dv/reset/warm_reset_block_model.py)
is the cycle model of the block's public ports, written from the MAS phase
table; [`test_warm_reset_block.py`](../../../../src/nand2linux/dv/reset/test_warm_reset_block.py)
covers register reads on both arms for every window word, every single-field
request deviation and every lane mask, the held request under a stall, the
once-only acceptance while busy, the STATUS bits, the nominal phase outputs,
the one-shot commit, pulse/REINIT ordering both ways, repeated epochs, exit
exactly on each bound and fault one cycle later, the late SAFE_WAIT offer,
fail-closed sticky FAULT outputs from every phase, cold-reset priority from
every phase including a held reset, the handshake composed with
`RefreshBoundaryModel` for every initial age of both timing profiles (one
commit, one REINIT), the refinement of `ResetModel`'s phases, and exhaustive
three-cycle input patterns from every phase, the epoch quarantine from the
commit through release (never during the drain, held for a fault after the
commit), the readiness composition, the SAFE_WAIT minimum bound against the
registered engine (bound 2 faults, bound 3 commits, both profiles) and the
bound derivation for both profiles (the closed-form drain bound dominates the
exact fixed point 731 / 763 by at most two refreshes). The complete model
suite command above runs them together (36 tests).

`n2l_warm_reset_contract` (`src/nand2linux/cfg/targets.json`, control file
first) compiles `n2l_pkg`, the block and
[`n2l_warm_reset_fixture`](../../../../src/nand2linux/dv/reset/n2l_warm_reset_fixture.sv)
(DV bounds 8/8/4/16/16, exported on ports the oracle reads back) and runs
[`test_warm_reset_rtl.py`](../../../../src/nand2linux/dv/reset/test_warm_reset_rtl.py):
the fixture is driven at falling edges and every output port is compared with
the model at every rising edge through reads, deviations, a held request, one
nominal sequence with a stubbed engine, a hung drain that faults and stays
faulted, a cold-reset recovery and a late offer. Seed 88, 12.5 MHz, 1024
cycles, 60 s. Its warning-qualified asserted execution is recorded above at
the exact source head. The block reads its integrated register offsets from
`n2l_pkg`; model success alone does not substitute for this RTL execution.

`n2l_warm_reset_soc` (halt-regression closure and control file, top
`n2l_halt_fixture`) runs
[`test_warm_reset_soc.py`](../../../../src/nand2linux/dv/reset/test_warm_reset_soc.py)
on the composed SoC over the pin-level SDRAM model through public ports only:
cold readiness (`platform_ready`) and the warm-reset capability/status words on
the host arm, invalid keyed writes (wrong key, partial lanes, wrong word,
wrong offset) leaving STATUS untouched, then two accepted requests each
observed as `warm_busy`, `rst_func` held for the pulse, the device CKE pin
never lowered, no fault, readiness and STATUS accepting again and retirement
from the reset vector in the new epoch. Its It also polls STATUS from the host arm while the
supervisor is quiescing (ERROR replies) and requires the commit to happen
anyway. `max_cycles` (24933) is the derived budget
`startup + 2 x (warm bounds + startup) + 23 host calls x 3 + load` and the
test asserts the equality. Seed 88, 25 MHz, 600 s. Its executed result is
recorded above; the integrated map constants remain part of its source closure.

### Injected stalls and composed stall cases

Injected timeouts are exercised where the handshake inputs are public ports,
the unit target `n2l_warm_reset_contract`
([`test_warm_reset_rtl.py`](../../../../src/nand2linux/dv/reset/test_warm_reset_rtl.py)):
hung drain (QUIESCE bound expires, FAULT, `rst_warm` never asserted), the
SAFE_WAIT offer first sampled in the bound-th cycle (FAULT, never a late
commit), REINIT never completing (RESET_HOLD bound, FAULT with `rst_warm` and
the quarantine held, no re-admission), readiness never returning (RELEASE_WAIT
bound, FAULT with admission stopped and the quarantine held, `rst_warm`
released), and cold-reset recovery from each. The canonical `n2l_halt_fixture`
has no injection hook and none was added: forcing SoC internals would break
its public-port contract, so these four cases are not repeated on the
composed SoC.

`n2l_sdram_warm_engine` (unit control file first; the production
`n2l_sdram_ctrl` under
[`n2l_sdram_warm_fixture`](../../../../src/nand2linux/dv/reset/n2l_sdram_warm_fixture.sv),
no device model; the oracle
[`test_sdram_warm_engine.py`](../../../../src/nand2linux/dv/reset/test_sdram_warm_engine.py)
decodes CS#/RAS#/CAS#/WE#/A10/mode word/CKE every cycle) covers the 25 MHz
(160/195) refresh profile of the DE2-115 and simulation: park from IDLE,
pending-qualified offer within the derived SAFE bound (offer visible only at
age <= R-2), one-cycle commit never on a REFRESH edge nor at age >= R, the
REINIT chain PRECHARGE ALL / eight REFRESH / MODE with CKE high, `initialized`
low from the commit until MODE and high from MODE on, `reinit_done` pulsing
exactly once after MODE, `engine_ready`, `refresh_count` unchanged (the REINIT
refreshes run in the INIT_REFRESH phase, which `refresh_issued` does not
count); the coincidence case raises pending below INTERVAL with the commit
withheld: no REFRESH across [INTERVAL, R), exactly one mandatory refresh at
age >= R before the commit with the offer withdrawn on that edge, then offer
and commit; and park release without a commit returns the engine to IDLE.
`max_cycles` = POWERUP + 64 + (DEADLINE + 8) + 3 x (3 x DEADLINE + 88 +
DEADLINE + 8) (age alignment and per-case re-alignment included), asserted
in-test.

An offer first observed after edge N remains pending through the supervisor
acceptance edge N+1; the test presents the registered commit for engine
consumption at N+2. It must not reply combinationally to the new offer.
Supervisor stimulus changes just after the host rising edge and settles
before the host falling edge, which is the device's DRAM_CLK rising edge.
The oracle captures command/address/bank/initialized/done together at that
device edge, then checks the counter on the following host rising edge.
The commit-consumption device cycle can carry NOP; the next device sample's
PRECHARGE ALL is retained in the full REINIT sequence. Post-host state must
not replace a prior physical command/address observation.
Host tests in `test_engine_sample_timing.py` reject early commit, missing
pending/offer, lost or fabricated first-command samples, input drives after
the device edge, and counter misattribution across changed post-edge pins.
The age tracker records the pre-consumption device age and advances to zero
after a sampled REFRESH, matching the controller's post-host state. They do not
replace asserted RTL execution of either profile.

Parked periodic refresh emits REFRESH directly in the SAFE_HOLD cycle at
the mandatory age, or at the optional interval without pending intent; the
next edge installs age zero and the existing tRC wait, returning to
SAFE_HOLD. The periodic counter includes that direct command exactly once
and excludes INIT_REFRESH commands during cold initialization and REINIT.
The same-edge mandatory assertion remains required; dispatching to a later
REFRESH phase does not satisfy this pin-level contract.
The pin observer checks every periodic command's counter increment on the
following edge, including an explicit pending-low parked refresh at INTERVAL,
and no increments for initialization commands. Missing or repeated direct
increments fail independently of the final refresh total.
After observing the optional command, the deferral case raises pending at
INTERVAL-1 before the next optional boundary and checks the no-refresh span
across INTERVAL. Its age-alignment wait is finite; it cannot wait for an age
that a direct optional refresh continuously resets before observation.

`n2l_warm_reset_soc_stalls` (halt-regression closure and control file)
runs [`test_warm_reset_soc_stalls.py`](../../../../src/nand2linux/dv/reset/test_warm_reset_soc_stalls.py):
for each hand-assembled program of
[`stall_programs.py`](../../../../src/nand2linux/dv/reset/stall_programs.py)
(a dirty-eviction store stream, an `lr.w`/`sc.w` loop with a live reservation,
16550 THR byte-interface writes, S-mode loads with `sfence.vma`
forcing Sv32 walks; encodings checked by
[`test_rv32_words.py`](../../../../src/nand2linux/dv/reset/test_rv32_words.py)),
the program is loaded under reset, then a finite phase search uses the original
per-program cycle allowance (400/300/300/600). Absence of the required phase
fails, not skips. The read-only fixture `warm_live` bits witness an accepted,
unreturned D-cache fill owner (bit 3), a queued MC writeback (bit 2), an active
Sv32 walker (bit 1) or a live LR reservation (bit 0). The dirty-eviction phase
requires bits 3 and 2 together, so reset is requested while a store-miss fill
and a dirty writeback are both outstanding. Their source
bindings are checked in `test_warm_stall_fixture.py`; there is no force or
product RTL modification. At a falling edge after device sampling, the test
selects a live phase, drives the single keyed host request after a 1ns settling
offset and before the next rising edge. The fixture snapshots actual supervisor
`request_accept`, live state and `model_writes` at that rising edge before NBA.
The accepted counter must advance exactly once and the selected phase must
still be live in that snapshot. A phase that disappears before acceptance fails
without retry. The dirty-case predicate is a nonempty writeback queue, not a
write whose command may already have reached pins. A write before acceptance
is included in the baseline and cannot satisfy post-acceptance drain progress.

The oracle then requires no fault, busy, reset held for the pulse, CKE high,
readiness and STATUS accepting. LR reservation and walker state must clear
while functional reset is held. The fixture latches the first public retirement
event after each functional reset, using the same pre-edge event as its existing
retirement counter; later events cannot overwrite it. The test requires that
first record's exact reset PC and first program word, with no trap, rather than
sampling some later PC in the reset page. The dirty case additionally requires
at least one model write strictly after acceptance and before functional reset.
Host adversaries in `test_stall_observation.py` exercise the actual request
coroutine, finite search failure, wrong acceptance count/live snapshot and
pre-acceptance write attribution; source adversaries reject observation at the
wrong edge, late/busy-based baselines and overwritten/stale first retirement.

UART observes a byte before the request on the 16550 byte interface only.
The halt fixture has no serial PHY and uses fast simulated TX. Actual PHY
shifter/FIFO reset, truncation, and per-clock board release are an explicit
separate acceptance gate; this case is not a substitute or a PHY PASS.
`max_cycles` (66428) is the summed derived budget, asserted in-test.

The stress observer adds only DV public outputs and passive source-hierarchy
taps; Python never reads generated simulator internals. The ROM wrapper has
typed passive sinks for these additional observations and does not gain warm
restart coverage. Its uncontrolled strict inventory has exactly the same226
subjects/full messages/multiplicities as the base warm inventory. The
warm-closure digest binds these passive observations without broadening either
control. Strict rc1 remains inventory only; asserted stress behavior is still
required. The separate ROM-top digest is fail-closed.

### Warm SoC diagnostic admission

The shared halt fixture retains `halted_only_when_requested` during warm
activity: halted implies external halt OR public `warm_busy`, not just the
external debug input. The SoC ORs the supervisor's quiesce request into the
CPU halt request; quiesce and public busy are the same registered-phase
predicate. Epoch quarantine is not a substitute because it starts after the
pre-commit drain. The assertion keeps its clock, cold-reset guard and fatal
behavior; unsolicited acknowledgement with both requests low still fails.
`test_halt_fixture_warm_request.py` guards these bindings and rejects missing
request terms, unconditional truth and disabling the invariant while busy.
The no-retirement-while-halted invariant is unchanged.

Only `n2l_warm_reset_soc` and `n2l_warm_reset_soc_stalls` add
`dv/reset/n2l_warm_soc_lint.v` immediately after the unchanged halt control.
The ordered 50 HDL files, common macro headers, top, visibility and 25 MHz
clock are bound by `test_warm_soc_admission.py`; both declared seeds remain88.
Strict uncontrolled inventory has225 warning occurrences:219 retain existing
exact halt dispositions; six new identities have these narrow rationales
(#301: only the `SYNCASYNCNET` subject still occurs on these targets; the
`TIMESCALEMOD` rules, now that both targets set their timescale, and the
`ext_irq_sources[2:1]` rule, no longer reported, were pruned):

- TIMESCALEMOD in `n2a_cdc_bit_sync.sv`, `n2a_ps2_rx.sv`, `n2l_ps2.sv` and
  `n2l_warm_reset.sv`: explicit clock edges and integer cycle bounds, with no
  simulation time delays or time queries. The fixture owns simulation units.
- UNUSEDSIGNAL for SoC `ext_irq_sources[2:1]`: the PLIC projection deliberately
  uses internal UART source1 and PS/2 FIFO source2 instead of these two external
  bits. Upper external sources and bit0 remain connected; source1/source2
  wiring assertions remain enabled.
- SYNCASYNCNET for exactly `n2l_halt_fixture.u_n2l_soc.rst_func_i`: PS/2 uses
  the required positive-edge asynchronous reset; the synchronous site reported
  by Verilator is solely `$past(!rst_func_i)` in the UART epoch-history SVA.
  This prevents comparison against a pre-reset UART epoch, not a functional
  reset-as-data clock crossing. PS/2 and the warm supervisor use the same SoC
  clock. `rst_func_i = rst || warm_rst`; warm release follows registered
  supervisor phase, while actual board cold reset comes from the two-flop
  destination-clock release synchronizer (`!KEY[0] || !pll_locked`).
  The [HAS](HAS.md) per-domain release requirement remains normative.
  This source rationale is not proof of analog recovery/removal, reset-tree
  skew/glitches, other clock-domain release, Quartus timing or physical reset.
  The halt fixture does not instantiate the board reset synchronizer.

The D-cache completion predicate consumes `write_complete`, so there is no
UNUSEDSIGNAL identity for it. The 225 full messages, files and multiplicities
are a subset of the shared 226-subject inventory. The shared halt control
keeps its inert exact unused-signal rule; no new subject or warning class is
admitted by this closure.

The companion has exactly12 file/full-message directives (relative and
slash-bounded absolute forms), no warning-class wildcard or `-Wno-fatal`.
Its hash, exact target membership and ordered HDL/header digest are checked
independently of the deliberately stale ROM digest. Mutation tests reject
different messages/files/rules, missing/duplicate/reordered controls, changed
HDL/headers, and admission into ROM or any other target. The original398 halt
directives remain byte-identical. Strict rc1 is inventory evidence, not a lint
or behavior PASS; each composed behavior gate must still execute independently.

### Posted dirty-victim completion witness

Between programs the existing loader asserts cold reset on a falling edge.
The core and fixture retirement counters use synchronous reset: at the first
rising edge the pre-edge Q104H offer can still be visible, but reset takes
priority over both architectural RF storage and fixture retirement counting.
The unconditional `no_retire_in_reset` assertion therefore requires every
sampled reset to produce no retirement offer at the **next** sample.
`reset_clears_retire_evidence` also requires zero count and tail there. Neither
assertion is disabled by reset, so a one-cycle reset is checked at its release
edge too. Host schedules reject lingering valid, stale/incremented counters
or tail, a same-edge/disabled assertion, and loss of reset priority. This does
not change cold-reset stimulus or the separately latched first warm-epoch
retirement check; it does not substitute for the HDL gate.

The stalls gate observes, without driving, the complete cache-to-MC posting
edge. `n2l_halt_fixture.warm_drain_sample` is latched at the host rising edge
from pre-NBA values. From bit0 to bit16 it contains: supervisor busy,
producers stopped, D-cache drained, MC drained, Q3 fill install, Q2 and Q3 issue,
Q3 read response, Q3 write completion, cache eviction, MC line-write input,
fetch request, data request, fill request, word write, functional reset,
cold reset. The two accompanying32-bit counters are the independently owned
cache eviction and MC line-write counters sampled at that same edge. The
**next** sample must increase each counter once for its preceding input
event, modulo2^32, unless the preceding functional reset cleared it.

`drain_observation.py` checks producer/input identity, no drained cache with
Q2/Q3 residue, no stopped producer with same-edge admission, and exactly-once
counter advancement. The dirty case must witness an actual Q3 fill with
its same-edge final eviction during warm drain; a phase miss fails, rather than being
counted as coverage. It also retains the separate device-model write delta
between actual reset-request acceptance and functional reset. Counter
conservation alone is not proof that the SDRAM received the write.

Host adversaries cover a final dirty-fill posting while MC reports its old
empty state, clean read/write fills, read/write hits and no-work completion;
they reject missing residue, premature stopped, dropped/extra posts,
missing/double/early counter increments, wrong reset priority and absent
phase witnesses. Source guards bind the existing Q2/Q3 signals and pre-edge
counter sampling; they are not a substitute for the asserted HDL stress
gate. No admission/backpressure or first-retirement oracle is relaxed.

The halt fixture alone covers25MHz, not the board profile or an active-refresh
coincidence. The separate board-profile consumer/ROM gates above supply their
scoped digital witnesses; native qualification and the physical observation
remain separately attributed. Adversarial cache/MC races beyond the exercised
programs and analog/electrical behavior are not exhaustively proved. The separate
controlled post-reset Linux boot above does not relax those evidence boundaries.


The 500000-baud warm-consumer refresh case aligns its TX burst to observed
public events rather than a boot-relative delay. With the CPU halted, it sends
one calibration byte through host THR, decodes that byte at the wire, and waits
for the PHY to drain. The monitor records the accepted host write and passive
console-to-PHY offer; their difference is the measured write-to-offer latency.
Three physical REFRESH commands establish two equal cadence intervals. An
unstable cadence, absent calibration event or undrained PHY fails the case.

The next burst's first THR write is placed after the last REFRESH by
`-(write_to_offer + 10 * bit_clks + 1) modulo refresh_period` edges, using a
full period for residue zero. The paced mux's second byte arrives one character
after its first offer; its nonempty FIFO pre-state is consumed one edge later.
The existing eight-byte burst supplies that second offer with the UART still
nonempty. Only public host writes drive the DUT; no divisor change, internal
forcing or refresh-parameter change creates the coincidence. The test does not
retry a burst until it gets a lucky overlap: the first queued busy-PHY witness
must meet the next physical REFRESH and the unchanged acceptance-edge oracle.
Calibration, placement and coincidence together are bounded by the existing
TX-search plus REFRESH-search allowance; the 320599-cycle case budget is unchanged.

The former fixed phase assumed a 64-edge physical REFRESH cadence and placed a
one-edge FIFO witness using an absolute boot-relative delay. It recurred with
a 32-edge physical cadence: a prior FIFO witness was gone by reset acceptance.
Cadence is now measured, not hardcoded as either value. Host-only adversaries
cover both cadences, changed offer latency, zero phase residue, and one-edge
misplacement. The original busy-but-empty-FIFO counterexample remains rejected.
The response case retains its existing TX phase. It observes the loader's
console-to-PHY offer while the shifter is busy, places the VGA host read on
that rising edge, checks its registered reply and the newly occupied PHY FIFO,
then requests warm reset on the next edge. The offer is a passive fixture
witness, not an injected handshake. This keeps the reply and queued byte
present at the actual acceptance edge despite changes in response latency.
A bounded diagnostic trace records queue transitions, physical REFRESH events
and the acceptance candidate. The Python edge sampler caches public VPI
handles while reading fresh values on every edge; its assertions and the
120-second per-scenario limit are unchanged.
Both cases still require a busy shifter and a nonempty PHY FIFO at the actual
reset-request acceptance edge, alongside all seeded peripheral,
response/refresh, reset-default and pixel-phase assertions. The clock,
aggregate search/case bounds and acceptance oracle are unchanged. Initial ROM traffic
uses 25 clocks per bit; the post-reset explicit DLL108 check uses 108.

## Controller100 / CPU25 acceptance

The #361 supervisor and MC remain in the CPU domain. The independent
`FAST_PROFILE` derives CPU bounds from BL4/CL+1 engine work and the 4:1
registered request/hold path; `test_warm_integration_budgets` binds both
fast composed target watchdogs to that derivation. Legacy watchdogs retain
the earlier conservative envelope, separately from the current x32 RTL
bounds in [reset MAS](MAS.md).

`n2l_warm_reset_soc_fast` and `n2l_warm_reset_soc_stalls_fast` cover supervisor
completion, dirty drain handoffs, LR/SC, UART and Sv32 live traffic under the
actual fast composition. The CKE witness begins ownership after cold reset
release first raises CKE and remains strict until the next external cold
assertion. It does not confuse CPU-synchronized cold release latency with a
warm loss of SDRAM ownership. The separate controller crossing campaign
checks off-edge cold assertion, safe IO/OE and no stale completion during
release; a retained async-reset implementation alone is not release proof.

The warm commit is based on the old slow sampled safe view. Pending intent
remains effective through the registered commit's aligned consumption,
including ages at and above the optional-refresh interval. The timed pin
campaign exercises this boundary, eight REFRESH commands and MODE, exactly
one held reinit completion and memory readback. Composed boot-DMA tests add
warm reload and injected late readiness/drain faults. Assertions and their
reset disable sampling/severity remain unchanged; the exact #361 reset/SVA
admission is owned by [platform DV](../platform/DV.md#exact-reset-sva-diagnostic-admission).

# PS/2 input DV

## Linux driver state regression

`python3 -B -Werror -m unittest src.nand2linux.tools.tests.test_ps2_driver`
compiles the actual driver tables, decoder, IRQ and open/close functions with
fake kernel input/MMIO boundaries, not a separate decoder model. It checks
plain/extended make, repeated make value2, break/orphan break, simultaneous
held modifier/key release on tagged errors, overflow/parity/frame/timeout
FIFO discard, prefix/Pause reset, post-error fresh make, unknown-code
non-release, clock-activity non-error, close/open and a stale IRQ after close.
Three deliberate source mutations (booleanized repeat, omitted release and
stale IRQ admission) must fail the harness. The input boundary models the
pinned Linux6.12.109 filtering of unchanged0/1 versus repeat2.
The [exact image003 qualification](../../../tools/n2l-linux/IMAGE003_QUALIFICATION.md)
separately records the completed kernel and project-driver build; it does not
turn this host harness into kernel execution evidence. Actual physical keyboard
delivery through Linux VT remains unproven; no attached-keyboard test is claimed.
Each native compilation is capped5s and
execution2s; no SDK, HDL or device is used. Locking is source-reviewed against
kernel callback semantics; single-threaded host tests do not prove SMP races.

## Retained RTL preparation record

This section preserves the original preparation checkpoint, not current
qualification status. Later exact executed G5/PS2/C6 evidence is indexed by the
[canonical consolidation map](../../../../src/nand2linux/cfg/consolidation_map.json)
and [platform DV](../platform/DV.md). In particular, C6 CPU software console
and precise-fault runs at1095fa024f77d377ff7e04b4098be7e966dfef85 are not
replaced or rerun by the userspace wrapper work. Neither is Linux-driver or
physical-keyboard evidence.

At the historical checkpoint, all Verilator targets below were **prepared and
not yet run**; only the
offline Python checks have executed. The Linux
targets are in the project registry
[`src/nand2linux/cfg/targets.json`](../../../../src/nand2linux/cfg/targets.json)
and the two common receiver contracts in the shared
[`cfg/targets.json`](../../../../cfg/targets.json) (the former standalone
`ps2_targets.json` was merged; no `--registry`). Plan
without launching: `python3 tools/build/build.py plan <target>`; `test` only in
a granted slot.

## Offline checks (executed)

`python3 -B -W error -m unittest src.nand2linux.dv.input.test_ps2
src.nand2linux.dv.input.test_ps2_bus src.nand2linux.dv.input.test_ps2_soc_fault`.
The deque/transaction oracle
([`ps2_model.py`](../../../../src/nand2linux/dv/input/ps2_model.py)) checks all byte/error combinations, raw prefixes, FIFO
full/pop/push/drop-new, draining, disable/control priority, timeout diagnostics
and clock rounding (2500 clocks at 12.5 MHz, 5000 at 25 MHz for 200 us). The
window oracle ([`ps2_bus_model.py`](../../../../src/nand2linux/dv/input/ps2_bus_model.py))
enumerates `access_legal` over every word offset, shift, width, atomic, PTE
and reserved-bit shape and the mcause each illegal shape must raise. The SoC
program test pins its instruction encodings and its derived cycle budget. These
are model checks, not SV execution.

## Isolated contracts (four targets)

`n2a_ps2_rx_contract`, `n2a_ps2_rx_contract_12m5`, `n2l_ps2_contract`,
`n2l_ps2_contract_12m5`: the unchanged receiver/peripheral fixtures and
coroutines of the standalone branch (public ports, seed 74, 1ns/1ps, 250000
cycles, 120 s; 40 ns or 80 ns period; 1/7/19 ns asynchronous pin phases). The
[common receiver DV](../../common/ps2/DV.md) owns the receiver matrix; the
Linux `public_port_fifo` matrix owns response stalls, all 15 non-full CONTROL
strobes, reserved bits, unchanged diagnostics on invalid writes,
clear-activity, full simultaneous stop/pop, pointer wrap, tagged frames,
reset/disable/abort at every partial-frame phase, the completed-stop/CONTROL
matrix and the held-valid case (zero pops while ready low, two distinct pops
for two ready/valid cycles). These four targets have not run in this
registry; earlier standalone passes are attributed to the standalone tree
(see the PR for provenance).

## Canonical bus contract (`n2l_ps2_bus_contract`)

Fixture [`n2l_ps2_bus_fixture`](../../../../src/nand2linux/dv/input/n2l_ps2_bus_fixture.sv):
the unchanged product `n2l_bus`, `n2l_plic` and `n2l_ps2` under a core-protocol
player (Q102H check inputs, Q103H request with `ready_Q103H`, Q105H response after two advancing edges),
the host port, the PS/2 pins, a UART source-1 stimulus and the two PLIC context
lines, at **12.5 MHz** (80 ns, 1ns/1ps, seed 74, 120000 cycles, 180 s). Its
target-local control file
[`n2l_ps2_bus_lint.v`](../../../../src/nand2linux/dv/input/n2l_ps2_bus_lint.v)
is listed first and carries exactly the package/bus/PLIC exemptions the unit
and halt controls already record for the same constructs (both path forms),
plus six exact fixture public-output `UNOPTFLAT` subjects. These are
`clint_req_o`, `vga_req_o`, `host_clint_req_o`,
`host_vga_req_o`, `warm_reset_req_o`, and `host_warm_reset_req_o` under
`n2l_ps2_bus_fixture`, not a class-wide exception. Each is a packed public
silence-witness output: the bus derives `wr_en` from independent decode and
command inputs, and derives `lane_wr_en` from that `wr_en` and the external
byte enable. No field feeds back into `wr_en`; the dependency graph terminates
at the inputs. The reported path is the unsplittable public vector through
`ASSIGNW` back to the same vector, not a bit-level combinational cycle. The
wrapper preserves these outputs and all 46 ports; only its internal PLIC
bundles cease to be public. Each module resides in its own matching-name DV
file, with `n2l_ps2_bus_dut.sv` immediately before the fixture in the source
list. Merely changing declaration order did not eliminate `DECLFILENAME`;
there is no exemption for that diagnostic. Neither module body changes.
`test_ps2_bus_lint.py` binds this rationale to exact bus/fixture bytes, isolated
target membership, full warning messages and the extracted field dependencies;
feedback, path, net and message mutations must be rejected. Fresh strict
inventory and behavior are required after a source change; these controls
alone are neither lint PASS nor behavior evidence. The source3035b69
uncontrolled inventory has303 subjects: only `DECLFILENAME` is removed from
the preceding304-subject order-only experiment, with no additions. The exact
ordered source/header closure is guarded alongside the rules; raw fatal-warning
exits are preserved as inventory-only results.

The current peripheral masks JTAG acceptance while reset is asserted. This
fixture keeps injection idle, so its bus/PLIC observation boundary and exact
warning controls stay unchanged. The source guard binds the updated peripheral
and ordered closure; the uncontrolled inventory comparison must retain the same
subjects, and the controlled behavioral test must pass before renewing those pins.

The controlled frontend also reports one later-stage `SYNCASYNCNET` subject:
`n2l_ps2_bus_fixture.reset_i`. Its asynchronous site is the peripheral's
`N2A_DFF_ARST_VAL` reset; its reported synchronous site is solely the fixture
request-acceptance assertion's `disable iff(reset_i)` reference. Both fixture
handshake assertions remain active and unchanged. The two path-form controls
match only that complete message and fixture path. The source guard pins the
peripheral, both fixture modules, bus and macro definitions; adverse checks
reject a different net, assertion/reset site, path, class or widened message.
This is one-clock DV reset/assertion bookkeeping, not a functional crossing
of reset as data. It grants no board reset-release/recovery/removal timing
approval or new reset behavior. The test drives reset away from its sampling
edge; physical synchronized release remains a separate composition contract.
The first controlled behavior attempt stopped on this warning before any test
ran; its failed build/XML absence remain preserved, not reclassified as PASS.

The coroutine
[`test_ps2_bus.py::ps2_bus_contract`](../../../../src/nand2linux/dv/input/test_ps2_bus.py)
covers, in order: reset state; the Q102H legality matrix (every word offset of
the window, all four shifts, read/write/reserved-bit/narrow/atomic/PTE shapes,
window edges, RAM/UART/PLIC not faulting) against the Python oracle with no pop
and no diagnostic change. The PS/2 upper-exclusive address `0x20000100` is
the adjacent mapped warm-reset window, not an unmapped address. A real Q103
read there must receive the fixture's tied-zero data without error and present
zero PS/2 requests; this proves routing, not warm-supervisor functionality.
`0x1ffffffc`, `0x20000200` and `0x20001000` must still fault. The window-local
PS/2 legality oracle continues to reject questions outside its own interval.
Then: enable, make/break/extended bytes (`1C F0 1C E0 75
E0 F0 75`) to a full FIFO, in-order drain with the level dropping on the final
pop, defined empty read; one-shot acceptance (a held DATA request across a
five-cycle stall is presented zero times, then accepted once; a distinct
back-to-back DATA request pops a second byte).

Full STATUS comparisons retain activity bit11: after receiving and draining
all bytes status is `0x802`, and disabling with one byte retained gives
`0x809`. Neither drain nor disable clears activity. CONTROL.clear_errors
explicitly clears it (and sticky error flags), so the empty status then is 2;
cold reset also yields 2. These expectations follow [HAS](HAS.md)'s STATUS and
CONTROL contract. Host checks exercise receive→drain→disable→clear
with retained byte identity; no masking of activity or weakened model equality.
The queue oracle also accepts an explicit clock-activity event from each
settled falling edge in the serial stimulus, independently of completed bytes.
An incomplete frame therefore retains both activity and timeout diagnostics
(`0xc02` with an empty FIFO). Timeout alone does not invent an edge. Host
adversaries distinguish these events and check disabled reception and CONTROL
abort/CLEAR_ERRORS priority against the [HAS](HAS.md) contract.

Host DATA/STATUS/CONTROL
commands answer ERROR with no pop and no enable change while the PLIC still
answers the host; parity/stop tags travelling with their bytes, sticky
diagnostics and `clear_errors`; an incomplete frame's timeout diagnostic with
no byte; nine bytes filling the FIFO and flagging overflow, the ninth dropped;
PLIC source 2 priority/enable/threshold, pending, claim returning 2, no
re-interrupt in service, complete re-pending while nonempty, disable masking
the level while keeping the byte, re-enable, UART source 1 claiming 1
unaffected; reset cancelling a posted response, emptying, disabling and the
legality check still live. Every read compares against the model's status and
head. The fixture restates the SoC handshake assertions and exposes the other
windows' request bundles.

## Whole-SoC precise faults (`n2l_ps2_soc_fault`)

Over the identical `n2l_halt_fixture` closure (public ports, SDRAM model,
25 MHz, seed 85, control file first; `max_cycles = (SDRAM_POWERUP_CYCLES +
1500) + 3000 + 8 = 9508`, asserted equal in the test), a literal-word RV32IMA
program ([`test_ps2_soc_fault.py`](../../../../src/nand2linux/dv/input/test_ps2_soc_fault.py),
no toolchain) installs an mepc+4 handler and executes: legal `lw STATUS` (2),
`sw CONTROL 1`, `lw CONTROL` (1); then `lb DATA`, `lh STATUS`, misaligned `lw
DATA+1`, `sw DATA`, `sb CONTROL`, `sw CONTROL 8`, `lw +0x58`, `amoswap.w
CONTROL`, `lw +0x200` (genuinely unmapped), `lw +0xfc`; plus legal
`lw DATA` (0) and `lw +0x100` (warm CAPABILITY `0x57520100`, no PS/2 pop).
The retire record must show exactly the causes `5 5 4 7 7 7 5 7 5 5` at the
expected PCs, the legal loads' values, no memory transaction on a trapping
record and exactly four word transactions into the window. IRQ delivery to the
CPU is not repeated here (PS/2 pins are idle in this composition); the PLIC
path is proven in the bus contract and the CPU's external-interrupt take by
the existing UART tests.

## CPU software consumer (`n2l_software_console`)

The opt-in public-pin wrapper enables real PS/2 serial input on the existing
halt/SDRAM composition. Default halt, ROM and G2 compositions keep PS/2 idle.
A literal 72-word image initializes text/font words, performs byte-lane text
updates, enables PS/2 and PLIC source 2, then reaches a setup marker. Debug
halt must acknowledge within the following 16 NOPs, before any DATA read.
Only then are six complete serial frames injected. Resumed software checks
STATUS, claims source 2, drains the six bytes in order, completes the source,
checks no pending claim, clears sticky activity, and writes a received byte
into text RAM. A coherent held host READ checks the final cached signature.
The independent decoder compares every PC/instruction, RF destination/value,
privilege, absence of CSR/traps and all 26 memory effects. Retirement is
sampled before the edge and verified against committed count/tail afterward;
the precise-fault target uses this same observation boundary.

At 25 MHz each serial half-bit is 1000 clocks; six frames require 132096
clocks including inter-frame gaps. Startup 6500, execution 7800 (fixed margin
plus 200 clocks per instruction-cache line), two halt bounds of 220, final
READ 200 and reset/terminal overhead give 147053 cycles, seed 74, wall cap
120 seconds. Setup pause misses, missing bytes, duplicate/drop effects,
wrong lanes/destinations and early consumer execution fail; no budget rises
are implicit. This is CPU software/MMIO evidence, not a Linux Set-2 driver,
interrupt-trap, raster/pixel, or physical keyboard claim.

The uncontrolled frontend at `4caadd6` reported 227 warnings (200 distinct
subjects), not lint PASS. Its prior 228-warning inventory at `4c84de42` found
a missing wrapper timescale; local 1ns/1ps declarations fixed that source
defect rather than suppressing it. The remaining 199 subjects match the
documented halt control; its bytes are unchanged. A two-path, full-message
software-target-only companion matches the remaining exact reset net
`n2l_software_console_fixture.u_fixture.u_n2l_soc.rst_func_i`. Its actual
sites are asynchronous PS/2 reset (`n2l_ps2.sv:114`) and synchronous UART SVA
history (`n2l_soc.sv:867`, `$past(!rst_func_i)`), not a new functional CDC path.
No assertion/reset logic is changed and this gives no physical reset-timing
approval. The target guard binds all 51 ordered HDL inputs, both headers,
top/options, companion/shared-control bytes and runtime oracle dependencies;
adversaries reject widening, missing rules, other consumers and source drift.

The three other changed elaborations were inventoried independently at
`4c84de42`: default halt, ROM and G2 each reported 227 warnings/200 subjects.
Each equals its accepted predecessor including full messages, sites and
multiplicity. Only changed fixture pins and ordered closure digests are
renewed; no existing control changes. Existing target objects stay unchanged.
Both behavior gates subsequently passed at exact `1095fa0`: software-consumer
seed74, 137566 cycles, 71 retirements/26 effects, six bytes
`1c f0 1c e0 75 f0`, source2 and coherent signature `0x600d0074`; corrected
fault seed85, 209740ns, exact ten causes and legal words. The software saved
artifact replays architectural effects, phase/count/tail and held READ;
actual data-pin driving/no-retire assertions remain live-test checks, not
independent electrical capture. The fault gate uses its live precise-retirement
oracle and XML/terminal, not a saved raw-record replay. Both had zero diagnostics
or owned leftovers. Hash-bound results are indexed in consolidation-map C6.
This does not relabel earlier long-running evidence as executed at this head.

## Recorded gates before any launch (historical initial integration)

- The halt-closure control `n2l_halt_lint.v` is frozen by hash and predates
  `n2l_ps2`/`n2a_ps2_rx`/the bus and package additions; its exact-message rules
  no longer describe this closure (for example the SoC's unused
  `ext_irq_sources` bits changed from `[1]` to `[2:1]`, new package constants are
  unused by the RTL). The ROM-shell closure digest and the control hashes in
  `test_rtl_paths.py` were deliberately NOT rotated: at this head
  `test_halt_lint_control_is_exact_first_in_its_targets_only` fails by design.
  Root's fresh strict no-control inventory, control re-review and repin in one
  reviewed commit are required before `n2l_halt_regression`,
  `n2l_linux_extensions`, `n2l_platform_registers`, `n2l_linux_shell`,
  `n2l_linux_rom_shell` or `n2l_ps2_soc_fault` may run.
- The loader smoke closure gained the three PS/2 sources; its diagram profile
  remains blocked as documented.
- The G3 SDRAM lint inventory (`test_sdram_g3_lint.py`) pins the bytes of
  `n2l_pkg.sv`, which the map commit and this integration extend; that pin is
  NOT advanced here and fails by design pending the G3 owner's re-inventory.
- The C3 structural guards (`test_soc_cleanup.py`) were advanced only for the
  intentional PS/2 deltas: the `n2l_soc` port list (`ps2_clk`, `ps2_data`) and
  the `u_n2l_bus` connections; every other instance pin is the edefe176 value.
- No Quartus compile, board programming, keyboard, electrical or timing
  evidence exists for this branch.

## Exact commands prepared for root

```sh
python3 tools/build/build.py test n2a_ps2_rx_contract
python3 tools/build/build.py test n2a_ps2_rx_contract_12m5
python3 tools/build/build.py test n2l_ps2_contract
python3 tools/build/build.py test n2l_ps2_contract_12m5
python3 tools/build/build.py test n2l_ps2_bus_contract
python3 tools/build/build.py test n2l_ps2_soc_fault      # after the halt-control gate
```

## Persistent console relay teardown

The actual C/PTY tests in `test_console_input.py` must cover both live and
workbench relays: fault a running session, send its owner-bound STOP, observe
complete END status1 and shell status1, then deliver VT input to the same boot
shell. This proves local RELEASE without disguising the failed session.
The transport-loss test must continue to prove that incomplete END never
releases keyboard ownership. Use explicitly compiled host-only console, peer,
relay and workbench binaries; these tests do not prove FPGA behavior.

With relay diagnostics enabled, the actual workbench test must verify a bounded
private file, successful full binary transfer metadata, frozen first-fault
metadata, observed STOP, and preserved nonzero result. Existing evidence files
must remain unchanged. Disabled diagnostics must produce no file. The target
build cache and Buildroot source staging include the diagnostic header.

## JTAG and physical input composition

Targets `n2l_jtag_keyboard_contract` (25 MHz default) and
`n2l_jtag_keyboard_contract_12m5` exercise the product endpoint with the existing
`n2l_ps2`, real serial receiver, eight-entry FIFO and local MMIO. The public-pin
fixture and `test_jtag_keyboard.py` never inspect private registers. Directed
wire/status assertions cover ordered Set-2 bytes, exact accepted/refused replay,
physical serial reception and parity tags, full FIFO and partial/zero refusal,
IR0/3 bypass and IR2 status with no submit, IR changes aborting partial scans,
short/long scan rejection, malformed framing and wrong sequence failing closed,
sequence wrap, busy-submission refusal without command overwrite, and stopped
TCK while system/physical input continues.

CONTROL collisions at each prefix0..3 cover enable, disable, clear FIFO and
clear diagnostics. A serial stop-edge collision proves physical priority over
JTAG; a full-FIFO simultaneous DATA pop accepts one new byte and returns the
old head. Reset at each offered prefix with stopped TCK clears FIFO/protocol
state and permits only a fresh sequence0 after synchronized release. Acceptance
is checked both at the public sink handshake and by draining DATA; the oracle
counts writes, never staging or bytes remaining after a software clear.

The existing PS/2 local/window/driver tests remain the compatibility gates.
UART hostbridge tests reject retired input while preserving console, VGA,
shared-window, mailbox, bulk and frame behavior. Native clocks/CDC/fit and any
physical evidence have separate owners; these tests grant no hardware slot.

`n2l_jtag_host_session` is the separately composed firstmate-owned target. It
runs the actual Python host session against this fixture, using the public
`Bench` scan/MMIO helpers. It covers physical input followed by ordered host
Set-2 bytes, zero/partial refusal with known-suffix resubmission, reconnection
from sequence/total, reply loss after Update-DR without replay, and FPGA reset
before the next submit stopping the host without a write. That composed test
complements the independent directed wire oracle rather than replacing it.

## JTAG SoC warning boundary

The canonical SoC fixtures tie the scan inputs idle and bind TDO to an explicitly
unused signal. Their public-depth instrumentation exposes two additional reset
vectors. `n2l_jtag_soc_lint.v` is included only in targets containing the product
SoC, immediately after the endpoint source; standalone endpoint tests remain
strict without this companion.

The companion admits `TIMESCALEMOD` only for `n2a_reset_sync` and
`n2l_jtag_keyboard`. Both are edge-driven RTL without delay expressions; the
existing fixture owns simulation time units. It also admits the full
`SYNCASYNCNET` message for the two named JTAG reset vectors in each of eleven
explicit fixture hierarchies. It has no wildcard net or diagnostic-class waiver.
The common reset vector shifts bit0 into bit1; bit1 asserts local reset
asynchronously and releases on its destination clock. The system release also
masks injection while the endpoint state is reset. These uses stay within that
local clock domain. Public packed-vector classification does not justify an
asynchronous timing exception in the FPGA.

`test_jtag_soc_lint.py` binds the common reset, endpoint and exact rules to their
source hashes, verifies the target boundary, and rejects wider classes, paths,
nets and duplicate rules. Changes require fresh strict lint of all eleven SoC
top compositions and representative behavior. Native stage-to-stage timing,
held-mailbox bounds and reset recovery/removal remain independent acceptance
requirements; this DV companion grants none of them.

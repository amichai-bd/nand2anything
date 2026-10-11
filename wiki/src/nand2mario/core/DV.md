# nand2mario core verification plan

## Strategy

The `n2m_timebase` focused target uses cocotb with Verilator and observes only
the public clock, reset, dot-enable and machine-cycle-enable ports. Two
independent Python phase models derive expected pulses from the specified
`65,536/390,625` dot ratio and `16,384/390,625` machine ratio; neither
inspects the RTL accumulator.

## Required checks

- Hold active-high synchronous reset across rising edges and require both
  enables low, then require the first machine pulse on active system edge 24
  and the first dot pulses on edges 6, 12, 18, 24, 30, 36, 42, 48.
- Compare every edge through the first five machine pulses with both Python
  models; every machine pulse must coincide with a dot pulse and be the
  fourth dot since the previous machine pulse.
- Assert reset from a nonzero phase and require the same phase-zero restart.
- Observe every pulse in one complete 390,625-system-edge reduced-ratio period:
  exactly 16,384 machine pulses, each at `ceil(k * 390625 / 16384)`, with only
  23- or 24-edge gaps, and exactly 65,536 dot pulses in the same period.
- Observe the first pulse after that full period to reject cumulative phase
  drift.
- Compile with Verilator assertions and warnings enabled; any warning, model
  mismatch, timeout, or missing result is a failure.

The target is deterministic. Its configured seed is recorded for consistent
builder evidence even though this directed test does not randomize stimulus.
Generated results and logs remain below `workdir/`.

## Limits

This test establishes the dot and normal-speed machine-cycle cadences only.
PPU raster timing belongs to the [video DV plan](../video/DV.md); double-speed
mode, host pause, CPU sequencing, board clock accuracy, and physical timing
are owned by later subsystem issues.

Run:

```sh
python3 tools/build/build.py test n2m_timebase
```

## ALU slice

The `n2m_cpu_alu` target uses an independent Python result/flag oracle for all
ten initial operations. Directed operands cross zero, nibble boundaries,
signed-value boundaries (`0x7f/0x80`), full-width carry/borrow boundaries, and
mixed patterns with both input carry values. A deterministic seeded phase adds
256 vectors per operation. Every unsupported five-bit encoding is checked for
the specified invalid behavior. Mismatches report the seed, transaction,
operation, operands, input flags, expected tuple, and observed tuple.

Acceptance requires a warning-clean Verilator compile and the bounded cocotb
test at the configured 25 MHz clock contract. The ALU is combinational, so the
test's transaction bound is a DV guard rather than simulated clock cycles.

Run:

```sh
python3 tools/build/build.py test n2m_cpu_alu
```

## Interface package

The native `n2m_interfaces` fixture compiles the package warning-clean and
checks the fixed widths of its scalar aliases and packed records together with
all four `access_kind_t` encodings. Behavioral request/response sequencing is
covered by the consumers that implement the protocol, starting with the CPU.

Run:

```sh
python3 tools/build/build.py test n2m_interfaces
```

## Complete CPU acceptance

The `n2m_cpu` cocotb target uses public compact bus and retirement ports, an
independent instruction-step Python model, and original generated programs.
Cover every legal base and CB encoding, both conditional outcomes, registers,
flags, memory effects and machine-cycle counts; all eleven illegal encodings
must lock without retirement. Cover early/delayed responses, stalls, faults,
enable pauses, EI/DI/RETI, interrupt priority and stack bytes, HALT bug/wakeup,
STOP entry/padding/wakeup, and reset from active states. Compare every retirement
and write effect, not just a final signature. No donor test pass is evidence.

Local assembler/linker units independently check encodings, relocations,
diagnostics and packaging. The original smoke image is explicitly built in
workdir and executed through the same CPU target. Tests use seed 42, finite
cycle and wall bounds, 25 MHz edges and warning-fatal Verilator assertions.
Existing ALU, interface and timebase targets remain compatibility checks.

Build the original image using the [software commands](../../../tools/n2m-sw/SPEC.md),
then run `N2M_CPU_IMAGE=workdir/nand2mario/cpu/software/program.gb python3 tools/build/build.py test n2m_cpu` in the supported cocotb
environment. The project registry fixes seed 42, a 1,000,000-system-edge bound
and a 120-second build/test timeout. Typical directed execution uses separated
machine enables for speed; the original image also runs with 24-edge spacing.
The standalone timebase target proves the exact fractional 23/24 cadence.

Coverage includes each ordinary base opcode twice with opposite flag polarities,
all 256 CB encodings, eight seeded original instruction streams with response
delays 0..4, eleven lock cases, all interrupt vectors plus priority masks,
EI/EI and EI/DI, RETI, HALT pending and late wake, IRQ withdrawal during a stalled
HALT wake, all four STOP selected/pending combinations, enable pauses, active
request reset, sticky response fault and the assembled image. Every architectural
comparison includes PC, opcode bytes/length, all byte registers, SP, IME and
sleep state; every write is compared in order. Timing checks cover unstalled
instruction intervals and five-cycle interrupt entry.

Wake phase regressions use 24-system-edge machine intervals: STOP receives a
one-edge wake immediately before and exactly on an enable; both resume at the
post-padding PC. An IRQ wholly between enables must leave HALT asleep with no
new read. A boundary-qualified IRQ starts a read delayed beyond another enable;
withdrawal then cannot cancel the request or duplicate its effects.
An IME=0 phase sweep delays only the fresh wake response by 0, 1, 4, 23, 24,
29 and 48 system edges. With subsequent accesses unstalled, the first
instruction must retire on the first machine boundary strictly after that
response, never on the response edge. Changing the post-HALT opcode from NOP
to INC B before wake rejects a stale-prefetch shortcut; withdrawing IF just
after admission checks retained wake. Faulted wake responses cannot retire,
and reset cancels a waiting wake. Public read/retirement events retain exact
system-edge and machine-boundary coordinates for these checks.

Interrupt ordering checks in the same `n2m_cpu` target use a synchronous IE/IF
responder model and observe public bus transactions, acknowledgements and
retirements. With return PC $0205 they verify upper-byte cancellation
(IE=$02 disables timer), upper-byte redirection (VBlank/STAT selects STAT), and
lower-byte non-cancellation (IE=$05 cannot cancel the selected serial IRQ).
Each runs with response delays 0, 23 and 29 system edges at a 24-edge machine
cadence, covering early, boundary-coincident and multi-cycle responses. Check
both stack bytes, the exact vector, remaining IF, and IME after cancellation;
record the event sequence with system and machine-cycle coordinates.
Two more stalled-push cases withdraw the selected IF bit or add a higher-priority
IF bit after selection. Neither may change the chosen vector/acknowledgement;
acknowledgement clears only the selected flag and preserves a new request.
Adjacent machine-enable cases complete the upper and lower pushes on
consecutive system edges. They verify all five vectors and their ACK masks,
upper-write cancellation to vector zero, and fault/reset suppression. This
specifically distinguishes ACK decoded from the newly selected vector from
ACK decoded from the previous PC on a coincident selection/completion edge.

A paired NOP-wait/HALT test injects the same IME-enabled request with 1- and
4-edge response latency. Both must enter on the qualified boundary and finish
five cycles later; the halted case must not add a fetch wait. Complementary
DI cases check an IRQ recognized before DI (DI must not execute) and at DI
completion (IME must disable immediately, with no stack write or ack).

The pinned Mooneye `interrupts/ie_push`, `di_timing-GS` and
`halt_ime1_timing2-GS` and `halt_ime0_nointr_timing` ROMs are the integration counterparts, under the
[conformance plan](../conformance/DV.md). Their source requirements at commit
`31510e12eea6286d36eea060a6adde755e1067aa` are
[IE push](https://github.com/Gekkio/mooneye-test-suite/blob/31510e12eea6286d36eea060a6adde755e1067aa/acceptance/interrupts/ie_push.s),
[DI](https://github.com/Gekkio/mooneye-test-suite/blob/31510e12eea6286d36eea060a6adde755e1067aa/acceptance/di_timing-GS.s), and
[IME=1 HALT](https://github.com/Gekkio/mooneye-test-suite/blob/31510e12eea6286d36eea060a6adde755e1067aa/acceptance/halt_ime1_timing2-GS.s), and
[IME=0 HALT](https://github.com/Gekkio/mooneye-test-suite/blob/31510e12eea6286d36eea060a6adde755e1067aa/acceptance/halt_ime0_nointr_timing.s).
The directed stimuli are original; the unmodified MIT ROMs and their license
remain hash-verified, generated inputs under `workdir/`.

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

Run the registered preparation wrapper in the supported cocotb environment:

```sh
python3 tools/build/regress.py run --entry registry:n2m_cpu:test --jobs 1
```

This builds the original smoke image in a fresh output directory before setting
`N2M_CPU_IMAGE` for the CPU test, and retains the complete image's size and hash.
A standalone `build.py test n2m_cpu` without that image is not a valid CPU run.
For manual preparation, use the [software commands](../../../tools/n2m-sw/SPEC.md)
and explicitly set `N2M_CPU_IMAGE` to the resulting `program.gb`.
The project registry fixes seed 42, a 1,000,000-system-edge bound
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

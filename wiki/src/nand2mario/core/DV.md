# nand2mario core verification

## Strategy

Cocotb on Verilator, assertions and warnings fatal, independent Python
models.

| Target | Model and bounds | Command |
| --- | --- | --- |
| `n2m_timebase` | Two phase models from the `65,536/390,625` and `16,384/390,625` ratios (never the accumulator); deterministic, seed recorded. | `python3 tools/build/build.py test n2m_timebase` |
| `n2m_cpu_alu` | Result/flag oracle for ten operations; seeded 256 vectors per op; mismatch reports seed, op, operands, flags, expected and observed. | `python3 tools/build/build.py test n2m_cpu_alu` |
| `n2m_interfaces` | Native fixture compiles the package warning-clean. | `python3 tools/build/build.py test n2m_interfaces` |
| `n2m_cpu` | Instruction-step model; seed 42, 1,000,000-edge bound, 120 s. | `N2M_CPU_IMAGE=workdir/nand2mario/cpu/software/program.gb python3 tools/build/build.py test n2m_cpu` |

Build the CPU image with the [software commands](../../../tools/n2m-sw/SPEC.md).

## Test map

| Requirement | Check |
| --- | --- |
| Timebase reset | Reset held low on both enables; first machine pulse on edge 24, dots on 6, 12, ..., 48; reset from a nonzero phase restarts identically. |
| Timebase cadence | Every edge through five machine pulses against both models; machine pulse coincides with the fourth dot. Full 390,625-edge period: 16,384 machine pulses at `ceil(k * 390625 / 16384)`, only 23/24 gaps, 65,536 dots; first pulse after the period rejects drift. |
| ALU | Operands crossing zero, nibble, `0x7f/0x80` and carry boundaries, both carry-ins; every invalid encoding. |
| Interface package | Widths of aliases and records and all four `access_kind_t` encodings. |
| CORE-R2 | Each ordinary base opcode twice with opposite flags, all 256 CB, eleven lock cases, eight seeded original streams with response delays 0..4; each retirement (PC, opcode bytes/length, registers, SP, IME, sleep) and every write in order. |
| Timing | Unstalled instruction intervals, five-cycle entry; directed runs use separated enables, the image also 24-edge spacing. |
| Interrupts | All vectors, priority masks, EI/EI, EI/DI, RETI, HALT pending and late wake, active-request reset, sticky fault, enable pauses. |
| IE push | Return PC `$0205` with a synchronous IE/IF responder: upper-byte cancel (IE `$02`), upper-byte redirect (VBlank/STAT → STAT), lower-byte non-cancel (IE `$05`), each at response delays 0, 23, 29 at 24-edge cadence; stack bytes, vector, IF, IME. Stalled pushes withdrawing the chosen IF or adding a higher one keep vector and ack; ack clears only its flag. Adjacent-enable pushes on consecutive edges: all five vectors and acks, cancel to zero, fault/reset suppression. |
| HALT/DI | IME-enabled request at 1- and 4-edge latency for NOP-wait and HALT: both enter on the boundary and finish five cycles later, HALT adds no fetch wait. IRQ before DI (DI does not execute) and at DI completion (no push, no ack). |
| Wake phase | STOP one-edge wake before and on an enable both resume after padding. IRQ between enables leaves HALT asleep. Boundary IRQ with a read delayed past an enable cannot be cancelled or duplicated. IME = 0 wake response delayed 0, 1, 4, 23, 24, 29, 48 edges retires on the first boundary strictly after it; NOP→INC B change rejects stale prefetch; IF withdrawn after admission; faulted response cannot retire; reset cancels. |
| STOP | All four selected/pending combinations. |
| Software | Assembler/linker units check encodings, relocations, diagnostics and packaging; the original smoke image runs through `n2m_cpu`. |

Mooneye counterparts ([conformance](../conformance/DV.md)) at `31510e12eea6286d36eea060a6adde755e1067aa`:
[`interrupts/ie_push`](https://github.com/Gekkio/mooneye-test-suite/blob/31510e12eea6286d36eea060a6adde755e1067aa/acceptance/interrupts/ie_push.s),
[`di_timing-GS`](https://github.com/Gekkio/mooneye-test-suite/blob/31510e12eea6286d36eea060a6adde755e1067aa/acceptance/di_timing-GS.s),
[`halt_ime1_timing2-GS`](https://github.com/Gekkio/mooneye-test-suite/blob/31510e12eea6286d36eea060a6adde755e1067aa/acceptance/halt_ime1_timing2-GS.s),
[`halt_ime0_nointr_timing`](https://github.com/Gekkio/mooneye-test-suite/blob/31510e12eea6286d36eea060a6adde755e1067aa/acceptance/halt_ime0_nointr_timing.s).
Stimuli here are original; the MIT ROMs stay hash-verified under `workdir/`.
PPU raster timing belongs to the [video plan](../video/DV.md).

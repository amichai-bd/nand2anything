# Common RV32 register-file verification

## Strategy

The cocotb test drives public ports against an independent 32-word Python
model. Verilator with warnings enabled, 25 MHz; waves opt-in; output under
`workdir/`. The two-state flow claims no X/Z coverage; assertions keep the
interface intent.

## Test map

| Check | `common_rv32_regfile`, `n2d_rv32_regfile` | `n2l_shared_regfile_consumer` |
| --- | --- | --- |
| Two reset edges clear every register | yes | reset |
| Every ordered read-index pair on both ports | yes | |
| Boundary and mixed-bit writes to `x0` suppressed | yes | `x0` |
| Distinct value in every nonzero register | yes | ordinary update |
| Same-index read: old before, new after the edge | yes | same-cycle visibility |
| Reset wins over a simultaneous write | yes | reset priority |
| 128 seeded random transitions, before and after each edge | yes | |
| Seed / bound / sim timeout | `20260917` / 192 edges / 25 us; builder 30 s | `17` / 8 edges / 5 us |

The common and nand2doom targets run the same oracle on different tops; the
nand2linux smoke checks the wrapper's mapping independently.

```text
python3 tools/build/build.py test common_rv32_regfile
python3 tools/build/build.py test n2d_rv32_regfile
python3 tools/build/build.py test n2l_shared_regfile_consumer
```

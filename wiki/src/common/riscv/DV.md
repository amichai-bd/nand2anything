# Common RV32 register-file design-verification plan

## Oracle and coverage

The cocotb test drives only public ports and maintains an independent 32-word
Python model. It proves:

1. two reset edges clear every observable register;
2. every ordered pair of read indices works on both ports;
3. boundary and mixed-bit writes to `x0` are suppressed;
4. every nonzero register stores a distinct value;
5. a same-index read sees old state before a write edge and new state after it;
6. reset wins over a simultaneous enabled write; and
7. 128 deterministic randomized transitions agree before and after each edge.

The common and nand2doom-wrapper targets run the same oracle against different
tops. The nand2linux smoke independently checks the project wrapper's reset,
`x0`, ordinary update, same-cycle visibility, and reset-priority mapping.

## Bounded regressions

All targets use Verilator with warnings enabled and a 25 MHz clock. The full
contract uses seed `20260917`, a 192-edge bound, a 25-microsecond simulation
timeout, and a 30-second builder timeout. The nand2linux smoke uses seed `17`,
an eight-edge bound, and a five-microsecond simulation timeout.

```text
python3 tools/build/build.py test common_rv32_regfile
python3 tools/build/build.py test n2d_rv32_regfile
python3 tools/build/build.py test n2l_shared_regfile_consumer
```

Waves are opt-in and all generated outputs remain under `workdir/`. The
two-state flow does not claim X/Z behavioral coverage; common assertions retain
the interface intent.

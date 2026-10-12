# Hack core verification

## Strategy

An independent Python model of A, D, PC, the ALU, jump predicates and the
pre-edge memory write drives public ports only; its instruction encoders
generate the smoke ROM (no assembler or borrowed binary). Warnings-fatal
Verilator, 25 MHz, waves opt-in, output under `workdir/`; seeds are printed
although the tests are directed.

## Test map

| Target | Checks |
| --- | --- |
| `hack_alu` | All 64 controls x eight directed X x eight directed Y: 4,096 checks of result, zero and negative |
| `hack_cpu_step` | `step_i` high. Reset with an apparent M write suppressed; A immediate and D updates; arithmetic through A and a ready M; taken, not-taken and unconditional jumps; simultaneous A, D, M with the old-A write address; positive and negative predicates; final reset. Write enable/address/data compared before every edge, A/D/PC after. Seed 22, 16 cycles, 300 s process timeout (cold build on a loaded host) |
| `hack_cpu_step_enable` | Second testcase, same top: an A-load, `D,M=M+1` and an unconditional jump each held several edges with `step_i` low (no state change, no write), then stepped once. Seed 22, 32 cycles |
| `hack_program_smoke` | 12-word program: loads 2 and 3, computes 5, `D;JGT` over a fail loop, writes RAM[0], pass loop. Retired PC trace `0 1 2 3 4 5 8 9 10`; every transition and write against the model; value 5 read from the common RAM after its latency. Unowned ROM address, fail path, unexpected write, missing signature or more than 12 cycles fails |

```text
python3 tools/build/build.py plan hack_cpu_step --action test
python3 tools/build/build.py test <target> --verilator /path/to/verilator
```

# Hack core design-verification plan

## Oracle boundary

Python owns an independent architectural model for A, D, PC, ALU behavior,
jump predicates, and the pre-edge memory-write event. Tests use only public RTL
ports and do not inspect Verilator-generated internals. Instruction encoders in
the same model generate the owned smoke ROM; there is no assembler or borrowed
binary dependency.

The existing `hack_alu` target remains the exhaustive combinational foundation:
all 64 controls cross eight directed X values and eight directed Y values for
4,096 checks of result, zero, and negative.

## Focused CPU-step target

`hack_cpu_step` drives `step_i` high throughout. It resets the CPU while
presenting an apparent M write and proves the write is suppressed. It then steps a directed sequence covering:

- A immediate and D destination updates;
- arithmetic through A and a directly supplied ready M operand;
- taken and not-taken conditional jumps plus unconditional jump;
- simultaneous A, D, and M destinations, including the old-A write address;
- positive and negative jump predicates; and
- a final reset back to zero architectural state.

Before every edge the test compares write enable/address/data with the model.
After every edge it compares A, D, and PC. The target uses seed 22, a 16-cycle
bound, 25 MHz, and a 300-second process timeout that covers a cold
Verilator build on a loaded shared host.

## Step-enable target

`hack_cpu_step_enable` runs the second testcase of the same module on the
same top. After reset it presents an A-load, an M-source `D,M=M+1` and an
unconditional jump, each first for several edges with `step_i` low (checking
no state change and no write) and then once with `step_i` high (checking the
model transition). It uses seed 22, a 32-cycle bound and a generous process
timeout.

## Bounded program-smoke target

`hack_program_smoke` builds a 12-word tuple with Python instruction encoders.
The useful trace loads 2 and 3, computes 5, takes `D;JGT` over a fail loop,
writes D to RAM[0], and enters a pass loop. The expected retired PC trace is:

```text
0 1 2 3 4 5 8 9 10
```

The test drives the ROM word selected by the public PC, compares every CPU
transition and write against the model, maintains its own RAM dictionary, and
then observes value 5 from the instantiated common RAM after its registered
read latency. Reaching an unowned ROM address, executing the fail path, making
an unexpected write, missing the signature, or exceeding 12 cycles fails.

## Commands and evidence

```text
python3 tools/build/build.py plan hack_cpu_step --action test
python3 tools/build/build.py test hack_cpu_step --verilator /path/to/verilator
python3 tools/build/build.py test hack_cpu_step_enable --verilator /path/to/verilator
python3 tools/build/build.py plan hack_program_smoke --action test
python3 tools/build/build.py test hack_program_smoke --verilator /path/to/verilator
```

Both targets use warnings-fatal Verilator and the pinned Python DV environment.
The target seed is printed even though this first slice is fully directed.
Waves remain opt-in and generated output stays under `workdir/`.

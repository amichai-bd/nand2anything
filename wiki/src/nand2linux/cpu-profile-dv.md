# Short CPU benchmark reference verification

The [benchmark measurement contract](cpu-benchmark.md) owns software behavior.
This reference uses the real `n2l_cpu` in the existing
[ideal-memory fixture](../../../src/nand2linux/dv/performance/n2l_cpu_perf_fixture.sv).
Instruction RAM is combinational, data memory service is one cycle with a
ready-qualified response alignment register for WB105, clock 25 MHz. No
Linux, caches, translated accesses, SDRAM, perf driver, or physical timing is
represented. Reference IPC cannot be substituted for board results.

## Source, scope and independent oracle

The [compiler helper](../../../src/nand2linux/dv/performance/profile_program.py)
builds a translation unit including the authoritative `cpu_benchmark.c` with
renamed unused main. Function/data sections and linker GC discard Linux/report
functions. It calls the same noinline `measured_work` counter/work envelope as
the Linux benchmark, with raw CSR snapshots enabled. No copied or rewritten
kernel assembly is used. The delivery Build still ingests one self-contained
source file. Source, binary, tool/arguments and elapsed compile time are saved
with disassembly and symbol ranges in the test output directory.

The deterministic test runs independent/dependent ALU; load-use gaps 0/1/3;
taken, not-taken and alternating branches; direct/indirect jumps; multiply,
divide, remainder; and empty boundary, each with 1 and 7 iterations. These
short counts do not alter the Linux benchmark's original 1024-work quanta.
Each test checks checksum with independent arithmetic and inner dynamic loop
instruction count (18/18/7/7/7/5/5/4/4/4/4/4/6 per iteration respectively).
The empty function has no loop and returns ten.

The existing Python architectural `machine_model.Machine` decodes the emitted
RV32IM program with an adapted 128 KiB RAM map. It predicts every retired PC,
instruction, register write and memory transaction from architectural state,
not RTL control signals. The fixture exposes the product public retirement bus.
The scoreboard rejects unexpected trap, poisoned/skipped path, wrong register
result, address or store value. Independent instruction-order accounting
predicts `instret` values at the observed public CSR Execute acceptance edge.
The test records architectural order before that edge's retirement; it does
not infer acceptance by subtracting a constant wall-clock lag from retirement.
This interrupt-disabled legal-CSR workload does not equate request-valid with
committed CSR effects in the general illegal/interrupt case. CSR values and
the stored snapshot subtraction must match.
This covers the exact start/end low-word instret read interval, including
compiler wrapper and snapshot overhead. Cycle low-read deltas are checked
against elapsed simulation edges; absolute reset-phase cycle offset is excluded.
High halves are zero in these bounded runs; rollover/denial belongs to other
CSR/native tests. No observed RTL retirement count is used as an expected value.
Each run also preserves `cpu-profile-retirement.jsonl` with cycle, order, PC,
instruction, register writes and memory transactions. The
[pipeline comparison plan](cpu-pipeline-dv.md) owns equal-work comparison and
the distinction between ideal-memory and composed-cache evidence.
Accepted data-memory requests are independently queued and matched to decoded
architectural effects. Checking continues through the function epilogue to the
startup's terminal loop so legal younger loads cannot be mistaken for duplicate
effects at the completion-marker store. Epilogue retirements have a separate
JSONL file, preserving the original comparison boundary.

The test additionally records kernel-only retirement counts so loop work is
separate from prologue/epilogue and outer snapshot costs. The empty measurement
is independently decoded and reported, never subtracted as a correction.
A Linux physical count cannot be equated to a short-reference count without
matching its compiled image, count and complete ROI; Linux/perf overhead and
interference remain separately stated unknowns.

## Observation and bounds

Read-only fixture outputs expose load-use hazard, fetch redirect and M-unit
multiply/divide request-wait conditions across the cycle low-read interval.
Their finite counts are diagnostic,
may overlap, and are not a complete cycle partition. They neither modify
product logic nor claim measured cache/TLB stalls.

Registry target `n2l_cpu_profile` uses seed 101, 100000 core-cycle bound and
90-second subprocess timeout. The cocotb timeout additionally includes image
loading. All logs, disassembly, program provenance and `cpu-profile.json` stay
under the selected issue workdir. Use the existing toolchain via
`CPU_BENCH_TOOL_PREFIX`; no duplicate SDK/tool build is needed:

```sh
CPU_BENCH_TOOL_PREFIX=/path/to/riscv32-buildroot-linux-musl- \
  python3 tools/build/build.py --workdir workdir/CPU-PROFILE-02/dv \
  test n2l_cpu_profile --verilator /path/to/verilator
```

Fixture changes require the existing `n2l_muldiv_fast` and `n2l_donut_cpu`
consumers as well. Linux perf integration is verified separately by native
mocked API tests, pinned software qualification and firstmate-owned physical
campaigns; none of these ideal-memory tests establish perf driver correctness.

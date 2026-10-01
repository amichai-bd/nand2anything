# G2 first slice: source checkpoint, not behavior acceptance

Canonical integration from0f426a1 preserves C3's SDRAM-only SoC and narrowed
199-identity control. The source below originated on7773c304; its isolated
fffaa4c two-image behavior passed, but does not qualify this changed closure.
G2 and ROM source-digest guards now bind independently reviewed fresh strict
inventories, each matching all226 C3 subjects. The initial ROM inventory with
eight empty-port warnings remains preserved; typed sinks corrected the source.
Controlled behavior still needs a separately reviewed exact-head runner/grant.

Base:7773c304e59846d6f3a70e5c6e86310172ec8422. Owning contract:
[platform DV](../../../../wiki/src/nand2linux/platform/DV.md#g2-directed-cache-event-source-gate).
Product RTL, existing program bodies and retained test oracles remain unchanged.
No SDK build, compiler invocation, HDL lint/compile/run or device action belongs
to this source checkpoint.

## Proposed first target

Registry target `n2l_g2_cache_events` uses the existing `n2l_halt_regression`
ordered HDL sources. Its strict inventory removed **only**
`src/nand2linux/dv/platform/n2l_halt_lint.v`; the remaining47sources are the
actual cached SoC, model, shadow and halt fixture. Exact251subject multiset
comparison and unchanged diagnostic-bearing source hashes support the
unchanged control directives under the new G2-only closure guard documented
in owning DV. Behavior execution still requires independent review/scheduling.

| Field | Value |
| --- | --- |
| kind / top | cocotb / n2l_halt_fixture |
| module / testcase | src.nand2linux.dv.platform.test_g2_cache_events / canonical_cache_events |
| clock / seed |25000000 /85 |
| max cycles / wall |50000 /120seconds |
| public depth / waves |1 /off |
| runtime inputs |none; two source-generated independent program images |

Each program allows24990observedcycles plus bounded image/reset initialization;
the2ms cocotb timeout caps the whole two-image simulation at50000clocks. The
power-up5000cycles is inside each allowance, not an extension. The runtime
test requires exact registry cap/clock/seed.

Before the first HDL run, schedule a bounded compiler-only stage for these two
programs with the **existing** toolchain, inspect diagnostics and linked symbol
separation, and preserve each source/ELF/bin/nm mapping. Reuse the existing
`compile_program`, now with optional `strict_log`: G2 makes any stderr or
warning/error stdout fatal and saves output; all previous callers keep their
existing compiler flags and oracle. Build code does not download/install tools.

Required executables from the established compiler closure (read-only hash
preflight, then separately granted invocation):

| Tool | Path | SHA256 |
| --- | --- | --- |
| gcc13.2.0 | /usr/bin/riscv64-unknown-elf-gcc |8c7a8599f3e56e6abe23d4d54025f77ad03efd4113394eac16f1d6060b626974 |
| objcopy | /usr/bin/riscv64-unknown-elf-objcopy |d4afe748d23929c4d42d349bffd1c9fd753bff6b28564121349b2ef0c0624b4a |
| nm | /usr/bin/riscv64-unknown-elf-nm |4eb6ec8f7dad5873eac6a59d445770527b1c42ce005b49fdf31a86212caafaa2 |

The normal helper flags remain rv32ima_zicsr_zifencei/ilp32, no standard
library/start files, no relaxation/build-id, text80000000. The helper's per
gcc/objcopy/nm calls retain20/10/10second bounds; these and the120second
aggregate are ceilings, not permission to extend a failing run. Actual ELF
and instruction layout remain unproven until the scheduled compiler stage.

## Consumers and limits

New observations copy existing public SoC-to-model wires only. The ROM-shell
fixture explicitly leaves them unused, avoiding missing-port ambiguity; its
future strict inventory must use the changed exact fixture hashes. Halt,
extensions and register consumers keep their existing inputs and observations.
No consolidation map or existing result is relabeled as covered.

Program A checks cold/warm load, all byte/halfword positions and signedness,
one actual dirty victim's eight halfwords/masks/PRECHARGE plus later external
refill, exact UART byte order/count and scratch readback. It does not claim
global memory drain ordering. Program B has image-initialized cold atomic and
PTE/data lines, exact AMO/LRSC effects and ordered Sv32 root/leaf/data READs.
MPRV/S data translation leaves code physical, avoiding code-page walk aliasing.
No-SDRAM repeated access is not called a TLB hit.

The second MMU cancellation/retry composition is explicitly pending: no
backend_wait port is invented, no hidden DUT state read, no existing cancel
oracle deleted. This slice does not close wholeG2 or boardCL-1 timing.

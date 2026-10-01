# nand2linux platform verification

> **Historical record (#102 E3).** Moved verbatim from `wiki/src/nand2linux/platform/DV.md`; describes the retained implementation (verification-only under `src/nand2linux/dv/retained/`; its obligations stay listed in `src/nand2linux/cfg/consolidation_map.json` until canonical tests prove retirement). Not a current specification: the canonical pages are `platform/`, `fpga/` and `rtl-layout.md`. Only relative links were re-resolved.

## Gates and ownership

All RTL tests use Verilator with fatal warnings and assertions enabled, cocotb
2.1.0, deterministic seeds, and a 25 MHz clock. Python owns stimulus and the
oracle. Tests use public ports, not generated model internals. Generated logs,
images, objects and XML stay in the active worktree's `workdir/`.

The display-disabled `n2l_sim_top` and blocking-memory fixtures tie pixel clock
low and pixel reset high. Their unused VGA sync outputs terminate in explicitly
named scalar sinks and each RGB output in a four-bit sink. These fixture-only
outputs have no DV consumer; no product connection or warning flag is changed.

Run the cheapest affected test during development, then the final scoped tier
on the review commit. Never infer shell readiness from unit checks.

| Target | Obligation |
| --- | --- |
| `n2l_shared_regfile_consumer` | Retained common storage reset/x0/read/write-edge behavior, seed 17. |
| `n2l_flat_memory_bus` | Retained shared RAM request/response, masks, errors, reset cancellation, maintenance ownership and priority, seed 27. |
| `n2l_baremetal_soc` | Retained arithmetic/branch/store/load program and exact architectural effects, three data effects and final signature, on the single replacement pipeline. |
| `n2l_machine_vectors` | All eight M operations with 49 boundary pairs and 32 seeded pairs; CSR operations, aliases, masks, counters, faults and FENCE.I; seed 61. |
| `n2l_machine_checkpoint` | Retained compiled ILP32 stack, arithmetic, CSR, ECALL/MRET, FENCE.I and `0x61c0ffee` signature. |
| `n2l_linux_platform` | Pipeline forwarding, decode errors, CLINT, PLIC and 16550 register path; 117 halt/resume architectural-equivalence variants. The register-path half is the shared coroutine `platform_register_checks`, which also runs on the cached SoC as [`n2l_cached_platform_registers`](../../platform/DV.md#platform-register-paths-on-the-canonical-soc); the halt half runs there as `n2l_cached_halt_regression`. |
| `n2l_linux_extensions` | LR/SC, all word AMOs, signed/unsigned boundary distinction, misaligned/illegal atomic negatives, M/S/U transitions/delegation, U privilege and S TSR/TW/TVM negatives, Sv32 translation and seven PTE/permission page-fault cases. The same 25-program oracle also runs on the cached SoC as [`n2l_cached_linux_extensions`](../../platform/DV.md#linux-extensions-on-the-canonical-soc). |
| `linux-shell` | Pinned firmware/kernel/initramfs boot and the exact interactive filesystem transcript below. |

The [board DV plan](../../fpga/DV.md) adds `n2l_blocking_cpu`, `n2l_atomic_wait`,
`n2l_mmu_wait`, `n2l_sdram_phase` and `n2l_loader`. These explicitly select the
blocking backend. The targets above retain wait-inactive behavior and unchanged
privilege, PTE, atomic and halt expectations. A changed core requires a newly
scheduled exact-head shell run; focused blocking passes do not replace it.

## Checkpoint reconciliation

The halt regression compares the entire defined retirement-effect sequence with
an uninterrupted baseline and independently requires the sole signature store
`0x600d0060`. It covers jump, taken/untaken branch, JALR, trap, MRET, FENCE.I,
SFENCE.VMA and SATP refetch, load-use replay, counter serialization, iterative
division and AMO drain. Each has zero/one/two instructions after the triggering
store and three request delays. Seven acknowledged-halt cycles must neither
retire nor change the retire count. A separate baseline/halted pair retains the
independent reviewer reproducer's exact post-edge store/ADDI/jump request timing;
no signature or effect is repinned.
The same oracle runs on the cached SoC as
[`n2l_cached_halt_regression`](../../platform/DV.md#haltresume-redirect-regression),
with a start-up allowance and three cache-miss/drain placements.

The former M-only wrapper has been removed. `n2l_checkpoint_top` applies the
historic zero reset PC and 1 KiB aperture to the same full-privilege pipeline
used for Linux. These fixtures retain access-fault addresses, compiler/linker
inputs, arithmetic vectors, all CSR forms and handler-observed trap state.

| Former expectation | Full ISA expectation and proof |
| --- | --- |
| Shared Doom cycle timing; one fetch per retirement | Linux pipeline may prefetch/squash. Check every retirement and architectural memory effect; keep isolated flat-bus transaction accounting. |
| MUL single cycle, divide iterative | Both multiply and divide may iterate; per-program bound includes all nine tested M instructions per operand pair. Results/operands are unchanged. |
| MISA `0x40001100`; any write traps | MISA `0x40141101` is fixed WARL. Reads and all write forms are legal and unchanged on readback. Read-only ID writes retain illegal-CSR negative coverage. |
| MSTATUS reset `0x1800`, MPP always M | Reset zero; writable MPP U/S/M, reserved 2 becomes U. MIE/MPIE preserved per ISA. Test masks and transitions independently. |
| MRET retains MPP=M | MRET clears MPP, restores MIE and sets MPIE. Same handler leaves status `0x88` with prior MIE=1, `0x80` otherwise. |
| MTVEC always direct | Bit 1 clears; bit 0 enables vectored interrupts. Synchronous exceptions still use the base address. |
| EBREAK MTVAL zero | EBREAK MTVAL is the faulting PC; handler readback checks it. ECALL MTVAL remains zero. |
| SRET/WFI always illegal | Legal privileged operations have separate transition coverage. Reserved encodings and prohibited-privilege operations retain negative coverage. |
| CSR counter sampled on blocking-core completion | CSR reads are sampled at execute, two pipeline edges before public Q104 observation. The independent clock/counter model accounts for that latency and retirement-time writes, including low/high overflow and writer suppression. |
| Direct `next_pc`/`tval` observation fields | Successor PC is checked at the next public retirement; saved trap PC/cause/value are checked by handler CSR reads. |

No expected value is copied from the RTL response. The mathematical M oracle,
instruction decoder, software CSR model and handler checks determine expected
architectural effects. Counter timing is tied to the documented pipeline,
not to reading hidden CSR state. Errors in an expected semantic mapping remain
test failures until diagnosed.

## Interactive filesystem oracle

Ordered boot markers: OpenSBI 1.3, the pinned Linux version, 8250 console enabled,
unused kernel image freed, and `/init` started. Each appears exactly once except
the console-enabled handover message, which must occur as exactly two adjacent,
identical lines, followed by exactly two adjacent identical SBI boot-console
disabled lines. Linux registers the real console before unregistering its boot
console, so both print these messages ([pinned Linux printk registration](https://github.com/gregkh/linux/blob/v6.12.109/kernel/printk/printk.c#L4070)).
This is one logical handover checkpoint; missing, extra, nonidentical or
nonadjacent copies fail. The raw UART evidence is never deduplicated.

The pinned OpenSBI boot prefix has one explicit byte exception. At commit
`057eb10b6d523540012e6947d5c9f63e95244e94`,
[`sbi_init.c`](https://github.com/riscv-software-src/opensbi/blob/057eb10b6d523540012e6947d5c9f63e95244e94/lib/sbi/sbi_init.c#L32)
prints the 289-character BANNER through
[`sbi_console.c`](https://github.com/riscv-software-src/opensbi/blob/057eb10b6d523540012e6947d5c9f63e95244e94/lib/sbi/sbi_console.c#L130).
`printc` reserves a terminator when one byte remains, skips that character,
and decrements the remaining count; `print` then flushes all 256 buffer bytes.
Thus logo character 256 is NUL. This is a pinned formatter behavior, not a
permitted arbitrary UART corruption. The oracle requires the exact 305-byte
version/banner prefix after line-ending normalization, SHA-256
`c179dc85943f228124921224f01cd48019908eb80686076eddae42bd985f0771`.
Its only NUL is at normalized offset 271 (raw CRLF offset 278). The
[source-derived fixture](../../../../../src/nand2linux/tools/tests/test_linux_shell.py)
retains the source pin, original source hash and BSD-2-Clause notice. Missing,
extra or misplaced NUL, or any other changed prefix byte, fails. No NUL is
removed from the returned text or raw evidence.

After the prompt, execute and verify:

1. `pwd` prints `/`.
2. `ls` lists the pinned root filesystem's exact top-level names once each.
3. `mkdir /tmp/n2a` returns without diagnostics.
4. `ls /tmp` contains the created directory exactly once.
5. `cd /tmp/n2a` returns without diagnostics.
6. `pwd` prints `/tmp/n2a`.
7. `ls -la` reports exactly the `.` and `..` directory entries, then a stable prompt.

Only CRLF/CRCRLF line endings and ANSI SGR rendition codes used by BusyBox's
colored `ls` are normalized for comparison, in one pass. Standalone CR, runs of
three or more CRs, and other escape sequences fail. Apart from the exact pinned
prefix above, the entire stream permits only printable ASCII, tabs and newlines
after normalization; DEL and C1 bytes fail. Generic `terminal_text` and reply
validation have no NUL exception. Direct handover and full-transcript entrypoints
validate the exact boot prefix and the remaining byte domain before splitting
on LF. Echo/prompt boundaries and the final suffix are checked before rendition
removal. Nothing may follow the final prompt, including whitespace or otherwise
recognized SGR codes. Raw bytes
are retained. Command echoes delimit replies. Missing, reordered, duplicate or extra replies,
failed commands, wrong cwd and timeout are failures. Host unit tests inject
these failures into the Python oracle independently of RTL.

The console collector observes a registered count/byte event, not each clock.
The watchdog checks every 1000 cycles. The run is bounded at 200,000,000 cycles
and 1800 wall seconds. Timeout reports the last 32 retired PC/instruction pairs
and console tail. `linux-shell.uart.log` and `linux-shell.json` preserve text,
ordered marker stamps, image hashes, cycles and assertion status.

## Commands

```text
python3 -m unittest discover -s src/nand2linux/tools/tests
python3 tools/build/build.py test n2l_shared_regfile_consumer
python3 tools/build/build.py test n2l_flat_memory_bus
python3 tools/build/build.py test n2l_baremetal_soc
python3 tools/build/build.py test n2l_machine_vectors
python3 tools/build/build.py test n2l_machine_checkpoint
python3 tools/build/build.py test n2l_linux_platform
python3 tools/build/build.py test n2l_linux_extensions
python3 tools/build/build.py test linux-shell
```

Select the pinned installed Verilator explicitly with `--verilator` or `PATH`.
Software preparation is explicit under the [tool specification](../../../../tools/n2l-linux/SPEC.md).
No command in this plan accesses physical hardware or invokes Quartus.

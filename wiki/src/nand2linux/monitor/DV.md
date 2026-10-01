# Bring-up monitor — verification

Owner of the verification contract for the [bring-up monitor](HAS.md)
(#171). Verilator is the only simulator; the target runs through the shared
builder:

```sh
python3 tools/build/build.py --registry src/nand2linux/cfg/targets.json \
    --workdir workdir/<slot> test n2l_monitor_smoke --verilator <pinned Verilator 5.052>
```

## `n2l_monitor_smoke`

Registry `src/nand2linux/cfg/targets.json`; top `n2l_halt_fixture` over the
unchanged halt closure (the same ordered sources as `n2l_hostwin_soc`) with
its own exact-message control file `src/nand2linux/dv/platform/n2l_monitor_lint.v`
listed first (a copy of the hostwin control, one control per target); 25 MHz,
seed 171, `max_cycles` 30,000,000, 900 s wall bound, public depth 1. Test
`src/nand2linux/dv/platform/test_monitor.py` (`monitor_smoke`).

**Image.** The test calls the committed build tool
(`n2l_monitor_build.build`) at test time, so the run needs the pinned
`riscv64-unknown-elf` toolchain like the halt regression does; nothing
generated is committed. The build directory, `result.json`, the fixture hex
and the witness `monitor-smoke.json` land in the target's `test/` directory.
The log line `MONITOR image <bytes> build_digest=<sha256> sha256=<sha256>`
and the witness record the exact bytes the run used; the banner's eight
digits must equal the recorded build digest. The fixture hex is
`monitor.bin` at word index `0x80000` (the firmware base) plus the four-word
reset trampoline at word 0 (HAS "Placement and entry").

**Stimulus (public ports only).** `initialize`/`load_hex` from
`linux_driver`, the hart held in halt while the first drop (`hello.txt`, 27
bytes, SEQ 1) is written through the external host port into the window and
committed in the mailbox, release; one UART byte (`0x21`) through
`rx_valid/rx_byte` after the banner; after `REPORT`, one idle byte (`k`) and a
second drop (`second.bin`, 772 bytes at offset `0x100`, SEQ 2).

**Observation.** A collector task samples `tx_valid/tx_byte` on every valid
clock (FAST TX may emit on consecutive clocks) into raw bytes and CR-LF lines
with the fixture cycle at each line end; the fixture's `console_count` must
equal the collected byte count at the end.

**Oracle.**

1. Banner `MONITOR 1 <build_digest[:8]>`; the echo line `!`; then exactly the
   nine check lines in HAS order, every one `PASS`; `SUMMARY pass=9 fail=0`;
   `REPORT <sha256>` equal to the SHA-256 recomputed from the banner, the
   check lines and the summary (LF-joined, echo excluded).
2. Details: `uart … echo=21`; `mailbox … plic=1 name=hello.txt size=27
   sha=ok seq=1 ack=clear` (the pre-release drop was verified and
   acknowledged, and PLIC source 3 was pending while it waited); `sdram
   bytes=1048576 … errors=0`; `clint … advance=ok irq=1`. Mailbox STATUS reads
   0 through the host port afterwards.
3. Idle: the typed byte appears in the raw stream; the second drop produces
   `DROP second.bin 772 ok` then `ACK 2`; STATUS reads 0 and SEQ reads 2.
4. Every wait is bounded by `DV_MAX_CYCLES`; the run ends below it.

**Runtime (2026-09-22, this machine).** The monitor reaches `REPORT` after
about 18.2 M SoC clocks (the 1 MiB SDRAM pass through the write-back cache is
the bulk: ≈ 3 s at the board's 12.5 MHz), the whole test about 18.3 M cycles;
Verilator runs it in ≈ 190 s at ≈ 95 k cycles/s. `max_cycles` = 30 M is
that measurement with a 1.6× margin, the 900 s bound its wall equivalent at
the measured rate.

## What this does and does not prove

Simulation of the canonical SoC over the pin-level SDRAM model with the same
monitor bytes the loader ships. It proves the check table, the report format
and digest, the drop protocol from the host port and the UART echo. It is not
board evidence: the boot ROM load path (`W`/`G`), the console at a physical
baud, the bridge packets and the VGA scan-out are separate obligations
([platform DV](../platform/DV.md), [hostbridge DV](../hostbridge/DV.md); the
loader/TUI path is specified in the [console SPEC](../../../tools/n2l-console/SPEC.md#explicit-session-loader-operations)
and judged offline by `test_loader_monitor.py`, `test_n2l_console_tui.py`
and the app pilot tests with the same `n2l_monitor_report` oracle this test
uses). The VGA text RAM is exercised with scan-out disabled (the halt
fixture's `VGA_ENABLE = 0`).

## Unit tests

`python3 -B -m unittest src.nand2linux.tools.tests.test_n2l_monitor_build`
pins `SOURCES`/`HEADERS`/`LINKER`/`FLAGS`, the trampoline encoding, the
digest embedding and recomputation (marker exactly once, placeholder
required), the hex conversion, `profile_for` against a copy of the retained
#160 Linux profile (same hardware block, `['monitor']` roles, refused while
its map pin is stale, admitted once re-pinned), and — when the toolchain is
present — builds twice and checks identical bytes, the 64 KiB budget, the ELF
entry and sections, the patched slot, the hex round trip, the one-build-per-
source-closure cache and the CLI's derived profile.
`test_n2l_monitor_report` pins the shared report oracle (check list, echo
byte, digest rule, every malformed-report rejection). The project registry guard
(`test_soc_cleanup.CANONICAL`) requires the monitor target; `tools.build.tests.test_layout` validates the composed registry and
constructs a real compile plan for every registered target.

# Bring-up monitor verification

## Strategy

`n2l_monitor_smoke` runs the shipped monitor bytes on the canonical SoC over
the pin-level SDRAM model and judges the console with the shared
`n2l_monitor_report` oracle. It proves the check table, report format and
digest, the host-port drop protocol and the UART echo, with VGA scan-out
disabled (`VGA_ENABLE = 0`). The boot ROM `W`/`G` path, physical baud, bridge
packets and scan-out are owned by [platform DV](../platform/DV.md),
[hostbridge DV](../hostbridge/DV.md) and the
[console SPEC](../../../tools/n2l-console/LOADER.md#explicit-session-loader-operations)
(judged offline by `test_loader_monitor.py`, `test_n2l_console_tui.py` and app
pilot tests with the same oracle).

```sh
python3 tools/build/build.py --registry src/nand2linux/cfg/targets.json \
    --workdir workdir/<slot> test n2l_monitor_smoke --verilator <pinned Verilator 5.052>
python3 -B -m unittest src.nand2linux.tools.tests.test_n2l_monitor_build
```

## `n2l_monitor_smoke`

Top `n2l_halt_fixture` over the halt closure (same sources as
`n2l_hostwin_soc`), control `src/nand2linux/dv/platform/n2l_monitor_lint.v`
first; 25 MHz, seed 171, `max_cycles` 30,000,000, 900 s, public depth 1; test
`src/nand2linux/dv/platform/test_monitor.py` (`monitor_smoke`). The test builds
the image with `n2l_monitor_build.build` (pinned toolchain) into the target's
`test/` directory, logs `MONITOR image <bytes> build_digest=<sha256> sha256=<sha256>`
and writes `monitor-smoke.json`. The hex is `monitor.bin` at word `0x80000`
plus the [trampoline](HAS.md#placement-and-entry).

**Stimulus (public ports).** With the hart halted, drop `hello.txt` (27 bytes,
SEQ 1) through the host port and commit; release; send `0x21` after the
banner; after `REPORT`, idle byte `k` and drop `second.bin` (772 bytes at
offset `0x100`, SEQ 2). A collector samples every valid `tx_byte`;
`console_count` must equal the collected count.

**Oracle.**

1. Banner `MONITOR 1 <build_digest[:8]>`, echo line `!`, the nine checks all
   `PASS` in order, `SUMMARY pass=9 fail=0`, and `REPORT` equal to the
   recomputed digest.
2. `uart … echo=21`; `mailbox … plic=1 name=hello.txt size=27 sha=ok seq=1 ack=clear`;
   `sdram bytes=1048576 … errors=0`; `clint … advance=ok irq=1`; STATUS 0 after.
3. Idle: the typed byte echoes; `DROP second.bin 772 ok` then `ACK 2`; STATUS 0,
   SEQ 2.
4. Every wait is bounded by `DV_MAX_CYCLES`.

**Runtime (measured).** `REPORT` at about 18.2 M SoC clocks (mostly the 1 MiB
SDRAM pass, ≈ 3 s on a 12.5 MHz board), the test about 18.3 M cycles, ≈ 190 s
at ≈ 95 k cycles/s. `max_cycles` is that with 1.6× margin.

## Unit tests

`test_n2l_monitor_build` pins `SOURCES`/`HEADERS`/`LINKER`/`FLAGS`, the
trampoline, digest embedding and recomputation (marker once, placeholder
required), hex conversion and `profile_for` (same hardware block, `['monitor']`
roles, refused with a stale map pin, admitted once re-pinned); with the
toolchain it builds twice for identical bytes and checks the budget, entry,
sections, slot, hex round trip, per-closure cache and CLI profile.
`test_n2l_monitor_report` pins the oracle (check list, echo, digest rule, every
malformed report). `test_soc_cleanup.CANONICAL` requires the target and
`tools.build.tests.test_layout` plans every registered target.

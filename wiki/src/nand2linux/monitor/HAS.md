# Bring-up monitor (bare-metal image)

This page owns the bare-metal bring-up monitor of the canonical `n2l_`
platform (issue #171): one small static rv32ima image the boot ROM loads in
seconds, which runs a table of SoC-level hardware checks, reports each on the
16550 console and then idles as a host-bridge and drop vehicle. Sources:
`src/nand2linux/sw/monitor/` (`monitor.c`, `start.S`, `monitor.ld`,
`string.h`), the workbench SHA-256 (`src/nand2linux/sw/workbench/sha256.c`)
and the generated map (`src/nand2linux/sw/include/n2l/memory_map.h`). Build
tool: `src/nand2linux/tools/n2l_monitor_build.py`; report oracle shared by
Verilator and the console: `src/nand2linux/tools/n2l_monitor_report.py`.
Verification: [DV](DV.md). The loader's monitor payload set is owned by the
[Linux software specification](../../../tools/n2l-linux/SPEC.md#loader-payload-sets),
the console's `/monitor` transaction and **Monitor** chip by the
[console specification](../../../tools/n2l-console/SPEC.md#explicit-session-loader-operations).

## Path rule: monitor first, Linux for Linux

**Monitor for fast turnaround and debug of SoC-level behaviour; the full
Linux image for Linux-specific behaviour and the real end-to-end flow.** The
monitor is the first image to load on a fresh bitstream or after an RTL change
to a device, the memory path, interrupts or the host bridge: it is 100–1000×
smaller than the Linux image, proves every check in Verilator with the same
bytes before the board, and prints a machine-readable verdict. It does not
replace the Linux image, the relay or the Linux drivers; anything that needs
the kernel (drivers, the filesystem, `/host`, the relay protocol) is the Linux
image's job.

## Placement and entry

| Fact | Value | Owner |
| --- | --- | --- |
| Entry / link base | `0x8020_0000` (`regions.firmware.base`) | [memory map](../../../../src/nand2linux/cfg/memory_map.yaml) |
| Loadable image | `.text` + `.rodata`, ≤ 64 KiB (`TEXT` region length; ≈ 11 KB today) | `monitor.ld` |
| `.bss` and stack | `0x8021_0000`.. `0x8022_0000` (8 KiB stack at the top); no initialised data | `monitor.ld` |
| Entry contract | the boot ROM's `G <entry> <dtb>`: `a0 = mhartid`, `a1 = dtb` (both ignored), caches coherent, I-cache swept | [platform MAS](../platform/MAS.md) "N2L1 boundary" |
| Console | 16550 re-initialised to 500000 8N1, FIFO trigger 1 (the loader hands over at the same rate before `G`; the banner follows the jump immediately) | `uart16550.h` |
| Never touched | `bootrom`, `n2l_data`, `kernel`, `dtb`, `payload_data`, the rest of `firmware`; `WARM_RESET.REQUEST` is never written | this page |

In Verilator the halt fixture resets at the RAM base, so the test's hex adds a
four-word reset trampoline there (`csrr a0,mhartid; li a1,0; lui t0,0x80200;
jr t0`) that reproduces the ROM jump; the monitor bytes are the same
`monitor.bin` the loader ships.

## Report format

Every line ends in CR LF. The monitor opens with an empty line so the banner
starts on a fresh console line after the loader's ACK byte.

```text
MONITOR 1 <digest8>
<name> PASS|FAIL <detail>        one line per check, in table order
SUMMARY pass=<n> fail=<n>
REPORT <sha256>
```

- `1` is the report format version. `<digest8>` is the first eight hex digits
  of the **build digest** (below).
- `<detail>` is a space-separated list of `key=value` facts; the exact keys are
  listed per check. A FAIL line carries the same keys so the failing fact is
  visible.
- `REPORT` is the SHA-256 (hex) of every report line so far — the banner, the
  check lines and the SUMMARY line — each terminated by a bare LF. Echo lines
  and idle-loop lines are not report lines and are excluded.
- `TRAP cause=<mcause> epc=<mepc> tval=<mtval>` followed by a halt is the only
  other output during the check phase: an unexpected exception reports itself
  and stops (a timer interrupt is handled, see `clint`).

## Check table

Each check is bounded (loop counts or an mtime budget at
`N2L_CLINT_TIMEBASE_HZ` ticks) so a broken device yields a FAIL line, not a
hang. Order and names are fixed; a check that cannot run its optional part
still passes and says so in its detail.

| Check | What is proven | PASS when | Detail keys |
| --- | --- | --- | --- |
| `uart` | 16550 scratch register round trip (`0x5a`, `0xa5`), LSR shows THRE and no OE; then waits 20 ms for one host byte and echoes it followed by CR LF | scratch and LSR checks hold (the echo is informative) | `scr=ok lsr=<hex2>` then `echo=<hex2>` or `no input` |
| `vga` | 16 cells of the last text row: save, write `0x41+3i`, read back, restore; the geometry word is reported | all 16 read back | `cells=16 geometry=<hex8>` |
| `ps2` | STATUS read, CONTROL enable written and read back, queued bytes counted and popped (no keyboard needed) | CONTROL reads back `1` | `ctrl=<hex1> pending=<n> status=<hex3>` |
| `mailbox` | CAPABILITY equals `0x4d420100`; if a drop is pending, the PLIC source 3 level is read, the drop is verified and acknowledged (below) | capability matches and, when pending, the digest matches and `pending` clears on ACK | `cap=<hex8> pending=0` or `cap=<hex8> pending=1 plic=<0|1> name=<name> size=<n> sha=ok|bad seq=<n> ack=clear|stuck` |
| `window` | last 4 KiB of the shared window: save, word pattern (`address ^ 0xa5a5a5a5`) read back, four byte-lane stores per word read back as one word, restore | no mismatch | `words=1024 lanes=4 errors=<n>` |
| `sdram` | 1 MiB at `0x8241_0000` (free range above `payload_data`, below `dtb`): address-in-data, inverted, then one word per 16-byte cache line, each pass with a `fence` between writes and reads so the data cache fills, evicts and writes back | no mismatch | `bytes=1048576 passes=3 stride=16 errors=<n>` |
| `clint` | mtime advances; mtimecmp is armed 2000 ticks ahead, MTIE/MIE enabled, the trap handler in `start.S` takes exactly one machine timer interrupt within 10 ms, parks mtimecmp and returns | advance seen, exactly one interrupt, taken at or after the armed time | `mtime=<hex8> advance=ok|stuck irq=<n> latency=<ticks>` |
| `plic` | source 3 priority `1` and context-0 enable `1<<3` read back, threshold 0; if source 3 is pending the claim returns `3` and is completed, else the claim reads `0`; enable is cleared again | read-backs and the claim outcome match | `prio=<n> en=<hex2> pending=<hex2> claim=<n>` |
| `warm_reset` | CAPABILITY equals `0x57520100`, STATUS is readable; REQUEST is never written | capability matches | `cap=<hex8> status=<hex8>` |

### Drop processing

A drop follows the [mailbox protocol](../hostbridge/HAS.md#mailbox-167): the
monitor reads SIZE, OFFSET, NAME (32 bytes, NUL-padded; spaces become `_` so
report fields stay space-separated) and SHA256 (eight little-endian words), requires
`OFFSET` word-aligned and `OFFSET + SIZE` inside the 64 KiB window, hashes the
window bytes with word loads, compares, and writes the consumed SEQ to ACK
whether the digest matched or not (a bad drop is reported, never left pending).

## Idle loop

After `REPORT` the monitor never exits:

- VGA: row 0 shows the banner, rows 3.. the report lines as they were printed,
  row 1 a status line refreshed every 0.5 s:
  `up=<s>s pass=<n> fail=<n> drops=<n> seq=<n> keys=<n> pending=<0|1>`.
- UART: every received byte is echoed as typed; before the next idle line the
  monitor emits CR LF so echoed typing stays on its own line.
- PS/2: every queued scancode is popped and printed as `KEY <hex3>` (data word
  with its parity/frame flags); injected scancodes from the bridge appear the
  same way.
- Mailbox: when `pending` rises the drop is processed as above and printed as
  `DROP <name> <size> ok|bad` then `ACK <seq>`.

No interrupt is enabled while idle (PLIC enable is cleared after the `plic`
check); everything is polled.

## Build and provenance

`python3 src/nand2linux/tools/n2l_monitor_build.py --output workdir/<dir>`
compiles `SOURCES` with the pinned freestanding toolchain
(`riscv64-unknown-elf-gcc` 13.2.0 / binutils 2.42 from
`src/nand2linux/cfg/platform.json`, the boot ROM's toolchain) and `FLAGS`
(`-march=rv32ima_zicsr_zifencei -mabi=ilp32 -Os -ffreestanding -fno-builtin
-nostdlib -nostartfiles -static -mno-relax -Wall -Wextra -Werror`, `-lgcc` only
for the SHA-256 length shifts), links with `monitor.ld`, checks the ELF
against the pinned map (entry and every allocated section inside
`regions.firmware`) and the 64 KiB budget, and writes `monitor.elf`,
`monitor.bin` (4-byte padded, what the loader's `W` ships), `monitor.hex`
(word hex at the firmware base for the halt fixture) and `result.json`.

**Build digest.** The linked image contains the slot
`N2LMON-DIGEST:00000000`. The build digest is the SHA-256 of the image with
the slot at its placeholder; the tool patches its first eight hex digits into
the slot, so the shipped bytes differ from the hashed bytes only there and the
digest is recomputable from any shipped image (`build_digest_of`).
`result.json` records `build_digest`, `sha256` (shipped bytes), `hex_sha256`,
`bytes`, the section table, the input digests (`SOURCES`, `HEADERS`, linker
script) and the tool paths with their digests. The build is reproducible: two
builds of the same inputs give identical bytes (a unit test checks it).

## Consumers and compatibility

- `n2l_monitor_smoke` ([DV](DV.md)) builds and runs the image in Verilator and
  judges the report with `n2l_monitor_report.parse`, the console's oracle.
- The console loader's [monitor payload set](../../../tools/n2l-linux/SPEC.md#loader-payload-sets)
  (`n2l1.PAYLOAD_SETS['monitor']`) loads `monitor.bin` at `0x8020_0000` and
  enters it with `G 0x80200000 0`; the Session's `go`/`monitor` operations
  ([console SPEC](../../../tools/n2l-console/SPEC.md#explicit-session-loader-operations))
  establish the profile console rate **before** `G` (current500000 needs no
  switch; frozen legacy115200 uses `B108`; the banner follows
  the jump within microseconds, so a host baud change after the `G` ACK would
  lose it), offer the `uart` check its one byte right after the ACK, collect
  the lines to `REPORT`, verify the banner digest against
  the loaded bytes and recompute the `REPORT` digest, then leave the session
  in mode `monitor`. The TUI's **Monitor** chip runs that transaction with one
  confirmation and remembers the verdict and duration. Because the monitor
  never returns to the boot ROM, a Linux load afterwards needs a reset or
  reprogram: the Monitor action is offered only before Linux is loaded.
- `n2l_monitor_build.profile_for` derives the monitor profile from a
  qualified Linux v2 profile of the same bitstream (same hardware binding and
  map pin; `['monitor']` roles, the image's SHA-256 as the one payload).
- Board evidence for #161/#163/#167/#170 (bridge PING, screen mirror of the
  monitor's VGA rows, injected keys as `KEY` lines, a window drop as
  `DROP … ok`) is recorded on those issues when the bridge bitstream lands;
  nothing on this page is physical evidence.

# Bring-up monitor architecture

A small static rv32ima bare-metal image the boot ROM loads in seconds. It runs
a fixed table of bounded SoC checks, reports them on the 16550 console with a
digest, then idles as a host-bridge and drop vehicle. Sources:
`src/nand2linux/sw/monitor/` (`monitor.c`, `start.S`, `monitor.ld`,
`string.h`), `src/nand2linux/sw/workbench/sha256.c`,
`src/nand2linux/sw/include/n2l/memory_map.h`. The
[Linux software spec](../../../tools/n2l-linux/SPEC.md#loader-payload-sets) owns
the loader payload set; the
[console spec](../../../tools/n2l-console/LOADER.md#explicit-session-loader-operations)
owns the `/monitor` transaction and **Monitor** chip.

**Path rule: monitor first, Linux for Linux.** Load the monitor first on a new
bitstream or after an RTL change to a device, memory path, interrupts or the
bridge: it is 100–1000× smaller than Linux, runs the same bytes in Verilator
and prints a machine-readable verdict. Anything needing the kernel (drivers,
filesystem, `/host`, relay) belongs to the Linux image.

## Placement and entry

| Fact | Value | Owner |
| --- | --- | --- |
| Entry / link base | `0x8020_0000` (`regions.firmware.base`) | [memory map](../../../../src/nand2linux/cfg/memory_map.yaml) |
| Loadable image | `.text` + `.rodata` ≤ 64 KiB (≈ 11 KB) | `monitor.ld` |
| `.bss` and stack | `0x8021_0000`..`0x8022_0000`, 8 KiB stack at the top; no initialised data | `monitor.ld` |
| Entry contract | Boot ROM `G <entry> <dtb>`: `a0 = mhartid`, `a1 = dtb` (ignored), caches coherent, I-cache swept | [platform MAS](../platform/MAS.md) "N2L1 boundary" |
| Console | 16550 re-initialised to 500000 8N1, FIFO trigger 1 (the loader hands over at that rate) | `uart16550.h` |
| Never touched | `bootrom`, `n2l_data`, `kernel`, `dtb`, `payload_data`, the rest of `firmware`; `WARM_RESET.REQUEST` | this page |

In Verilator the halt fixture resets at the RAM base, so the test hex adds a
four-word trampoline there (`csrr a0,mhartid; li a1,0; lui t0,0x80200; jr t0`);
the monitor bytes are the shipped `monitor.bin`.

## Report format

Lines end in CR LF; an empty line precedes the banner.

```text
MONITOR 1 <digest8>
<name> PASS|FAIL <detail>        one line per check, in table order
SUMMARY pass=<n> fail=<n>
REPORT <sha256>
```

`1` is the format version; `<digest8>` the first eight hex digits of the build
digest. `<detail>` is space-separated `key=value` facts, the same keys on FAIL.
`REPORT` is the SHA-256 of the banner, check and SUMMARY lines, each terminated
by a bare LF (echo and idle lines excluded). The only other check-phase output
is `TRAP cause=<mcause> epc=<mepc> tval=<mtval>` followed by a halt.
`src/nand2linux/tools/n2l_monitor_report.py` is the shared oracle.

## Check table

Each check is bounded (loop counts or an mtime budget in
`N2L_CLINT_TIMEBASE_HZ` ticks), so a broken device yields FAIL, not a hang.
Order and names are fixed.

| Check | Proves | PASS when | Detail keys |
| --- | --- | --- | --- |
| `uart` | Scratch round trip (`0x5a`, `0xa5`), LSR THRE and no OE; waits 20 ms for one host byte and echoes it plus CR LF | scratch and LSR hold | `scr=ok lsr=<hex2>` then `echo=<hex2>` or `no input` |
| `vga` | 16 cells of the last row saved, written `0x41+3i`, read back, restored | all 16 match | `cells=16 geometry=<hex8>` |
| `ps2` | STATUS read; CONTROL enable written and read back; queued bytes counted and popped | CONTROL reads `1` | `ctrl=<hex1> pending=<n> status=<hex3>` |
| `mailbox` | CAPABILITY `0x4d420100`; a pending drop is verified and ACKed with the PLIC source 3 level read | capability and, if pending, digest match and `pending` clears | `cap=<hex8> pending=0` or `cap=<hex8> pending=1 plic=<0\|1> name=<name> size=<n> sha=ok\|bad seq=<n> ack=clear\|stuck` |
| `window` | Last 4 KiB of the window: save, `address ^ 0xa5a5a5a5` words, four byte-lane stores per word, restore | no mismatch | `words=1024 lanes=4 errors=<n>` |
| `sdram` | 1 MiB at `0x8241_0000` (above `payload_data`, below `dtb`): address-in-data, inverted, one word per 16-byte line, `fence` between writes and reads so the D-cache fills, evicts and writes back | no mismatch | `bytes=1048576 passes=3 stride=16 errors=<n>` |
| `clint` | mtime advances; mtimecmp armed 2000 ticks ahead with MTIE/MIE; exactly one timer interrupt within 10 ms, then mtimecmp parked | advance, one interrupt at or after the armed time | `mtime=<hex8> advance=ok\|stuck irq=<n> latency=<ticks>` |
| `plic` | Source 3 priority 1, context-0 enable `1<<3`, threshold 0; a pending source 3 claims 3 and completes, else claim 0; enable cleared | read-backs and claim match | `prio=<n> en=<hex2> pending=<hex2> claim=<n>` |
| `warm_reset` | CAPABILITY `0x57520100`, STATUS readable; REQUEST never written | capability matches | `cap=<hex8> status=<hex8>` |

**Drop processing** follows the [mailbox protocol](../hostbridge/HAS.md#mailbox):
read SIZE, OFFSET, NAME (spaces become `_`) and SHA256 (eight little-endian
words), require OFFSET word-aligned and OFFSET + SIZE inside 64 KiB, hash the
window with word loads, compare, and ACK the consumed SEQ whether or not it
matched.

## Idle loop

After `REPORT` the monitor polls forever with no interrupt enabled:

| Source | Output |
| --- | --- |
| VGA | Row 0 banner, rows 3.. the report, row 1 refreshed every 0.5 s: `up=<s>s pass=<n> fail=<n> drops=<n> seq=<n> keys=<n> pending=<0\|1>` |
| UART | Each byte echoed; CR LF before the next idle line |
| PS/2 | Each scancode as `KEY <hex3>` (data word with flags), JTAG-injected ones too |
| Mailbox | `DROP <name> <size> ok\|bad` then `ACK <seq>` |

## Build and provenance

`python3 src/nand2linux/tools/n2l_monitor_build.py --output workdir/<dir>`
compiles `SOURCES` with the boot ROM's pinned `riscv64-unknown-elf-gcc` 13.2.0 /
binutils 2.42 (`src/nand2linux/cfg/platform.json`) and `FLAGS`
(`-march=rv32ima_zicsr_zifencei -mabi=ilp32 -Os -ffreestanding -fno-builtin
-nostdlib -nostartfiles -static -mno-relax -Wall -Wextra -Werror`, `-lgcc` for
the SHA-256 length shifts), links `monitor.ld`, checks entry and every
allocated section inside `regions.firmware` and the 64 KiB budget, and writes
`monitor.elf`, `monitor.bin` (4-byte padded, shipped by `W`), `monitor.hex`
(words at the firmware base) and `result.json`.

**Build digest.** The image holds the slot `N2LMON-DIGEST:00000000`; the build
digest is the SHA-256 of the image with the placeholder, and its first eight hex
digits are patched into the slot, so it is recomputable from shipped bytes
(`build_digest_of`). `result.json` records `build_digest`, `sha256`,
`hex_sha256`, `bytes`, sections, input and tool digests. Builds are byte
reproducible.

## Consumers

- `n2l_monitor_smoke` ([DV](DV.md)) judges the report with the console's oracle.
- The [monitor payload set](../../../tools/n2l-linux/SPEC.md#loader-payload-sets)
  (`n2l1.PAYLOAD_SETS['monitor']`) loads `monitor.bin` at `0x8020_0000` and
  enters with `G 0x80200000 0`. The Session keeps 500000 through `G` (the
  banner follows within microseconds), sends the `uart` byte right after the
  ACK, collects to `REPORT`, checks both digests and leaves mode `monitor`.
  The monitor never returns to the ROM, so Linux afterwards needs a reset or
  reprogram; the Monitor action is offered only before Linux loads.
- `n2l_monitor_build.profile_for` derives the monitor profile from a qualified
  Linux v2 profile of the same bitstream (same hardware binding and map pin,
  `['monitor']` roles, the image SHA-256 as the one payload).
- Board evidence (PING, VGA mirror, `KEY` lines, `DROP … ok`) is separate.

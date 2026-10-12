# nand2linux boot artifacts

Builds the destination loader ROM and the matching DE2-115 device tree
(12.5 MHz timebase) from explicit repository source, with outputs, tool
versions and input/output hashes recoverable below `workdir/`. Plans write
nothing and open no hardware; the tool builds no donor artifact and programs
nothing. Kernel and OpenSBI recipes belong to the
[Linux software tool](../n2l-linux/SPEC.md); the
[platform MAS](../../src/nand2linux/platform/MAS.md#n2l1-boundary) owns memory
and loader behavior; physical delivery is a separate gate.

## Boot build (`n2l_boot.py`)

| Option | Behavior |
| --- | --- |
| `--plan` | Prints output directory, ROM/workspace map, compiler and timeout configuration; no mutation. |
| `--build` | Compiles the freestanding RV32IMA loader; emits padded 4096-word `boot.hex`, ELF, binary, board DTS/DTB and a JSON manifest (every source, tool and output hash; not a deployment record). Default output `workdir/nand2linux/boot`; others must resolve under this checkout's `workdir/`; existing output symlinks are rejected before tools run. Requires GCC 13.2.0, binutils 2.42, DTC 1.7.2. Compiler warnings fail. |
| `--timeout-cycles` | Explicit DV timeout; default the configured clock, 12500000; recorded. |
| `--test-payload` | Also compiles `dv/fpga/loader_payload.S` at the firmware address into `payload.elf`, `payload.bin`, `payload.hexbytes` for the public-pin loader test; only with a shortened timeout; hashes recorded; production Quartus preparation rejects this DV manifest. |
| `--display` | Adds the board's `nand2linux,vga-text` node at the 16 KiB aperture and selects `console=tty0 console=ttyS0,500000 earlycon=sbi` (ttyS0 last for `/dev/console`). The original single-serial bootargs must match exactly before replacement; changed or duplicate bootargs fail. Changes DTS/DTB only, not loader code; recorded. Without it there is no display node. |

The board DTS derives from the platform template with a 12.5 MHz timebase and
UART `clock-frequency` 200000000 (prescale 1); the simulation recipe is
unchanged. Failures exit nonzero. Source projection tests do not replace a
scheduled DTC roundtrip or driver probe on the board.

## Boot ROM directory (`n2l_boot_build.py`)

[`n2l_boot_build.py --output workdir/<fresh>`](../../../src/nand2linux/tools/n2l_boot_build.py)
produces the N2L1 boot ROM directory the [Quartus staging](../n2l-quartus/SPEC.md)
consumes: `boot_loader.elf`, `boot_loader.bin`, `n2l_boot_rom.hex`,
`nand2linux.dtb` and `manifest.json` with exactly the contract
`n2l_quartus.validate_cached` checks (`protocol` N2L1, the inputs declared in
`cfg/de2_115.json` `boot_manifest` with sha256, the four outputs,
`linker_sha256` of `render_linker(pinned_layout())`, `map_sha256`).

| Step | Contract |
| --- | --- |
| Compile | Two freestanding compiles `-march=rv32ima_zicsr_zifencei -mabi=ilp32 -ffreestanding -fno-builtin -Os -Wall -Wextra -I src/nand2linux/sw/include`. |
| Link | `-nostdlib -nostartfiles -Wl,--build-id=none -T<rendered linker>`. |
| Extract | `objcopy -O binary --only-section=.text`; `dtc -I dts -O dtb` with a byte-identical DTB→DTB roundtrip; `pack_rom` for the hex. |
| Check | ELF32 LE RISC-V EXEC, entry at the ROM base, allocated sections exactly `.text` filling the ROM window and `.bss` inside the loader data window; `.text` equals the binary; input closure re-hashed after the build. |
| Tools | `riscv64-unknown-elf-gcc`/`objcopy` from PATH and the pinned DTC under the main checkout's `workdir/` (`--gcc/--objcopy/--dtc` override), each reporting the `cfg/platform.json` pin. Every child 60 s, exit 0, empty stderr. |
| Output | Fresh directory under `workdir/`; `build.log` and `tools.json` (paths, hashes) beside the artifacts. |

It reproduces the programmed aa76 ROM byte for byte (hex `bcaa1b7f…`, binary
`6d68fb67…`, DTB `14a7b9dd…`). The console's Synthesize runs it when the boot
directory setting is blank, and **Rebuild boot dir and synthesize** runs it
into a fresh stamped sibling when recorded inputs no longer match
([console board chips](../n2l-console/SPEC.md#board-chips)).

## UART build policy

ROM reset, monitor initialization and the board DTS use 500000 baud (OpenSBI
early UART and Linux console); the boot PTY wrapper inherits termios; the
inittab has no getty. 12.5 MHz SoC / 25 MHz VGA with a 200 MHz 16550 reference:
divisor 25 gives exactly 500000; no PLL change. The ROM's explicit B command
remains after loader admission (B108 ≈ 115200; reset restores 500000); no baud
sweep or fallback.

`cfg/console_uart.json` is the one loader wire contract: the all-500000 policy,
command limits and codec prototype digest every v2 loader profile declares;
mixed or other policies are rejected; profiles name the current protocol
source, whose hash must equal the qualified ROM source hash (old hashes are
never reclassified). The retired 115200 v1 profile no longer exists.

`python3 -m src.nand2linux.tools.n2l_runtime_dtb --output workdir/<fresh>`
builds the normal `nand2linux.dts` and opt-in `nand2linux_2m.dts` (2 Mbaud
runtime experiment) with the pinned DTC, recording source, tool and output
hashes in `manifest.json`; the 2 Mbaud tree includes the normal one and changes
only the three runtime UART properties (any other decoded difference is
rejected). Bind `nand2linux_2m.dtb` and its hash to the verified-DMA image
manifest; the N2L1 producer keeps the normal DTS. Not a production-rate
qualification.

## Tests

| Test | Coverage |
| --- | --- |
| `test_uart_policy.py` | Native actual-source ROM overrun, ROM/DTS compile and DTB roundtrip, current-policy, mixed and retired-policy rejection. |
| `test_n2l_runtime_dtb` | Both compiled trees, fresh output and provenance. |

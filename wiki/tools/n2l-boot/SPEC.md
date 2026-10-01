# Boot build interface

`python3 src/nand2linux/tools/n2l_boot.py --plan` prints the output directory,
ROM/workspace map, compiler and timeout configuration without mutation.
`--build` compiles the local freestanding RV32IMA loader and emits a padded
4096-word `boot.hex`, ELF, binary, board DTS/DTB and JSON manifest. Default
output is `workdir/nand2linux/boot`; alternate outputs must resolve beneath
this checkout's workdir. Existing output symlinks are rejected before tools run.
GCC 13.2.0, binutils 2.42 and DTC 1.7.2 are required, matching platform tooling.
`--timeout-cycles` explicitly selects a DV timeout; the default is the configured clock, 12500000.
The manifest records the choice and every source/tool/output hash. It is not a
physical deployment record. Compiler warnings fail the build.

`--test-payload` additionally compiles the original `dv/fpga/loader_payload.S`
at the configured firmware address and emits `payload.elf`, `payload.bin` and
`payload.hexbytes` for the public-pin loader test. It is allowed only with an
explicitly shortened timeout. Its extra source and output hashes are recorded;
the production Quartus preparation rejects that DV manifest.

The board DTS derives from the platform template/configuration with a 12.5 MHz
timebase and UART clock-frequency 200000000 for prescale 1. The simulation
recipe is unchanged. Failures return nonzero and do not claim artifact validity.
`--display` explicitly adds the DE10-Lite `nand2linux,vga-text` node at the
board-configured 16 KiB aperture. Only this projection selects
`console=tty0 console=ttyS0,500000 earlycon=sbi`: kernel printk requests both
the foreground VT and serial console, with ttyS0 last for `/dev/console`.
The original single-serial bootargs must match exactly before replacement;
changed or duplicate bootargs fail instead of silently dropping options.
Timer/UART clocks remain the board contract; the shell VT mirror is separately
owned by the display rootfs.
The manifest records this option. Without it the existing loader/flat-compatible
projection has no display node. The option changes generated DTS/DTB, not loader
instructions or protocol. Source-only projection tests do not replace a scheduled
DTC compile/roundtrip or driver probe on the real board.
The [FPGA MAS](../../src/nand2linux/fpga/MAS.md) owns memory and loader behavior.

## Build (`n2l_boot_build.py`, #166)

[`n2l_boot_build.py --output workdir/<fresh>`](../../../src/nand2linux/tools/n2l_boot_build.py)
produces the N2L1 boot ROM directory the Quartus staging owner consumes:
`boot_loader.elf`, `boot_loader.bin`, `n2l_boot_rom.hex`, `nand2linux.dtb` and
`manifest.json` with exactly the producer contract `n2l_quartus.validate_cached`
checks (`protocol` N2L1, the inputs declared in `cfg/de10_lite.json`
`boot_manifest` with their sha256, the four outputs, `linker_sha256` of
`render_linker(pinned_layout())`, `map_sha256`). Command shape equals the
reviewed cached boot producer: two freestanding compiles
(`-march=rv32ima_zicsr_zifencei -mabi=ilp32 -ffreestanding -fno-builtin -Os
-Wall -Wextra -I src/nand2linux/sw/include`), a `-nostdlib -nostartfiles
-Wl,--build-id=none -T<rendered linker>` link, `objcopy -O binary
--only-section=.text`, `dtc -I dts -O dtb` with a DTB→DTB roundtrip that must be
byte-identical, then `pack_rom` for the hex. The ELF is struct-parsed (ELF32 LE
RISC-V EXEC, entry at the ROM base, allocated sections exactly `.text` filling
the ROM window from its base and `.bss` inside the loader data window) and
`.text` must equal the extracted binary; the input closure is re-hashed after
the build. Tools: `riscv64-unknown-elf-gcc`/`objcopy` from PATH and the pinned
DTC copy (`workdir/issue60-author-evidence/dependencies/dtc-1.7.2/bin/dtc` in
the main checkout, overridable with `--gcc/--objcopy/--dtc`); each must report
the version pinned in `cfg/platform.json` (GCC 13.2.0, binutils 2.42, DTC
1.7.2). Every child has a 60 s deadline and must exit 0 with empty stderr; the
output directory must be fresh and below `workdir/`; `build.log` and
`tools.json` (tool paths and hashes) are written next to the artifacts. On
2026-09-22 the build from `main` reproduced the programmed aa76 ROM byte for
byte (hex `bcaa1b7f…`, binary `6d68fb67…`, DTB `14a7b9dd…`). The console's
Synthesize step runs this build first whenever its boot directory setting is
blank, and its **Rebuild boot dir and synthesize** action runs the same build
into a fresh stamped sibling when a configured directory's recorded inputs no
longer match the checkout ([console SPEC](../n2l-console/SPEC.md), "Bring-up
pipeline strip").

## UART build policy

Current ROM reset, monitor initialization and the board DTS use 500000 baud.
The DTS supplies OpenSBI's early UART rate and Linux's serial console rate.
The boot PTY wrapper inherits termios; the shipped inittab has no getty.
The board remains 12.5 MHz SoC / 25 MHz VGA with a 200 MHz 16550 reference
clock: divisor 25 gives exactly 500000 baud. No PLL or clock change is required.

For the verified-DMA runtime experiment, run
`python3 -m src.nand2linux.tools.n2l_runtime_dtb --output workdir/<fresh>`.
This builds both the normal `nand2linux.dts` and opt-in
`nand2linux_2m.dts` with the pinned DTC and records source, tool and output
hashes in `manifest.json`. The 2 Mbaud tree includes the normal tree and
changes only the three runtime UART properties; the builder rejects any
additional decoded property difference. Bind `nand2linux_2m.dtb` and its
recorded hash to the verified-DMA image manifest. The N2L1 boot producer
above continues to compile the normal DTS. `test_n2l_runtime_dtb` checks the
two compiled trees and the fresh-output/provenance contract. Selecting this
source is not a production-rate or board-boot qualification.

`cfg/console_loader.json` remains a frozen legacy qualification (115200 reset
and console, 500000 transfer). Its protocol and DTS are validated against the
exact git snapshot named by `cfg/console_uart.json`, including the original
protocol hash. An unavailable snapshot fails admission. New approved v2
profiles may select that legacy policy or the current all-500000 policy;
mixed policies are rejected. The current policy requires current protocol
source and qualified ROM source hashes to agree. Old artifact hashes are
never reclassified as a current deployment. Current profiles still require
all existing hardware and payload binding checks.

The ROM's explicit B command remains available after known loader admission.
B108 selects approximately 115200 on this board; reset restores 500000.
Legacy hardware that resets at 115200 requires its matching qualified
bitstream. There is no baud sweep or automatic recovery fallback.

Validation includes the native actual-source ROM overrun test, ROM/DTS
compiler and DTB roundtrip, frozen legacy profile checks, and current/mixed
policy rejection tests in `test_uart_policy.py`. Hardware qualification and
physical UART observation remain separate from these build checks.

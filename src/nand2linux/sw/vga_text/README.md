# VGA text reader build

The separate [fixed digital-state capture](../../../../wiki/tools/n2l-capture/SPEC.md)
adds control/font sampling without changing this cells-only API. Its output is
sequential memory-derived reconstruction, not an atomic raster or photograph;
target build/capture/publication require separate authorization.

`vga_text_read.c` has one acquisition/formatting implementation and two compile-time
backends: libc Linux calls (default) and freestanding RV32 Linux calls
(`N2L_VGA_FREESTANDING`). The latter needs no target libc, sysroot, runtime or
kernel rebuild. It is a Linux executable, not bare-metal firmware. Do not use
`riscv64-unknown-elf-gcc` or link a bare-metal runtime.

The owning [console SPEC](../../../../wiki/tools/n2l-console/SPEC.md) defines
the frame, memory bounds, deployment and physical acceptance gates. Compilation
does not authorize deployment or execution on the target.

## Primary-source ABI audit

The retained Linux **6.12.109** archive has SHA256
`5484e552a334e15019f4aeba89e5b58f04651cf2f4e24e04de9f152f1c38e3fa`.
The following upstream files are the ABI authority; no implementation is copied:

- `arch/riscv/include/asm/syscall.h`: syscall number in `a7`, arguments in
  `a0` through `a5`, result/negative errno in `a0`.
- `include/uapi/asm-generic/unistd.h`: openat 56, close 57, write 64, exit 93,
  munmap 215, RV32 mmap2 222.
- `arch/riscv/kernel/sys_riscv.c`: mmap2 offset units are **4096 bytes**, regardless
  of kernel page size. Pass `0x30001` for physical byte address `0x30001000`.
- `include/uapi/linux/fcntl.h`: AT_FDCWD -100;
  `include/uapi/asm-generic/fcntl.h`: O_RDONLY 0 and O_SYNC octal 04010000.
  `include/uapi/asm-generic/mman-common.h` and
  `include/uapi/linux/mman.h`: PROT_READ 1 and MAP_SHARED 1.

Cross-check: musl **1.2.6** archive SHA256
`d585fd3b613c66151fc3249e8ed44f77020cb5e6c1e635a616d3f9f82460512a`,
`arch/riscv32/{syscall_arch.h,bits/syscall.h.in,crt_arch.h}` and
`src/mman/mmap.c`. Kernel errors occupy -4095 through -1; valid mappings are
not classified by a signed-pointer test. This helper also refuses a null map.

Startup aligns the Linux-provided stack to 16 bytes, calls `main`, then exits
through syscall 93. Disable small data and linker relaxation so no uninitialized
global pointer is used. There are no constructors, TLS, heap or runtime helpers.
The output loop advances on short writes; zero, error or impossible oversized
write results fail without retry. Both cleanup calls are attempted before any
frame is emitted. A write failure can leave an incomplete frame for the host
to reject. Default libc and freestanding builds retain the same frame/status
and read-only acquisition behavior.

## Pinned local toolchain and bounded command

Use the exact **Clang 18.1.8 / LLD 18.1.8** binaries from the
[host setup procedure](../../../../wiki/bkm/bkm_host.md#clang-and-lld).
The upstream Ubuntu 18.04 release matches these existing pins. Set `N2L_CLANG`
and `N2L_LLD` to the reviewed absolute executable paths. Require SHA256:

| File | SHA256 |
| --- | --- |
| clang (resolved clang-18) | `7cb5d097969e46eb669a3f834825e426e3661974dfa0749a3928923476891837` |
| ld.lld (resolved lld) | `3001bd7d2f884a8bf590b4c39e20ba5c2210301ea53a6cec7c4dcfccbbfecc21` |

From the worktree, after build scheduling and hash verification:

```sh
mkdir -p workdir/n2l-vga-helper
TMPDIR="$PWD/workdir/n2l-vga-helper" timeout 30 "$N2L_CLANG" \
  --target=riscv32-linux-gnu -march=rv32ima_zicsr_zifencei -mabi=ilp32 \
  -DN2L_VGA_FREESTANDING -std=c11 -Os -ffreestanding -fno-builtin \
  -fno-stack-protector -fno-pic -fno-pie -mno-relax -msmall-data-limit=0 \
  -nostdlib -static --ld-path="$N2L_LLD" \
  -Wl,--no-relax,-e,_start,--build-id=none,-z,noexecstack \
  -Wall -Wextra -Werror src/nand2linux/sw/vga_text/vga_text_read.c \
  -o workdir/n2l-vga-helper/vga_text_read
N2L_VGA_ELF=workdir/n2l-vga-helper/vga_text_read \
  timeout 30 python3 -B -m unittest src.nand2linux.tools.tests.test_vga_text_read -v
readelf -h -l -A workdir/n2l-vga-helper/vga_text_read
sha256sum src/nand2linux/sw/vga_text/vga_text_read.c \
  workdir/n2l-vga-helper/vga_text_read
```

Export `N2L_CLANG` for the test's host compiler too. Tests compile/run only fake
host backends; the target ELF is inspected, never executed. Keep all compiler
and test subprocesses bounded to 30 seconds or less. Retain tool and source
hashes, version output, exact argv, diagnostics, ELF headers/attributes and
output hash under `workdir`. Require ELF32 little-endian RISC-V EXEC, ILP32,
flags 0, no interpreter/dynamic segment, no C/F/D/V ISA, no writable executable
segment and no executable stack. The guest artifact must be at most 32768 bytes.
Host tests do not establish target syscall, MMIO, UART or VGA mirroring behavior.

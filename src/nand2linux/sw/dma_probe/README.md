# Boot-DMA release witness firmware

`marker.S` is a 4,096-byte firmware-role image for the physical
[`/dma-probe`](../../../../wiki/tools/n2l-console/SPEC.md) runs that issue
N2L-UART-DMA-03 needs to show "no CPU release on failure". The verified-record
ROM stub enters it at the firmware base `0x80200000`. It programs the 16550 at
`0x10000000` for divisor 6 and 8N1, which is the board's exact-average
2 Mbaud mode. It then writes the 31-byte line
`<<N2L-DMA-03-6-CPU-RELEASED>>\r\n` to THR exactly 16 times, polling LSR.THRE
before each byte, and parks in `j .` with no further UART access. A release
therefore emits exactly 496 bytes, about 2.5 ms at 2 Mbaud. That is far below
the native driver's roughly 4 KB RX queue and the console's 1 MiB post-DMA
transcript cap. Any marker byte at the host means the CPU was released into
this image. The marker does not
contain the boot engine's `N2DMA` identification text.

Build from the repository root (GNU `riscv64-unknown-elf` 13.2.0/binutils
2.42 produced the pin below; two builds were byte-identical):

```sh
mkdir -p workdir/dma_probe
riscv64-unknown-elf-gcc -march=rv32ima_zicsr_zifencei -mabi=ilp32 -mno-relax \
  -nostdlib -nostartfiles -Wl,--build-id=none -Wl,-Ttext=0x80200000 \
  -o workdir/dma_probe/marker.elf src/nand2linux/sw/dma_probe/marker.S
riscv64-unknown-elf-objcopy -O binary --only-section=.text \
  workdir/dma_probe/marker.elf workdir/dma_probe/marker.bin
sha256sum workdir/dma_probe/marker.bin
```

Expected: 4,096 bytes, SHA256
`694370fa2acbf12a17c14b1a87113399cc73ad29c80597916caca78ffe27f0b6`.
`src/nand2linux/tools/tests/test_dma_probe_marker.py` rebuilds it and
checks that pin. It also decodes the loop count and the branch to the park
from the image, and requires the total emitted bytes to be 496 and below
64 KiB.

## Probe use

Pair the marker with any in-window kernel and DTB pattern. The retained
current-fit probe patterns `kernel.bin` (4,096 B, SHA256 `4e441a35…05ec`) and
`dtb.bin` (256 B, SHA256 `cdccadec…99da`) are suitable. Cold-program the
reviewed SOF before each probe, and run these two probes first in the board
session.

1. `/dma-probe WRONG_DIGEST marker.bin 694370fa… kernel.bin 4e441a35…
   dtb.bin cdccadec… LOADER_READY`, then `/confirm`. The probe loads the real
   bytes with one altered manifest digest. It requires the stored-SDRAM
   mismatch, sends `G`, requires no reply and never sends the commit token.
   Its result is `reset-required`. Follow it with `listen 10`. The raw RX log
   from the probe through the listen must contain no byte of the marker. A
   marker would mean the CPU was released after a failed verification. The
   496 bytes fit the driver's RX queue, so a late wrongful release is still
   visible to the listen. The probe sends `G` but never the commit token `C`.
   No marker therefore proves the CPU is not released after a failed digest
   and `G`. It does not show that a `C` sent after failed verification is
   refused. Only simulation covers that, in `n2l_boot_dma_pin_scan_abort`.
2. Cold-program again. `/dma-probe BAD_CRC_RETRY marker.bin … LOADER_READY
   READBACK` is the positive control. It rejects one bad-CRC chunk before
   commit, checks the uncommitted `q` cursor, retries, verifies, reads back,
   and releases the CPU. The raw RX log after release must then contain
   exactly 16 complete marker lines (496 bytes) and nothing more from the
   image. There is no Linux prompt, so the post-release boot drain ends at
   its 120-second deadline. The session stays `boot-pending`, healthy, with a
   496-byte boot transcript (`boot_bytes=496`, `boot_prompt=false`). Do not
   Sync; cold-program the board to recover.

This source has not been run in simulation or on the board. Its 16550 byte
accesses match the ns16550a `reg-io-width = <1>` contract that OpenSBI and
Linux already use on this platform.

# Architecture and media sources

These links accompany the medium-length films. URLs are displayed, not read aloud.

- [Hack machine language · official Nand2Tetris](https://www.nand2tetris.org/project04): official primary specification portal.
- [Hack Chapter4 · machine language specification](https://www.nand2tetris.org/_files/ugd/44046b_d70026d8c1424487a451eaba3e372132.pdf): official primary specification.
- [Hack computer architecture · official Nand2Tetris](https://www.nand2tetris.org/project05): official primary specification portal.
- [Hack Chapter 5 · hardware specification](https://www.nand2tetris.org/_files/ugd/44046b_552ed0898d5d491aabafd8a768a87c6f.pdf): official primary specification.
- [RISC-V Volume I · Unprivileged ISA](https://docs.riscv.org/reference/isa/v20260120/unpriv/unpriv-index.html): official ratified specification, release20260120.
- [RISC-V Volume II · Privileged ISA](https://docs.riscv.org/reference/isa/v20260120/priv/priv-index.html): official ratified specification, release20260120.
- [Game Boy · Pan Docs](https://gbdev.io/pandocs/): community-maintained technical reference, not Nintendo original.
- [Nintendo Game Boy Programming Manual v1.1 · archived original](https://archive.org/details/GameBoyProgManVer1.1): Nintendo-authored historical manual, third-party Internet Archive copy, not Nintendo-hosted.

## Tetris repository media

The GIF is a three-frame sampled emulator animation, not real-time FPGA footage. The photograph records the historical first DE2-115 VGA run from PR 97, not the current build. Download the two files below into a local ignored asset directory, then run `python3 prepare_tetris_media.py --assets PATH`. The helper verifies their pinned hashes and generates a labeled side-by-side 60-second silent clip under ignored `public/tetris/`.

- [tetris-sampled.gif](https://amichai-bd.github.io/nand2anything/wiki/showcase/tetris/sampled.gif) · SHA256 `4498612a028fd97c2b078393a8de57ee90f8a97286ff8a36e53c5dec913ee0ed`
- [tetris-webcam-vga.jpg](https://amichai-bd.github.io/nand2anything/wiki/showcase/tetris/webcam-vga.jpg) · SHA256 `923a37dd6fe28e5b3b8939a33e0d5c8f06a313269ba8ae67e847a99d1e9a11d9`

## Comparison boundaries

RTL nonblank lines (including comments) and RTL file counts use the 2026-10-11 snapshot, excluding third-party and shared common code. Recorded FPGA fits share the DE2-115 EP4CE115F29C7 device and 25 MHz clock, but differ in date, source revision, workload and memory configuration. These are historical repository records, not fresh current-main synthesis. Logic elements are not ALMs or ASIC gate counts. The file-count series is deliberately non-monotonic. Exact source links and configurations are in `data/complexity-evidence.json`.

The 100% AI-generated claim is the project creator’s statement about project-authored code. It does not claim authorship of upstream Linux, Doom, game content, or architecture specifications. No independent authorship audit was performed.

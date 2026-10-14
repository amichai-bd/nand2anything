# nand2mario specifications

nand2mario is the 25 MHz Game Boy (LR35902) path: original Game Boy games
on our FPGA with SDRAM, game switching, UART and VGA; not RISC-V, no caches
or OS; local tools serve verification programs. Delivered checkpoints and
board evidence are in the [project architecture](../../project/architecture.md)
and the [nand2mario showcase](../../showcase/nand2mario/README.md). The
[source lineage](source-lineage.md) owns reference evidence and reuse.

Each block has a design page (`HAS.md`) and a verification page (`DV.md`):

| Block | Scope | RTL |
| --- | --- | --- |
| [Core](core/HAS.md) ([DV](core/DV.md)) | Timebase, interface package, ALU, LR35902 CPU | `rtl/core/` |
| [Memory](memory/HAS.md) ([DV](memory/DV.md)) | Memory map, open bus, IE, peripheral and cartridge ports, dual-port RAM | `rtl/memory/` |
| [Cartridge](cartridge/HAS.md) ([DV](cartridge/DV.md)) | Header-selected ROM-only/MBC1, backing and load ports, on-chip backing | `rtl/cartridge/` |
| [Storage](storage/HAS.md) ([DV](storage/DV.md)) | SDRAM controller (adapted MIT) and SDRAM backing | `rtl/storage/` |
| [UART loader](uart/HAS.md) ([DV](uart/DV.md)) | Cartridge load protocol, core hold, frame snapshot, host tool | `rtl/uart/` |
| [Timer](timer/HAS.md) ([DV](timer/DV.md)) | DIV/TIMA/TMA/TAC, overflow reload | `rtl/timer/` |
| [Interrupts](interrupts/HAS.md) ([DV](interrupts/DV.md)) | IF register | `rtl/interrupts/` |
| [Video](video/HAS.md) ([DV](video/DV.md)) | DMG PPU | `rtl/video/` |
| [Display](display/HAS.md) ([DV](display/DV.md)) | Frame bridge, three-bank store, VGA scanout, snapshot | `rtl/video/` |
| [DMA](dma/HAS.md) ([DV](dma/DV.md)) | OAM DMA and CPU bus gate | `rtl/dma/` |
| [Joypad](joypad/HAS.md) ([DV](joypad/DV.md)) | P1, interrupt, STOP wake | `rtl/joypad/` |
| [Serial](serial/HAS.md) ([DV](serial/DV.md)) | SB/SC, internal-clock transfer | `rtl/serial/` |
| [Audio](audio/HAS.md) ([DV](audio/DV.md)) | Silent DMG APU registers | `rtl/audio/` |
| [System](system/HAS.md) ([DV](system/DV.md)) | `n2m_system` composition, reset domains, I/O fan-out | `rtl/system/` |
| [ASIC chip](chip/HAS.md) ([DV](chip/DV.md)) | IHP pad-ring chip top, external cartridge bus, three-target estimates | `rtl/system/`, `asic/` |
| [Board](fpga/HAS.md) ([DV](fpga/DV.md)) | DE10-Lite and DE2-115 tops, Quartus gate ([board tools](../../tools/n2m-board/SPEC.md)) | `fpga/` |
| [Menu/library](sw/HAS.md) | Original menu, catalogue, native library engine | `rtl/cartridge/`, `sw/` |
| [Conformance](conformance/DV.md) | Mooneye suite and licensed games | — |
| [RTL diagram](rtl-diagram/README.md) | Elaborated instance viewer | — |

# nand2mario source lineage

## Purpose and authority

This page records the lineage of the owner-authored nand2mario reference RTL
used as evidence for this project. It accounts for every SystemVerilog or
Verilog source under `src/rtl/` and `src/fpga/` in the pinned snapshot, records
its license finding, and states what may be reused and where its behavior
belongs in this repository. It does not authorize copying beyond the license
decisions below and does not import RTL or the reference testbench environment.

The repository [ownership map](../../ownership.md), [common RTL
inventory](../common/README.md), [RTL BKM](../../bkm/bkm_rtl.md), and [DV
BKM](../../bkm/bkm_dv.md) remain authoritative. Each implemented block has its
own HAS, MAS, and DV plan, which own behavior. This page owns only source
lineage, reuse action, and destination.

## Pinned source and reproducibility

The inventory is pinned to nand2mario revision
`21614b96fdd7ff0fa101c13a504ba15c533adf34` (the same revision selected by
[the common inventory](../common/README.md)). Inspection reads blobs from this
exact git tree, not from the reference checkout's moving `HEAD` or working
tree. A branch name or later source commit must not be used silently.
The CPU/software adaptation below uses its own separate pin; all other rows use
this pin.

The manifest contains **103 of 103** RTL files: 90 below `src/rtl/` and 13
below `src/fpga/de10_lite/`. A row hash is SHA-256 over the exact blob bytes
returned by `git show <revision>:<source-path>`. Dependencies are lexical
references to another module/package in the snapshot; `M` denotes the reference
macro header. `none` means no in-snapshot RTL symbol dependency was found, not
that the block has no clock, reset, protocol, or specification dependency.

Reproduce the source set and any row fingerprint with:

```sh
git -C <nand2mario-checkout> ls-tree -r --name-only \
  21614b96fdd7ff0fa101c13a504ba15c533adf34 | \
  rg '^(src/rtl|src/fpga)/.*\.(sv|svh|v)$'
git -C <nand2mario-checkout> show \
  21614b96fdd7ff0fa101c13a504ba15c533adf34:<source-path> | sha256sum
```

## License and action codes

| Code | Finding and permitted action |
| --- | --- |
| `N` | No applicable reuse grant was found for the original project file. Use it only as behavior/interface evidence and independently **rewrite** the destination. Common authorship or local access is not permission to copy. |
| `S` | The SDRAM controller/package declares SPDX `MIT` and is covered by adjacent `src/rtl/storage/LICENSE-sdram-controller.txt`, SHA-256 `16de8866e862560fdf969e5ef613b621f81c78a36eacbf82fd8aa549aaa1d80a`. Only these named blobs may be adapted, retaining the notice, hashes, and modification history. |
| `G` | The nine PPU files declare `GPL-3.0-or-later` and carry upstream/local-modification records. This code is **not exercised**: by owner decision (2026-10-05) the PPU is an independent rewrite from public Game Boy documentation, so these files are behavior evidence only, like `N`, and no GPL adaptation, notice or source obligation attaches to this repository. |
| `O` | The owner explicitly authorized a private intra-owner transfer of these files. This is not a public reuse grant or third-party relicensing; adapt only the pinned files and behavior named below, and record the changes and fresh verification. |

`common-replace` means consume the independently rewritten common contract and
do not retain the reference product source. `replace-proof` means the one-off
proof top is not carried over; only a maintained integrated top or bounded
structural check recreates its purpose. All other `rewrite` rows remain
project-owned. `adapt-MIT` and `owner-adapt` are the only source-derivative
actions allowed by this page; the former `adapt-GPL` action is withdrawn.

The owner authorizes `owner-adapt` of the ALU and its required operation
definitions from commit `05098fb3c726e9e29092c99ce46030c75db713c2`.
The ALU and package blobs at that commit have the same SHA-256 values recorded
in the inventory below, so this authorization does not repin or change the
103-file inventory.

The reference PPU's provenance is anchored by `src/rtl/ppu/upstream.json` at SHA-256
`d4fd09d930ad68ff5783238d2a0a067fac93b550a7a7f443ebf0a48908b50d77`,
`src/rtl/ppu/THIRD_PARTY.md` at
`a01f7ad20eb96d95385dd05ea3a229b84462c0e99d6ab2ebf4fde08a605597b8`, and
`src/rtl/ppu/GPL-3.0.txt` at
`3972dc9744f6499f0f9b2dbf76696f2ae7ad8af9b23dde66d6af86c9dfb36986`.
Those records identify MiSTer Gameboy revision
`7a5ff50528cd9c1d13ffb675e7df8506bffaa078`. Because the nand2anything PPU is
an independent rewrite ([video HAS](video/HAS.md)), none of these records
travel into this repository; they stay with the reference tree. The
rewrite rationale: the destination must be unencumbered for the project's
own licensing and the background layer is small enough to specify and verify
from Pan Docs behavior alone, with the reference used only to cross-check
observable timing. The Intel on-chip-flash implementation is installed tool IP and is
not in the source snapshot: the flash wrapper/model boundary is rewritten and
vendor IP is never copied or committed.

## Per-file manifest

Destinations name the owning path in this repository for each behavior.
Implemented today are the CPU (`rtl/core/n2m_cpu*.sv`), timebase, interface
package, dual-port RAM, the Game Boy memory map (`rtl/memory/n2m_memory_pkg.sv`,
`n2m_memory_decode.sv`, `n2m_memory.sv`), the cartridge mapper and on-chip
backing (`rtl/cartridge/n2m_cartridge_pkg.sv`, `n2m_cartridge.sv`,
`n2m_cartridge_backing.sv`), the timer (`rtl/timer/n2m_timer_pkg.sv`, `n2m_timer.sv`),
the interrupt-flag register (`rtl/interrupts/n2m_interrupts.sv`), the
PPU (`rtl/video/n2m_ppu_pkg.sv`, `n2m_ppu_registers.sv`,
`n2m_ppu_timing.sv`, `n2m_ppu_window.sv`, `n2m_ppu_objects.sv`,
`n2m_ppu_background.sv`, `n2m_ppu_mix.sv`, `n2m_ppu.sv`), the OAM DMA
(`rtl/dma/n2m_dma_pkg.sv`, `n2m_dma.sv`), the joypad
(`rtl/joypad/n2m_joypad.sv`), the serial port (`rtl/serial/n2m_serial.sv`)
the SDRAM controller and package adapted under their MIT notice and the
SDRAM cartridge backing (`rtl/storage/n2m_sdram_pkg.sv`, `n2m_sdram_ctrl.sv`,
`n2m_sdram_backing.sv`), the UART cartridge loader
(`rtl/uart/n2m_loader_pkg.sv`, `n2m_uart_loader.sv`), the display tier with
its frame snapshot (`rtl/video/n2m_display_pkg.sv`, `n2m_snapshot_pkg.sv`,
`n2m_frame_bridge.sv`, `n2m_frame_ram.sv`, `n2m_vga_scanout.sv`,
`n2m_frame_snapshot.sv`, `n2m_display.sv`) and the system
composition (`rtl/system/n2m_system.sv`: timebase, CPU, DMA, memory,
cartridge with the on-chip or SDRAM backing, loader, timer, interrupt
flags, PPU, display, joypad and serial with the I/O fan-out) and the DE10-Lite board top (`fpga/n2m_de10_lite.sv`), an independent rewrite that replaces the reference board proofs. Other destinations are not yet implemented; the memory,
cartridge, storage, uart, timer, interrupt, PPU, DMA, joypad and serial rows below name
the behavior each reference file evidenced inside the rewritten blocks. The
PPU and DMA are independent rewrites from public Game Boy documentation
(Pan Docs); the reference PPU and DMA files were read as behavior evidence
only and no code was copied from them.

| Subsystem | Source path | SHA-256 | License | Snapshot dependencies | Destination | Action |
| --- | --- | --- | --- | --- | --- | --- |
| `fpga/de10_lite` | `src/fpga/de10_lite/adc_proof.sv` | `75717fa112faca77ac68c8e4018efc9058dc2f167121cb80c328de510d76d588` | `N` | `M, n2m_adc_backend, n2m_reset_control` | `src/nand2mario/fpga/n2m_de10_lite.sv` | **replace-proof** |
| `fpga/de10_lite` | `src/fpga/de10_lite/clocking_proof.sv` | `d98317d35587b0a53e51e7bf5e171e5013b77eaa2d41da4b2b8d69e98ba5351f` | `N` | `M, n2m_clocking, n2m_timebase` | `src/nand2mario/fpga/n2m_de10_lite.sv` | **replace-proof** |
| `fpga/de10_lite` | `src/fpga/de10_lite/controls_proof.sv` | `ad05e90e5b4c243c0a16dea5273e4a64ee893f67c297a397f185984d7872fd9f` | `N` | `M, n2m_adc_backend, n2m_clocking, n2m_frame_bridge, n2m_input_pkg, n2m_interfaces_pkg, n2m_joypad, n2m_physical_controls, n2m_reset_control, n2m_timebase, n2m_uart` | `src/nand2mario/fpga/n2m_de10_lite.sv` | **replace-proof** |
| `fpga/de10_lite` | `src/fpga/de10_lite/flash_proof.sv` | `df836bafe44d1ceb86717c53f05d96e4284c6c0aafa0f96d3616d3a7bf02576d` | `N` | `M, n2m_clocking, n2m_flash_pkg, n2m_flash_reader` | `src/nand2mario/fpga/n2m_de10_lite.sv` | **replace-proof** |
| `fpga/de10_lite` | `src/fpga/de10_lite/intel_memory_proof.sv` | `410d0a391ed8307c19ce45cdf79164b97695c525c8d5842b2a14ad7090a1d2c9` | `N` | `M, n2m_clocking, n2m_intel_ram` | `src/nand2mario/fpga/n2m_de10_lite.sv` | **replace-proof** |
| `fpga/de10_lite` | `src/fpga/de10_lite/n2m_clocking.sv` | `fffcffb13d479c1f94c183726da84dac48bdd0dd807558fe4c9bdb46c6add4c8` | `N` | `n2m_reset_control` | `src/nand2mario/fpga/n2m_de10_lite.sv` | **replace-proof** |
| `fpga/de10_lite` | `src/fpga/de10_lite/n2m_controls_system.sv` | `a44e8dffcf860fcbd0a11dcf4ec4784f2f977f7780b368d295d46077e711127f` | `N` | `n2m_adc_backend, n2m_interfaces_pkg, n2m_physical_controls, n2m_reset_control, n2m_v05_system` | `src/nand2mario/fpga/n2m_de10_lite.sv` | **replace-proof** |
| `fpga/de10_lite` | `src/fpga/de10_lite/ppu_proof.sv` | `a287eb30aa9cfe541ec912546f9aa1557c7333496854dad7b4bc65de9e7d7e0b` | `N` | `M, n2m_clocking, n2m_frame_bridge, n2m_ppu, n2m_timebase` | `src/nand2mario/fpga/n2m_de10_lite.sv` | **replace-proof** |
| `fpga/de10_lite` | `src/fpga/de10_lite/sdram_proof.sv` | `d6a82324349b94bc4215f3f0dfaa3d1ecb3f1ee3cbf9547ef11199411fc56119` | `N` | `M, n2m_clocking, n2m_input_pkg, n2m_sdram_ctrl, n2m_sdram_pkg, n2m_timebase, n2m_uart` | `src/nand2mario/fpga/n2m_de10_lite.sv` | **replace-proof** |
| `fpga/de10_lite` | `src/fpga/de10_lite/snapshot_proof.sv` | `ec2da6434419266c401f83deaa39eaba73d155a0ce3b236029cd92bb8d56aaaa` | `N` | `n2m_frame_snapshot, n2m_interfaces_pkg` | `src/nand2mario/fpga/n2m_de10_lite.sv` | **replace-proof** |
| `fpga/de10_lite` | `src/fpga/de10_lite/v05_controls_proof.sv` | `a5fb18374d2f5405715dc99053a290d8bd78855b8190d8aeb3ca0b7fafd09920` | `N` | `n2m_clocking, n2m_controls_system, n2m_interfaces_pkg, n2m_sdram_ctrl` | `src/nand2mario/fpga/n2m_de10_lite.sv` | **replace-proof** |
| `fpga/de10_lite` | `src/fpga/de10_lite/v05_proof.sv` | `8b5cfc6c6496e8ad57c304006beb4e84cc8649143b1d37883ad45a9989540301` | `N` | `n2m_clocking, n2m_interfaces_pkg, n2m_sdram_ctrl, n2m_v05_system` | `src/nand2mario/fpga/n2m_de10_lite.sv` | **replace-proof** |
| `fpga/de10_lite` | `src/fpga/de10_lite/vga_proof.sv` | `40410269bb80ffcbad1cfa778d6f47845030c77939d092047f1cb9177c6beee6` | `N` | `M, n2m_clocking, n2m_frame_bridge, n2m_timebase` | `src/nand2mario/fpga/n2m_de10_lite.sv` | **replace-proof** |
| `audio` | `src/rtl/audio/n2m_apu.sv` | `647a21958cc731c8a442140700e85756f88af1c0ba87e4c7b0eb6fd2340d98fd` | `N` | `M, n2m_interfaces_pkg` | `src/nand2mario/rtl/audio/n2m_apu.sv` | **rewrite** |
| `cartridge` | `src/rtl/cartridge/n2m_loader.sv` | `d7b1b2a2a4cba443f13e212780f9bdb4b29f5ed3e12c904fd230d0972fb27229` | `N` | `M, n2m_interfaces_pkg, n2m_loader_engine, n2m_loader_key1, n2m_rom_port_arbiter, n2m_storage_arbiter` | `src/nand2mario/rtl/uart/n2m_uart_loader.sv` | **rewrite**; the hold/release of the core and the image load live in the UART loader, which drives the core reset directly instead of a boot-source profile |
| `cartridge` | `src/rtl/cartridge/n2m_loader_engine.sv` | `f9825f95a50e213a77231924535e51d0e8361ae1ea983a8b48a011eeb92b0147` | `N` | `M, n2m_interfaces_pkg, n2m_uart_pkg` | `src/nand2mario/rtl/uart/n2m_uart_loader.sv` | **rewrite**; the commit of a verified payload into the backing is the loader's commit sequence over the cartridge load port |
| `cartridge` | `src/rtl/cartridge/n2m_loader_key1.sv` | `2a95181d060d4cf29c8b31ffad4a94ac2d57ff305965c134d9cd3084200b7500` | `N` | `M, n2m_interfaces_pkg` | none | **rewrite**; no boot-time key selection exists, the host chooses the image |
| `cartridge` | `src/rtl/cartridge/n2m_mbc1.sv` | `c52479044308c6e8106a4b4e8d315662167e439ac24bdbb906d518fe8df285c7` | `N` | `M, n2m_interfaces_pkg, n2m_memory_pkg` | `src/nand2mario/rtl/cartridge/n2m_cartridge.sv` | **rewrite**; full MBC1 (RAMG/BANK1/BANK2/MODE, both modes, header masks, cartridge RAM) selected by the loaded header, behind a stall-capable backing port; the reference 64 KiB no-RAM profile owner is evidence only |
| `cartridge` | `src/rtl/cartridge/n2m_rom_port_arbiter.sv` | `eba595c2b94d4742e5b0444ee5c03cc52fa4964cf261298af950ade27a74596f` | `N` | `M` | `src/nand2mario/rtl/system/n2m_system.sv` | **rewrite**; the selection between the direct preload port and the loader is a mux in the composition, the mapper and the loader are arbitrated inside the backing |
| `cartridge` | `src/rtl/cartridge/n2m_storage_arbiter.sv` | `b2f8af2544211e3cce8412770eea639d38849af9ca85c87b9870d4b3f6376ccc` | `N` | `M, n2m_interfaces_pkg` | `src/nand2mario/rtl/storage/n2m_sdram_backing.sv` | **rewrite**; a two-port (mapper first) adapter from the cartridge backing and load ports to the single-beat controller, no line buffering |
| `clocking` | `src/rtl/clocking/n2m_reset_control.sv` | `8bc1db7da3367397506331a8ebe9c420d614fb59e53d5f552c7b9fbd71289be7` | `N` | `M` | `src/nand2mario/fpga/n2m_de10_lite.sv` | **common-replace**; the common `n2a_reset_sync` on KEY0 and PLL lock |
| `clocking` | `src/rtl/clocking/n2m_timebase.sv` | `72bae6ea31889c60fcddfb1653836e3d5ca8c4b064a8bff430e2dfd1575e7d29` | `N` | `M` | `src/nand2mario/rtl/core/n2m_timebase.sv` | **rewrite**; one accumulator emits the dot enable and every fourth dot as the machine enable |
| `common` | `src/rtl/common/macros.svh` | `d9de388a1ed49dcf7085f6816b77054a91e0645c59da2da65daf718acf3de5f8` | `N` | `none` | `src/common/rtl/macros.vh` | **common-replace** |
| `common` | `src/rtl/common/n2m_intel_ram.sv` | `5e736ff7dc387a4e824bb59c55e97bcda8b7f89e601f2fefd6cb06f60b6e36a8` | `N` | `M, n2m_sim_dual_port_ram` | `src/nand2mario/rtl/memory/n2m_dual_port_ram.sv` | **rewrite**; consolidate wrapper/model behavior into one inferred RAM, no vendor wrapper copied |
| `common` | `src/rtl/common/n2m_sim_dual_port_ram.sv` | `0fa9d0910d48d9e1ea2995a93c229cfc527d78d68305732ebed3ae47ca2ffc8d` | `N` | `M, n2m_intel_ram` | `src/nand2mario/rtl/memory/n2m_dual_port_ram.sv` | **rewrite**; same consolidated RTL in simulation, no separate simulation RAM copied |
| `cpu` | `src/rtl/cpu/n2m_cpu.sv` | `ef2b073488558a95ede5989381e0979bb7836a2948753b4e2ee129dcd03d72b1` | `O` | `M, n2m_cpu_bus, n2m_cpu_control, n2m_cpu_execute, n2m_cpu_pkg, n2m_cpu_retire, n2m_cpu_stop_policy, n2m_interfaces_pkg` | `src/nand2mario/rtl/core/n2m_cpu.sv` | **owner-adapt** |
| `cpu` | `src/rtl/cpu/n2m_cpu_alu.sv` | `035d3b4b4e2c6d194575afaf81ef97948719e310415790b736c4fd98bdf5995d` | `O` | `n2m_cpu_pkg` | `src/nand2mario/rtl/core/n2m_cpu_alu.sv` | **owner-adapt** |
| `cpu` | `src/rtl/cpu/n2m_cpu_bus.sv` | `258bd0935bd70364d6823c96137daf1e6018be6b196cd82c8ac2991aede9b953` | `O` | `M, n2m_cpu_pkg` | `src/nand2mario/rtl/core/n2m_cpu_bus.sv` | **owner-adapt** |
| `cpu` | `src/rtl/cpu/n2m_cpu_control.sv` | `142e294ccb058f4ba85e9abb6348c92d08f827d33b38f80c8c6d420d806ae1ea` | `O` | `M, n2m_cpu_pkg, n2m_interfaces_pkg` | `src/nand2mario/rtl/core/n2m_cpu_control.sv` | **owner-adapt** |
| `cpu` | `src/rtl/cpu/n2m_cpu_execute.sv` | `f90cca5fa7d8ec6a6cd1e8dcfe16b618d24fc1198a9ac9960631a85eb0b0b185` | `O` | `n2m_cpu_alu, n2m_cpu_pkg` | `src/nand2mario/rtl/core/n2m_cpu_execute.sv` | **owner-adapt** |
| `cpu` | `src/rtl/cpu/n2m_cpu_pkg.sv` | `7f76a7584adc4fa7bd314e34b175ed2d0634c4b738ce2b1c30f1f3e7e252acd8` | `O` | `none` | `src/nand2mario/rtl/core/n2m_cpu_pkg.sv` | **owner-adapt** |
| `cpu` | `src/rtl/cpu/n2m_cpu_retire.sv` | `5fffa705b744286a3ca2d466dcc6f3a71a95dfb748e31913ab784e07aa2a75c5` | `O` | `M, n2m_cpu_pkg, n2m_interfaces_pkg` | `src/nand2mario/rtl/core/n2m_cpu_retire.sv` | **owner-adapt** |
| `cpu` | `src/rtl/cpu/n2m_cpu_stop_policy.sv` | `f28c7cd56e59d232cf26127d26c5d399e4129a2e147d42fe0c233bf213c44159` | `O` | `n2m_cpu_pkg` | `src/nand2mario/rtl/core/n2m_cpu_stop_policy.sv` | **owner-adapt** |
| `display` | `src/rtl/display/dmg_tile_pixel.sv` | `006a26dfaddb37010805ab56d56d17d99b1a29530469a6e90d81e031b1eb465d` | `N` | `M` | `src/nand2mario/rtl/video/n2m_ppu_pkg.sv` | **rewrite**; tile bit extraction and BGP mapping are the package's pure helpers used by the renderer |
| `dma` | `src/rtl/dma/n2m_dma.sv` | `aaac92e644a1227cf7d12d2c94c757a0a3485120355cfbbeec7177314ba8e5a0` | `N` | `M, n2m_cpu_pkg, n2m_dma_engine, n2m_dma_service, n2m_memory_cpu_port, n2m_memory_pkg, n2m_oam_pkg, n2m_oam_qualify` | `src/nand2mario/rtl/dma/n2m_dma.sv` | **rewrite**; one block holding the register, the tick-stepped engine and the CPU bus gate in front of the memory map, no service/qualify split copied |
| `dma` | `src/rtl/dma/n2m_dma_engine.sv` | `cc51dbcee8425cc1acb9128b764c4e8ba76ca9a9cf1e8de5f7fd01c7137dcaa7` | `N` | `M, n2m_dma_pkg, n2m_interfaces_pkg` | `src/nand2mario/rtl/dma/n2m_dma.sv` | **rewrite**; the one-machine-cycle arm delay, 160 bytes at one per machine cycle, page aliasing above `$DF` and restart on a new write are documented in the DMA HAS from Pan Docs and evidenced here |
| `dma` | `src/rtl/dma/n2m_dma_pkg.sv` | `872b14fe68aea5c770890644b61ddca127ff14455f2b3eea7997ec968c445f83` | `N` | `none` | `src/nand2mario/rtl/dma/n2m_dma_pkg.sv` | **rewrite**; address, length, page alias and restriction helpers only |
| `dma` | `src/rtl/dma/n2m_dma_service.sv` | `f74ef8e681604bd43081f3d469c8326b5846ccd7ae0514d0e1684ced66936b7b` | `N` | `M, n2m_memory_decode, n2m_memory_pkg, n2m_oam_corrupt, n2m_oam_pkg` | `src/nand2mario/rtl/dma/n2m_dma.sv` | **rewrite**; the CPU restriction is a bus gate answering open bus below `$FF00`, no OAM corruption |
| `dma` | `src/rtl/dma/n2m_oam_corrupt.sv` | `cdd5df0f8d1621c677d9c6e1e89f3f0b84a9df69e5bcc288f1db49b1cfc4f00b` | `N` | `M, n2m_oam_pkg` | none (OAM corruption is out of scope) | **rewrite**; not implemented |
| `dma` | `src/rtl/dma/n2m_oam_pkg.sv` | `5ce76e6cf17f9f6f902b5be092be66017076b38e43a912c8d4b3dd639ed60239` | `N` | `none` | `src/nand2mario/rtl/video/n2m_ppu_pkg.sv` | **rewrite**; OAM geometry and attribute bits live in the video package |
| `dma` | `src/rtl/dma/n2m_oam_qualify.sv` | `f6e10b480352fe432affd75e3c4246ee79873a7a67d6f26cf727b4f928969515` | `N` | `M, n2m_cpu_pkg, n2m_oam_pkg` | none (OAM corruption is out of scope) | **rewrite**; not implemented |
| `input` | `src/rtl/input/n2m_adc_backend.sv` | `07b1a58211c8afd18d72cb0773dc781fd8cb18ff99c21fc61168b3ad79766b7d` | `N` | `M, n2m_sim_adc_control, n2m_sim_adc_pll` | `src/nand2mario/rtl/input/n2m_adc_backend.sv` | **rewrite** |
| `input` | `src/rtl/input/n2m_adc_pairs.sv` | `1098f11063d035d5d0d1636e7d8038a9f78122c235db0d78fb078a93a395acdc` | `N` | `M, n2m_controls_pkg` | `src/nand2mario/rtl/input/n2m_adc_pairs.sv` | **rewrite** |
| `input` | `src/rtl/input/n2m_button_filter.sv` | `754b9312100ec2bb1f11ac0008cd045577b859183f98fafcf3e878b8fe0a0fd4` | `N` | `M` | `src/nand2mario/rtl/input/n2m_button_filter.sv` | **rewrite** |
| `input` | `src/rtl/input/n2m_controls_mask.sv` | `95cea52d8bb0e36626bfbde63dc77cf5eb57a210de5b60381832b824f6f057c3` | `N` | `M, n2m_controls_pkg` | `src/nand2mario/rtl/input/n2m_controls_mask.sv` | **rewrite** |
| `input` | `src/rtl/input/n2m_controls_pkg.sv` | `ed2b62aebfb7fa129c8eaf654a2b3e3898c8aeb387028de689abc306b3b6787d` | `N` | `none` | `src/nand2mario/rtl/input/n2m_controls_pkg.sv` | **rewrite** |
| `input` | `src/rtl/input/n2m_input.sv` | `8ac1847aabcaa111efed6d4c327b49458435979f90db5ae4a461724d6fb2c76d` | `N` | `M, n2m_input_pkg` | `src/nand2mario/rtl/input/n2m_input.sv` | **rewrite** |
| `input` | `src/rtl/input/n2m_input_pkg.sv` | `0120843e613a3d574def8605e9b0cfd91ab4f0096d20f2b0c7e464ecc300ce4e` | `N` | `none` | `src/nand2mario/rtl/input/n2m_input_pkg.sv` | **rewrite** |
| `input` | `src/rtl/input/n2m_physical_controls.sv` | `a72ccd6bddca747212ad41ede9feeda70639c86dc67a9d0166ebdde1aa2721cd` | `N` | `n2m_adc_pairs, n2m_button_filter, n2m_controls_mask` | `src/nand2mario/rtl/input/n2m_physical_controls.sv` | **rewrite** |
| `input` | `src/rtl/input/n2m_sim_adc_control.sv` | `86a129a071f382664166bbd5510b30c410bbbd61abc6424ed63217cf107709d5` | `N` | `M, n2m_adc_backend` | `src/nand2mario/dv/models/n2m_sim_adc_control.sv` | **rewrite** |
| `input` | `src/rtl/input/n2m_sim_adc_pll.sv` | `fae3761dbc9c45557ddf418478f47fccc6c5618daafd66d300ca8f4a33ab00d1` | `N` | `M, n2m_adc_backend` | `src/nand2mario/dv/models/n2m_sim_adc_pll.sv` | **rewrite** |
| `interfaces` | `src/rtl/interfaces/n2m_interfaces_pkg.sv` | `fa61d0f0282dd2a357af8153ad387f988fbdd32533d2200fc3f9f3aa354ec8b6` | `N` | `none` | `src/nand2mario/rtl/core/n2m_interfaces_pkg.sv` | **rewrite** |
| `interrupts` | `src/rtl/interrupts/n2m_interrupts.sv` | `4a74108401ef219b90d02840d032490bfea97a72f3af2bcc2a8f0351c478be5e` | `N` | `M, n2m_interfaces_pkg, n2m_interrupts_pkg` | `src/nand2mario/rtl/interrupts/n2m_interrupts.sv` | **rewrite**; IF only on the one-cycle peripheral port with per-bit set requests, no A/B capture, no IE copy, no host observation ports |
| `interrupts` | `src/rtl/interrupts/n2m_interrupts_pkg.sv` | `dbc6b4492b5de421b7b3198f7188f05c1d648b000644fa4de48eb85388b3a393` | `N` | `none` | `src/nand2mario/rtl/interrupts/n2m_interrupts.sv` | **rewrite**; no captured-operation record is needed, so no package exists |
| `joypad` | `src/rtl/joypad/n2m_joypad.sv` | `1bbb2e05286057b2c9010477da11e4109096d5510cf51b74800e4a94885ef6e6` | `N` | `M, n2m_interfaces_pkg, n2m_joypad_matrix, n2m_joypad_pkg` | `src/nand2mario/rtl/joypad/n2m_joypad.sv` | **rewrite**; P1 on the one-cycle peripheral port with buttons sampled every edge, the select bits reset to both rows, the fall detector made from the same line comparison, no input commit or host observation ports |
| `joypad` | `src/rtl/joypad/n2m_joypad_matrix.sv` | `7b75f14d502c39f6c04c922d12092de5d886dfd8091018aa75f36f8fc8433e5c` | `N` | `n2m_interfaces_pkg` | `src/nand2mario/rtl/joypad/n2m_joypad.sv` | **rewrite**; the row/select line logic is two combinational expressions inside the joypad module, no matrix module |
| `joypad` | `src/rtl/joypad/n2m_joypad_pkg.sv` | `ffd99ef86adff97155d95ac42313806b77075bab2e223b477492285349236357` | `N` | `none` | `src/nand2mario/rtl/joypad/n2m_joypad.sv` | **rewrite**; the button and select registers are plain registers, no state package |
| `memory` | `src/rtl/memory/n2m_memory_cpu_port.sv` | `479205a280fe2efa4318b4ac9720beb55d7e2b8403eaeebb73be6f68927e3c70` | `N` | `M, n2m_memory_decode, n2m_memory_pkg` | `src/nand2mario/rtl/memory/n2m_memory.sv` | **rewrite**; CPU dispatch, fixed-$FF destinations and peripheral forwarding folded into the one-edge held-request responder, no T4 commit handshake |
| `memory` | `src/rtl/memory/n2m_memory_decode.sv` | `0a2281c51f2c3e8750eaa6da6ba640a6b4161e815f212bc134a1524ba64cb23b` | `N` | `n2m_interfaces_pkg, n2m_memory_pkg` | `src/nand2mario/rtl/memory/n2m_memory_decode.sv` | **rewrite**; destination/offset decode only, region enum reduced to the implemented map |
| `memory` | `src/rtl/memory/n2m_memory_pkg.sv` | `69b0b33c42a4da11e1a09670f63d696d7cd7124b9dc00ca33b0e0fe928af09bb` | `N` | `n2m_interfaces_pkg` | `src/nand2mario/rtl/memory/n2m_memory_pkg.sv` | **rewrite**; bounds and destination enum only, no OAM row helpers or host peek selectors |
| `memory` | `src/rtl/memory/n2m_memory_stores.sv` | `7a29a8e2afdd1424a595dbd17f89d9bd004fb9ac14b3b9066cb19f9b7803626e` | `N` | `M, n2m_intel_ram, n2m_interfaces_pkg, n2m_memory_pkg` | `src/nand2mario/rtl/memory/n2m_memory.sv`, `src/nand2mario/rtl/cartridge/n2m_cartridge_backing.sv` | **rewrite**; four single-clock map stores on the project RAM, the ROM store moved behind the cartridge backing port, no WRAM clear sequence, host peek, OAM row ports or wave store |
| `ppu` | `src/rtl/ppu/n2m_ppu.sv` | `0a5e4ef729fbab7403566fbba64a52689ec39f27e748242d5d4b398a2ffc3d7e` | `G` | `M, n2m_ppu_fetch, n2m_ppu_mix, n2m_ppu_objects, n2m_ppu_position, n2m_ppu_registers, n2m_ppu_shift, n2m_ppu_timing, n2m_ppu_window` | `src/nand2mario/rtl/video/n2m_ppu.sv` | **rewrite**; composition of the owned register, timing, window, object, tile and mixer blocks, no code copied |
| `ppu` | `src/rtl/ppu/n2m_ppu_fetch.sv` | `071ef5c9f0bc31c63cbdcdbcef1e3f5c606e210c720dfaab158228b260c21428` | `G` | `M` | `src/nand2mario/rtl/video/n2m_ppu_background.sv` | **rewrite**; background tile fetch as a three-read sequence per tile, no FIFO fetcher copied |
| `ppu` | `src/rtl/ppu/n2m_ppu_mix.sv` | `319c7ed2f25b6471480bfd253fbd4f807aa2a891e17b411f17afde61e924647f` | `G` | `none` | `src/nand2mario/rtl/video/n2m_ppu_mix.sv` | **rewrite**; DMG object/tile priority and palettes written from Pan Docs, no code copied |
| `ppu` | `src/rtl/ppu/n2m_ppu_objects.sv` | `5a64068d0b1af56f82b65882137e6887f1fb1be7471d1fcc5d2da740886dc489` | `G` | `M` | `src/nand2mario/rtl/video/n2m_ppu_objects.sv` | **rewrite**; four-byte OAM scan per entry in mode 2, a row fetch at the start of mode 3 and a per-pixel smallest-X chain, no code copied |
| `ppu` | `src/rtl/ppu/n2m_ppu_position.sv` | `64b27796145e9d0422278bce7c5f04fb728b2ed239f559bb33b1473884b84fee` | `G` | `M` | `src/nand2mario/rtl/video/n2m_ppu_background.sv` | **rewrite**; pixel position derives from the dot counter and the latched fine scroll |
| `ppu` | `src/rtl/ppu/n2m_ppu_registers.sv` | `83e1d6eeabea626a680f603381304cc4af1ece2332fee509819d1bbbd6e223f7` | `G` | `M, n2m_interfaces_pkg` | `src/nand2mario/rtl/video/n2m_ppu_registers.sv` | **rewrite**; LCDC/STAT/SCY/SCX/LYC/BGP on the memory peripheral-port contract |
| `ppu` | `src/rtl/ppu/n2m_ppu_shift.sv` | `5f98c3dcdba9189c3d8d2eaffd4e76d0d6d84156bdc5a1589e0623d93c88bf63` | `G` | `M` | `src/nand2mario/rtl/video/n2m_ppu_background.sv` | **rewrite**; no shift register, the row bytes are indexed by the dot |
| `ppu` | `src/rtl/ppu/n2m_ppu_timing.sv` | `e73e54b884d9874bc4589321f2873b2f96e7b53bd4bc6959aeac2660d7151240` | `G` | `M` | `src/nand2mario/rtl/video/n2m_ppu_timing.sv` | **rewrite**; dot/line counters, fixed-length mode 3 plus fine penalty, STAT line edge, VBlank entry |
| `ppu` | `src/rtl/ppu/n2m_ppu_window.sv` | `b33082f07bfe86aaf4286d2fbdc4ca223874376f78e4f16f1ee79cdc3572f3fd` | `G` | `M` | `src/nand2mario/rtl/video/n2m_ppu_window.sv` | **rewrite**; WY latch, per-line decision and window line counter written from Pan Docs, no code copied |
| `serial` | `src/rtl/serial/n2m_serial.sv` | `3544765e24be90a1b0c6171bfa2b57263742d6a68f3296b78c06b109c960029a` | `N` | `M, n2m_interfaces_pkg` | `src/nand2mario/rtl/serial/n2m_serial.sv` | **rewrite**; the reference evidenced only the SB/SC storage and SC read mask, the internal-clock 8192 Hz transfer, completion interrupt and transmit observation are specified from DMG documentation |
| `snapshot` | `src/rtl/snapshot/n2m_frame_snapshot.sv` | `6f261315bb8adbe73300ecd8755ce6218b3b9dc21b818b5c15dce2a9f7b8a4c8` | `N` | `M, n2m_intel_ram, n2m_interfaces_pkg, n2m_snapshot_pkg` | `src/nand2mario/rtl/video/n2m_frame_snapshot.sv`, `n2m_frame_bridge.sv` | **rewrite**; the displayed-frame pin lives in the bridge and the byte reader shares the frame store's read port in clocks the scanout leaves free; no snapshot RAM or vendor wrapper, no code copied |
| `snapshot` | `src/rtl/snapshot/n2m_snapshot_pkg.sv` | `c83d23330d81ce485422bf5fcb8f9df6420abbba77d27fd71f6137699276cc06` | `N` | `n2m_interfaces_pkg` | `src/nand2mario/rtl/video/n2m_snapshot_pkg.sv` | **rewrite**; own record format (magic, version, on-screen flag, bank, frame ID, packed shades) and port records |
| `storage` | `src/rtl/storage/n2m_boot_copier.sv` | `d06600779628978cd3d89ceeb7e7ffd3f0d7b604c1c7712fcb851bf07c7f94e7` | `N` | `M, n2m_flash_pkg, n2m_flash_reader, n2m_interfaces_pkg` | `src/nand2mario/rtl/storage/n2m_boot_copier.sv` | **rewrite** |
| `storage` | `src/rtl/storage/n2m_flash_pkg.sv` | `cfc3290366b712707c319b73fa47b2be341dcd946ab9204a6dc7d0933ddc0484` | `N` | `none` | `src/nand2mario/rtl/storage/n2m_flash_pkg.sv` | **rewrite** |
| `storage` | `src/rtl/storage/n2m_flash_reader.sv` | `2896493df5e704f89521a751ff6bd6a776ce7b15892f2d780301579c37dbd31d` | `N` | `M, n2m_flash_pkg, n2m_sim_onchip_flash` | `src/nand2mario/rtl/storage/n2m_flash_reader.sv` | **rewrite** |
| `storage` | `src/rtl/storage/n2m_sdram_ctrl.sv` | `3180497b6542c323e236e23f1a2ccdf6822239ebb99ffa50cdd1ba37176c7f86` | `S` | `M, n2m_sdram_pkg` | `src/nand2mario/rtl/storage/n2m_sdram_ctrl.sv` | **adapt-MIT**; implemented with the SPDX notice and `LICENSE-sdram-controller.txt` beside it: single-beat x16 access with byte enables, write completion, split data bus, synchronous reset, repository macros ([modification record](storage/MAS.md#adaptation-record)) |
| `storage` | `src/rtl/storage/n2m_sdram_pkg.sv` | `2682a7a28943a40f75b29940eea8206f1501cc4ae21e3d5e83f52500b3df0cdf` | `S` | `none` | `src/nand2mario/rtl/storage/n2m_sdram_pkg.sv` | **adapt-MIT**; implemented, same record |
| `storage` | `src/rtl/storage/n2m_sim_onchip_flash.sv` | `ba52dd498f6de1d7df0f26a5a62b01ab171b24e91beee771c2d38b75da418cc9` | `N` | `n2m_flash_reader` | `src/nand2mario/dv/models/n2m_sim_onchip_flash.sv` | **rewrite** |
| `storage` | `src/rtl/storage/n2m_sim_sdram.sv` | `87c6e8681cf0f674aea2dfa7c17df45f27b6cc5fffa5d02ce96365baa1d6d4c6` | `N` | `none` | `src/nand2mario/dv/storage/n2m_sdram_model.sv` | **rewrite**; owned cycle-level device model with datasheet timing checks, CL2 placement and garbage fill, written from the device contract |
| `system` | `src/rtl/system/n2m_v05_system.sv` | `d6bbb2019d3ee92068c8953b5292e1fd1f8359103bd37061da25aa811bb8df27` | `N` | `M, n2m_apu, n2m_boot_copier, n2m_cpu, n2m_cpu_pkg, n2m_dma, n2m_frame_bridge, n2m_frame_snapshot, n2m_input_pkg, n2m_interfaces_pkg, n2m_interrupts, n2m_joypad, n2m_loader, n2m_mbc1, n2m_memory_pkg, n2m_memory_stores, n2m_ppu, n2m_serial, n2m_timebase, n2m_timer, n2m_timer_pkg, n2m_uart` | `src/nand2mario/rtl/system/n2m_system.sv` | **rewrite**; the single growing composition, currently timebase + CPU + memory + cartridge mapper and on-chip backing + timer + interrupt flags + background PPU + display tier + joypad + serial behind an I/O fan-out |
| `timer` | `src/rtl/timer/n2m_timer.sv` | `22c6d3e2e071f3555a0bd8e348fff599409b953d237d8a32a751537c02203f7b` | `N` | `M, n2m_interfaces_pkg, n2m_timer_pkg` | `src/nand2mario/rtl/timer/n2m_timer.sv` | **rewrite**; 14-bit machine-cycle divider, two-state reload sequence, one-cycle peripheral port, no T-cycle delay counters, no host observation ports |
| `timer` | `src/rtl/timer/n2m_timer_pkg.sv` | `8c8b851222c895f51da03d145cc941d3eef98e212fcd9939df53826c75e702df` | `N` | `none` | `src/nand2mario/rtl/timer/n2m_timer_pkg.sv` | **rewrite**; the package holds only the reload state type, register addresses live in the timer module |
| `uart` | `src/rtl/uart/n2m_uart.sv` | `0eb76d14e274816428b51ee3d719eed242ecd791469c625df00a47ba8c645b4d` | `N` | `n2m_input, n2m_input_pkg, n2m_interfaces_pkg, n2m_uart_commands, n2m_uart_exchange, n2m_uart_packet_rx, n2m_uart_packet_tx, n2m_uart_pkg, n2m_uart_rx, n2m_uart_tx` | `src/nand2mario/rtl/uart/n2m_uart_loader.sv` | **rewrite**; the loader is the only host endpoint today: frame parser, executor and response sequencer in one module over the common PHY ([uart HAS](uart/HAS.md)); input injection and host registers are not implemented; the snapshot exchange is the loader's own SNAP_PIN/SNAP_RELEASE/SNAP_READ commands |
| `uart` | `src/rtl/uart/n2m_uart_commands.sv` | `5653aae3453b1777cc7f681f8d1d89be214729f397fa29de7ae71f5d8fc117a3` | `N` | `M, n2m_input_pkg, n2m_interfaces_pkg, n2m_uart_core_control, n2m_uart_host_registers, n2m_uart_load, n2m_uart_pkg, n2m_uart_response, n2m_uart_sdram, n2m_uart_validate` | `src/nand2mario/rtl/uart/n2m_uart_loader.sv`, `n2m_loader_pkg.sv` | **rewrite**; PING/HOLD/RELEASE/WRITE/READ with an own CRC-16 frame and status byte |
| `uart` | `src/rtl/uart/n2m_uart_core_control.sv` | `d8f28ab3ecd82f4d5da912dce54f5e28a53e9147291df66ea7c0e03e33a015fc` | `N` | `M, n2m_input_pkg, n2m_interfaces_pkg` | `src/nand2mario/rtl/uart/n2m_uart_loader.sv` | **rewrite**; the hold level that enters the system's core reset |
| `uart` | `src/rtl/uart/n2m_uart_exchange.sv` | `b3f5acbcbe3b7b65739d9aec3676a7067c62eeb15ab377086db687dc462d2fac` | `N` | `M, n2m_interfaces_pkg, n2m_uart_exchange_store, n2m_uart_pkg` | `src/nand2mario/rtl/uart/n2m_uart_exchange.sv` | **rewrite** |
| `uart` | `src/rtl/uart/n2m_uart_exchange_store.sv` | `4819d622a2337e7f201634470eb781529813fe03a3180e61c8f92f1aa47543bd` | `N` | `n2m_intel_ram, n2m_uart_pkg` | `src/nand2mario/rtl/uart/n2m_uart_exchange_store.sv` | **rewrite** |
| `uart` | `src/rtl/uart/n2m_uart_host_registers.sv` | `670b8c821e4c5590b249d85f6f743da00af5132b9f7b4e9d4cb7d9f29fb5fe0b` | `N` | `n2m_interfaces_pkg` | `src/nand2mario/rtl/uart/n2m_uart_host_registers.sv` | **rewrite** |
| `uart` | `src/rtl/uart/n2m_uart_load.sv` | `10f7729577e10396d6f8c381e38d1c02e57c547f3b322d2c7bcd3ef179323242` | `N` | `M, n2m_interfaces_pkg, n2m_uart_pkg, n2m_uart_presence_store` | `src/nand2mario/rtl/uart/n2m_uart_loader.sv` | **rewrite**; the WRITE commit over the cartridge load port, no presence tracking |
| `uart` | `src/rtl/uart/n2m_uart_packet_rx.sv` | `048b0ee460cc4731bc6deb2944d3b8c11ae17617c5b066df71690ca0abd78c9a` | `N` | `M, n2m_interfaces_pkg, n2m_uart_packet_store, n2m_uart_pkg` | `src/nand2mario/rtl/uart/n2m_uart_loader.sv` | **rewrite**; the frame parser with the CRC-16, the receive timeout and the framing abort |
| `uart` | `src/rtl/uart/n2m_uart_packet_store.sv` | `15719f8b3141437c5a5ced17a8bdd270232c75b950df50d16ed80d850212a830` | `N` | `n2m_intel_ram, n2m_uart_pkg` | `src/nand2mario/rtl/uart/n2m_uart_loader.sv` | **rewrite**; the 256-byte payload buffer on the project dual-port RAM |
| `uart` | `src/rtl/uart/n2m_uart_packet_tx.sv` | `048c68fa0968f320073d57dc90fb0e37a20259d182347a16dae5dd3c064f95d8` | `N` | `M, n2m_interfaces_pkg, n2m_uart_pkg` | `src/nand2mario/rtl/uart/n2m_uart_loader.sv` | **rewrite**; the response sequencer |
| `uart` | `src/rtl/uart/n2m_uart_pkg.sv` | `fe0b017ae6fe490c8e8c669d854b36e728f0d41843e8115d4a1792763dd739bb` | `N` | `n2m_interfaces_pkg` | `src/nand2mario/rtl/uart/n2m_loader_pkg.sv` | **rewrite**; own frame, command and status encodings |
| `uart` | `src/rtl/uart/n2m_uart_presence_store.sv` | `49edd84dd89de1ef76eb88fd8c446aee5d82d351c123163b0f50d1c62a8b00e9` | `N` | `n2m_intel_ram, n2m_interfaces_pkg` | `src/nand2mario/rtl/uart/n2m_uart_presence_store.sv` | **rewrite** |
| `uart` | `src/rtl/uart/n2m_uart_response.sv` | `6556b2e0a6000e622a22fc092ce97fe80cba886d127c5db00e4aae81835e1cb9` | `N` | `M, n2m_interfaces_pkg, n2m_uart_pkg` | `src/nand2mario/rtl/uart/n2m_uart_loader.sv` | **rewrite**; the status byte and the echoed header of every response |
| `uart` | `src/rtl/uart/n2m_uart_rx.sv` | `e4755354b7e150fee31d925ac11d8afc4c50ca36d6b2a8a2084914d4487bec25` | `N` | `M, n2m_interfaces_pkg` | `src/common/rtl/n2a_uart_rx.sv` | **common-replace** |
| `uart` | `src/rtl/uart/n2m_uart_sdram.sv` | `0925e0f695a02ba853f91964401f843e63b39e0c16eee7a086e2015267f849c5` | `N` | `M, n2m_interfaces_pkg` | `src/nand2mario/rtl/uart/n2m_uart_loader.sv` | **rewrite**; the READ command reads the backing byte by byte through the load port, no line-level SDRAM commands |
| `uart` | `src/rtl/uart/n2m_uart_tx.sv` | `690ee3a7061819257e34013709fcad6c491be4d972c86a0e5ba124f54253d440` | `N` | `M, n2m_interfaces_pkg` | `src/common/rtl/n2a_uart_tx.sv` | **common-replace** |
| `uart` | `src/rtl/uart/n2m_uart_validate.sv` | `e2e3aa8776d9675f68bf54e029ff2aecf34e7bbe66ca7ef5987681433c14c9f6` | `N` | `n2m_interfaces_pkg, n2m_memory_pkg, n2m_uart_pkg` | `src/nand2mario/rtl/uart/n2m_uart_loader.sv`, `n2m_loader_pkg.sv` | **rewrite**; the status decision (CRC, command, arguments, hold, address range) |
| `vga` | `src/rtl/vga/n2m_frame_bridge.sv` | `66e8679d0f17e1701967229d79e007ded10c27187b52dddbeaadb3ed0ce2fef3` | `N` | `M, n2m_frame_ram, n2m_vga_scan` | `src/nand2mario/rtl/video/n2m_frame_bridge.sv` | **rewrite**; same-clock three-bank role rotation (writing/ready/displayed) with the swap at the raster origin, a completion-count frame ID and the snapshot pin; no pixel-clock mailbox, synchronizers, observer port or host blank |
| `vga` | `src/rtl/vga/n2m_frame_ram.sv` | `d4a688b2532686557a4260bf4fe27263707022edaee1e44cc8760d5de39f6a85` | `N` | `n2m_intel_ram` | `src/nand2mario/rtl/video/n2m_frame_ram.sv` | **rewrite**; three common `n2a_sdp_ram` banks behind one write and one read port, no dual-clock or vendor wrapper |
| `vga` | `src/rtl/vga/n2m_vga_scan.sv` | `c95201b849f4dd09792eb8730b451e3005fcd57e07877963d9e5a20c6bdb3c2c` | `N` | `M` | `src/common/rtl/n2a_vga_timing.sv` | **common-replace**; raster timing is the common block, the 3x scaling, centering, palette and output pipeline are the project wrapper `src/nand2mario/rtl/video/n2m_vga_scanout.sv` |

## Verification policy

The reference full testbench tree is not imported.
Every subsystem has deterministic Python-driven Verilator tests and an
explicit timeout. Randomized tests expose and record a seed. Warnings fail the
run unless an owning specification gives a narrow justification. Generated
programs, cartridge images, logs, and waves stay below `workdir/`; no
commercial ROM, game asset, vendor model, or generated Quartus output is
committed.

Verification has four tiers:

1. **Sub-IP:** one target per package/block boundary, using independent Python
   arithmetic, protocol, timing, pixel, storage, or sample models.
2. **CPU:** generated instruction steps and short programs compare retire
   traces, bus transactions, and final signatures within fixed enable/cycle
   bounds.
3. **System:** a composed system runs one generated image to representative
   CPU, memory, input, frame, UART, and audio observables.
4. **FPGA:** structural checks and Quartus compile/timing. Physical board
   evidence is a separately authorized action and never substitutes for
   Verilator behavior.

Broader ROM compatibility suites must not weaken the license and asset
boundaries above.

## CPU and minimal software adaptation

The owner authorizes intra-owner adaptation of the seven CPU files (all CPU
rows except the ALU) from
`c8d0db4e290d9412ce3f5d736e68561b127975c6`. Their hashes match the
inventory. This permission applies to these rows only; it does not grant
third-party relicensing or authorize other imports.
The interface package, ALU, timebase and common macros are project-owned.
The CPU package supplies only CPU-local definitions; no generated donor
interface package replaces the compact project interface records.
The extended DAA/rotate/bit cases from the same pinned ALU blob are adapted
inside execute while the ALU module keeps its operation set. Selected
software placement constants from the pinned interface blob populate only
the local software configuration. Their exact source hashes are included in
the same import record; no other interface contents are copied.

The minimal software closure comprises assembler, expressions, object validator,
linker and direct-image packaging, opcode data and corresponding schemas under
`src/nand2mario/tools/sw/`. Local configuration replaces donor builder imports.
Per-file hashes and adaptations are recorded in
[`src/nand2mario/cfg/cpu-import.json`](../../../src/nand2mario/cfg/cpu-import.json);
MIT opcode notices accompany the tools.
Original CPU smoke sources live under `src/nand2mario/sw/cpu/`.
No external oracle, vendor library, commercial image or sibling checkout is a
runtime dependency. The [software PRD](../../tools/n2m-sw/PRD.md) and
[SPEC](../../tools/n2m-sw/SPEC.md) own the runnable tool contract.

## Original menu and native library ABI

Issue [#495](https://github.com/amichai-bd/nand2anything/issues/495), the
explicit remainder of the owner-approved [#418](https://github.com/amichai-bd/nand2anything/issues/418),
ports the original menu at donor commit `510be34b49f5bc666ad828260ed0e193546736dd`.
Assembly and the five linked font/grey/cursor/splash/star assets are exact
copies; local paths, layout unit names and build entry points are adapted.
The independent layout/font reference and fixture helpers retain their source
lineage. The original `exit-demo` is verification software. Per-file hashes,
including native ABI reference rows, are in the
[software import manifest](../../../src/nand2mario/cfg/sw-import.json).

The [menu/library contract](sw/menu.md) owns the bounded native implementation.
Its byte-port copy engine is an independent rewrite of the required catalogue,
snapshot, CRC, switch and reset behavior; donor RTL, PPU implementation and
line-based host/flash tooling are not copied. The donor's lack of a repository
license is not described as an open-source license: this is the specific
owner-authorized intra-owner port. Existing MIT notices remain unchanged.

## Licensed game programs

The [game qualification manifest](../../../src/nand2mario/cfg/games.json)
selects three unmodified author-release MIT game binaries from the standalone
catalog at `d35a51a83eacc871247278843b0b2dc770e587aa`. Each has a source/release
identity, binary hash and separately pinned license notice. The fetch helper
retains the notices alongside downloaded images below `workdir/`; no game
binary, foreign RTL or reference screenshot is imported. Original Springtrail
and Stackdrop sources were inspected but are not adapted in this qualification.
The [qualification contract](game-qualification.md) owns the source-independent
title oracle, scope and limitations; standalone hardware results are not
transferred to this implementation.

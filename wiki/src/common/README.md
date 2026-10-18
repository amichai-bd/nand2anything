# Common RTL inventory and promotion contract

Decides which reference RTL concepts belong in `src/common/`; each block's
`HAS.md` owns its interface. The [ownership map](../../ownership.md) and
[RTL BKM](../../bkm/bkm_rtl.md) stay authoritative.

## Promotion rules

- A common block needs a project-neutral contract, a real consumer and common
  tests; maps, pixel policy, protocols, images and pins stay in wrappers.
- Search here and `src/common/` before adding a project block; a decision
  authorizes a contract, never copying reference RTL.
- RTL in `src/common/rtl/`, tests in `src/common/dv/<block>/`; `fpga/` and
  `sw/` only with a shared consumer. Interfaces and macro argument order are
  stable.
- A consumer-visible change keeps a compatibility wrapper or updates the owning
  spec and tests; never a silent second contract.

## Implemented contracts

| Block | Modules | Owner |
| --- | --- | --- |
| Macros, reset and scalar CDC | `macros.vh`, `assertion_macros.vh`, `n2a_reset_sync`, `n2a_cdc_bit_sync` | [clock/reset](clock_reset/HAS.md) |
| Memories and SDRAM boundary | `n2a_sync_ram`, `n2a_sdp_ram`, `n2a_sdp_ram_enabled`, `n2a_tdp_ram`, `n2a_sdp_ram_dc`, `n2a_sync_ram_held`, `n2a_rom` | [memory](memory/HAS.md) |
| RV32 register file | `n2a_rv32_regfile` | [riscv](riscv/HAS.md) |
| UART 8-N-1 byte PHY | `n2a_uart_tx`, `n2a_uart_rx` | [uart](uart/HAS.md) |
| VGA raster timing | `n2a_vga_timing` | [vga](vga/HAS.md) |
| PS/2 receiver | `n2a_ps2_rx` | [ps2](ps2/HAS.md) |
| Virtual JTAG keyboard | `n2a_jtag_keyboard`, `n2a_jtag_virtual` | [jtag](jtag/HAS.md) |
| UART memory endpoint | `n2a_uart_mem` | [uart_mem](uart_mem/HAS.md) |

## Reference snapshots and reuse authority

| Reference | Revision | License finding | Permitted use |
| --- | --- | --- | --- |
| owner-authored Game Boy baseline | `21614b96fdd7ff0fa101c13a504ba15c533adf34` | No root license; most candidates have no SPDX. `src/rtl/storage/n2m_sdram_ctrl.sv` and its package use the adjacent MIT license, SHA-256 `16de8866e862560fdf969e5ef613b621f81c78a36eacbf82fd8aa549aaa1d80a`. | Behavior and interfaces as evidence; rewrite unlicensed candidates. The MIT SDRAM files may be adapted with notice, exact source hashes, compatibility and verification. |
| owner-authored Linux baseline | `e8084fb072bef2ffcdcd374b76db0ee9195e82be` | No root license; no third-party license declarations; owner-authored. | Rewrite unlicensed third-party candidates. Owner RTL may be adapted with issue, provenance and focused tests; no external notice needed. |

**Copy** retains substantially identical source; **adapt** derives from
licensed source keeping notice and provenance; **rewrite** implements the
nand2anything spec independently. Public readability or shared authorship is
not a reuse license. No direct copy is approved by this inventory.

## Candidate classification

Evidence comes from the two reference snapshots; consumers are the projects
that need the concept.

| Area | Reference evidence | Decision |
| --- | --- | --- |
| Assertion/register vocabulary | Same five basic shapes; nand2mario adds async/power-up forms and `$fatal`, Linux array loops and `$error`. | **Implemented** (rewrite), prefix `N2A_`; initialization, memory loops and CDC are not macros. |
| Reset synchronization | `n2m_reset_control` mixes reset, PLL delay and lock; `rv_button_reset_sync` is a per-domain two-stage synchronizer. | **Implemented** (rewrite); PLL, lock and board polarity stay in wrappers. |
| Stable asynchronous levels | Both embed two-stage chains in UART, PS/2, button and reset RTL. | **Implemented** (rewrite) scalar synchronizer; protocol crossings and debounce stay explicit. |
| Single-port synchronous RAM | nand2mario RAM is dual-port, byte-enabled, vendor-selected; Linux memories mix read styles, host ports, sparse storage, lanes and sweeps. | **Implemented** `n2a_sync_ram`; wrappers own maps, images, extra ports, lanes and latency. |
| Dual-port, dual-clock, framebuffer RAM | `n2m_intel_ram` serves the frame bridge; Linux has separate IMEM/DMEM/VGA primitives; collision, init, lane and latency differ. | **Same-clock and collision-undefined dual-clock implemented** ([memory](memory/HAS.md)); collision-excluded deferred. |
| SDRAM controller | MIT nand2mario controller; Linux controller built around cache lines; geometry, burst, refresh and arbitration differ. | **Project-owned**; nand2doom may adapt the MIT controller with its notice ([boundary](memory/HAS.md#sdram-compatibility-boundary)). |
| UART 8-N-1 PHY | Fractional `CLOCK_HZ`/`BAUD` vs integer `CLKS_PER_BIT`; both sync RX, sample mid-start, LSB first, flag stop errors. | **Implemented** (rewrite), 25 MHz/115200 default. |
| UART packet, loader, debug, 16550 | Maps, checksums, halt policy and host interfaces differ. | **Common memory endpoint implemented** ([uart_mem](uart_mem/HAS.md)): load, verify and live readback with the map as data. Project debug protocols, loaders and 16550 stay project-owned, above the common PHY. |
| VGA raster timing | `n2m_vga_scan` hard-codes Game Boy scaling; `rv_vga_sync_gen` uses `rv_pkg` types. | **Implemented** `n2a_vga_timing`; scaling, palettes and latency stay in wrappers. |
| Framebuffer and frame CDC | 2-bit triple buffer, text/font, 8bpp indexed. | **Project-owned**; sharing needs its own spec and CDC proof. |
| PS/2 receiver | Unlicensed Linux receiver only. | **Implemented** (independent rewrite); key mapping and buffering stay project-owned. |
| Virtual JTAG keyboard | Owner-authored Linux 64-bit mailbox on Virtual JTAG instance 0. | **Promoted** with host tool `tools/jtag`. |
| Buttons, joystick, debounce | Polarity, debounce and routing differ. | **Board-owned**; reuse the scalar synchronizer. |
| Board clocks, PLLs, pin adapters | Tops, PLL/reset wrappers and `altsyncram` adapters differ. | **Project-owned** around common RTL; Quartus facts never define simulation. |

## Representative source fingerprints

`M` is the nand2mario reference, `L` the Linux baseline. All are rewrite-only
behavior evidence except the project-owned `n2m_intel_ram`, `n2m_frame_bridge`,
MIT `n2m_sdram_ctrl`, `n2l_ram`, `rv_dmem_ram`, the cache array and
`rv_uart_host_ctrl`, none promoted. Per-file manifests are
the nand2mario [source lineage](../nand2mario/source-lineage.md) and nand2linux
[provenance](../../../src/nand2linux/cfg/provenance.json).

| Reference path | SHA-256 |
| --- | --- |
| M `src/rtl/common/macros.svh` | `d9de388a1ed49dcf7085f6816b77054a91e0645c59da2da65daf718acf3de5f8` |
| M `src/rtl/clocking/n2m_reset_control.sv` | `8bc1db7da3367397506331a8ebe9c420d614fb59e53d5f552c7b9fbd71289be7` |
| M `src/rtl/common/n2m_intel_ram.sv` | `5e736ff7dc387a4e824bb59c55e97bcda8b7f89e601f2fefd6cb06f60b6e36a8` |
| M `src/rtl/uart/n2m_uart_rx.sv` | `e4755354b7e150fee31d925ac11d8afc4c50ca36d6b2a8a2084914d4487bec25` |
| M `src/rtl/uart/n2m_uart_tx.sv` | `690ee3a7061819257e34013709fcad6c491be4d972c86a0e5ba124f54253d440` |
| M `src/rtl/vga/n2m_vga_scan.sv` | `c95201b849f4dd09792eb8730b451e3005fcd57e07877963d9e5a20c6bdb3c2c` |
| M `src/rtl/vga/n2m_frame_bridge.sv` | `66e8679d0f17e1701967229d79e007ded10c27187b52dddbeaadb3ed0ce2fef3` |
| M `src/rtl/storage/n2m_sdram_ctrl.sv` | `3180497b6542c323e236e23f1a2ccdf6822239ebb99ffa50cdd1ba37176c7f86` |
| L `src/rtl/common/macros.svh` | `df33ed4a05abe62ee36ec3c915aebc982bbeb98cfc5e3d91fe22ad056a2b4b8a` |
| L `src/fpga/rv_cpu/de10_lite/rv_button_reset_sync.sv` | `4c040f0b3c2bd125e2763aa89c4f3ce2be860c268b344e38befd9a3e16fef866` |
| L `src/rtl/rv_cpu/n2l_ram.sv` | `df7ea4638232670636fae5e2fe7a438692675c2700f38da63f4e5f6107a1c8bd` |
| L `src/rtl/rv_cpu/rv_dmem_ram.sv` | `7cacbb3f0a2be0c0e0e8c91f3548f9f8803120b6218e5262ad76231785307ebf` |
| L `src/rtl/uart_ctrl/uart_ctrl_rx.sv` | `1c0940a9bf0565883a5d3e50505545c72905d48946ca39141fb0c8f0d4f7b5d5` |
| L `src/rtl/uart_ctrl/uart_ctrl_tx.sv` | `e5f5402c166faf095df1112a364ecd0d3d4d6cf2f3a7f8c1427626497bdc0be5` |
| L `src/rtl/rv_cpu/rv_vga_subsystem/rv_vga_sync_gen.sv` | `0e228b99b53aabc4b32db76de482cacaa7ae4c51c2d5c669441bcbfeffcd16a9` |
| L `src/rtl/ps2_keyboard/ps2_keyboard_rx.sv` | `8779806819d542ec5475df5da24f7a1fbcbecc4e5bb194233b7b9810c8f80957` |
| L cache-array reference | `312b2f8f56979598f3bc8f658cf99aeb66c594563345c58faedb72f3054d3b03` |
| L `src/rtl/rv_cpu/rv_uart_host_ctrl.sv` | `46c8603999529d342d461fd2c4b879aa5bdd69f03113cf8895fab433a007b9c8` |

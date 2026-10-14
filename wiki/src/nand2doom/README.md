# nand2doom architecture

The destination is bare-metal Doom on our RV32IM CPU with I/D caches,
framebuffer, memory controller and SDRAM; the
[cross-project owner](../../project/architecture.md) separates that goal from
checkpoints. [Physical samples and a webcam still](../../showcase/doom/README.md)
keep their executed-source and asset provenance; they are not a current-head
fit, timing proof or FPS measurement. The [ownership map](../../ownership.md)
and [BKMs](../../bkm/) cover what is not specialized here.

| Page | Owns |
| --- | --- |
| [RISC-V ownership](../riscv/ownership.md) | Neutral RV32IM execution, request/response, observation and promotion boundaries |
| [Core](core/HAS.md) | Machine-mode composition, pipeline, prediction, traps, debug stop, PMON |
| [Platform](platform/HAS.md) | Integration, clocks and reset, address map, boot, RTL style, milestones |
| [Memory](memory/HAS.md) | Caches, arbiter, debug adapter, SDRAM controller, maintained Halt |
| [Video](video/HAS.md) | Double-buffered 320x200x8 framebuffer, palette, VGA scanout |
| [I/O](io/HAS.md) | UART debug, bulk and stream loading, PS/2 and JTAG keyboard input |
| [Software](software/HAS.md) | C ABI, runtime, image format, Doom port, assets, capture mailbox |
| [FPGA](fpga/HAS.md) | DE10-Lite and DE2-115 tops, pins, constraints, Quartus gate, fits |
| [Host UART tool](../../tools/n2d-uart/SPEC.md) | Serial CLI, manifest loading, hardware-free planning |
| [Performance roadmap](performance-roadmap.md) | Target, baseline, levers and studies |
| [RTL diagram](rtl-diagram/README.md) | Elaborated instance viewer |

## Product source layout and compatibility

Product SystemVerilog keeps the `n2d_` prefix in three owner categories under
`src/nand2doom/rtl/`; board settings and constraints stay in
`src/nand2doom/fpga/`, ASIC flow inputs in `src/nand2doom/asic/`
([ASIC top](platform/HAS.md#asic-top)), simulation-only compositions and
tests in `src/nand2doom/dv/<block>/`. Board tops bind DRAM and PS/2 pins directly.

| Category | Contents |
| --- | --- |
| `core/` | CPU core functionality: `n2d_rv32i_decode_alu`, `n2d_rv32i_core_step`, and the six-stage pipelined product core `n2d_rv32im_core` with its stage modules (`n2d_core_pkg`, `n2d_core_types_pkg`, `n2d_if`, `n2d_dec`, `n2d_exe`, `n2d_ma`, `n2d_wb`, `n2d_ctrl`, `n2d_csr`, `n2d_muldiv`) and `n2d_pmon`. Both cores instantiate the common `n2a_rv32_regfile` directly. |
| `ls/` | Load-store path: `n2d_ls_types_pkg`, `n2d_icache`, `n2d_dcache`, `n2d_cached_rv32im`, `n2d_memory_arbiter`, `n2d_memory_controller`, `n2d_sdram_controller`, `n2d_debug_memory_adapter`. |
| `other/` | UART debug, peripherals, board and compositions: `n2d_pkg`, `n2d_types_pkg`, `n2d_uart_stream`, `n2d_uart_bulk`, `n2d_uart_debug_engine`, `n2d_uart_debug`, `n2d_debug_device_line_bridge`, `n2d_ps2_keyboard`, `n2d_framebuffer_vga`, `n2d_pmon_platform_events`, `n2d_system`, `n2d_jtag_tap`, `n2d_de10_lite_clock`, `n2d_de10_lite`, `n2d_de2_115_clock`, `n2d_de2_115`, `n2d_asic_top`. |

Grouping preserves module names, hierarchy, target and host command names,
firmware inputs and every interface contract. The register and assertion
style is in the [platform](platform/HAS.md#rtl-style). Synthesis and hardware
evidence applies only to the exact sources it records.

## Common reuse boundaries

| Boundary | Ownership and compatibility obligation |
| --- | --- |
| UART byte PHY | Common RX/TX; Doom keeps the debug parser, transactions, bulk routing, timeouts and framing. |
| VGA timing | Common timing generator; Doom keeps the framebuffer, palette, MMIO and scanout. |
| Reset and CDC | Common reset and bit synchronizers; keep asynchronous PHY reset, synchronized release and 25 MHz. |
| Register file and staging RAM | Common RV32 register file and RAMs; keep reset, old-data latency, masks and capacity. |
| PS/2 | Doom combines filtering, receive, FIFO and injection; a common receiver needs its own contract and consumer tests. |
| SDRAM | Doom owns its controller. Linux also uses burst-eight CAS-two lines, but Doom's open-row policy, bank map, refresh reserve and capture differ; the Linux BL8 controller is not a drop-in backend. |
| Cache/framebuffer arrays | Shared wrappers need identical latency, enables, masks, collision and initialization plus synthesis evidence. |

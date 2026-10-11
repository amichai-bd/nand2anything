# nand2doom architecture

The destination is bare-metal Doom on our compatible RISC-V CPU with the
needed extensions, I/D caches, framebuffer, memory controller and SDRAM.
The [cross-project owner](../../project/architecture.md) separates that goal
from exact checkpoints. [Actual physical samples and a separate webcam still](../../showcase/doom/README.md)
retain their executed-source and licensed engine/artwork provenance; they are
not a new current-head fit, exhaustive timing proof or real-time FPS measurement.

These pages are the canonical architecture contract for nand2doom:

- [Cross-project RISC-V ownership](../riscv/ownership.md) defines the neutral
  RV32IM execution, request/response, observation, and promotion boundaries.
- [CPU core](core/HAS.md) defines the nand2doom machine-mode composition, trap
  state, and debug stop behavior around the shared candidate.
- [Platform](platform/HAS.md) owns integration, clocks and reset, the address
  map, boot flow, block ownership, and ordered acceptance milestones.
  Its [microarchitecture](platform/MAS.md) and [DV plan](platform/DV.md) own the
  implemented system composition and end-to-end gates.
- [Memory](memory/HAS.md) defines the I-cache, D-cache, memory controller,
  SDRAM, uncached paths, and the DE10-Lite memory-resource budget.
- [Video](video/HAS.md) defines the double-buffered 320x200x8 indexed framebuffer,
  its full- and half-width bank geometries, palette, VGA scanout, and display
  verification.
- [I/O](io/HAS.md) defines UART host debug and PS/2 keyboard input.
- [Host UART tool](../../tools/n2d-uart/SPEC.md) defines serial CLI commands,
  validated manifest loading, and hardware-free planning.
- [Software](software/HAS.md) defines the RV32IM C ABI, freestanding runtime,
  image format, Doom platform boundary, and asset policy.
- [Performance roadmap](performance-roadmap.md) records the measured Doom IPC
  and cycle breakdown, the playable-frame-rate target, and the ranked
  bottlenecks and levers.

The repository-wide [ownership map](../../ownership.md) and engineering
[BKMs](../../bkm/) remain authoritative for material not specialized here.
Microarchitecture specifications are added with the implementation issue for
each real block; these architecture pages do not prescribe RTL decomposition.

## Product source layout and compatibility

All nand2doom product SystemVerilog files keep the `n2d_` prefix and live in
three owner categories under `src/nand2doom/rtl/`:

| Category | Contents |
| --- | --- |
| `core/` | CPU core functionality: `n2d_rv32i_decode_alu`, `n2d_rv32i_core_step`, and the six-stage pipelined product core `n2d_rv32im_core` with its stage modules (`n2d_core_pkg`, `n2d_core_types_pkg`, `n2d_if`, `n2d_dec`, `n2d_exe`, `n2d_ma`, `n2d_wb`, `n2d_ctrl`, `n2d_csr`, `n2d_muldiv`) and `n2d_pmon`. Both cores instantiate the common `n2a_rv32_regfile` directly. |
| `ls/` | Load-store path: `n2d_ls_types_pkg`, `n2d_icache`, `n2d_dcache`, `n2d_cached_rv32im`, `n2d_memory_arbiter`, `n2d_memory_controller`, `n2d_sdram_controller`, `n2d_debug_memory_adapter`. |
| `other/` | UART debug, peripherals, board and compositions: `n2d_pkg`, `n2d_types_pkg`, `n2d_uart_stream`, `n2d_uart_bulk`, `n2d_uart_debug_engine`, `n2d_uart_debug`, `n2d_debug_device_line_bridge`, `n2d_ps2_keyboard`, `n2d_framebuffer_vga`, `n2d_pmon_platform_events`, `n2d_system`, `n2d_jtag_tap`, `n2d_de10_lite_clock`, `n2d_de10_lite`, `n2d_de2_115_clock`, `n2d_de2_115`. |

Board settings and constraints remain in `src/nand2doom/fpga/`; simulation-only
compositions and tests remain in `src/nand2doom/dv/<block>/`. Block
specifications keep their locations here. The DE10-Lite and DE2-115 tops bind
their DRAM and PS/2 pins directly; there are no pin-renaming adapter modules.

Path grouping preserves module names, instance hierarchy, public target and
host command names, firmware inputs, and all existing interface contracts.
CPU, cache, memory, debug halt/drain, capture, and bulk-protocol state and timing
are unchanged. The [memory contract](memory/HAS.md) retains Doom's SDRAM
protocol; the Linux BL8 controller is not an interchangeable backend.

Product RTL writes no clocked process of its own. Every register group is a
packed struct (or a few scalars) whose next value is computed in a blocking
`always_comb` block and registered through one canonical
[common register macro](../common/clock_reset/HAS.md); asynchronous-reset
blocks keep the asynchronous forms. Right-hand sides read the `_q` values, so
old-value evaluation, last-assignment priority, reset values, pulse defaults
and cycle timing follow from the `_q` values alone. Flop arrays (palette, staged debug
words, FIFO entries) use the common array/indexed-write macros; RAM storage
uses the common `n2a_sync_ram`/`n2a_sdp_ram` contracts. Ordinary nets are
`logic` with separate `assign` statements; `DRAM_DQ` is the only resolved
`tri` bus. Assertions use the common clocked, property, initial and parameter
forms that reproduce each site's original event control, guard path, action
and simulation-only or always-present inclusion; no product file carries an
`` `ifdef SYNTHESIS ``. Vendor-versus-portable selection (memory contracts and
the board PLL) happens only through source lists that name exactly one backend
file per pair. Pure helpers live in `n2d_pkg`; there are no module-local
functions. Every state record and enum is a package type, never a
module-local typedef ([RTL BKM](../../bkm/bkm_rtl.md#types-and-shared-constants-live-in-packages)):
records that use the core stage types live in `n2d_core_pkg`, and the other
blocks' records live in the type-only `n2d_core_types_pkg`, `n2d_ls_types_pkg`
and `n2d_types_pkg` (types only, so a standalone block closure lists its
package without unused-parameter lint). A field whose width follows a block
parameter (cache ways, prefetch slots, debug burst words, timeouts,
framebuffer width) is a register of its own beside the packaged record, with
the same zero reset. Each source list names a package before its first user. Synthesis and hardware evidence applies only to the exact sources
it records; changed-source acceptance requires new evidence.

## Common reuse boundaries

| Boundary | Existing ownership and compatibility obligation |
| --- | --- |
| UART byte PHY | Common RX/TX; Doom retains debug parser, transactional execution, bulk routing, timeout and framing policy. |
| VGA timing | Common timing generator; Doom retains indexed framebuffer, palette, MMIO and scanout pipeline. |
| Reset and CDC | Common reset and bit synchronizers; preserve asynchronous PHY reset, synchronized board release and the 25 MHz system clock. |
| Register file and staging RAM | Common RV32 register file and synchronous RAM; preserve reset, old-data latency, masks and staging capacity. |
| PS/2 | Doom currently combines physical filtering/receive with keyboard FIFO and MMIO/UART injection policy. A common receiver extraction requires its own contract and consumer tests; retain FIFO timing and arbitration. |
| SDRAM | Doom currently owns its controller and board adapter. Both Doom and Linux use burst-eight CAS-two lines, but Doom's open-row policy, bank map, refresh reserve and read-capture contract differ; any common promotion must retain each contract. |
| Cache/framebuffer arrays | Doom owns cache policy and framebuffer banking/inference. Shared wrapper adoption requires identical latency, enables, masks, collision and initialization behavior plus synthesis evidence. |

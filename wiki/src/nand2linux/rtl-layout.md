# Linux RTL layout and implementation identity

nand2linux has one product implementation: the CPU with MMU, TLB, instruction
and data caches and SDRAM memory controller. Its modules and packages use the
`n2l_` prefix and live exactly one level below `src/nand2linux/rtl/` in one of
three groups. The canonical rename step (C5 in the
[consolidation map](../../../src/nand2linux/cfg/consolidation_map.json)) has
landed: the files carry plain `n2l_` names (the historical `n2l_cached_`
qualifier appears only in recorded inventories and the migration table below),
and no second product implementation exists under `rtl/`; the retained
implementation is verification-only under `dv/retained/`.

The former cacheless implementation is no longer product RTL. Its 31 files
were relocated verbatim (module names, ports and behaviour unchanged, `git mv`
history preserved) to `src/nand2linux/dv/retained/{core,ls,other}/`, where they
serve only as the host of retained verification oracles whose obligations
(G2, G3, G5, C8 in the map) are not yet ported to the single implementation.
The retained registry targets, the source-only retained board configuration
and their tests point at that tree. Nothing there is selected by a canonical
command, synthesised, or programmed; each file is deleted only when its
obligation row in the map permits (C4). Public target names, ports, clocks,
protocols and software addresses are unchanged by the relocation.

## Current groups

| Group | Contents | Retained files (now `dv/retained/<group>/`) | Product files (`rtl/<group>/`) |
| --- | --- | --- | --- |
| `rtl/core/` | CPU pipeline, decode, execute, register file, M unit, CSR/privilege, core control, and the core packages. | `n2l_{pkg,cpu,ctrl,dec,exe,if,wb,csr,regfile,muldiv}.sv` | `n2l_{pkg,cpu,ctrl,dec,exe,if,wb,csr,regfile,muldiv}.sv` |
| `rtl/ls/` | All load/store logic: memory-access stage, atomics, MMU, TLB, caches, memory controller, memory adapters/buses and SDRAM controller/packages. | `n2l_{ma,atomic,mmu,tlb,blocking_memory,board_memory,flat_memory_bus,sdram_ctrl,sdram_pkg}.sv` | `n2l_{ma,atomic,mmu,tlb,icache,icache_tq,dcache,dcache_tq,dcache_tq_entry,cache_array,cache_pipe,cache_pipe_wrap,cache_pkg,cache_top,mem_ctrl,sdram_ctrl,sdram_pkg}.sv` |
| `rtl/other/` | Peripherals, boot ROMs, SoC interconnect/address decode, board integration and other compositions without a clearer owner. | `n2l_{soc,bus,clint,plic,uart16550,uart_phy,display,display_ram,board_system,de10_lite,de10_lite_clock}.sv` | `n2l_{soc,bus,clint,plic,uart16550,uart_phy,uart_mux,hostbridge,hostbridge_pkg,hostwin,jtag_keyboard,jtag_virtual,vga,vga_engine,vga_ram,vga_sync_gen,ps2,boot_rom,reset_sync,warm_reset,de10_lite_top,de10_pll}.sv` (`n2l_ps2` composes the common `n2a_ps2_rx`; `n2l_uart_mux`/`n2l_hostbridge` are the #161 host bridge, `n2l_hostwin` its #167 shared window and mailbox) |

The memory-access stage and atomic unit are load/store logic and therefore
`ls`; adapters and buses that carry only memory traffic sit beside the memory
controller. Boot ROMs and the SoC address decoders are compositions and stay in
`other` rather than implying a new architecture. `src/nand2linux/rtl/LICENSE-MAFIA`
stays at the RTL root, byte-identical, as the Mafia notice for the cached
SDRAM lineage. No group nests further. Doom keeps its own layout rule.

Grouping changed only paths: filenames, module names, source-list membership,
profile identity and every port/clock/timing contract are unchanged. Path
consumers updated with the move are both target registries, the current source
manifest, the board configuration, both QSF files, the Quartus/display tools
and their tests, DV `include` lines and the cached RTL `include` lines.
Historical warning inventories, the cached transfer manifest and the #90
migration map below keep the paths they recorded.

## Historical #90 mechanical map

The machine-readable [map](../../../src/nand2linux/cfg/rtl_migration.json)
records the pre-migration source hashes and exact symbol substitutions of the
#90 flattening. A rename does not change source authorship or notice
ownership. The "new basename" column names the flat file that #90 produced; the
current group of each basename is in the table above.

### Exact mechanical map

| Old RTL-relative path | New basename | Symbol change |
| --- | --- | --- |
| cached/common/macros.svh | n2l_cached_macros.svh |  |
| cached/rv_cpu/n2l_boot_rom.sv | n2l_cached_boot_rom.sv | n2l_boot_rom → n2l_cached_boot_rom |
| cached/rv_cpu/n2l_bus.sv | n2l_cached_bus.sv | n2l_bus → n2l_cached_bus |
| cached/rv_cpu/n2l_mem_ctrl.sv | n2l_cached_mem_ctrl.sv | n2l_mem_ctrl → n2l_cached_mem_ctrl |
| cached/rv_cpu/n2l_reset_sync.sv | n2l_cached_reset_sync.sv | n2l_reset_sync → n2l_cached_reset_sync |
| cached/rv_cpu/n2l_sdram_ctrl.sv | n2l_cached_sdram_ctrl.sv | n2l_sdram_ctrl → n2l_cached_sdram_ctrl |
| cached/rv_cpu/n2l_sdram_pkg.sv | n2l_cached_sdram_pkg.sv | n2l_sdram_pkg → n2l_cached_sdram_pkg |
| cached/rv_cpu/n2l_soc.sv | n2l_cached_soc.sv | n2l_soc → n2l_cached_soc |
| cached/rv_cpu/n2l_uart_phy.sv | n2l_cached_uart_phy.sv | n2l_uart_phy → n2l_cached_uart_phy |
| cached/rv_cpu/n2l_vga/n2l_vga.sv | n2l_cached_vga.sv | n2l_vga → n2l_cached_vga |
| cached/rv_cpu/n2l_vga/n2l_vga_engine.sv | n2l_cached_vga_engine.sv | n2l_vga_engine → n2l_cached_vga_engine |
| cached/rv_cpu/n2l_vga/n2l_vga_ram.sv | n2l_cached_vga_ram.sv | n2l_vga_ram → n2l_cached_vga_ram |
| cached/rv_cpu/n2l_vga/n2l_vga_sync_gen.sv | n2l_cached_vga_sync_gen.sv | n2l_vga_sync_gen → n2l_cached_vga_sync_gen |
| cached/rv_cpu/rv_atomic.sv | n2l_cached_atomic.sv | rv_atomic → n2l_cached_atomic |
| cached/rv_cpu/rv_cache_array.sv | n2l_cached_cache_array.sv | rv_cache_array → n2l_cached_cache_array |
| cached/rv_cpu/rv_cache_pipe.sv | n2l_cached_cache_pipe.sv | rv_cache_pipe → n2l_cached_cache_pipe |
| cached/rv_cpu/rv_cache_pipe_wrap.sv | n2l_cached_cache_pipe_wrap.sv | rv_cache_pipe_wrap → n2l_cached_cache_pipe_wrap |
| cached/rv_cpu/rv_cache_pkg.sv | n2l_cached_cache_pkg.sv | rv_cache_pkg → n2l_cached_cache_pkg |
| cached/rv_cpu/rv_cache_top.sv | n2l_cached_cache_top.sv | rv_cache_top → n2l_cached_cache_top |
| cached/rv_cpu/rv_clint.sv | n2l_cached_clint.sv | rv_clint → n2l_cached_clint |
| cached/rv_cpu/rv_cpu.sv | n2l_cached_cpu.sv | rv_cpu → n2l_cached_cpu |
| cached/rv_cpu/rv_csr.sv | n2l_cached_csr.sv | rv_csr → n2l_cached_csr |
| cached/rv_cpu/rv_ctrl.sv | n2l_cached_ctrl.sv | rv_ctrl → n2l_cached_ctrl |
| cached/rv_cpu/rv_dcache.sv | n2l_cached_dcache.sv | rv_dcache → n2l_cached_dcache |
| cached/rv_cpu/rv_dcache_tq.sv | n2l_cached_dcache_tq.sv | rv_dcache_tq → n2l_cached_dcache_tq |
| cached/rv_cpu/rv_dcache_tq_entry.sv | n2l_cached_dcache_tq_entry.sv | rv_dcache_tq_entry → n2l_cached_dcache_tq_entry |
| cached/rv_cpu/rv_dec.sv | n2l_cached_dec.sv | rv_dec → n2l_cached_dec |
| cached/rv_cpu/rv_exe.sv | n2l_cached_exe.sv | rv_exe → n2l_cached_exe |
| cached/rv_cpu/rv_icache.sv | n2l_cached_icache.sv | rv_icache → n2l_cached_icache |
| cached/rv_cpu/rv_icache_tq.sv | n2l_cached_icache_tq.sv | rv_icache_tq → n2l_cached_icache_tq |
| cached/rv_cpu/rv_if.sv | n2l_cached_if.sv | rv_if → n2l_cached_if |
| cached/rv_cpu/rv_ma.sv | n2l_cached_ma.sv | rv_ma → n2l_cached_ma |
| cached/rv_cpu/rv_mmu.sv | n2l_cached_mmu.sv | rv_mmu → n2l_cached_mmu |
| cached/rv_cpu/rv_muldiv.sv | n2l_cached_muldiv.sv | rv_muldiv → n2l_cached_muldiv |
| cached/rv_cpu/rv_pkg.sv | n2l_cached_pkg.sv | rv_pkg → n2l_cached_pkg |
| cached/rv_cpu/rv_plic.sv | n2l_cached_plic.sv | rv_plic → n2l_cached_plic |
| cached/rv_cpu/rv_regfile.sv | n2l_cached_regfile.sv | rv_regfile → n2l_cached_regfile |
| cached/rv_cpu/rv_tlb.sv | n2l_cached_tlb.sv | rv_tlb → n2l_cached_tlb |
| cached/rv_cpu/rv_uart16550.sv | n2l_cached_uart16550.sv | rv_uart16550 → n2l_cached_uart16550 |
| cached/rv_cpu/rv_wb.sv | n2l_cached_wb.sv | rv_wb → n2l_cached_wb |
| cached/uart_ctrl/uart_ctrl_pkg.sv | n2l_cached_uart_ctrl_pkg.sv | uart_ctrl_pkg → n2l_cached_uart_ctrl_pkg |
| core/n2l_atomic.sv | n2l_atomic.sv | n2l_atomic → n2l_atomic |
| core/n2l_cpu.sv | n2l_cpu.sv | n2l_cpu → n2l_cpu |
| core/n2l_csr.sv | n2l_csr.sv | n2l_csr → n2l_csr |
| core/n2l_ctrl.sv | n2l_ctrl.sv | n2l_ctrl → n2l_ctrl |
| core/n2l_dec.sv | n2l_dec.sv | n2l_dec → n2l_dec |
| core/n2l_exe.sv | n2l_exe.sv | n2l_exe → n2l_exe |
| core/n2l_if.sv | n2l_if.sv | n2l_if → n2l_if |
| core/n2l_ma.sv | n2l_ma.sv | n2l_ma → n2l_ma |
| core/n2l_mmu.sv | n2l_mmu.sv | n2l_mmu → n2l_mmu |
| core/n2l_muldiv.sv | n2l_muldiv.sv | n2l_muldiv → n2l_muldiv |
| core/n2l_pkg.sv | n2l_pkg.sv | n2l_pkg → n2l_pkg |
| core/n2l_regfile.sv | n2l_regfile.sv | n2l_regfile → n2l_regfile |
| core/n2l_tlb.sv | n2l_tlb.sv | n2l_tlb → n2l_tlb |
| core/n2l_wb.sv | n2l_wb.sv | n2l_wb → n2l_wb |
| devices/n2l_clint.sv | n2l_clint.sv | n2l_clint → n2l_clint |
| devices/n2l_plic.sv | n2l_plic.sv | n2l_plic → n2l_plic |
| devices/n2l_uart16550.sv | n2l_uart16550.sv | n2l_uart16550 → n2l_uart16550 |
| devices/n2l_uart_phy.sv | n2l_uart_phy.sv | n2l_uart_phy → n2l_uart_phy |
| display/n2l_display.sv | n2l_display.sv | n2l_display → n2l_display |
| display/n2l_display_ram.sv | n2l_display_ram.sv | n2l_display_ram → n2l_display_ram |
| memory/n2l_blocking_memory.sv | n2l_blocking_memory.sv | n2l_blocking_memory → n2l_blocking_memory |
| memory/n2l_board_memory.sv | n2l_board_memory.sv | n2l_board_memory → n2l_board_memory |
| memory/n2l_boot_rom.sv | (removed by #102) | `n2l_board_memory` composes the common `n2a_rom` directly; no rename-only wrapper remains |
| memory/n2l_sdram_ctrl.sv | n2l_sdram_ctrl.sv | n2l_sdram_ctrl → n2l_sdram_ctrl |
| memory/n2l_sdram_pkg.sv | n2l_sdram_pkg.sv | n2l_sdram_pkg → n2l_sdram_pkg |
| platform/n2l_bus.sv | n2l_bus.sv | n2l_bus → n2l_bus |
| platform/n2l_flat_memory_bus.sv | n2l_flat_memory_bus.sv | n2l_flat_memory_bus → n2l_flat_memory_bus |
| platform/n2l_soc.sv | n2l_soc.sv | n2l_soc → n2l_soc |

### Board RTL map

Constraints and QSF/SDC remain in `fpga/`; all five board modules join flat RTL.

| Old path | New path | Symbol |
| --- | --- | --- |
| src/nand2linux/fpga/cached/n2l_de10_lite_top.sv | src/nand2linux/rtl/n2l_cached_de10_lite_top.sv | {'n2l_de10_lite_top': 'n2l_cached_de10_lite_top'} |
| src/nand2linux/fpga/cached/n2l_de10_pll.sv | src/nand2linux/rtl/n2l_cached_de10_pll.sv | {'n2l_de10_pll': 'n2l_cached_de10_pll'} |
| src/nand2linux/fpga/n2l_board_system.sv | src/nand2linux/rtl/n2l_board_system.sv | {'n2l_board_system': 'n2l_board_system'} |
| src/nand2linux/fpga/n2l_de10_lite.sv | src/nand2linux/rtl/n2l_de10_lite.sv | {'n2l_de10_lite': 'n2l_de10_lite'} |
| src/nand2linux/fpga/n2l_de10_lite_clock.sv | src/nand2linux/rtl/n2l_de10_lite_clock.sv | {'n2l_de10_lite_clock': 'n2l_de10_lite_clock'} |

## Specification changes

Cached HAS/MAS/DV and retained platform/display/FPGA specifications resolve
new paths and symbols while retaining their separate contracts. Cached board
SoC/SDRAM remain 12.5 MHz, pixel remains 25 MHz, BL8/CL2 capture remains CL-1,
and N2L1 remains distinct from retained N2A1 and 25 MHz flat simulation.
Tool specifications retain command names and describe updated source closures.

## Shared promotion inventory

Cached and retained UART16550/PHY implementations have distinct consumers;
retained PHY already consumes common UART synchronizers. Cached VGA engine,
sync generator and dual-clock RAM are candidates only after preserving their
CPU/pixel enables, read latency and collision contract. Retained display RAM
has its own display/snapshot interface. Cached cache arrays and boot ROM must
retain reset/clear/read-first semantics and initialization. Cached SDRAM and
retained SDRAM must preserve their respective line/word adapters and phase
parameters. Shared promotion is coordinated by #90/#65, not implemented here.

## Sequential and assertion vocabulary

Both profiles use only the canonical `src/common/rtl/macros.vh` and
`assertion_macros.vh` names; no product file writes a clocked process, a raw
nonblocking assignment, a module-scope function or task, a `SYNTHESIS`
conditional, or an ordinary `wire`, with the exceptions listed below.

- **Registers.** Every former `always_ff` is blocking `always_comb` next-state
  logic plus one macro per register: `N2A_DFF`, `N2A_DFF_EN`, `N2A_DFF_RST`,
  `N2A_DFF_RST_VAL`, `N2A_DFF_RST_EN`; `N2A_DFF_ARST_VAL` only for the cached
  reset synchroniser and the behavioural PLL model, whose resets were already
  asynchronous. Next-state conditions and sources read the registers, so the
  sampled values, reset terms (`rst`, `rst || invalidate`,
  `rst || walk_drop_Q102H`), enables and last-assignment order are those of
  the former processes. Register arrays (TLB entries, PLIC tables, 16550 and
  PHY FIFOs, cached register file, write buffer) use `N2A_DFF_ARRAY_RST_EN`;
  the un-reset I-cache fetch-buffer and D-cache bypass-latch slots use
  `N2A_DFF_ARRAY_EN` with the former write condition as enable.
- **Memories.** Inferred RAM/ROM ports use `N2A_MEM_READ`, `N2A_MEM_READ_EN`
  and `N2A_MEM_WRITE`, one process per port and no reset: boot ROMs, cache
  arrays (one write port muxing the clearing sweep over `wr_en`, none in
  reset), VGA lane RAMs and display replica lanes. Reads and writes of one
  array are separate processes; a same-edge collision stays read-first.
- **Assertions.** Cached assertions are the `N2A_ASSERT_ERROR*` family
  (`$error`, concurrent, disabled only by `N2A_DISABLE_ASSERTIONS`, which the
  cached QSF sets; unaffected by `SYNTHESIS`). Retained assertions are the
  fatal `N2A_ASSERT*` family, omitted under `SYNTHESIS`. The former procedural
  checks are `N2A_ASSERT_CLOCKED` / `N2A_ASSERT_CLOCKED_WHEN` with the original
  process guard, default severity, active-region sampling; the former unnamed
  properties of `n2l_blocking_memory` are named `N2A_ASSERT_PROPERTY`
  (default action) and its wait counters are `N2A_ASSERT_HISTORY_RST`
  registers cleared by `rst`, counting while a request is pending and not
  done, otherwise zero. No check changed severity, sampling or guard.
- **Functions.** Pure helpers live in `n2l_pkg` (CLINT,
  PLIC and 16550 decode, bus windows, display colour components, boot-ROM
  window) and `n2l_sdram_pkg` (memory-controller window and forwarding
  reference). Module parameters and register state arrive as explicit
  arguments; word indexes and IIR codes are package parameters mirroring the
  former module local parameters.
- **Nets.** Ordinary signals are `logic`. The only resolved bidirectional net
  is the DE10-Lite SDRAM data bus `DRAM_DQ` (`n2l_de10_lite`, `n2l_soc`,
  `n2l_sdram_ctrl`, and the retained `dv/retained/other/n2l_de10_lite`) and
  its DV counterparts (`n2l_sdram_model.dq`, loader fixture `dram_dq`),
  declared `tri` and listed in the common checker's resolved-net inventory.
- **Identifiers.** Package parameters, software macros, header guards and the
  software header directory use the `N2L_`/`n2l/` prefix in place of the
  predecessor implementation's prefix, with unchanged values (`CSR_N2L_LFSR*` for the custom CSR 0x7c0). The cached
  memory-map contract is schema `n2l.memory_map.v1` with platform values
  `legacy`/`n2l`; its current file hash is pinned in
  `cfg/memory_map_pin.json` beside the transferred-bytes hash it
  replaced. Historical warning inventories, transfer manifests and provenance
  documents keep the strings they recorded.

### Board clock backend

The canonical board uses `n2l_de10_pll`: 12.5 MHz SoC/SDRAM and
25 MHz VGA, with the specified 200 MHz UART reference parameter. Simulation
targets retain their explicit 25 MHz contracts. The former cacheless Intel
and portable clock backends and their registry targets were retired at C4;
the consolidation map retains their original paths, hashes and evidence.
The current public `n2l_reset_sync` qualification proves digital asynchronous
assertion/two-edge release, not analog PLL or physical reset behavior.

### Remaining style exceptions

None in product RTL: `tools/style/rtl_style.py check --project nand2linux`
reports no finding. ROM contents use `N2A_MEM_INIT_FILE` (both boot ROMs)
and, for the standalone ROM `PLUSARG_INIT` contract, `N2A_MEM_INIT_PLUSARG`
with the same packed 512-character path, format and missing-argument fatal.
The canonical SoC fixes this parameter to zero and has no runtime cache or
backend plusargs. Its static cache control and SDRAM-only composition are
specified in [platform MAS](platform/MAS.md#canonical-composition-simplification-102-c3).

## Verification boundary

The historical #90 check compares tokens after only listed path and identifier
substitutions and rejects collisions, missing entries, profile substitutions
and altered logic; it is pinned to the #90 merge commit. The #96 rename of
macro call sites was gated by an inverse token comparison per file (rename the
canonical names back, swap the two array-reset arguments back, and require
token identity with the previous commit) plus the header body comparison
recorded in the common macro specification. These are source checks, not an
actual HDL preprocessor or behavioral run. Historical warning/source hashes
remain historical; new source closures require fresh explicitly scheduled
simulation/synthesis evidence.

The source-only checker is `python3 src/nand2linux/tools/rtl_mapping.py`; its
positive/adverse unit tests are in `src/nand2linux/tools/tests/test_rtl_mapping.py`.
It compares the #90 merge commit `5575335` against the recorded baseline, not
the working tree, requires both commits locally and performs no network or
compiler action. The current [source manifest](../../../src/nand2linux/cfg/rtl_source_manifest.json)
is separate from the historical cached transfer and warning inventories.

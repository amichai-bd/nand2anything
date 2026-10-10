# Linux RTL layout and implementation identity

nand2linux has one product implementation: the CPU with MMU, TLB, instruction
and data caches and SDRAM memory controller. Its modules and packages use the
`n2l_` prefix and live exactly one level below `src/nand2linux/rtl/` in one of
three groups. No second product implementation exists under `rtl/`.

## Groups

| Group | Contents | Product files (`rtl/<group>/`) |
| --- | --- | --- |
| `rtl/core/` | CPU pipeline, decode, execute, register file, M unit, CSR/privilege, core control, and the core package. | `n2l_{pkg,cpu,ctrl,dec,exe,if,wb,csr,regfile,muldiv}.sv` |
| `rtl/ls/` | All load/store logic: memory-access stage, atomics, MMU, TLB, caches, memory controller, boot DMA into SDRAM and SDRAM controller/packages. | `n2l_{ma,atomic,mmu,tlb,icache,icache_tq,dcache,dcache_tq,dcache_tq_entry,cache_array,cache_pipe,cache_pipe_wrap,cache_pkg,cache_top,mem_ctrl,sdram_ctrl,sdram_pkg,boot_sdram_mux}.sv` and the `n2l_boot_dma_*.sv` engine, checker and package files |
| `rtl/other/` | Peripherals, boot ROM, SoC interconnect/address decode, board integration and other compositions without a clearer owner. | `n2l_{soc,bus,clint,plic,uart16550,uart_phy,uart_mux,hostbridge,hostbridge_pkg,hostwin,jtag_keyboard,jtag_virtual,vga,vga_engine,vga_ram,vga_sync_gen,ps2,boot_rom,boot_uart_handoff,boot_dma_board,reset_sync,warm_reset,de2_115,de2_115_pll}.sv` (`n2l_ps2` composes the common `n2a_ps2_rx`; `n2l_uart_mux`/`n2l_hostbridge` are the UART host bridge and `n2l_hostwin` its shared window and mailbox) |

The memory-access stage and atomic unit are load/store logic and therefore
`ls`; adapters and buses that carry only memory traffic sit beside the memory
controller. The boot ROM and the SoC address decoder are compositions and stay
in `other` rather than implying a new architecture. No non-HDL notice file sits
beside the RTL; owner product RTL needs no external copy-license framing.
No group nests further. Constraints, QSF and SDC live in
`src/nand2linux/fpga/`. Doom keeps its own layout rule.

Path consumers of this layout are the target registry, the
board configuration, the QSF, the Quartus/display tools and their tests, and
DV `include` lines. Recorded warning inventories, the transfer manifest and
provenance documents keep the paths and strings they recorded.

## Shared promotion inventory

The UART16550/PHY implementation consumes the common UART synchronizers. The
VGA engine, sync generator and dual-clock RAM are candidates for common
promotion only after preserving their CPU/pixel enables, read latency and
collision contract. Cache arrays and the boot ROM must retain
reset/clear/read-first semantics and initialization. The SDRAM controller must
preserve its line/word adapters and phase parameters.

## Sequential and assertion vocabulary

Product RTL uses only the canonical `src/common/rtl/macros.vh` and
`assertion_macros.vh` names; no product file writes a clocked process, a raw
nonblocking assignment, a module-scope function or task, a `SYNTHESIS`
conditional, or an ordinary `wire`, with the exceptions listed below.

- **Registers.** Sequential state is blocking `always_comb` next-state logic
  plus one macro per register: `N2A_DFF`, `N2A_DFF_EN`, `N2A_DFF_RST`,
  `N2A_DFF_RST_VAL`, `N2A_DFF_RST_EN`; `N2A_DFF_ARST_VAL` only where the reset
  is asynchronous by contract (the reset synchroniser and the behavioural PLL
  model). Next-state conditions and sources read the registers, so the
  sampled values, reset terms (`rst`, `rst || invalidate`,
  `rst || walk_drop_Q102H`), enables and last-assignment order are explicit.
  Register arrays (TLB entries, PLIC tables, 16550 and PHY FIFOs, register
  file, write buffer) use `N2A_DFF_ARRAY_RST_EN`; the un-reset I-cache
  fetch-buffer and D-cache bypass-latch slots use `N2A_DFF_ARRAY_EN` with the
  write condition as enable.
- **Memories.** Inferred RAM/ROM ports use the `N2A_MEM_*` port macros (or the
  common `n2a_*` memories), one process per port and no reset: the boot ROM,
  cache arrays (one write port muxing the clearing sweep over `wr_en`, none in
  reset) and VGA lane RAMs. Reads and writes of one array are separate
  processes; a same-edge collision stays read-first.
- **Assertions.** Product assertions are the `N2A_ASSERT_ERROR*` family
  (`$error`, concurrent, disabled only by `N2A_DISABLE_ASSERTIONS`, which the
  QSF sets; unaffected by `SYNTHESIS`), plus `N2A_ASSERT_PARAM` for parameter
  checks and the `N2A_ASSERT_CLOCKED_ARST_FATAL*` forms for asynchronous-reset
  invariants.
- **Functions.** Pure helpers live in `n2l_pkg` (CLINT, PLIC and 16550
  decode, bus windows, boot-ROM window) and `n2l_sdram_pkg`
  (memory-controller window and forwarding reference). Module parameters and
  register state arrive as explicit arguments; word indexes and IIR codes are
  package parameters.
- **Nets.** Ordinary signals are `logic`. The only resolved bidirectional net
  is the SDRAM data bus `DRAM_DQ` (`n2l_de2_115`, `n2l_soc`,
  `n2l_sdram_ctrl`) and its DV counterparts (`n2l_sdram_model.dq`, loader
  fixture `dram_dq`), declared `tri` and listed in the common checker's
  resolved-net inventory.
- **Identifiers.** Package parameters, software macros, header guards and the
  software header directory use the `N2L_`/`n2l/` prefix
  (`CSR_N2L_LFSR*` for the custom CSR 0x7c0). The memory-map contract is
  schema `n2l.memory_map.v1` with platform values `legacy`/`n2l`; its current
  file hash is pinned in `cfg/memory_map_pin.json` beside the transferred-bytes
  hash.

### Board clock backend

The DE2-115 board, the only nand2linux board, uses `n2l_de2_115_pll`: CPU/MC/caches/peripherals
25 MHz, SDRAM controller/IO 100 MHz and device 100 MHz nominally -3 ns relative
to the controller, with 25 MHz VGA and the specified 200 MHz UART reference
parameter. The [platform HAS](platform/HAS.md) and
[DE2-115 clock table](fpga/DE2-115.md#board-facts) own these domains.
Simulation targets explicitly select the fast or legacy clock profile. The public `n2l_reset_sync` qualification proves
digital asynchronous assertion/two-edge release, not analog PLL or physical
reset behavior.

### Remaining style exceptions

None in product RTL: `tools/style/rtl_style.py check --project nand2linux`
reports no finding. The canonical SoC has no runtime cache or backend
plusargs. Its static cache control and SDRAM-only composition are specified in
[platform MAS](platform/MAS.md#canonical-composition).

## Verification boundary

Layout and path checks are source checks, not an HDL preprocessor or
behavioral run: `src/nand2linux/tools/tests/test_rtl_paths.py` checks the
project registry, recursive include closure and the QSF source/top closure.
Recorded warning/source hashes describe the
sources they were captured from; a changed source closure requires fresh
simulation/synthesis evidence.

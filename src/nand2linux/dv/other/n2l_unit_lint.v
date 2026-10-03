// DV-only Verilator control file for the focused cached unit targets that
// compile the full cached package under a small top: n2l_vga_ram_contract,
// n2l_boot_rom_contract, n2l_boot_rom_plusarg, n2l_mem_ctrl_witness,
// n2l_boot_sdram_mux,
// n2l_warm_reset_contract, n2l_sdram_warm_engine and n2l_sdram_warm_engine_board
// (wiki/src/nand2linux/reset/DV.md), plus the nine canonical G5 scanout
// targets explicitly listed in test_rtl_paths.py and platform/DV.md. G5 adds
// no rules; n2l_uart_observed_overrun likewise adds no rules: its exact293
// package-only inventory is292 UNUSEDPARAM and the same one helper projection.
// UART product and public fixture diagnostics are never exempt. G5 adds
// no control rules: its unused full-package constants and exact mmio helper
// projection have the same justification; no G5 fixture/engine diagnostic is
// exempt. It is listed
// FIRST in exactly those targets, so its file-scoped controls apply to the
// sources read after it, and it never enters the cached SoC simulation
// closure or the cached QSF.
//
// A focused unit consumes five declarations of the full cached platform
// package while the package is compiled unchanged. Exactly three package
// diagnostics are exempt, each stated for two path forms and each confined
// to its one package file; every other file,
// rule and message stays warning-fatal under --Wall:
//   1. UNUSEDPARAM in n2l_pkg.sv: platform constants the unit does not
//      reference (constants used only by other platform blocks).
//   3. UNUSEDPARAM in n2l_sdram_pkg.sv: SDRAM device timing constants
//      (clock, power-up, refresh, CL capture, tRP/tRCD/tRC/tWR/tMRD, mode
//      value, bank/row/column/half-address widths) that the memory-controller
//      unit does not reference; the SDRAM controller unit consumes them.
//   2. UNUSEDSIGNAL in n2l_pkg.sv for one exact subject/bit-range: the package
//      function mmio_read_data_from_word intentionally consumes byte_en and
//      the low local_addr bits of its t_mmio_access argument; the ignored
//      aggregate fields ('access'[67:36,31:0]) are declaration noise for
//      this unit, not a RAM diagnostic. Two -match strings cover Verilator
//      wording drift ("function variable" on 5.052, "signal" on 5.032) while
//      the subject and bit range stay exact. Any other UNUSEDSIGNAL remains
//      fatal.
// Owning statements: wiki/src/nand2linux/platform/DV.md "Cached VGA RAM contract",
// "Cached boot ROM contract" and "Memory-controller write-buffer witness"
// (the SDRAM package rule).
// Each exemption is stated twice with an exact -file pattern for the path
// form each builder flow hands to Verilator: the repository-relative path
// (native compile) and the slash-bound absolute suffix (the cocotb driver
// resolves sources to absolute paths). A single `*src/...` glob is not used:
// it would also match `notsrc/...`.
`verilator_config
lint_off -rule UNUSEDPARAM -file "src/nand2linux/rtl/core/n2l_pkg.sv"
lint_off -rule UNUSEDPARAM -file "*/src/nand2linux/rtl/core/n2l_pkg.sv"
lint_off -rule UNUSEDSIGNAL -file "src/nand2linux/rtl/core/n2l_pkg.sv" -match "*Bits of function variable are not used: 'access'[67:36,31:0]*"
lint_off -rule UNUSEDSIGNAL -file "src/nand2linux/rtl/core/n2l_pkg.sv" -match "*Bits of signal are not used: 'access'[67:36,31:0]*"
lint_off -rule UNUSEDSIGNAL -file "*/src/nand2linux/rtl/core/n2l_pkg.sv" -match "*Bits of function variable are not used: 'access'[67:36,31:0]*"
lint_off -rule UNUSEDSIGNAL -file "*/src/nand2linux/rtl/core/n2l_pkg.sv" -match "*Bits of signal are not used: 'access'[67:36,31:0]*"
lint_off -rule UNUSEDPARAM -file "src/nand2linux/rtl/ls/n2l_sdram_pkg.sv"
lint_off -rule UNUSEDPARAM -file "*/src/nand2linux/rtl/ls/n2l_sdram_pkg.sv"

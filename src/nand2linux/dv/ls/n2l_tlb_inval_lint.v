// DV-only Verilator control file of the n2l_tlb_inval target only
// (wiki/src/nand2linux/platform/DV.md "Selective TLB invalidation"). It is
// listed first in that target, never in a product, SoC or QSF closure.
// Every other file, rule and message stays warning-fatal under --Wall:
//   1. UNUSEDPARAM in n2l_pkg.sv: platform constants the one-TLB unit does
//      not reference.
//   2. UNUSEDSIGNAL in n2l_pkg.sv for the package function
//      mmio_read_data_from_word's ignored 'access'[67:36,31:0] fields, in
//      both tool wordings, as in dv/other/n2l_unit_lint.v.
//   3. UNUSEDSIGNAL in n2l_tlb.sv for 'selected'[48:29] only: the selected
//      entry's VPN has already taken part in the match, as in
//      dv/memory/n2l_mmu_epoch_lint.v.
// Each is stated for the repository-relative and the slash-bound absolute
// path form (the cocotb driver resolves sources to absolute paths).
`verilator_config
lint_off -rule UNUSEDPARAM -file "src/nand2linux/rtl/core/n2l_pkg.sv"
lint_off -rule UNUSEDPARAM -file "*/src/nand2linux/rtl/core/n2l_pkg.sv"
lint_off -rule UNUSEDSIGNAL -file "src/nand2linux/rtl/core/n2l_pkg.sv" -match "*Bits of function variable are not used: 'access'[67:36,31:0]*"
lint_off -rule UNUSEDSIGNAL -file "src/nand2linux/rtl/core/n2l_pkg.sv" -match "*Bits of signal are not used: 'access'[67:36,31:0]*"
lint_off -rule UNUSEDSIGNAL -file "*/src/nand2linux/rtl/core/n2l_pkg.sv" -match "*Bits of function variable are not used: 'access'[67:36,31:0]*"
lint_off -rule UNUSEDSIGNAL -file "*/src/nand2linux/rtl/core/n2l_pkg.sv" -match "*Bits of signal are not used: 'access'[67:36,31:0]*"
lint_off -rule UNUSEDSIGNAL -file "src/nand2linux/rtl/ls/n2l_tlb.sv" -match "*Bits of signal are not used: 'selected'[48:29]*"
lint_off -rule UNUSEDSIGNAL -file "*/src/nand2linux/rtl/ls/n2l_tlb.sv" -match "*Bits of signal are not used: 'selected'[48:29]*"

// DV-only Verilator control for n2l_hostbridge_contract: the
// product n2l_uart_mux and n2l_hostbridge under n2l_hostbridge_fixture, which
// compiles the whole n2l_pkg for its constants and structs. Listed FIRST only
// in that target (src/nand2linux/cfg/targets.json). Owner:
// wiki/src/nand2linux/hostbridge/DV.md "Unit contract". Each exemption is
// stated for the two exact path forms the builder flows hand to Verilator
// (repository-relative and slash-bound absolute suffix). The n2l_pkg rules are
// the n2l_unit_lint.v package exemptions (platform constants this small top
// does not reference; the intentionally partial use of the aggregate argument
// of mmio_read_data_from_word). No wildcard file, no lint_on, no -Wno.
`verilator_config
lint_off -rule UNUSEDPARAM -file "src/nand2linux/rtl/core/n2l_pkg.sv"
lint_off -rule UNUSEDPARAM -file "*/src/nand2linux/rtl/core/n2l_pkg.sv"
lint_off -rule UNUSEDSIGNAL -file "src/nand2linux/rtl/core/n2l_pkg.sv" -match "*Bits of function variable are not used: 'access'[67:36,31:0]*"
lint_off -rule UNUSEDSIGNAL -file "*/src/nand2linux/rtl/core/n2l_pkg.sv" -match "*Bits of function variable are not used: 'access'[67:36,31:0]*"
lint_off -rule UNUSEDSIGNAL -file "src/nand2linux/rtl/core/n2l_pkg.sv" -match "*Bits of signal are not used: 'access'[67:36,31:0]*"
lint_off -rule UNUSEDSIGNAL -file "*/src/nand2linux/rtl/core/n2l_pkg.sv" -match "*Bits of signal are not used: 'access'[67:36,31:0]*"

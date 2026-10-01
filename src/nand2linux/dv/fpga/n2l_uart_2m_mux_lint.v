// Exact mux-only package diagnostics; only n2l_uart_exact_2m_mux admits these.
// The full host-bridge test instantiates consumers absent from this unit.
`verilator_config
lint_off -rule UNUSEDPARAM -file "src/nand2linux/rtl/other/n2l_hostbridge_pkg.sv" -match "*Parameter is not used: 'HB_MAX_BURST_WORDS'*"
lint_off -rule UNUSEDPARAM -file "*/src/nand2linux/rtl/other/n2l_hostbridge_pkg.sv" -match "*Parameter is not used: 'HB_MAX_BURST_WORDS'*"
lint_off -rule UNUSEDPARAM -file "src/nand2linux/rtl/other/n2l_hostbridge_pkg.sv" -match "*Parameter is not used: 'HB_B_SEQ'*"
lint_off -rule UNUSEDPARAM -file "*/src/nand2linux/rtl/other/n2l_hostbridge_pkg.sv" -match "*Parameter is not used: 'HB_B_SEQ'*"
lint_off -rule UNUSEDPARAM -file "src/nand2linux/rtl/other/n2l_hostbridge_pkg.sv" -match "*Parameter is not used: 'HB_B_ADDR'*"
lint_off -rule UNUSEDPARAM -file "*/src/nand2linux/rtl/other/n2l_hostbridge_pkg.sv" -match "*Parameter is not used: 'HB_B_ADDR'*"
lint_off -rule UNUSEDPARAM -file "src/nand2linux/rtl/other/n2l_hostbridge_pkg.sv" -match "*Parameter is not used: 'HB_B_DATA'*"
lint_off -rule UNUSEDPARAM -file "*/src/nand2linux/rtl/other/n2l_hostbridge_pkg.sv" -match "*Parameter is not used: 'HB_B_DATA'*"
lint_off -rule UNUSEDPARAM -file "src/nand2linux/rtl/other/n2l_hostbridge_pkg.sv" -match "*Parameter is not used: 'HB_B_BYTE_EN'*"
lint_off -rule UNUSEDPARAM -file "*/src/nand2linux/rtl/other/n2l_hostbridge_pkg.sv" -match "*Parameter is not used: 'HB_B_BYTE_EN'*"
lint_off -rule UNUSEDPARAM -file "src/nand2linux/rtl/other/n2l_hostbridge_pkg.sv" -match "*Parameter is not used: 'HB_MODE_RUN'*"
lint_off -rule UNUSEDPARAM -file "*/src/nand2linux/rtl/other/n2l_hostbridge_pkg.sv" -match "*Parameter is not used: 'HB_MODE_RUN'*"

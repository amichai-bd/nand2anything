`verilator_config
// ROM-shell target only: exact functional-reset net, async PS2 / UART SVA history.
lint_off -rule SYNCASYNCNET -file "src/nand2linux/rtl/other/n2l_soc.sv" -match "*Signal flopped as both synchronous and async: 'n2l_rom_shell_fixture.u_fixture.u_n2l_soc.rst_func_i'*"
lint_off -rule SYNCASYNCNET -file "*/src/nand2linux/rtl/other/n2l_soc.sv" -match "*Signal flopped as both synchronous and async: 'n2l_rom_shell_fixture.u_fixture.u_n2l_soc.rst_func_i'*"

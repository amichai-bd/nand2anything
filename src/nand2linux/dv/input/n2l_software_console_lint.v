`verilator_config
// Exact software-console hierarchy only; async PS2 reset and UART SVA history.
lint_off -rule SYNCASYNCNET -file "src/nand2linux/rtl/other/n2l_soc.sv" -match "Signal flopped as both synchronous and async: 'n2l_software_console_fixture.u_fixture.u_n2l_soc.rst_func_i'"
lint_off -rule SYNCASYNCNET -file "*/src/nand2linux/rtl/other/n2l_soc.sv" -match "Signal flopped as both synchronous and async: 'n2l_software_console_fixture.u_fixture.u_n2l_soc.rst_func_i'"

// The product SoC's functional reset is intentionally used synchronously by
// its assertion and asynchronously by PS/2. This fixture adds no reset use.
`verilator_config
lint_off -rule SYNCASYNCNET -file "src/nand2linux/rtl/other/n2l_soc.sv" -match "*Signal flopped as both synchronous and async: 'n2l_boot_dma_rom_uart_fixture.u_soc.rst_func_i'*"
lint_off -rule SYNCASYNCNET -file "*/src/nand2linux/rtl/other/n2l_soc.sv" -match "*Signal flopped as both synchronous and async: 'n2l_boot_dma_rom_uart_fixture.u_soc.rst_func_i'*"

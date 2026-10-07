// The product SoC's functional reset is intentionally used synchronously by
// its assertion and asynchronously by PS/2. This fixture adds no reset use.
`verilator_config
lint_off -rule SYNCASYNCNET -file "src/nand2linux/rtl/other/n2l_soc.sv" -match "*Signal flopped as both synchronous and async: 'n2l_boot_dma_rom_uart_fixture.u_soc.rst_func_i'*"
lint_off -rule SYNCASYNCNET -file "*/src/nand2linux/rtl/other/n2l_soc.sv" -match "*Signal flopped as both synchronous and async: 'n2l_boot_dma_rom_uart_fixture.u_soc.rst_func_i'*"
// The product I-cache (D2: 512 sets x 8 ways, 64 KiB, tree-PLRU) and the 8-way
// I variants of this composition: the unused copied way-state / encoded-hit /
// fill-flag Q3 fields and write-set enable/index at those widths.
lint_off -rule UNUSEDSIGNAL -file "src/nand2linux/rtl/ls/n2l_cache_pipe.sv" -match "*Bits of signal are not used: 'cache_pipe_lu_Q3H'[379:185,24:23]*"
lint_off -rule UNUSEDSIGNAL -file "*/src/nand2linux/rtl/ls/n2l_cache_pipe.sv" -match "*Bits of signal are not used: 'cache_pipe_lu_Q3H'[379:185,24:23]*"
lint_off -rule UNUSEDSIGNAL -file "src/nand2linux/rtl/ls/n2l_cache_pipe.sv" -match "*Bits of signal are not used: 'wr_data_set_Q3H'[185:176]*"
lint_off -rule UNUSEDSIGNAL -file "*/src/nand2linux/rtl/ls/n2l_cache_pipe.sv" -match "*Bits of signal are not used: 'wr_data_set_Q3H'[185:176]*"

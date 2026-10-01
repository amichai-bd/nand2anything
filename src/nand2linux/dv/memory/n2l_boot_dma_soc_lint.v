// Composed SoC's known PS/2 asynchronous reset also feeds synchronous
// assertions. This exact hierarchy-only diagnostic is shared in kind with
// the existing loader/halt fixtures; no DMA or SDRAM warning is admitted.
`verilator_config
lint_off -rule SYNCASYNCNET -file "src/nand2linux/rtl/other/n2l_soc.sv" -match "*Signal flopped as both synchronous and async: 'n2l_boot_dma_soc_fixture.u_soc.rst_func_i'*"
lint_off -rule SYNCASYNCNET -file "*/src/nand2linux/rtl/other/n2l_soc.sv" -match "*Signal flopped as both synchronous and async: 'n2l_boot_dma_soc_fixture.u_soc.rst_func_i'*"

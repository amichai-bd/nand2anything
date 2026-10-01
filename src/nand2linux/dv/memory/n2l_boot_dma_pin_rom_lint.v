// The shared SoC fixture exposes only PC/instruction from its retire bus.
// Its PS/2 reset also feeds synchronous assertions in this exact hierarchy.
`verilator_config
lint_off -rule UNUSEDSIGNAL -file "src/nand2linux/dv/memory/n2l_boot_dma_soc_fixture.sv" -match "*Bits of signal are not used: 'retire'[252:0]*"
lint_off -rule UNUSEDSIGNAL -file "*/src/nand2linux/dv/memory/n2l_boot_dma_soc_fixture.sv" -match "*Bits of signal are not used: 'retire'[252:0]*"
lint_off -rule SYNCASYNCNET -file "src/nand2linux/rtl/other/n2l_soc.sv" -match "*Signal flopped as both synchronous and async: 'n2l_boot_dma_pin_rom_fixture.u_fixture.u_soc.rst_func_i'*"
lint_off -rule SYNCASYNCNET -file "*/src/nand2linux/rtl/other/n2l_soc.sv" -match "*Signal flopped as both synchronous and async: 'n2l_boot_dma_pin_rom_fixture.u_fixture.u_soc.rst_func_i'*"

// Warm-SoC-only companion; exact six subjects in reset/DV.md.
// No ROM/board admission; old halt control remains separately unchanged.
`verilator_config
lint_off -rule SYNCASYNCNET -file "src/nand2linux/rtl/other/n2l_soc.sv" -match "*Signal flopped as both synchronous and async: 'n2l_halt_fixture.u_n2l_soc.rst_func_i'*"
lint_off -rule SYNCASYNCNET -file "*/src/nand2linux/rtl/other/n2l_soc.sv" -match "*Signal flopped as both synchronous and async: 'n2l_halt_fixture.u_n2l_soc.rst_func_i'*"

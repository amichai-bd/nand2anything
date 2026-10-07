// Loader-top-only six-subject companion; platform/DV.md owns rationale.
// Source3e0 strict218:212 existing matches + these six. Old382 body unchanged.
// No physical reset recovery/removal or full-ROM behavior qualification.
`verilator_config
lint_off -rule SYNCASYNCNET -file "src/nand2linux/rtl/other/n2l_soc.sv" -match "*Signal flopped as both synchronous and async: 'n2l_loader_fixture.u_n2l_soc.rst_func_i'*"
lint_off -rule SYNCASYNCNET -file "*/src/nand2linux/rtl/other/n2l_soc.sv" -match "*Signal flopped as both synchronous and async: 'n2l_loader_fixture.u_n2l_soc.rst_func_i'*"
lint_off -rule UNUSEDSIGNAL -file "src/nand2linux/rtl/other/n2l_soc.sv" -match "*Signal is not used: 'icache_any_valid'*"
lint_off -rule UNUSEDSIGNAL -file "*/src/nand2linux/rtl/other/n2l_soc.sv" -match "*Signal is not used: 'icache_any_valid'*"
lint_off -rule UNUSEDSIGNAL -file "src/nand2linux/rtl/other/n2l_soc.sv" -match "*Signal is not used: 'dcache_any_valid'*"
lint_off -rule UNUSEDSIGNAL -file "*/src/nand2linux/rtl/other/n2l_soc.sv" -match "*Signal is not used: 'dcache_any_valid'*"

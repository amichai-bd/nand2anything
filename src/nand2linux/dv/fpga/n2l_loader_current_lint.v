// Loader-top-only six-subject companion; platform/DV.md owns rationale.
// Source3e0 strict218:212 existing matches + these six. Old382 body unchanged.
// No physical reset recovery/removal or full-ROM behavior qualification.
`verilator_config
lint_off -rule TIMESCALEMOD -file "src/common/rtl/n2a_cdc_bit_sync.sv" -match "*Timescale missing on this module as other modules have it (IEEE 1800-2023 3.14.2.3)*"
lint_off -rule TIMESCALEMOD -file "*/src/common/rtl/n2a_cdc_bit_sync.sv" -match "*Timescale missing on this module as other modules have it (IEEE 1800-2023 3.14.2.3)*"
lint_off -rule TIMESCALEMOD -file "src/common/rtl/n2a_ps2_rx.sv" -match "*Timescale missing on this module as other modules have it (IEEE 1800-2023 3.14.2.3)*"
lint_off -rule TIMESCALEMOD -file "*/src/common/rtl/n2a_ps2_rx.sv" -match "*Timescale missing on this module as other modules have it (IEEE 1800-2023 3.14.2.3)*"
lint_off -rule TIMESCALEMOD -file "src/nand2linux/rtl/other/n2l_ps2.sv" -match "*Timescale missing on this module as other modules have it (IEEE 1800-2023 3.14.2.3)*"
lint_off -rule TIMESCALEMOD -file "*/src/nand2linux/rtl/other/n2l_ps2.sv" -match "*Timescale missing on this module as other modules have it (IEEE 1800-2023 3.14.2.3)*"
lint_off -rule TIMESCALEMOD -file "src/nand2linux/rtl/other/n2l_warm_reset.sv" -match "*Timescale missing on this module as other modules have it (IEEE 1800-2023 3.14.2.3)*"
lint_off -rule TIMESCALEMOD -file "*/src/nand2linux/rtl/other/n2l_warm_reset.sv" -match "*Timescale missing on this module as other modules have it (IEEE 1800-2023 3.14.2.3)*"
lint_off -rule UNUSEDSIGNAL -file "src/nand2linux/rtl/other/n2l_soc.sv" -match "*Bits of signal are not used: 'ext_irq_sources'[2:1]*"
lint_off -rule UNUSEDSIGNAL -file "*/src/nand2linux/rtl/other/n2l_soc.sv" -match "*Bits of signal are not used: 'ext_irq_sources'[2:1]*"
lint_off -rule SYNCASYNCNET -file "src/nand2linux/rtl/other/n2l_soc.sv" -match "*Signal flopped as both synchronous and async: 'n2l_loader_fixture.u_n2l_soc.rst_func_i'*"
lint_off -rule SYNCASYNCNET -file "*/src/nand2linux/rtl/other/n2l_soc.sv" -match "*Signal flopped as both synchronous and async: 'n2l_loader_fixture.u_n2l_soc.rst_func_i'*"
lint_off -rule UNUSEDSIGNAL -file "src/nand2linux/rtl/other/n2l_soc.sv" -match "*Signal is not used: 'icache_any_valid'*"
lint_off -rule UNUSEDSIGNAL -file "*/src/nand2linux/rtl/other/n2l_soc.sv" -match "*Signal is not used: 'icache_any_valid'*"
lint_off -rule UNUSEDSIGNAL -file "src/nand2linux/rtl/other/n2l_soc.sv" -match "*Signal is not used: 'dcache_any_valid'*"
lint_off -rule UNUSEDSIGNAL -file "*/src/nand2linux/rtl/other/n2l_soc.sv" -match "*Signal is not used: 'dcache_any_valid'*"

// Warm-SoC-only companion; exact six subjects in reset/DV.md.
// No ROM/board admission; old halt control remains separately unchanged.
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
lint_off -rule SYNCASYNCNET -file "src/nand2linux/rtl/other/n2l_soc.sv" -match "*Signal flopped as both synchronous and async: 'n2l_halt_fixture.u_n2l_soc.rst_func_i'*"
lint_off -rule SYNCASYNCNET -file "*/src/nand2linux/rtl/other/n2l_soc.sv" -match "*Signal flopped as both synchronous and async: 'n2l_halt_fixture.u_n2l_soc.rst_func_i'*"

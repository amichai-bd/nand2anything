// Performance composition only: the same exact SoC diagnostics the halt and
// ROM-shell compositions waive (owners: wiki/src/nand2linux/platform/DV.md and
// wiki/src/nand2linux/input/DV.md), restated for the n2l_perf_fixture hierarchy.
// The functional-reset net and the JTAG reset stages stay in their clock
// domain; no new rule, file or category is waived.
`verilator_config
lint_off -rule SYNCASYNCNET -file "src/nand2linux/rtl/other/n2l_soc.sv" -match "*Signal flopped as both synchronous and async: 'n2l_perf_fixture.u_fixture.u_n2l_soc.rst_func_i'*"
lint_off -rule SYNCASYNCNET -file "*/src/nand2linux/rtl/other/n2l_soc.sv" -match "*Signal flopped as both synchronous and async: 'n2l_perf_fixture.u_fixture.u_n2l_soc.rst_func_i'*"
lint_off -rule SYNCASYNCNET -file "src/common/rtl/n2a_reset_sync.sv" -match "Signal flopped as both synchronous and async: 'n2l_perf_fixture.u_fixture.u_n2l_soc.u_jtag_keyboard.u_sys_reset.stages_q'"
lint_off -rule SYNCASYNCNET -file "*/src/common/rtl/n2a_reset_sync.sv" -match "Signal flopped as both synchronous and async: 'n2l_perf_fixture.u_fixture.u_n2l_soc.u_jtag_keyboard.u_sys_reset.stages_q'"
lint_off -rule SYNCASYNCNET -file "src/common/rtl/n2a_reset_sync.sv" -match "Signal flopped as both synchronous and async: 'n2l_perf_fixture.u_fixture.u_n2l_soc.u_jtag_keyboard.u_scan_reset.stages_q'"
lint_off -rule SYNCASYNCNET -file "*/src/common/rtl/n2a_reset_sync.sv" -match "Signal flopped as both synchronous and async: 'n2l_perf_fixture.u_fixture.u_n2l_soc.u_jtag_keyboard.u_scan_reset.stages_q'"

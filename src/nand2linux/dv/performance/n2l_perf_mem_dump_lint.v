// Unit-only cold reset also disables canonical concurrent phase ERROR checks.
// Exact two phase instances; assertions and async reset sampling stay enabled.
// Owner: perf/DV.md MC50 telemetry dump edge. No product/SoC warning rule.
`verilator_config
lint_off -rule SYNCASYNCNET -file "src/nand2linux/rtl/ls/n2l_memory_phase.sv" -match "*Signal flopped as both synchronous and async: 'n2l_perf_mem_dump_fixture.u_cpu_phase.rst'*"
lint_off -rule SYNCASYNCNET -file "*/src/nand2linux/rtl/ls/n2l_memory_phase.sv" -match "*Signal flopped as both synchronous and async: 'n2l_perf_mem_dump_fixture.u_cpu_phase.rst'*"
lint_off -rule SYNCASYNCNET -file "src/nand2linux/rtl/ls/n2l_memory_phase.sv" -match "*Signal flopped as both synchronous and async: 'n2l_perf_mem_dump_fixture.u_ctrl_phase.rst'*"
lint_off -rule SYNCASYNCNET -file "*/src/nand2linux/rtl/ls/n2l_memory_phase.sv" -match "*Signal flopped as both synchronous and async: 'n2l_perf_mem_dump_fixture.u_ctrl_phase.rst'*"
// CPI-class count is owned by the full CPU monitor, absent from this unit.
lint_off -rule UNUSEDPARAM -file "src/nand2linux/dv/performance/n2l_perf_pkg.sv" -match "*Parameter is not used: 'CPI_CLASSES'*"
lint_off -rule UNUSEDPARAM -file "*/src/nand2linux/dv/performance/n2l_perf_pkg.sv" -match "*Parameter is not used: 'CPI_CLASSES'*"

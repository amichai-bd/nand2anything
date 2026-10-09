// Exact real three-clock warm fixture reset subjects: canonical async macros
// and unchanged concurrent ERROR disable iff reset. No other diagnosis or
// composition is admitted; owning platform/DV.md MC50 bounded feasibility.
`verilator_config
lint_off -rule SYNCASYNCNET -file "src/nand2linux/rtl/ls/n2l_mc_sdram_crossing.sv" -match "*Signal flopped as both synchronous and async: 'n2l_mc50_warm_fixture.u_boundary.rst'*"
lint_off -rule SYNCASYNCNET -file "*/src/nand2linux/rtl/ls/n2l_mc_sdram_crossing.sv" -match "*Signal flopped as both synchronous and async: 'n2l_mc50_warm_fixture.u_boundary.rst'*"
lint_off -rule SYNCASYNCNET -file "src/nand2linux/rtl/ls/n2l_memory_phase.sv" -match "*Signal flopped as both synchronous and async: 'n2l_mc50_warm_fixture.u_boundary.u_phase.rst'*"
lint_off -rule SYNCASYNCNET -file "*/src/nand2linux/rtl/ls/n2l_memory_phase.sv" -match "*Signal flopped as both synchronous and async: 'n2l_mc50_warm_fixture.u_boundary.u_phase.rst'*"
lint_off -rule SYNCASYNCNET -file "src/nand2linux/rtl/ls/n2l_sdram_ctrl.sv" -match "*Signal flopped as both synchronous and async: 'n2l_mc50_warm_fixture.u_ctrl.rst'*"
lint_off -rule SYNCASYNCNET -file "*/src/nand2linux/rtl/ls/n2l_sdram_ctrl.sv" -match "*Signal flopped as both synchronous and async: 'n2l_mc50_warm_fixture.u_ctrl.rst'*"
lint_off -rule SYNCASYNCNET -file "src/nand2linux/rtl/ls/n2l_sdram_crossing.sv" -match "*Signal flopped as both synchronous and async: 'n2l_mc50_warm_fixture.u_mailbox.rst'*"
lint_off -rule SYNCASYNCNET -file "*/src/nand2linux/rtl/ls/n2l_sdram_crossing.sv" -match "*Signal flopped as both synchronous and async: 'n2l_mc50_warm_fixture.u_mailbox.rst'*"

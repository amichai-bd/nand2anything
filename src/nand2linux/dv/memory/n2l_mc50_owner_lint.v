// Exact owner-fixture cold reset subjects only; async macro reset and
// unchanged concurrent ERROR disable iff reset. Owning platform/DV.md.
`verilator_config
lint_off -rule SYNCASYNCNET -file "src/nand2linux/rtl/ls/n2l_mc_sdram_crossing.sv" -match "*Signal flopped as both synchronous and async: 'n2l_mc50_owner_fixture.u_boundary.rst'*"
lint_off -rule SYNCASYNCNET -file "*/src/nand2linux/rtl/ls/n2l_mc_sdram_crossing.sv" -match "*Signal flopped as both synchronous and async: 'n2l_mc50_owner_fixture.u_boundary.rst'*"
lint_off -rule SYNCASYNCNET -file "src/nand2linux/rtl/ls/n2l_memory_phase.sv" -match "*Signal flopped as both synchronous and async: 'n2l_mc50_owner_fixture.u_boundary.u_phase.rst'*"
lint_off -rule SYNCASYNCNET -file "*/src/nand2linux/rtl/ls/n2l_memory_phase.sv" -match "*Signal flopped as both synchronous and async: 'n2l_mc50_owner_fixture.u_boundary.u_phase.rst'*"
lint_off -rule SYNCASYNCNET -file "src/nand2linux/rtl/ls/n2l_sdram_crossing.sv" -match "*Signal flopped as both synchronous and async: 'n2l_mc50_owner_fixture.u_mailbox.rst'*"
lint_off -rule SYNCASYNCNET -file "*/src/nand2linux/rtl/ls/n2l_sdram_crossing.sv" -match "*Signal flopped as both synchronous and async: 'n2l_mc50_owner_fixture.u_mailbox.rst'*"
lint_off -rule SYNCASYNCNET -file "src/nand2linux/rtl/ls/n2l_memory_phase.sv" -match "*Signal flopped as both synchronous and async: 'n2l_mc50_owner_fixture.u_cpu_phase.rst'*"
lint_off -rule SYNCASYNCNET -file "*/src/nand2linux/rtl/ls/n2l_memory_phase.sv" -match "*Signal flopped as both synchronous and async: 'n2l_mc50_owner_fixture.u_cpu_phase.rst'*"

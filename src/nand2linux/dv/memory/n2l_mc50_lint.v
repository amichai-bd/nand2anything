// DV-only exact reset diagnostic subjects of the bounded MC50 fixture.
// Each reset asynchronously clears canonical flop macros and also disables
// concurrent ERROR assertions. No synchronously reset state is added here;
// assertion inclusion, sampling and reset remain unchanged. No other rule,
// source or hierarchy is admitted. Owning platform/DV.md MC50 feasibility.
`verilator_config
lint_off -rule SYNCASYNCNET -file "src/nand2linux/rtl/ls/n2l_mc_sdram_crossing.sv" -match "*Signal flopped as both synchronous and async: 'n2l_mc50_feasibility_fixture.u_engine_crossing.rst'*"
lint_off -rule SYNCASYNCNET -file "*/src/nand2linux/rtl/ls/n2l_mc_sdram_crossing.sv" -match "*Signal flopped as both synchronous and async: 'n2l_mc50_feasibility_fixture.u_engine_crossing.rst'*"
lint_off -rule SYNCASYNCNET -file "src/nand2linux/rtl/ls/n2l_memory_phase.sv" -match "*Signal flopped as both synchronous and async: 'n2l_mc50_feasibility_fixture.u_engine_crossing.u_phase.rst'*"
lint_off -rule SYNCASYNCNET -file "*/src/nand2linux/rtl/ls/n2l_memory_phase.sv" -match "*Signal flopped as both synchronous and async: 'n2l_mc50_feasibility_fixture.u_engine_crossing.u_phase.rst'*"
lint_off -rule SYNCASYNCNET -file "src/nand2linux/rtl/ls/n2l_memory_phase.sv" -match "*Signal flopped as both synchronous and async: 'n2l_mc50_feasibility_fixture.u_cpu_mc_phase.rst'*"
lint_off -rule SYNCASYNCNET -file "*/src/nand2linux/rtl/ls/n2l_memory_phase.sv" -match "*Signal flopped as both synchronous and async: 'n2l_mc50_feasibility_fixture.u_cpu_mc_phase.rst'*"

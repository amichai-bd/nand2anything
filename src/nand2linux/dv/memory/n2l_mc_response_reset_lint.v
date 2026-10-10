// The approved CPU-registered functional level asynchronously zeros the421
// response FFs and also disables canonical concurrent ERROR assertions.
// Release is held through a CPU edge; actual recovery/removal and old-valid
// hold are separate native obligations. Only this fixture's exact alias is
// admitted; assertion inclusion/sampling/severity and all other rules remain.
`verilator_config
lint_off -rule SYNCASYNCNET -file "src/nand2linux/rtl/ls/n2l_mc_crossing.sv" -match "*Signal flopped as both synchronous and async: 'n2l_mc_response_reset_fixture.u_crossing.response_reset'*"
lint_off -rule SYNCASYNCNET -file "*/src/nand2linux/rtl/ls/n2l_mc_crossing.sv" -match "*Signal flopped as both synchronous and async: 'n2l_mc_response_reset_fixture.u_crossing.response_reset'*"

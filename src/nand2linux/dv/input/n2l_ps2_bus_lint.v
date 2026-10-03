// DV-only Verilator control for n2l_ps2_bus_contract: the canonical
// n2l_bus and n2l_plic composed with n2l_ps2 under a small public-port top that
// compiles the whole n2l_pkg. Listed FIRST only in that target
// (src/nand2linux/cfg/targets.json). Owner: wiki/src/nand2linux/input/DV.md
// "Canonical bus contract". Each exemption is stated for the two exact path
// forms the builder flows hand to Verilator (repository-relative for the
// native compile, slash-bound absolute suffix for the cocotb driver), as the
// unit control n2l_unit_lint.v does; no wildcard file, no lint_on, no -Wno.
//
// The first three rules are the n2l_unit_lint.v package exemptions (platform
// constants this small top does not reference; the intentionally partial use
// of the aggregate argument of mmio_read_data_from_word). The next two are
// the n2l_bus/n2l_plic messages the reviewed halt-closure control
// (n2l_halt_lint.v) records for the same unchanged constructs: the bus's
// host_access word offset/lanes are consumed only by the RAM/CLINT/VGA arms'
// word index, and the PLIC's WARL range comparison is constant at the
// configured PLIC_PRIORITY_MAX. The seven exact public packed-output subjects
// below have only a wr_en -> lane_wr_en field edge, not a bit-level cycle.
// They remain visible through the pass-through wrapper; input/DV.md owns the
// source-bound proof. No other UNOPTFLAT net, path or message is admitted.
`verilator_config
// One fixture reset net: asynchronous peripheral reset versus the unchanged
// fixture assertion's disable iff. No functional reset-as-data crossing;
// no board recovery/removal or synchronized-release claim (input/DV.md).
lint_off -rule SYNCASYNCNET -file "src/nand2linux/dv/input/n2l_ps2_bus_fixture.sv" -match "Signal flopped as both synchronous and async: 'n2l_ps2_bus_fixture.reset_i'"
lint_off -rule SYNCASYNCNET -file "*/src/nand2linux/dv/input/n2l_ps2_bus_fixture.sv" -match "Signal flopped as both synchronous and async: 'n2l_ps2_bus_fixture.reset_i'"
lint_off -rule UNUSEDPARAM -file "src/nand2linux/rtl/core/n2l_pkg.sv"
lint_off -rule UNUSEDPARAM -file "*/src/nand2linux/rtl/core/n2l_pkg.sv"
lint_off -rule UNUSEDSIGNAL -file "src/nand2linux/rtl/core/n2l_pkg.sv" -match "*Bits of function variable are not used: 'access'[67:36,31:0]*"
lint_off -rule UNUSEDSIGNAL -file "*/src/nand2linux/rtl/core/n2l_pkg.sv" -match "*Bits of function variable are not used: 'access'[67:36,31:0]*"
lint_off -rule UNUSEDSIGNAL -file "src/nand2linux/rtl/core/n2l_pkg.sv" -match "*Bits of signal are not used: 'access'[67:36,31:0]*"
lint_off -rule UNUSEDSIGNAL -file "*/src/nand2linux/rtl/core/n2l_pkg.sv" -match "*Bits of signal are not used: 'access'[67:36,31:0]*"
lint_off -rule UNUSEDSIGNAL -file "src/nand2linux/rtl/other/n2l_bus.sv" -match "*Bits of signal are not used: 'host_access'[67:36]*"
lint_off -rule UNUSEDSIGNAL -file "*/src/nand2linux/rtl/other/n2l_bus.sv" -match "*Bits of signal are not used: 'host_access'[67:36]*"
lint_off -rule CMPCONST -file "src/nand2linux/rtl/other/n2l_plic.sv" -match "*Comparison is constant due to limited range*"
lint_off -rule CMPCONST -file "*/src/nand2linux/rtl/other/n2l_plic.sv" -match "*Comparison is constant due to limited range*"
// Exact public packed-output scheduling subjects; acyclic field proof in input/DV.md.
lint_off -rule UNOPTFLAT -file "src/nand2linux/dv/input/n2l_ps2_bus_fixture.sv" -match "Signal unoptimizable: Circular combinational logic: 'n2l_ps2_bus_fixture.clint_req_o'"
lint_off -rule UNOPTFLAT -file "*/src/nand2linux/dv/input/n2l_ps2_bus_fixture.sv" -match "Signal unoptimizable: Circular combinational logic: 'n2l_ps2_bus_fixture.clint_req_o'"
lint_off -rule UNOPTFLAT -file "src/nand2linux/dv/input/n2l_ps2_bus_fixture.sv" -match "Signal unoptimizable: Circular combinational logic: 'n2l_ps2_bus_fixture.vga_req_o'"
lint_off -rule UNOPTFLAT -file "*/src/nand2linux/dv/input/n2l_ps2_bus_fixture.sv" -match "Signal unoptimizable: Circular combinational logic: 'n2l_ps2_bus_fixture.vga_req_o'"
lint_off -rule UNOPTFLAT -file "src/nand2linux/dv/input/n2l_ps2_bus_fixture.sv" -match "Signal unoptimizable: Circular combinational logic: 'n2l_ps2_bus_fixture.host_clint_req_o'"
lint_off -rule UNOPTFLAT -file "*/src/nand2linux/dv/input/n2l_ps2_bus_fixture.sv" -match "Signal unoptimizable: Circular combinational logic: 'n2l_ps2_bus_fixture.host_clint_req_o'"
lint_off -rule UNOPTFLAT -file "src/nand2linux/dv/input/n2l_ps2_bus_fixture.sv" -match "Signal unoptimizable: Circular combinational logic: 'n2l_ps2_bus_fixture.host_vga_req_o'"
lint_off -rule UNOPTFLAT -file "*/src/nand2linux/dv/input/n2l_ps2_bus_fixture.sv" -match "Signal unoptimizable: Circular combinational logic: 'n2l_ps2_bus_fixture.host_vga_req_o'"
lint_off -rule UNOPTFLAT -file "src/nand2linux/dv/input/n2l_ps2_bus_fixture.sv" -match "Signal unoptimizable: Circular combinational logic: 'n2l_ps2_bus_fixture.warm_reset_req_o'"
lint_off -rule UNOPTFLAT -file "*/src/nand2linux/dv/input/n2l_ps2_bus_fixture.sv" -match "Signal unoptimizable: Circular combinational logic: 'n2l_ps2_bus_fixture.warm_reset_req_o'"
lint_off -rule UNOPTFLAT -file "src/nand2linux/dv/input/n2l_ps2_bus_fixture.sv" -match "Signal unoptimizable: Circular combinational logic: 'n2l_ps2_bus_fixture.host_warm_reset_req_o'"
lint_off -rule UNOPTFLAT -file "*/src/nand2linux/dv/input/n2l_ps2_bus_fixture.sv" -match "Signal unoptimizable: Circular combinational logic: 'n2l_ps2_bus_fixture.host_warm_reset_req_o'"

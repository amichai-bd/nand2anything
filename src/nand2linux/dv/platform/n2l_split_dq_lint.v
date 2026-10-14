// Exact intentional open legacy inout on the always-split internal controller.
// The public SoC retains legacy resolved pins by default. See platform/ASIC.md.
`verilator_config
lint_off -rule PINCONNECTEMPTY -file "src/nand2linux/rtl/other/n2l_soc.sv" -match "*Instance pin connected by name with empty reference: 'DRAM_DQ'*"
lint_off -rule PINCONNECTEMPTY -file "*/src/nand2linux/rtl/other/n2l_soc.sv" -match "*Instance pin connected by name with empty reference: 'DRAM_DQ'*"

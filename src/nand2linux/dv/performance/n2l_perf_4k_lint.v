// 4 KiB-geometry performance composition only (n2l_perf_linux_4k): the same
// exact unused-bit diagnostics the other CACHE_SET_ADRS_WIDTH = 6 compositions
// waive (n2l_g2_composed_lint.v): with 64 sets the narrower set-entry fields
// leave these packed bits unread. No other rule, file or message is waived.
`verilator_config
lint_off -rule UNUSEDSIGNAL -file "src/nand2linux/rtl/ls/n2l_cache_pipe.sv" -match "Bits of signal are not used: 'cache_pipe_lu_Q3H'[290:181,20:19]"
lint_off -rule UNUSEDSIGNAL -file "*/src/nand2linux/rtl/ls/n2l_cache_pipe.sv" -match "Bits of signal are not used: 'cache_pipe_lu_Q3H'[290:181,20:19]"
lint_off -rule UNUSEDSIGNAL -file "src/nand2linux/rtl/ls/n2l_cache_pipe.sv" -match "Bits of signal are not used: 'wr_data_set_Q3H'[106:100]"
lint_off -rule UNUSEDSIGNAL -file "*/src/nand2linux/rtl/ls/n2l_cache_pipe.sv" -match "Bits of signal are not used: 'wr_data_set_Q3H'[106:100]"

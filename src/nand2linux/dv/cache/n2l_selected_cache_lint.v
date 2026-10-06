// Isolated pipe excludes TQ and requester adapters; these package constants
// belong to those consumers. No functional/width warning is waived.
`verilator_config
lint_off -rule UNUSEDPARAM -file "src/nand2linux/rtl/ls/n2l_cache_pkg.sv" -match "*Parameter is not used: 'CACHE_NUM_TQ_ENTRY'*"
lint_off -rule UNUSEDPARAM -file "*/src/nand2linux/rtl/ls/n2l_cache_pkg.sv" -match "*Parameter is not used: 'CACHE_NUM_TQ_ENTRY'*"
lint_off -rule UNUSEDPARAM -file "src/nand2linux/rtl/ls/n2l_cache_pkg.sv" -match "*Parameter is not used: 'CACHE_REQ_CORE'*"
lint_off -rule UNUSEDPARAM -file "*/src/nand2linux/rtl/ls/n2l_cache_pkg.sv" -match "*Parameter is not used: 'CACHE_REQ_CORE'*"
lint_off -rule UNUSEDPARAM -file "src/nand2linux/rtl/ls/n2l_cache_pkg.sv" -match "*Parameter is not used: 'CACHE_REQ_PTE'*"
lint_off -rule UNUSEDPARAM -file "*/src/nand2linux/rtl/ls/n2l_cache_pkg.sv" -match "*Parameter is not used: 'CACHE_REQ_PTE'*"
lint_off -rule UNUSEDPARAM -file "src/nand2linux/rtl/ls/n2l_cache_pkg.sv" -match "*Parameter is not used: 'CACHE_REQ_WARM'*"
lint_off -rule UNUSEDPARAM -file "*/src/nand2linux/rtl/ls/n2l_cache_pkg.sv" -match "*Parameter is not used: 'CACHE_REQ_WARM'*"
lint_off -rule UNUSEDPARAM -file "src/nand2linux/rtl/ls/n2l_cache_pkg.sv" -match "*Parameter is not used: 'CACHE_REQ_IPROBE'*"
lint_off -rule UNUSEDPARAM -file "*/src/nand2linux/rtl/ls/n2l_cache_pkg.sv" -match "*Parameter is not used: 'CACHE_REQ_IPROBE'*"
lint_off -rule UNUSEDPARAM -file "src/nand2linux/rtl/ls/n2l_cache_pkg.sv" -match "*Parameter is not used: 'CACHE_REQ_HOST'*"
lint_off -rule UNUSEDPARAM -file "*/src/nand2linux/rtl/ls/n2l_cache_pkg.sv" -match "*Parameter is not used: 'CACHE_REQ_HOST'*"
lint_off -rule UNUSEDPARAM -file "src/nand2linux/rtl/ls/n2l_cache_pkg.sv" -match "*Parameter is not used: 'CACHE_REQ_DEMAND'*"
lint_off -rule UNUSEDPARAM -file "*/src/nand2linux/rtl/ls/n2l_cache_pkg.sv" -match "*Parameter is not used: 'CACHE_REQ_DEMAND'*"
lint_off -rule UNUSEDPARAM -file "src/nand2linux/rtl/ls/n2l_cache_pkg.sv" -match "*Parameter is not used: 'CACHE_REQ_PREFETCH'*"
lint_off -rule UNUSEDPARAM -file "*/src/nand2linux/rtl/ls/n2l_cache_pkg.sv" -match "*Parameter is not used: 'CACHE_REQ_PREFETCH'*"
// Eight D ways (DCACHE_WAY_WIDTH 3: n2l_pipeline_tq_8way at 256 sets and
// n2l_tq_forwarding_contract_8way at 64 sets): the unused copied way-state /
// encoded-hit / fill-flag Q3 fields and write-set enable/index at those widths.
lint_off -rule UNUSEDSIGNAL -file "src/nand2linux/rtl/ls/n2l_cache_pipe.sv" -match "*Bits of signal are not used: 'cache_pipe_lu_Q3H'[386:184,23:22]*"
lint_off -rule UNUSEDSIGNAL -file "*/src/nand2linux/rtl/ls/n2l_cache_pipe.sv" -match "*Bits of signal are not used: 'cache_pipe_lu_Q3H'[386:184,23:22]*"
lint_off -rule UNUSEDSIGNAL -file "src/nand2linux/rtl/ls/n2l_cache_pipe.sv" -match "*Bits of signal are not used: 'wr_data_set_Q3H'[192:184]*"
lint_off -rule UNUSEDSIGNAL -file "*/src/nand2linux/rtl/ls/n2l_cache_pipe.sv" -match "*Bits of signal are not used: 'wr_data_set_Q3H'[192:184]*"
lint_off -rule UNUSEDSIGNAL -file "src/nand2linux/rtl/ls/n2l_cache_pipe.sv" -match "*Bits of signal are not used: 'cache_pipe_lu_Q3H'[400:182,21:20]*"
lint_off -rule UNUSEDSIGNAL -file "*/src/nand2linux/rtl/ls/n2l_cache_pipe.sv" -match "*Bits of signal are not used: 'cache_pipe_lu_Q3H'[400:182,21:20]*"
lint_off -rule UNUSEDSIGNAL -file "src/nand2linux/rtl/ls/n2l_cache_pipe.sv" -match "*Bits of signal are not used: 'wr_data_set_Q3H'[206:200]*"
lint_off -rule UNUSEDSIGNAL -file "*/src/nand2linux/rtl/ls/n2l_cache_pipe.sv" -match "*Bits of signal are not used: 'wr_data_set_Q3H'[206:200]*"

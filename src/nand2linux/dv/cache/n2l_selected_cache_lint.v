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

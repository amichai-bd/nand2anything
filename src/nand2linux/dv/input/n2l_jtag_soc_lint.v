// Exact SoC-composition diagnostics; never used by the standalone JTAG oracle.
// Ownership: wiki/src/nand2linux/input/DV.md, JTAG SoC warning boundary.
// These clocked modules contain no delays; the surrounding fixture owns units.
// Public-depth in Verilator exposes packed reset stages as one signal: bit0
// shifts into bit1; bit1 drives local asynchronous reset with synchronous
// release. sys_reset also masks inject_valid, already zero while that local
// state is reset. All these uses stay in their destination clock domain.
// Native STA still checks release and stage0-to-stage1 timing; these DV
// diagnostics grant no timing exception.
`verilator_config
lint_off -rule SYNCASYNCNET -file "src/common/rtl/n2a_reset_sync.sv" -match "Signal flopped as both synchronous and async: 'n2l_halt_fixture.u_n2l_soc.u_jtag_keyboard.u_sys_reset.stages_q'"
lint_off -rule SYNCASYNCNET -file "*/src/common/rtl/n2a_reset_sync.sv" -match "Signal flopped as both synchronous and async: 'n2l_halt_fixture.u_n2l_soc.u_jtag_keyboard.u_sys_reset.stages_q'"
lint_off -rule SYNCASYNCNET -file "src/common/rtl/n2a_reset_sync.sv" -match "Signal flopped as both synchronous and async: 'n2l_halt_fixture.u_n2l_soc.u_jtag_keyboard.u_scan_reset.stages_q'"
lint_off -rule SYNCASYNCNET -file "*/src/common/rtl/n2a_reset_sync.sv" -match "Signal flopped as both synchronous and async: 'n2l_halt_fixture.u_n2l_soc.u_jtag_keyboard.u_scan_reset.stages_q'"
lint_off -rule SYNCASYNCNET -file "src/common/rtl/n2a_reset_sync.sv" -match "Signal flopped as both synchronous and async: 'n2l_loader_fixture.u_n2l_soc.u_jtag_keyboard.u_sys_reset.stages_q'"
lint_off -rule SYNCASYNCNET -file "*/src/common/rtl/n2a_reset_sync.sv" -match "Signal flopped as both synchronous and async: 'n2l_loader_fixture.u_n2l_soc.u_jtag_keyboard.u_sys_reset.stages_q'"
lint_off -rule SYNCASYNCNET -file "src/common/rtl/n2a_reset_sync.sv" -match "Signal flopped as both synchronous and async: 'n2l_loader_fixture.u_n2l_soc.u_jtag_keyboard.u_scan_reset.stages_q'"
lint_off -rule SYNCASYNCNET -file "*/src/common/rtl/n2a_reset_sync.sv" -match "Signal flopped as both synchronous and async: 'n2l_loader_fixture.u_n2l_soc.u_jtag_keyboard.u_scan_reset.stages_q'"
lint_off -rule SYNCASYNCNET -file "src/common/rtl/n2a_reset_sync.sv" -match "Signal flopped as both synchronous and async: 'n2l_software_console_fixture.u_fixture.u_n2l_soc.u_jtag_keyboard.u_sys_reset.stages_q'"
lint_off -rule SYNCASYNCNET -file "*/src/common/rtl/n2a_reset_sync.sv" -match "Signal flopped as both synchronous and async: 'n2l_software_console_fixture.u_fixture.u_n2l_soc.u_jtag_keyboard.u_sys_reset.stages_q'"
lint_off -rule SYNCASYNCNET -file "src/common/rtl/n2a_reset_sync.sv" -match "Signal flopped as both synchronous and async: 'n2l_software_console_fixture.u_fixture.u_n2l_soc.u_jtag_keyboard.u_scan_reset.stages_q'"
lint_off -rule SYNCASYNCNET -file "*/src/common/rtl/n2a_reset_sync.sv" -match "Signal flopped as both synchronous and async: 'n2l_software_console_fixture.u_fixture.u_n2l_soc.u_jtag_keyboard.u_scan_reset.stages_q'"
lint_off -rule SYNCASYNCNET -file "src/common/rtl/n2a_reset_sync.sv" -match "Signal flopped as both synchronous and async: 'n2l_rom_shell_fixture.u_fixture.u_n2l_soc.u_jtag_keyboard.u_sys_reset.stages_q'"
lint_off -rule SYNCASYNCNET -file "*/src/common/rtl/n2a_reset_sync.sv" -match "Signal flopped as both synchronous and async: 'n2l_rom_shell_fixture.u_fixture.u_n2l_soc.u_jtag_keyboard.u_sys_reset.stages_q'"
lint_off -rule SYNCASYNCNET -file "src/common/rtl/n2a_reset_sync.sv" -match "Signal flopped as both synchronous and async: 'n2l_rom_shell_fixture.u_fixture.u_n2l_soc.u_jtag_keyboard.u_scan_reset.stages_q'"
lint_off -rule SYNCASYNCNET -file "*/src/common/rtl/n2a_reset_sync.sv" -match "Signal flopped as both synchronous and async: 'n2l_rom_shell_fixture.u_fixture.u_n2l_soc.u_jtag_keyboard.u_scan_reset.stages_q'"
lint_off -rule SYNCASYNCNET -file "src/common/rtl/n2a_reset_sync.sv" -match "Signal flopped as both synchronous and async: 'n2l_g2_composed_fixture.u_platform.u_n2l_soc.u_jtag_keyboard.u_sys_reset.stages_q'"
lint_off -rule SYNCASYNCNET -file "*/src/common/rtl/n2a_reset_sync.sv" -match "Signal flopped as both synchronous and async: 'n2l_g2_composed_fixture.u_platform.u_n2l_soc.u_jtag_keyboard.u_sys_reset.stages_q'"
lint_off -rule SYNCASYNCNET -file "src/common/rtl/n2a_reset_sync.sv" -match "Signal flopped as both synchronous and async: 'n2l_g2_composed_fixture.u_platform.u_n2l_soc.u_jtag_keyboard.u_scan_reset.stages_q'"
lint_off -rule SYNCASYNCNET -file "*/src/common/rtl/n2a_reset_sync.sv" -match "Signal flopped as both synchronous and async: 'n2l_g2_composed_fixture.u_platform.u_n2l_soc.u_jtag_keyboard.u_scan_reset.stages_q'"
lint_off -rule SYNCASYNCNET -file "src/common/rtl/n2a_reset_sync.sv" -match "Signal flopped as both synchronous and async: 'n2l_warm_consumers_fixture.u_loader.u_n2l_soc.u_jtag_keyboard.u_sys_reset.stages_q'"
lint_off -rule SYNCASYNCNET -file "*/src/common/rtl/n2a_reset_sync.sv" -match "Signal flopped as both synchronous and async: 'n2l_warm_consumers_fixture.u_loader.u_n2l_soc.u_jtag_keyboard.u_sys_reset.stages_q'"
lint_off -rule SYNCASYNCNET -file "src/common/rtl/n2a_reset_sync.sv" -match "Signal flopped as both synchronous and async: 'n2l_warm_consumers_fixture.u_loader.u_n2l_soc.u_jtag_keyboard.u_scan_reset.stages_q'"
lint_off -rule SYNCASYNCNET -file "*/src/common/rtl/n2a_reset_sync.sv" -match "Signal flopped as both synchronous and async: 'n2l_warm_consumers_fixture.u_loader.u_n2l_soc.u_jtag_keyboard.u_scan_reset.stages_q'"
lint_off -rule SYNCASYNCNET -file "src/common/rtl/n2a_reset_sync.sv" -match "Signal flopped as both synchronous and async: 'n2l_warm_rom_fixture.u_loader.u_n2l_soc.u_jtag_keyboard.u_sys_reset.stages_q'"
lint_off -rule SYNCASYNCNET -file "*/src/common/rtl/n2a_reset_sync.sv" -match "Signal flopped as both synchronous and async: 'n2l_warm_rom_fixture.u_loader.u_n2l_soc.u_jtag_keyboard.u_sys_reset.stages_q'"
lint_off -rule SYNCASYNCNET -file "src/common/rtl/n2a_reset_sync.sv" -match "Signal flopped as both synchronous and async: 'n2l_warm_rom_fixture.u_loader.u_n2l_soc.u_jtag_keyboard.u_scan_reset.stages_q'"
lint_off -rule SYNCASYNCNET -file "*/src/common/rtl/n2a_reset_sync.sv" -match "Signal flopped as both synchronous and async: 'n2l_warm_rom_fixture.u_loader.u_n2l_soc.u_jtag_keyboard.u_scan_reset.stages_q'"
lint_off -rule SYNCASYNCNET -file "src/common/rtl/n2a_reset_sync.sv" -match "Signal flopped as both synchronous and async: 'n2l_boot_dma_soc_fixture.u_soc.u_jtag_keyboard.u_sys_reset.stages_q'"
lint_off -rule SYNCASYNCNET -file "*/src/common/rtl/n2a_reset_sync.sv" -match "Signal flopped as both synchronous and async: 'n2l_boot_dma_soc_fixture.u_soc.u_jtag_keyboard.u_sys_reset.stages_q'"
lint_off -rule SYNCASYNCNET -file "src/common/rtl/n2a_reset_sync.sv" -match "Signal flopped as both synchronous and async: 'n2l_boot_dma_soc_fixture.u_soc.u_jtag_keyboard.u_scan_reset.stages_q'"
lint_off -rule SYNCASYNCNET -file "*/src/common/rtl/n2a_reset_sync.sv" -match "Signal flopped as both synchronous and async: 'n2l_boot_dma_soc_fixture.u_soc.u_jtag_keyboard.u_scan_reset.stages_q'"
lint_off -rule SYNCASYNCNET -file "src/common/rtl/n2a_reset_sync.sv" -match "Signal flopped as both synchronous and async: 'n2l_boot_dma_rom_fixture.u_fixture.u_soc.u_jtag_keyboard.u_sys_reset.stages_q'"
lint_off -rule SYNCASYNCNET -file "*/src/common/rtl/n2a_reset_sync.sv" -match "Signal flopped as both synchronous and async: 'n2l_boot_dma_rom_fixture.u_fixture.u_soc.u_jtag_keyboard.u_sys_reset.stages_q'"
lint_off -rule SYNCASYNCNET -file "src/common/rtl/n2a_reset_sync.sv" -match "Signal flopped as both synchronous and async: 'n2l_boot_dma_rom_fixture.u_fixture.u_soc.u_jtag_keyboard.u_scan_reset.stages_q'"
lint_off -rule SYNCASYNCNET -file "*/src/common/rtl/n2a_reset_sync.sv" -match "Signal flopped as both synchronous and async: 'n2l_boot_dma_rom_fixture.u_fixture.u_soc.u_jtag_keyboard.u_scan_reset.stages_q'"
lint_off -rule SYNCASYNCNET -file "src/common/rtl/n2a_reset_sync.sv" -match "Signal flopped as both synchronous and async: 'n2l_boot_dma_pin_rom_fixture.u_fixture.u_soc.u_jtag_keyboard.u_sys_reset.stages_q'"
lint_off -rule SYNCASYNCNET -file "*/src/common/rtl/n2a_reset_sync.sv" -match "Signal flopped as both synchronous and async: 'n2l_boot_dma_pin_rom_fixture.u_fixture.u_soc.u_jtag_keyboard.u_sys_reset.stages_q'"
lint_off -rule SYNCASYNCNET -file "src/common/rtl/n2a_reset_sync.sv" -match "Signal flopped as both synchronous and async: 'n2l_boot_dma_pin_rom_fixture.u_fixture.u_soc.u_jtag_keyboard.u_scan_reset.stages_q'"
lint_off -rule SYNCASYNCNET -file "*/src/common/rtl/n2a_reset_sync.sv" -match "Signal flopped as both synchronous and async: 'n2l_boot_dma_pin_rom_fixture.u_fixture.u_soc.u_jtag_keyboard.u_scan_reset.stages_q'"
lint_off -rule SYNCASYNCNET -file "src/common/rtl/n2a_reset_sync.sv" -match "Signal flopped as both synchronous and async: 'n2l_boot_dma_rom_uart_fixture.u_soc.u_jtag_keyboard.u_sys_reset.stages_q'"
lint_off -rule SYNCASYNCNET -file "*/src/common/rtl/n2a_reset_sync.sv" -match "Signal flopped as both synchronous and async: 'n2l_boot_dma_rom_uart_fixture.u_soc.u_jtag_keyboard.u_sys_reset.stages_q'"
lint_off -rule SYNCASYNCNET -file "src/common/rtl/n2a_reset_sync.sv" -match "Signal flopped as both synchronous and async: 'n2l_boot_dma_rom_uart_fixture.u_soc.u_jtag_keyboard.u_scan_reset.stages_q'"
lint_off -rule SYNCASYNCNET -file "*/src/common/rtl/n2a_reset_sync.sv" -match "Signal flopped as both synchronous and async: 'n2l_boot_dma_rom_uart_fixture.u_soc.u_jtag_keyboard.u_scan_reset.stages_q'"

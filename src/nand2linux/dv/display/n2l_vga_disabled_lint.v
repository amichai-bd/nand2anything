// Structural SCANOUT_ENABLE=0 only; n2l_vga_structural_disabled target only.
// Owner: platform/DV.md, structural-disabled exact-message disposition.
// Nine signals lose their scanout consumer in this elaboration. Registers,
// both RAM bus ports and all assertions remain live. No enabled-top waiver.
// Validity requires exact source hashes and strict283-subject inventory.
`verilator_config
lint_off -rule UNUSEDSIGNAL -file "src/nand2linux/rtl/other/n2l_vga.sv" -match "*Signal is not used: 'scanout_enable'*"
lint_off -rule UNUSEDSIGNAL -file "*/src/nand2linux/rtl/other/n2l_vga.sv" -match "*Signal is not used: 'scanout_enable'*"
lint_off -rule UNUSEDSIGNAL -file "src/nand2linux/rtl/other/n2l_vga.sv" -match "*Signal is not used: 'text_char_code'*"
lint_off -rule UNUSEDSIGNAL -file "*/src/nand2linux/rtl/other/n2l_vga.sv" -match "*Signal is not used: 'text_char_code'*"
lint_off -rule UNUSEDSIGNAL -file "src/nand2linux/rtl/other/n2l_vga.sv" -match "*Signal is not used: 'font_row'*"
lint_off -rule UNUSEDSIGNAL -file "*/src/nand2linux/rtl/other/n2l_vga.sv" -match "*Signal is not used: 'font_row'*"
lint_off -rule UNUSEDSIGNAL -file "src/nand2linux/rtl/other/n2l_vga.sv" -match "*Signal is not used: 'pix_rst'*"
lint_off -rule UNUSEDSIGNAL -file "*/src/nand2linux/rtl/other/n2l_vga.sv" -match "*Signal is not used: 'pix_rst'*"
lint_off -rule UNUSEDSIGNAL -file "src/nand2linux/rtl/other/n2l_vga.sv" -match "*Signal is not used: 'pixel_x'*"
lint_off -rule UNUSEDSIGNAL -file "*/src/nand2linux/rtl/other/n2l_vga.sv" -match "*Signal is not used: 'pixel_x'*"
lint_off -rule UNUSEDSIGNAL -file "src/nand2linux/rtl/other/n2l_vga.sv" -match "*Signal is not used: 'pixel_y'*"
lint_off -rule UNUSEDSIGNAL -file "*/src/nand2linux/rtl/other/n2l_vga.sv" -match "*Signal is not used: 'pixel_y'*"
lint_off -rule UNUSEDSIGNAL -file "src/nand2linux/rtl/other/n2l_vga.sv" -match "*Signal is not used: 'raw_hsync'*"
lint_off -rule UNUSEDSIGNAL -file "*/src/nand2linux/rtl/other/n2l_vga.sv" -match "*Signal is not used: 'raw_hsync'*"
lint_off -rule UNUSEDSIGNAL -file "src/nand2linux/rtl/other/n2l_vga.sv" -match "*Signal is not used: 'raw_vsync'*"
lint_off -rule UNUSEDSIGNAL -file "*/src/nand2linux/rtl/other/n2l_vga.sv" -match "*Signal is not used: 'raw_vsync'*"
lint_off -rule UNUSEDSIGNAL -file "src/nand2linux/rtl/other/n2l_vga.sv" -match "*Signal is not used: 'raw_status'*"
lint_off -rule UNUSEDSIGNAL -file "*/src/nand2linux/rtl/other/n2l_vga.sv" -match "*Signal is not used: 'raw_status'*"

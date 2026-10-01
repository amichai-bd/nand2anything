################################################################################
#
# Linux kernel extension: the nand2linux VGA text-console driver
#
################################################################################

LINUX_EXTENSIONS += n2l-vga-console

define N2L_VGA_CONSOLE_PREPARE_KERNEL
	$(N2L_VGA_CONSOLE_DIR)/prepare-kernel-tree.sh --linux-dir=$(@D)
endef

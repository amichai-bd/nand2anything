################################################################################
#
# Linux kernel extension: the nand2linux receive-only PS/2 keyboard (issue #74)
#
################################################################################

LINUX_EXTENSIONS += n2l-ps2-kbd

define N2L_PS2_KBD_PREPARE_KERNEL
	$(N2L_PS2_KBD_DIR)/prepare-kernel-tree.sh --linux-dir=$(@D)
endef

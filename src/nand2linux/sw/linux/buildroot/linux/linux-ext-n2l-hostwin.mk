################################################################################
#
# Linux kernel extension: the nand2linux host window mailbox (issue #162)
#
################################################################################

LINUX_EXTENSIONS += n2l-hostwin

define N2L_HOSTWIN_PREPARE_KERNEL
	$(N2L_HOSTWIN_DIR)/prepare-kernel-tree.sh --linux-dir=$(@D)
endef

################################################################################
#
# n2l-vga-console: the nand2linux VGA text-console driver sources (issue #74)
#
# A local-site package holding the driver (src/n2l_vga_con.c), its Kconfig
# fragment, and the prepare-kernel-tree.sh the linux extension
# linux/linux-ext-n2l-vga-console.mk runs before the kernel is patched. Nothing
# is built or installed here: the driver is compiled into the kernel Image
# (CONFIG_MODULES is off). Contract: wiki/src/sw/linux-text-console.md.
#
################################################################################

N2L_VGA_CONSOLE_VERSION = 1.0
N2L_VGA_CONSOLE_SITE = $(BR2_EXTERNAL_NAND2LINUX_PATH)/package/n2l-vga-console/src
N2L_VGA_CONSOLE_SITE_METHOD = local
N2L_VGA_CONSOLE_LICENSE = GPL-2.0
N2L_VGA_CONSOLE_INSTALL_TARGET = NO

$(eval $(generic-package))

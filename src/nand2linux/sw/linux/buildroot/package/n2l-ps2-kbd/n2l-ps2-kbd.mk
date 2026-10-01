################################################################################
#
# n2l-ps2-kbd: the nand2linux receive-only PS/2 keyboard driver sources (#74)
#
# A local-site package holding the driver (src/n2l_ps2_kbd.c), its Kconfig
# fragment, its device-tree binding and the prepare-kernel-tree.sh the linux
# extension linux/linux-ext-n2l-ps2-kbd.mk runs before the kernel is patched.
# Nothing is built or installed here: the driver is compiled into the kernel
# Image (CONFIG_MODULES is off). Contract: wiki/src/nand2linux/input/HAS.md.
#
################################################################################

N2L_PS2_KBD_VERSION = 1.0
N2L_PS2_KBD_SITE = $(BR2_EXTERNAL_NAND2LINUX_PATH)/package/n2l-ps2-kbd/src
N2L_PS2_KBD_SITE_METHOD = local
N2L_PS2_KBD_LICENSE = GPL-2.0
N2L_PS2_KBD_INSTALL_TARGET = NO

$(eval $(generic-package))

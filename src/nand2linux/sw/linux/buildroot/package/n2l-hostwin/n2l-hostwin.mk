################################################################################
#
# n2l-hostwin: the nand2linux host window mailbox driver sources (#162)
#
# A local-site package holding the driver (src/n2l_hostwin.c), its Kconfig
# fragment, its device-tree bindings and the prepare-kernel-tree.sh the linux
# extension linux/linux-ext-n2l-hostwin.mk runs before the kernel is patched.
# Nothing is built or installed here: the driver is compiled into the kernel
# Image (CONFIG_MODULES is off). Contract: wiki/src/nand2linux/hostbridge/LINUX.md.
#
################################################################################

N2L_HOSTWIN_VERSION = 1.0
N2L_HOSTWIN_SITE = $(BR2_EXTERNAL_NAND2LINUX_PATH)/package/n2l-hostwin/src
N2L_HOSTWIN_SITE_METHOD = local
N2L_HOSTWIN_LICENSE = GPL-2.0
N2L_HOSTWIN_INSTALL_TARGET = NO

$(eval $(generic-package))

# nand2linux BR2_EXTERNAL tree (issue #47; packages since #74). Every
# package/<name>/<name>.mk is picked up here; the kernel extensions live in
# linux/ (Config.ext.in, linux-ext-*.mk) and are included by Buildroot's
# linux.mk. Contract: wiki/src/sw/linux/br2-external.md, wiki/src/sw/linux/buildroot.md.
include $(sort $(wildcard $(BR2_EXTERNAL_NAND2LINUX_PATH)/package/*/*.mk))

################################################################################
#
# n2l-hostd: the host drop daemon from the repository sources (issue #162).
# The build tool stages the exact sources into N2L_HOSTD_SOURCE
# (linux_software.py stage_hostd_sources, list in n2l_hostd_build.py) and passes
# that directory on the make command line; N2L_HOSTD_CFLAGS equals that module's
# FLAGS and the source order its SOURCES (test-enforced). Unlike n2l-relay there
# is no host-side qualified build to match byte for byte, so Buildroot strips
# the binary normally.
#
################################################################################

N2L_HOSTD_VERSION = 1.0
N2L_HOSTD_SITE = $(N2L_HOSTD_SOURCE)
N2L_HOSTD_SITE_METHOD = local

ifeq ($(BR2_PACKAGE_N2L_HOSTD),y)
ifeq ($(N2L_HOSTD_SOURCE),)
$(error N2L_HOSTD_SOURCE=<staged hostd source directory> is required; linux_software.py build stages it)
endif
endif

N2L_HOSTD_SOURCES = \
	src/nand2linux/sw/hostd/hostd.c \
	src/nand2linux/sw/hostd/mailbox.c \
	src/nand2linux/sw/hostd/readiness.c \
	src/nand2linux/sw/hostd/inbox_check.c \
	src/nand2linux/sw/workbench/sha256.c \
	src/nand2linux/sw/workbench/digest.c \
	src/nand2linux/sw/workbench/service.c \
	src/nand2linux/sw/workbench/worker_files.c \
	src/nand2linux/sw/workbench/child_reaper.c \
	src/nand2linux/sw/workbench/wire_adapter.c \
	src/nand2linux/sw/workbench/child_adapter.c

N2L_HOSTD_CFLAGS = -march=rv32ima_zicsr_zifencei -mabi=ilp32 -std=c11 -Os -static -fno-pie -no-pie -mno-relax -Wl,--no-relax,--build-id=none,-z,noexecstack -Wall -Wextra -Werror -D_GNU_SOURCE -DN2L_MAILBOX_BLOCK

define N2L_HOSTD_BUILD_CMDS
	cd $(@D) && LC_ALL=C SOURCE_DATE_EPOCH=0 $(TARGET_CC) $(N2L_HOSTD_CFLAGS) \
		-I$(@D)/src/nand2linux/sw/workbench -I$(@D)/headers \
		$(addprefix $(@D)/,$(N2L_HOSTD_SOURCES)) -o $(@D)/n2l-hostd
endef

define N2L_HOSTD_INSTALL_TARGET_CMDS
	$(INSTALL) -D -m 0755 $(@D)/n2l-hostd $(TARGET_DIR)/usr/bin/n2l-hostd
endef

$(eval $(generic-package))

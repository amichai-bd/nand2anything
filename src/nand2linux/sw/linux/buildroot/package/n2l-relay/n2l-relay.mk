################################################################################
#
# n2l-relay: the console relay from the repository sources (issue #160).
# The build tool stages the exact sources and generated headers into
# N2L_RELAY_SOURCE (linux_software.py stage_relay_sources) and passes that
# directory on the make command line; the argv below equals the console's
# host-side relay build (n2l_console_relay.FLAGS/SOURCES, test-enforced), so
# the installed bytes are identical to the qualified host build. The binary is
# stripped with --strip-debug only (BR2_STRIP_EXCLUDE_FILES keeps Buildroot
# from stripping it further).
#
################################################################################

N2L_RELAY_VERSION = 1.0
N2L_RELAY_SITE = $(N2L_RELAY_SOURCE)
N2L_RELAY_SITE_METHOD = local

ifeq ($(BR2_PACKAGE_N2L_RELAY),y)
ifeq ($(N2L_RELAY_SOURCE),)
$(error N2L_RELAY_SOURCE=<staged relay source directory> is required; linux_software.py build stages it)
endif
endif

N2L_RELAY_SOURCES = \
	src/nand2linux/sw/live/relay.c \
	src/nand2linux/sw/workbench/service.c \
	src/nand2linux/sw/workbench/child_reaper.c \
	src/nand2linux/sw/workbench/worker_files.c \
	src/nand2linux/sw/workbench/sha256.c \
	src/nand2linux/sw/workbench/wire_adapter.c \
	src/nand2linux/sw/workbench/child_adapter.c \
	src/nand2linux/sw/linux/buildroot/package/n2l-console/src/input.c

N2L_RELAY_CFLAGS = -march=rv32ima_zicsr_zifencei -mabi=ilp32 -std=c11 -Os -static -fno-pie -no-pie -mno-relax -Wl,--no-relax,--build-id=none,-z,noexecstack -Wall -Wextra -Werror -D_GNU_SOURCE -DN2L_LIVE_RV32 -DN2L_LIVE_WORKBENCH -DN2L_LIVE_LOCAL_INPUT

define N2L_RELAY_BUILD_CMDS
	cd $(@D) && LC_ALL=C SOURCE_DATE_EPOCH=0 $(TARGET_CC) $(N2L_RELAY_CFLAGS) \
		-I$(@D)/headers -I$(@D)/src/nand2linux/sw/workbench \
		$(addprefix $(@D)/,$(N2L_RELAY_SOURCES)) -o $(@D)/n2l-relay.elf
	$(TARGET_STRIP) --strip-debug -o $(@D)/n2l-relay $(@D)/n2l-relay.elf
endef

define N2L_RELAY_INSTALL_TARGET_CMDS
	$(INSTALL) -D -m 0755 $(@D)/n2l-relay $(TARGET_DIR)/usr/bin/n2l-relay
endef

$(eval $(generic-package))

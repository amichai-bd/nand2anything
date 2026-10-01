N2L_CONSOLE_VERSION = 1.0
N2L_CONSOLE_SITE = $(BR2_EXTERNAL_NAND2LINUX_PATH)/package/n2l-console/src
N2L_CONSOLE_SITE_METHOD = local

define N2L_CONSOLE_BUILD_CMDS
	$(TARGET_CC) $(TARGET_CFLAGS) -std=c11 -Wall -Wextra -Werror \
		$(@D)/console.c $(@D)/input.c $(TARGET_LDFLAGS) -o $(@D)/n2l-console
endef

define N2L_CONSOLE_INSTALL_TARGET_CMDS
	$(INSTALL) -D -m 0755 $(@D)/n2l-console $(TARGET_DIR)/usr/bin/n2l-console
endef

$(eval $(generic-package))

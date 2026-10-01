#!/bin/sh
# nand2linux host window mailbox (issue #162): drop the driver, its Kconfig
# fragment and its device-tree bindings into the Linux tree before Buildroot
# patches and configures it (LINUX_PRE_PATCH_HOOKS of the n2l-hostwin kernel
# extension). Idempotent.
set -eu
linux_dir=
for arg in "$@"; do
    case "$arg" in
        --linux-dir=*) linux_dir="${arg#--linux-dir=}" ;;
        *) echo "usage: $0 --linux-dir=<kernel source>" >&2; exit 2 ;;
    esac
done
[ -n "$linux_dir" ] || { echo "usage: $0 --linux-dir=<kernel source>" >&2; exit 2; }
here=$(cd "$(dirname "$0")" && pwd)
misc_dir="$linux_dir/drivers/misc"
binding_dir="$linux_dir/Documentation/devicetree/bindings/misc"
[ -f "$misc_dir/Kconfig" ] && [ -f "$misc_dir/Makefile" ] || {
    echo "$misc_dir is not a Linux misc driver directory" >&2; exit 1; }
cp "$here/n2l_hostwin_uapi.h" "$misc_dir/n2l_hostwin_uapi.h"
cp "$here/n2l_hostwin.c" "$misc_dir/n2l_hostwin.c"
cp "$here/Kconfig.n2l" "$misc_dir/Kconfig.n2l"
if [ -d "$binding_dir" ]; then
    cp "$here/nand2linux,host-mailbox.yaml" "$binding_dir/nand2linux,host-mailbox.yaml"
    cp "$here/nand2linux,hostwin.yaml" "$binding_dir/nand2linux,hostwin.yaml"
fi
grep -q 'CONFIG_N2L_HOSTWIN' "$misc_dir/Makefile" ||
    echo 'obj-$(CONFIG_N2L_HOSTWIN)	+= n2l_hostwin.o' >> "$misc_dir/Makefile"
# The misc menu ends with the file's last line, "endmenu".
grep -q 'Kconfig.n2l' "$misc_dir/Kconfig" ||
    sed -i '$ s|^endmenu$|source "drivers/misc/Kconfig.n2l"\n\nendmenu|' "$misc_dir/Kconfig"
grep -q 'Kconfig.n2l' "$misc_dir/Kconfig"
echo "n2l-hostwin: driver added to $misc_dir"

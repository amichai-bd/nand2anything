#!/bin/sh
# nand2linux VGA text console (issue #74): drop the driver into the Linux
# tree before Buildroot patches and configures it (LINUX_PRE_PATCH_HOOKS of the
# n2l-vga-console kernel extension). Idempotent.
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
console_dir="$linux_dir/drivers/video/console"
[ -f "$console_dir/Kconfig" ] && [ -f "$console_dir/Makefile" ] || {
    echo "$console_dir is not a Linux console driver directory" >&2; exit 1; }
cp "$here/n2l_vga_con.c" "$console_dir/n2l_vga_con.c"
cp "$here/Kconfig.n2l" "$console_dir/Kconfig.n2l"
grep -q 'CONFIG_N2L_VGA_CONSOLE' "$console_dir/Makefile" ||
    echo 'obj-$(CONFIG_N2L_VGA_CONSOLE)    += n2l_vga_con.o' >> "$console_dir/Makefile"
grep -q 'Kconfig.n2l' "$console_dir/Kconfig" ||
    sed -i 's|^endmenu$|source "drivers/video/console/Kconfig.n2l"\n\nendmenu|' "$console_dir/Kconfig"
grep -q 'Kconfig.n2l' "$console_dir/Kconfig"
echo "n2l-vga-console: driver added to $console_dir"

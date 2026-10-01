#!/bin/sh
# nand2linux receive-only PS/2 keyboard (issue #74): drop the driver, its
# Kconfig fragment and its device-tree binding into the Linux tree before
# Buildroot patches and configures it (LINUX_PRE_PATCH_HOOKS of the
# n2l-ps2-kbd kernel extension). Idempotent.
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
kbd_dir="$linux_dir/drivers/input/keyboard"
binding_dir="$linux_dir/Documentation/devicetree/bindings/input"
[ -f "$kbd_dir/Kconfig" ] && [ -f "$kbd_dir/Makefile" ] || {
    echo "$kbd_dir is not a Linux keyboard driver directory" >&2; exit 1; }
cp "$here/n2l_ps2_kbd.c" "$kbd_dir/n2l_ps2_kbd.c"
cp "$here/Kconfig.n2l" "$kbd_dir/Kconfig.n2l"
[ -d "$binding_dir" ] && cp "$here/nand2linux,ps2-rx.yaml" "$binding_dir/nand2linux,ps2-rx.yaml"
grep -q 'CONFIG_KEYBOARD_N2L_PS2' "$kbd_dir/Makefile" ||
    echo 'obj-$(CONFIG_KEYBOARD_N2L_PS2)    += n2l_ps2_kbd.o' >> "$kbd_dir/Makefile"
grep -q 'Kconfig.n2l' "$kbd_dir/Kconfig" ||
    sed -i 's|^endif$|source "drivers/input/keyboard/Kconfig.n2l"\n\nendif|' "$kbd_dir/Kconfig"
grep -q 'Kconfig.n2l' "$kbd_dir/Kconfig"
echo "n2l-ps2-kbd: driver added to $kbd_dir"

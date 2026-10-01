/* nand2linux bring-up monitor placement (issue #171): one image in the
 * machine-mode firmware window (memory_map.yaml regions.firmware, base
 * 0x80200000). The loadable image (.text and .rodata) lives in the first
 * 64 KiB (the size budget, enforced by the region length); .bss and the
 * stack follow in the next 64 KiB. Like the boot loader, the monitor has no
 * initialised data, so the binary is exactly the TEXT region contents and
 * nothing is loaded outside it. Nothing here touches the kernel, dtb,
 * payload_data, bootrom or n2l_data windows. The build tool checks the ELF
 * against the pinned map (n2l_monitor_build). */
OUTPUT_ARCH(riscv)
ENTRY(_start)
MEMORY
{
    TEXT (rx) : ORIGIN = 0x80200000, LENGTH = 0x00010000
    DATA (rw) : ORIGIN = 0x80210000, LENGTH = 0x00010000
}
SECTIONS
{
    .text : ALIGN(4) {
        KEEP(*(.text.start))
        *(.text*)
        . = ALIGN(4);
    } > TEXT
    .rodata : ALIGN(4) {
        *(.rodata*)
        *(.srodata*)
        . = ALIGN(4);
    } > TEXT
    __image_end = .;
    .data : ALIGN(4) {
        *(.data*)
        *(.sdata*)
    } > DATA
    .bss (NOLOAD) : ALIGN(4) {
        __bss_start = .;
        *(.bss*)
        *(.sbss*)
        *(COMMON)
        . = ALIGN(4);
        __bss_end = .;
    } > DATA
    __stack_size = 0x2000;
    __stack_top = ORIGIN(DATA) + LENGTH(DATA);
    __stack_bottom = __stack_top - __stack_size;
    ASSERT(_start == ORIGIN(TEXT), "monitor: _start must sit at the firmware window base")
    ASSERT(SIZEOF(.data) == 0, "monitor: no initialised data (the binary is the TEXT region only)")
    ASSERT(__bss_end <= __stack_bottom, "monitor: .bss overlaps the stack")
    /DISCARD/ : { *(.comment) *(.note*) *(.riscv.attributes) *(.eh_frame*) }
}

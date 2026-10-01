OUTPUT_ARCH(riscv)
ENTRY(_start)
signature = 0x300;
SECTIONS {
    . = 0;
    .text : { *(.text.start) *(.text .text.*) }
    .rodata : { *(.rodata .rodata.*) }
    .data : { *(.data .data.*) }
    .bss : { *(.bss .bss.*) *(COMMON) }
    ASSERT(. <= 0x300, "checkpoint overlaps signature")
    ASSERT(SIZEOF(.data) == 0 && SIZEOF(.bss) == 0,
           "checkpoint startup does not initialize data/bss")
}

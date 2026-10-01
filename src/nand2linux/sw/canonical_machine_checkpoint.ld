OUTPUT_ARCH(riscv)
ENTRY(_start)
/* Same 1 KiB checkpoint map, relocated into canonical SDRAM. */
checkpoint_base = 0x80000000;
signature = checkpoint_base + 0x300;
checkpoint_stack = checkpoint_base + 0x400;
SECTIONS {
    . = checkpoint_base;
    .text : { *(.text.start) *(.text .text.*) }
    .rodata : { *(.rodata .rodata.*) }
    .data : { *(.data .data.*) }
    .bss : { *(.bss .bss.*) *(COMMON) }
    ASSERT(. <= signature, "checkpoint overlaps signature")
    ASSERT(SIZEOF(.data) == 0 && SIZEOF(.bss) == 0,
           "checkpoint startup does not initialize data/bss")
}

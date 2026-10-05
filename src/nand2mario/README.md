# nand2mario (`n2m`)

Game Boy-compatible RTL, Python DV, original software/assets, and integration
specific to nand2mario belong here. Reuse common UART, VGA, memory, package,
macro, and board infrastructure. The default system clock is 25 MHz.

The LR35902 CPU lives in `rtl/core/n2m_cpu.sv` with focused control, execute,
bus, retirement and STOP-policy blocks. It reuses the accepted timebase and
ALU. Its [architecture and verification](../../wiki/src/nand2mario/core/HAS.md)
cover the compact bus/retirement interfaces and 25 MHz clock enables.

Original smoke software is in `sw/cpu/` (CPU smoke) and `sw/system/` (memory
map smoke); the self-contained local
[assembler/linker commands](../../wiki/tools/n2m-sw/SPEC.md) use no sibling
checkout, commercial ROM or external oracle.

`rtl/core/n2m_interfaces_pkg.sv` publishes the system-domain CPU bus and retirement
records. `rtl/memory/` holds the Game Boy memory map (`n2m_memory_pkg.sv`,
`n2m_memory_decode.sv`, `n2m_memory.sv`) and the project-owned byte-enabled
dual-port RAM it stores in. `rtl/system/n2m_system.sv` is the single growing
full-system simulation top (timebase, CPU and memory today). The
[memory](../../wiki/src/nand2mario/memory/HAS.md) and
[system](../../wiki/src/nand2mario/system/HAS.md) specifications own their
behavior; `dv/memory/` and `dv/system/` hold the Python models and tests.

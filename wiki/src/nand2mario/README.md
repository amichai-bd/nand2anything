# nand2mario specifications

nand2mario is the 25 MHz, 1989 Game Boy/LR35902-compatible system path, not
RISC-V, with no CPU caches or OS. Its destination is original Game Boy gameplay
on our FPGA, SDRAM control, game switching, UART and VGA, not a second compiler/OS
project. The local assembler/tools retain their verification-program scope and
attribution. The [showcase](../../showcase/README.md#replacement-ownership) entry is
pending; core/RAM tests do not establish physical gameplay.
The [project comparison](../../project/architecture.md) distinguishes
its target architecture from delivered checkpoints. The
[source lineage](source-lineage.md) pins the reference source evidence,
license/action boundary, destinations, and dependencies.

Current architecture indexes:

- [Core HAS](core/HAS.md) and [Core MAS](core/MAS.md) define the CPU-facing
  behavior and initial decomposition.
- [Memory HAS](memory/HAS.md), [Memory MAS](memory/MAS.md), and [Memory DV](memory/DV.md)
  define the project-local dual-port, byte-enabled, optional dual-clock RAM.
- [System HAS](system/HAS.md) and [System MAS](system/MAS.md) define the target
  composed behavior, integration boundaries, and verification tiers.

Implemented RTL is the core (`rtl/core/`) and the dual-port RAM
(`rtl/memory/`). Each further subsystem gets its own HAS, MAS, and DV plan
with its implementation. Those documents own behavior; the source lineage owns
reference lineage and reuse action.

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
  define the Game Boy system memory map (regions, echo, open-bus defaults, IE,
  the peripheral port and the ROM load port) and the project-local dual-port,
  byte-enabled, optional dual-clock RAM beneath it.
- [System HAS](system/HAS.md), [System MAS](system/MAS.md) and
  [System DV](system/DV.md) define the target composed behavior, integration
  boundaries, verification tiers, and the first `n2m_system` composition.

Implemented RTL is the core (`rtl/core/`), the memory map and dual-port RAM
(`rtl/memory/`), and the first system top (`rtl/system/`: timebase, CPU and
memory). Each further subsystem gets its own HAS, MAS, and DV plan with its
implementation. Those documents own behavior; the source lineage owns
reference lineage and reuse action.

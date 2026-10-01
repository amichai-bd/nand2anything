# Selected owner-authored Linux baseline software adaptation

The owner explicitly authorized reuse of their owner-authored Linux baseline RTL/software in issue
#61. This is a specific permission for owner-authored material, not a grant
for third-party content or a newly inferred repository-wide license.

- Source repository: owner-archive:nand2linux
- Revision: `fb305a98086278c93b0d63788f27323d4dbf1bb9`
- Source: `src/sw/include/frog/csr.h`
- Original whole-file SHA-256: `6e7c1b763a4318a216001952981e8519c0b1f317754d65d46ca8a94c0c6366fd`
- Destination: [csr.h](csr.h)
- Adaptation: retain only seven CSR access macros with their memory clobbers;
  rename the prefix/guard and omit privilege constants, broad runtime and trap
  API. Preserve the source comments accompanying the selected macros.
- The source file has no copyright, SPDX, or license notice. No third-party
  code, Mafia RTL, RISC-V manual content, or legacy DV is copied here.
- Verification: `n2l_canonical_compiled_checkpoint` compiles and executes the macros with
  arithmetic and an exception/return, checked through public retirement ports.

The owned startup, linker layout, and machine checkpoint are local code.

# Terminal demos (issue #109): original code

- Destination: [demos/donut.c](demos/donut.c), [demos/matrix.c](demos/matrix.c),
  [demos/README.md](demos/README.md).
- Authorship: written for this repository by its author. `donut.c`'s rendering
  approach follows the widely published ASCII-torus technique (parametric
  torus, perspective projection with a 1/depth buffer, luminance from the
  surface normal against a fixed light, a character ramp); its constants, ramp,
  identifiers, fixed-point arithmetic and code are this repository's own. No
  code was copied from any published torus or "Matrix rain" program, and no
  third-party license applies. `matrix.c`'s drop/trail model and xorshift
  generator are likewise original code over textbook techniques.
- Verification: `src.nand2linux.tools.tests.test_terminal_demos` (host compiler,
  frame contract, determinism). The RV32 build and the physical run are separate
  root-scheduled gates recorded in the issue's MR.

# Playable terminal demos and Aquarium catalog source

- Destinations: [demos/snake.c](demos/snake.c),
  [demos/tetris.c](demos/tetris.c),
  [demos/ascii_aquarium.c](demos/ascii_aquarium.c).
- Snake and Tetris are original implementations authored for this repository
  by the demo implementer crewmate. They use textbook grid movement,
  collision, four-cell shapes, row compaction and xorshift32 techniques;
  no external game source, artwork, assets or libraries were copied.
  Each source contains its own small terminal/pacing helpers because the
  console snapshots and compiles exactly one source file.
- Aquarium is a byte-identical distribution copy of the existing original
  repository source [dropbox/ascii_aquarium.c](dropbox/ascii_aquarium.c).
  That Dropbox file remains the sole owning source; update it and refresh the
  catalog copy together. Keeping both regular-file paths preserves existing
  Dropbox consumers and standalone catalog snapshots; symlinks are refused by
  those workflows. The equality test prevents independent implementations.
- Verification: `src.nand2linux.tools.tests.test_playable_demos` checks strict
  host compilation, bounded deterministic rendering, actual PTY gameplay,
  terminal restoration, directed game rules and the Aquarium copy. RV32 and
  physical acceptance remain separate firstmate integration gates.

# CPU benchmark (CPU-BENCH-01): original code

[demos/cpu_benchmark.c](demos/cpu_benchmark.c) and its focused verification are
original repository code authored by the implementer crewmate. They use short
RV32 instruction sequences and deterministic arithmetic/memory patterns; no
external benchmark implementation, assets or tables were copied. The owning
[contract](../../../wiki/src/nand2linux/cpu-benchmark.md) distinguishes native
functional checks, target compiler qualification and firstmate physical evidence.

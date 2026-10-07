---
name: rtl-coder
description: Implement or modify synthesizable SystemVerilog in nand2anything with explicit interfaces, common-component reuse, 25 MHz targets, Verilator compatibility, assertions, specifications, and tests.
---

# RTL coder

Follow the canonical [RTL BKM](../../../wiki/bkm/bkm_rtl.md); this skill adds
the repeatable implementation procedure and does not redefine RTL style.

Before editing, read the owning architecture/module specification and identify
all instantiations, interfaces, clocks, resets, and verification consumers.
Search `src/common/` before creating project-local packages, macros, UART, VGA,
memory, or clock/reset logic. If no owning spec exists, add the minimum current
behavior spec in the same issue.

Place Linux/Doom product RTL in `src/<project>/rtl/{core,ls,other}/`,
including board modules, with `n2l_`/`n2d_` names; the project layout page owns
the exact file map. Other projects retain `rtl/<block>/`.
Common RTL lives in `src/common/rtl/`; simulation-only compositions live in
`src/<project>/dv/<block>/` (also for common). Keep
`wiki/src/<project>/<block>/` specification locations unchanged.

Target the default 25 MHz system clock. Use explicit widths and signedness,
synthesizable constructs, deterministic reset behavior, and small modules.
Document timing and protocol intent. Add assertions for local invariants where
they improve failure localization.

Write registers as blocking next-state logic plus one canonical macro per
register from `src/common/rtl/macros.vh`; never write `always_ff`, a raw
nonblocking assignment, `wire`/`reg`, a module-local `function`/`task`, a raw
`initial`, a raw `assert`, or `` `ifdef SYNTHESIS`` in product RTL. Pick the
assertion form from `src/common/rtl/assertion_macros.vh` that keeps the
original inclusion, sampling class, and severity (the BKM table maps each
original shape); use `N2A_ASSERT_PARAM` for parameter checks. When converting
existing sequential code, reproduce reset priority, enable, pulse, and
old-value semantics exactly and prove it with the block's focused test, not by
token comparison. Memory arrays keep one `N2A_MEM_*` port process per port;
never copy a whole memory as a next-state array. Move reusable pure helpers
into the project package with explicit parameters. Declare every new
`typedef` and every constant shared by more than one module in the project or
subsystem package, never in a module ([RTL BKM](../../../wiki/bkm/bkm_rtl.md#types-and-shared-constants-live-in-packages)).

Run the fast style gate on every touched project before compiling:

```sh
python3 tools/style/rtl_style.py check --project <project>
```

Compile and test with Verilator. Do not introduce Questa-only constructs or a
Quartus simulation dependency. Exercise focused behavior and boundary/error
cases, then update the DV plan and interface docs.

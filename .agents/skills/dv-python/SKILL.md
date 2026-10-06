---
name: dv-python
description: Create Python-based verification for nand2anything Verilator RTL, including deterministic tests, reference models, scoreboards, common-block tests, and regression entries.
---

# Python DV

Follow the canonical [DV BKM](../../../wiki/bkm/bkm_dv.md); this skill adds the
repeatable test-development procedure and does not redefine DV policy.

Place project models, tests, fixtures, and simulation-only HDL in
`src/<project>/dv/<block>/`, including `dv/fpga/` for board tests. Project
host helpers and their unit tests belong in project `tools/`; target facts
belong in project `cfg/`. Preserve common block-local DV layout.

Derive checks from the owning specification, not from RTL implementation.
Separate stimulus, reference behavior, observation, and checking enough that a
shared mistake is visible. Prefer fast directed tests before random or composed
regressions. Common blocks receive project-neutral tests plus integration tests
in each materially different consumer.

Tests are deterministic by default, print and accept seeds when randomized,
have bounded timeouts, fail with useful context, and return nonzero on failure.
Wall-clock timeouts are recommendations, not acceptance limits: if one expires
while the run is still progressing, rerun with `--timeout-seconds N` (or a
larger outer bound) and record the measured duration instead of stopping.
Simulated-cycle budgets are functional bounds; diagnose before raising them.
Keep generated binaries, traces, waves, and logs in `workdir/`.

Run against Verilator only. Record exact commands and results, and update
regression configuration and the DV plan when coverage ownership changes.

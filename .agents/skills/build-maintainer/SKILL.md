---
name: build-maintainer
description: Maintain the shared Python build interface and project-owned tools and declarative configuration, emphasizing fast local Verilator feedback and reproducible 25 MHz Quartus actions.
---

# Build maintainer

Follow the canonical [DevOps BKM](../../../wiki/bkm/bkm_devops.md); this skill
adds the repeatable tool-maintenance procedure and does not redefine tool or
configuration ownership.

Root `tools/` and `cfg/` own only general/shared behavior and facts. Put
project helpers and their tests in `src/<project>/tools/` and project facts
in `src/<project>/cfg/`. Keep `python3 tools/build/build.py` as the shared
entry point and compose project registries through explicit configuration.

Keep the public interface small and composable. Configuration owns project
facts; tools validate and consume it. Costly or mutating actions should show
their plan before execution when practical. Every action uses explicit inputs,
propagates failures, and writes generated artifacts only below `workdir/`.
The owner-approved run-metadata exception is the machine-local database outside
the checkout described in the DevOps BKM and build SPEC; never place it in a
disposable worktree or commit it. It is not an exception for build artifacts.

Verilator is the sole simulator. Quartus actions cover synthesis and FPGA
artifacts, never simulation. Default timing configuration is 25 MHz. Provide
focused unit tests for parsing, planning, and failure behavior before adding
integration coverage. Avoid abstraction without a real project consumer.

Prefer heavy Quartus synthesis, fitting and timing analysis on the WSL2
desktop, following the [host BKM](../../../wiki/bkm/bkm_host.md#scope).
Transfer the SOF and source/input/tool/timing/warning evidence to Omarchy for
verified programming. Smaller simulations and useful Quartus builds there
remain allowed; preserve an already progressing fit.

Configured wall-clock bounds (`timeout_seconds`, Quartus board timeouts, outer
`timeout` wrappers) are recommendations, not acceptance limits. A timeout
message must say so and name the override; on an expiry during a progressing
run, rerun with a larger bound (`build.py compile|test --timeout-seconds N`)
and record the measured duration rather than stopping. See the
[build SPEC](../../../wiki/tools/build/SPEC.md#wall-clock-bounds-are-recommendations).

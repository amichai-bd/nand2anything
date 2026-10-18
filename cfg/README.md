# Configuration

Shared tool and cross-project regression configuration belongs here. Project
targets, memory maps, and board facts belong in `src/<project>/cfg/`.
Configuration describes intent; Python under the owning `tools/` interprets and
validates it. Add a schema or checker with every non-trivial format. The
[DevOps BKM](../wiki/bkm/bkm_devops.md) owns the configuration/tool boundary.

[`targets.json`](targets.json) is the versioned registry consumed by the
[build tool](../tools/build/build.py). Its schema is defined by the build
[SPEC](../wiki/tools/build/SPEC.md). It owns shared targets and explicitly
composes each project's `cfg/targets.json`, without duplicating its entries.

[`bench.json`](bench.json) is the committed board-bench registry: board kinds
and IDCODEs, project data per board, and the synthesis start gate. The
[bench SPEC](../wiki/tools/bench/SPEC.md#registry) defines it; per-machine
device identities stay outside git.

[`host.json`](host.json) holds the pinned host prerequisites (Python minimum and
`compression.zstd` release, Pillow baseline, level0 Python modules, Verilator version, Quartus release, canonical native root and Windows install globs, RISC-V prefix,
tool list and pin source, and DTC prefix) consumed by the
[host readiness check](../tools/host/host_check.py). Its fields are defined
by the host [SPEC](../wiki/tools/host/SPEC.md).

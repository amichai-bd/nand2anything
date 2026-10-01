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

# Retired cacheless implementation

The verification-only cacheless RTL and its 32 legacy registry entries were
retired under #102 C4 after scoped successor evidence was reviewed. The exact
68 primary paths and original hashes are recorded in
[`consolidation_map.json`](../../cfg/consolidation_map.json), `retired_at_c4`;
git history retains their source. Historical evidence is not rewritten.

Useful shared Python models, program generators and architectural oracles remain
in `dv/platform/` and are exercised by canonical successors. Software/tool
retirement is a separate dependent slice; this primary record does not claim
that slice or current hardware acceptance. The map owns the obligations and
the [layout page](../../../../wiki/src/nand2linux/rtl-layout.md) owns layout.

# nand2linux RTL instance diagram

The offline [viewer](nand2linux-rtl-diagram.html) draws module instances,
definition-span LOC, hierarchy and source provenance. The
[shared specification](../../../tools/rtl-diagram/SPEC.md) owns extraction
and rendering; the diagram is not behavioral, lint, timing or physical proof.

## Current profiles

[`cfg/rtl_diagram.json`](../../../../cfg/rtl_diagram.json) describes two views
of the single canonical implementation, not selectable product variants:

| Profile | Top / source owner | Boundary |
| --- | --- | --- |
| `loader-simulation` | `n2l_loader_fixture`; registry target `n2l_loader_smoke` | Portable memories and SDRAM device model; assertions enabled. |
| `de2-115-synthesis` | `n2l_de2_115` (the only nand2linux board); checked-in `n2l_de2_115.qsf` sources and macros | Intel backends; QSF `N2A_DISABLE_ASSERTIONS` preserved; vendor `altpll` and `altsyncram` opaque. |

The earlier assertion elaboration blocker is obsolete: the memory controller
uses explicitly asserted scalar aliases instead of `$past` on unpacked
struct-array fields, and the asserted loader composition has executed. The
current simulation profile must elaborate successfully; no `blocked` exception
or assertion-disable macro is supplied for it. Published models bind their
actual extraction head and source hashes; `check` verifies current freshness.

The synthesis view includes the UART mux, hardware host bridge and shared
host-window/mailbox block. The published metadata records the actual
opaque-boundary counts; these are module instances, not M9K usage or
simulated RAM implementations, and the diagram does not establish fit
acceptance ([DE2-115 fit and timing](../fpga/DE2-115.md#fit-and-timing)).

The committed HTML/JSON were published from the retired DE10-Lite synthesis
profile and are stale until regenerated
([#24](https://github.com/amichai-bd/nand2anything/issues/24)); `check`
reports them stale. The profile elaborates past the DE2-115 PLL; a
`sld_virtual_jtag` opaque boundary (already missing for the retired profile)
is part of that regeneration.

The extractor fails if a declared opaque module is absent. Opaque bodies do
not establish FPGA implementation or timing.

The [platform HAS](../platform/HAS.md), [MAS](../platform/MAS.md),
[DV](../platform/DV.md), [input HAS](../input/HAS.md),
[reset HAS](../reset/HAS.md) and [RTL layout](../rtl-layout.md) own behavior,
interfaces and source organization.

## Publication and regeneration

The committed HTML/JSON describe the two canonical profiles above. Their
embedded source identities and retained diagnostics distinguish metadata
extraction from behavioral or native acceptance; changed inputs require
regeneration and a fresh `check` before publication.
[`summaries.json`](summaries.json) contains reviewed canonical module summaries;
[common summaries](../../common/rtl-diagram/summaries.json) cover shared blocks.

```sh
python3 tools/rtl_diagram/rtl_diagram.py plan nand2linux --workdir workdir/rtl-diagram
python3 tools/rtl_diagram/rtl_diagram.py build nand2linux --workdir workdir/rtl-diagram
python3 tools/rtl_diagram/rtl_diagram.py publish nand2linux --workdir workdir/rtl-diagram
python3 tools/rtl_diagram/rtl_diagram.py check nand2linux
```

`plan` is read-only. Each frontend is bounded to 30 seconds and uses
`--json-only --timing --assert`; synthesis imports its QSF macros unchanged.
Metadata extraction retains diagnostics and uses the tool-owned `-Wno-fatal`
policy, which is not a warning waiver for simulation or synthesis acceptance.
Build and publication require separate authorization and exact-source review.
`check` returns status3 for stale source, profile or rendering inputs.

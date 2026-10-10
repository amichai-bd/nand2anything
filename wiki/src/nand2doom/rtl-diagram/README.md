# nand2doom RTL instance diagram

Open [`nand2doom-rtl-diagram.html`](nand2doom-rtl-diagram.html) in a browser
(offline; no network asset). It draws every module instance that the
Verilator front end elaborates below each documented top, with box area
following definition LOC, click/keyboard details, search and an explicit
inventory of unreached project modules. The
[shared specification](../../../tools/rtl-diagram/SPEC.md) owns the mechanics,
metrics and viewer behavior; this page owns only the nand2doom entry.

## Profiles

Profiles are declared under `projects.nand2doom` in
[`cfg/rtl_diagram.json`](../../../../cfg/rtl_diagram.json) and take their
source lists from the project [registry](../../../../src/nand2doom/cfg/targets.json)
or, for the synthesis profile, from the Quartus configuration.

| Profile | Kind | Top | Source owner | View |
| --- | --- | --- | --- | --- |
| `system-simulation` | simulation | `n2d_system` | target `n2d_system_product` | Synthesizable platform boundary with simulation guards. |
| `system-synthesis-guards` | simulation | `n2d_system` | target `n2d_system_product_synthesis` (`SYNTHESIS`) | The portable product closure with the `SYNTHESIS` macro guards active. Not the Quartus closure; compare with `system-simulation` for guarded differences. |
| `de10-lite-synthesis` | synthesis | `n2d_de10_lite` | [`n2d_quartus.json`](../../../../src/nand2doom/cfg/n2d_quartus.json) `sources`, `SYNTHESIS=1` as the Quartus generator writes it, opaque `altpll`, `altsyncram` and `sld_virtual_jtag` | The actual Quartus source closure: board top, Intel clock backend, Intel memory backends and the Virtual JTAG endpoint. The vendor PLL, RAM and Virtual JTAG megafunctions are opaque boundaries; the build fails if any is not instantiated. |
| `integrated-simulation` | simulation | `n2d_integrated_system` | target `n2d_integrated_system` | DV integration top with the fast preload SDRAM subsystem. |
| `cached-core-simulation` | simulation | `n2d_cached_rv32im` | target `n2d_cached_rv32im` | Core composed with both caches. |
| `rv32i-step-simulation` | simulation | `n2d_rv32i_core_step` | target `n2d_rv32i_core_step` | Retained RV32I step core instantiating the common RV32 register file directly. |

The [platform](../platform/HAS.md), [memory](../memory/HAS.md),
[video](../video/HAS.md), [I/O](../io/HAS.md) and [core](../core/HAS.md)
specifications own behavior; the diagram shows elaborated composition only.
The portable `n2d_de10_lite_clock` definition is reached by no documented
profile and is listed in the viewer's Unreached tab rather than drawn.
The synthesis profile instantiates the distinct Intel definition of that
module; sharing a module name does not count the portable file as reached.

## Files and regeneration

- [`nand2doom-rtl-diagram.html`](nand2doom-rtl-diagram.html): the viewer.
- [`nand2doom-rtl-diagram.json`](nand2doom-rtl-diagram.json): the model and
  provenance (repository head, Verilator version and command, per-source
  SHA-256, LOC metric and area constants).
- [`summaries.json`](summaries.json): reviewed module summaries shown as the
  TL;DR; common modules use the [common summaries](../../common/rtl-diagram/summaries.json),
  except `n2a_jtag_keyboard`, `n2a_jtag_virtual` and `n2a_sdp_ram_enabled`,
  which have no common entry yet and are curated here (a project entry
  overrides a common one). A unit test requires a curated summary for every
  definition any nand2doom profile lists.

```sh
python3 tools/rtl_diagram/rtl_diagram.py build nand2doom
python3 tools/rtl_diagram/rtl_diagram.py publish nand2doom
python3 tools/rtl_diagram/rtl_diagram.py check nand2doom
```

`check` returns status `3` when any recorded source hash or the profile set
no longer matches the repository; regenerate and republish in the issue that
changes the RTL or diagram inputs.

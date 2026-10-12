# nand2doom RTL instance diagram

[`nand2doom-rtl-diagram.html`](nand2doom-rtl-diagram.html) is an offline viewer
of every module instance Verilator elaborates below each profile's top; the
[shared specification](../../../tools/rtl-diagram/SPEC.md) owns mechanics and
metrics. Block pages own behavior.

## Profiles

Declared under `projects.nand2doom` in
[`cfg/rtl_diagram.json`](../../../../cfg/rtl_diagram.json); sources come from
the [registry](../../../../src/nand2doom/cfg/targets.json) or the Quartus
configuration.

| Profile | Kind | Top | Source owner | View |
| --- | --- | --- | --- | --- |
| `system-simulation` | simulation | `n2d_system` | target `n2d_system_product` | Platform boundary with simulation guards. |
| `system-synthesis-guards` | simulation | `n2d_system` | target `n2d_system_product_synthesis` (`SYNTHESIS`) | Portable closure with `SYNTHESIS` guards; not the Quartus closure. |
| `de10-lite-synthesis` | synthesis | `n2d_de10_lite` | [`n2d_quartus.json`](../../../../src/nand2doom/cfg/n2d_quartus.json) `sources`, `SYNTHESIS=1` | Quartus closure; `altpll`, `altsyncram` and `sld_virtual_jtag` are opaque and must be instantiated. |
| `integrated-simulation` | simulation | `n2d_integrated_system` | target `n2d_integrated_system` | DV top with fast preload SDRAM. |
| `cached-core-simulation` | simulation | `n2d_cached_rv32im` | target `n2d_cached_rv32im` | Core with both caches. |
| `rv32i-step-simulation` | simulation | `n2d_rv32i_core_step` | target `n2d_rv32i_core_step` | RV32I step core. |

The portable `n2d_de10_lite_clock` is reached by no profile and is listed as
Unreached; the synthesis profile uses the distinct Intel definition.

## Files and regeneration

- [`nand2doom-rtl-diagram.json`](nand2doom-rtl-diagram.json): model and
  provenance (head, Verilator version and command, per-source SHA-256).
- [`summaries.json`](summaries.json): reviewed module summaries;
  `n2a_jtag_keyboard`, `n2a_jtag_virtual` and `n2a_sdp_ram_enabled` are
  curated here, others come from the
  [common summaries](../../common/rtl-diagram/summaries.json). A unit test
  requires a summary for every listed definition.

```sh
python3 tools/rtl_diagram/rtl_diagram.py build nand2doom
python3 tools/rtl_diagram/rtl_diagram.py publish nand2doom
python3 tools/rtl_diagram/rtl_diagram.py check nand2doom
```

`check` returns `3` when a source hash or the profile set is stale.

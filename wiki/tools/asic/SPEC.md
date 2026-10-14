# ASIC flow

`tools/asic/asic.py` runs a product block's unchanged RTL through
OpenROAD-flow-scripts (ORFS): synthesis, floorplan, place, CTS, route and GDS
on one of three platforms. It then writes a summary JSON, so the same RTL can
be compared across targets. It is a local, offline-after-install estimation
tool. It does not tape out and does not run in `ci-gate`. The
[host BKM](../../bkm/bkm_host.md#asic-toolchain) owns the install procedure.

## Outcomes

1. One command takes `<project>/<design>` through ORFS to a chosen stage on
   `sky130hd`, `ihp-sg13g2` or `asap7`. All output goes under `workdir/asic/`.
2. Each run writes a `summary.json` with:
   - area and cell count;
   - setup and hold worst slack;
   - register-to-register fmax;
   - utilization and power;
   - route and KLayout DRC per rule;
   - the pinned tool versions.
3. `sweep` reruns the flow at several study clock periods and reports the
   fastest period at which timing is met.
4. `doctor` checks every tool, version and the ORFS checkout, printing PASS or
   FAIL with a fix for each. `smoke` proves an install with a hack_cpu
   synthesis in seconds.

## Platforms and clock

| Platform | Role | Corner | SDC time unit |
| --- | --- | --- | --- |
| `ihp-sg13g2` | Primary open PDK (130 nm, fabricable, dense SRAM macros) | typ 1.20 V 25 C | ns |
| `sky130hd` | Comparison open PDK (130 nm, fabricable) | tt 1.80 V 25 C | ns |
| `asap7` | Predictive 7 nm. Timing and area only; never fabricable. KLayout DRC is reported, not gated. | TC (TT 0.7 V) | ps |

Configs constrain the products' 25 MHz clock (40 ns) by default. `--period-ns`
and `sweep` set `N2A_CLOCK_PERIOD` (in the platform unit) and
`ABC_CLOCK_PERIOD_IN_PS`. That gives a **study clock** for estimates. It is
never a product clock change; the AGENTS.md 25 MHz default still governs
products. IO paths keep the SDC's 20% input and 20% output budgets of the
period.

## Command line

```text
python3 -B tools/asic/asic.py doctor
python3 -B tools/asic/asic.py install [--dry-run] [--orfs-only]
python3 -B tools/asic/asic.py smoke
python3 -B tools/asic/asic.py run   --design P/D --platform X [--stage S] [--period-ns N] [--no-drc] [--jobs J] [--timeout-seconds T]
python3 -B tools/asic/asic.py sweep --design P/D --platform X --periods-ns 40,20,10 [--stage S] [--jobs J] [--timeout-seconds T]
python3 -B tools/asic/asic.py render --design P/D --platform X [--tag p40ns] [--out DIR]
python3 -B tools/asic/asic.py gatesim --design P/D --platform X --target T [--netlist synth|final] [--tag p40ns] [--timeout-seconds S]
```

| Option | Default | Meaning |
| --- | --- | --- |
| `--design` | required | `<project>/<design>`, e.g. `nand2tetris/hack_cpu` |
| `--platform` | required | A key of `platforms` in [`cfg/asic.json`](../../../cfg/asic.json) |
| `--stage` | `finish` (`run`), `cts` (`sweep`) | `synth`, `floorplan`, `place`, `cts`, `route` or `finish`. Each runs every earlier stage. |
| `--period-ns` | `40` | Study clock period |
| `--no-drc` | off | Skip KLayout DRC after `finish` |
| `--jobs` | `2` | ORFS `NUM_CORES` |
| `--timeout-seconds` | `3600` (`smoke`: 600) | Recommended bound per make target, not an acceptance limit. On expiry, rerun with a larger bound. |

| Command | Behavior | Exit |
| --- | --- | --- |
| `doctor` | `PASS`/`WARN`/`FAIL name detail` lines with `fix:` hints, then `doctor: PASS` or `doctor: FAIL (names)`; `ihp sram views` checks every pinned file's sha256. Only a missing `nix-build` is a WARN, since only `install` needs it. | 1 on any FAIL |
| `install` | Prints, then runs: `nix-build tools/asic/toolchain.nix -o $N2A_ASIC_HOME/toolchain`, then a sparse, blobless fetch of the pinned ORFS commit into `$N2A_ASIC_HOME/orfs`, then `curl` of each pinned IHP SRAM view into `$N2A_ASIC_HOME/ihp-sram`, kept only if its sha256 matches (else deleted, nonzero). `--dry-run` only prints; `--orfs-only` skips `nix-build` (for the [no-root route](../../bkm/bkm_host.md#no-root-route-nix-portable)). | nonzero on a failed step |
| `smoke` | `cfg/asic.json` `smoke` (hack_cpu, ihp-sg13g2, synth); `smoke: PASS` needs a pass status and a nonzero cell count | 1 on FAIL |
| `run` | One flow, then `summary.json` printed and written | 1 unless status `pass` |
| `sweep` | One `run` per period, slowest first, then `sweep.json` | 1 if any point failed to run |
| `gatesim` | Simulates a run's gate-level netlist (`1_2_yosys.v` after synthesis or `6_final.v` after routing) under registry cocotb target `T`: Yosys turns the platform liberty (`gatesim_liberty` in `cfg/asic.json`, IHP typ) into functional cell models, the target's product RTL (`src/common/rtl/`, `src/*/rtl/`) is dropped and its DV models, fixture, test, seed, bounds and runtime inputs are kept; lint is off for the two generated files only. Writes `gatesim-<netlist>/gatesim.json` (status, netlist sha256, seed, source revision). Zero-delay functional check of what synthesis and the frontend produced, not timing-annotated signoff | 1 unless the test passes |
| `render` | KLayout batch ([`render_layout.py`](../../../tools/asic/render_layout.py)) renders the run's `6_final.gds` to `<design>-<platform>.png` (whole die) and, when the GDS holds an IHP SRAM macro, `<design>-<platform>-corner.png` (a 240 x 160 um window on the top-left corner of the lowest, leftmost macro); then `render.json` (evidence class "post-route layout, not fabricated", source revision, GDS sha256, KLayout version, per-image bytes, sha256 and view box). Colours: `cfg/asic.json` `render`, the same roles on every platform (top metals hollow; lower metals, gate and active solid; black outlines on macro and pad instances); fill and every other layer hidden, and on a view wider than `detail_max_um` (1000 um) also the transistor-level layers marked `detail`, which would only paint every pixel; no text or grid; a 32-colour median-cut palette PNG without metadata, so a rerun is byte-identical | 2 without a finished run |

Usage errors (bad design, platform, stage or periods) exit 2. Each run
deletes and recreates its work directory, so a stale ORFS log never masks a
failure.

## Design inputs

The [layout rule](../../../AGENTS.md#canonical-layout-and-reuse) allows:

| Path | Holds |
| --- | --- |
| `src/<project>/asic/openroad/<design>.mk` | Shared design facts: `DESIGN_NAME`, `VERILOG_FILES`, include dirs, defines, `SYNTH_HDL_FRONTEND = slang` |
| `src/<project>/asic/openroad/<platform>/<design>/config.mk` | Includes the shared file. Sets only `PLATFORM`, `SDC_FILE`, the corner and placement knobs (and later macro views) |
| `.../<platform>/<design>/constraint.sdc` | `clk_period` at 25 MHz in the platform unit, overridable by `N2A_CLOCK_PERIOD` |

A new platform is one config and SDC pair plus a `cfg/asic.json` entry. A full
IHP chip (first: [`hack_chip`](../../src/nand2tetris/chip/HAS.md))
adds `DIE_AREA`/`CORE_AREA`, ORFS `pad.tcl` as `FOOTPRINT_TCL` with
`IO_*_PINS`, and its own `pdn.tcl` and `macros.tcl` beside the config, plus a
`power.tcl` when its clock is not a port (below). Its SRAM
views come from `$N2A_IHP_SRAM`, which `run` exports as
`$N2A_ASIC_HOME/ihp-sram`.

## Outputs

`workdir/asic/<project>/<design>/<platform>/<tag>/` holds ORFS `logs/`,
`reports/`, `results/` (GDS, DEF, netlist), `objects/`, `flow.log` and
`summary.json`. The tag is `p<period>ns`, `smoke`, or `sweep/p<period>ns`;
`sweep.json` sits in `.../sweep/`.

| `summary.json` key | Source |
| --- | --- |
| `area_um2.stdcell`, `cells` | Latest stage's ORFS metrics; Yosys `stat` after synthesis |
| `area_um2.macros`, `macros`, `area_um2.padcells` | Hard-macro (SRAM) area and count, pad-ring cell area; `null` for a block without them |
| `area_um2.core`, `area_um2.die`, `utilization` | ORFS floorplan and later metrics |
| `setup_ws_ns`, `hold_ws_ns`, `timing_met` | Worst slack, converted to ns |
| `fmax_reg2reg_mhz` | ORFS `timing__fmax__clock:core_clock`, register to register only; `sweep` covers IO paths |
| `power_w` | ORFS total power at the stage corner (default activity). OpenSTA seeds activity only at ports, so a clock defined on a pad's core-side pin gets data activity; that design's `power.tcl` re-reports with the clock pad seeded ([n2t chip](../../src/nand2tetris/chip/HAS.md#estimates)) |
| `drc.route_violations` | Detailed-router DRC count |
| `drc.klayout_violations`, `drc.klayout_rules` | KLayout deck result (`6_drc.lyrdb`) per rule |
| `toolchain`, `status`, `elapsed_s`, `work` | Tool versions, `pass` or the failure reason, wall time, work dir |
| `source.revision`, `source.dirty` | Repository commit when the run started and whether tracked files differed from it, so a published number can be pinned |

## Toolchain pins

[`cfg/asic.json`](../../../cfg/asic.json) `toolchain` is the only copy of
the pins:
- [`tools/asic/toolchain.nix`](../../../tools/asic/toolchain.nix) reads the
  nixpkgs tarball, its hash, and the yosys-slang URL and commit from it.
  `test_asic.py` fails if a literal pin reappears there.
- `doctor` checks that the installed Yosys, OpenROAD and KLayout versions, and
  the ORFS commit, equal the pinned values.

| Item | Pin |
| --- | --- |
| nixpkgs | nixos-26.05 channel `7993f34ee47e`. OpenROAD, Yosys, KLayout and GNU time come prebuilt from cache.nixos.org. |
| OpenROAD | `26Q2` |
| Yosys | `0.62`, with the yosys-slang plugin at `64b44616` (the commit ORFS 26Q2 pins), built from source |
| KLayout | `0.30.8` |
| ORFS | tag `26Q2`, `036d1062`; sparse: `common`, `sky130hd`, `sky130hs/rcx_patterns.rules` (sky130hd's RCX link target), `ihp-sg13g2`, `asap7` |
| IHP SRAM views | IHP-Open-PDK `5e6d592e` (Apache-2.0), `cfg/asic.json` `ihp_sram`: LEF, GDS, CDL, datasheet and typ/slow/fast liberty of `RM_IHPSG13_1P_4096x16_c3` and `RM_IHPSG13_2P_1024x16_c2`, one sha256 each. ORFS 26Q2 lacks the 2P macro, and its 1P liberty gives `max_capacitance` in farads, which the resizer reads as 0 pF ([memory HAS](../../src/common/memory/HAS.md#ihp-sg13g2-sram-backends)). |

ORFS and OpenROAD use the same quarterly tag. A newer ORFS against OpenROAD
26Q2 fails in its final report (newer RCX and GUI commands). Bump the pins
together.

## Known limitations

- **yosys-slang `64b44616` drops `initial $readmemh`.** The pinned slang
  frontend ignores an initial-block `$readmemh` without a warning (Yosys's
  built-in Verilog reader keeps it), so an image-initialized array such as
  `n2a_rom`'s synthesizes as undefined and is removed while the flow still
  passes. Until the pin moves, no ASIC design may rely on `$readmemh` contents:
  the n2t chip keeps its program memory off chip
  ([chip HAS](../../src/nand2tetris/chip/HAS.md)), and a design with on-chip
  initialized memory must prove the contents survive with `gatesim` on its
  netlist.
- **No LVS on IHP.** The ORFS 26Q2 `ihp-sg13g2` platform leaves
  `KLAYOUT_LVS_FILE` unset (commented out in its `config.mk`), so `make lvs`
  reports "LVS not supported on this platform". IHP designs record KLayout DRC
  only; LVS is a tapeout-time step outside this flow.
- `gatesim` cell models are zero-delay; the SRAM and pad models are the DV
  models, not vendor timing views.

## Files

| Path | Role |
| --- | --- |
| [`tools/asic/asic.py`](../../../tools/asic/asic.py) | CLI |
| [`tools/asic/render_layout.py`](../../../tools/asic/render_layout.py) | KLayout batch script behind `render` |
| [`tools/asic/toolchain.nix`](../../../tools/asic/toolchain.nix) | Pinned toolchain |
| [`cfg/asic.json`](../../../cfg/asic.json) | Pins, platforms, smoke design |
| `src/<project>/asic/openroad/` | Design inputs (above) |

## Tests

| Behavior | Test |
| --- | --- |
| Pins read only from `cfg/asic.json`, version parsing, doctor PASS/FAIL and hints (SRAM views missing or changed), install plan, SRAM fetch failing closed on a digest mismatch, render specs and the deterministic palette PNG, argv, units, synth/DRC report parsing, summary, sweep choice, CLI errors | [`test_asic.py`](../../../tools/asic/tests/test_asic.py) |
| hack_cpu configs on every platform: shared include, allowed keys, 25 MHz SDC per unit, override hook | [`test_hack_cpu_sky130_floorplan.py`](../../../src/nand2tetris/tools/tests/test_hack_cpu_sky130_floorplan.py) |
| hack_computer_core on every platform; hack_chip IHP-only: IHP backends, every pad once (12 per side), every SRAM bank placed once inside the core, clock pad at 40 ns, pinned views | [`test_hack_chip_asic.py`](../../../src/nand2tetris/tools/tests/test_hack_chip_asic.py) |
| n2m chip configs: core sources follow the `n2m_chip` target, allowed keys, 25 MHz SDC per unit, every pad placed once, one RAM backend per source list | [`test_n2m_asic.py`](../../../src/nand2mario/tools/tests/test_n2m_asic.py) |
| `asic/` layout, including the shared include | [`test_layout.py`](../../../tools/build/tests/test_layout.py) |

These run in `ci-gate` through the [`cfg/ci.json`](../../../cfg/ci.json) ASIC
rule. Flow runs are local evidence recorded in the PR. Results live in the
owning HAS, e.g. the [n2t core](../../src/nand2tetris/core/HAS.md#asic-estimates)
and the [n2m chip](../../src/nand2mario/chip/HAS.md#estimates).

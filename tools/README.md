# Tools

Start with executable [`bin/tools`](../bin/tools), [`bin/n2l_tui`](../bin/n2l_tui)
or [`bin/dashbord`](../bin/dashbord) (also `bin/dashboard`), without flags in a
terminal. The [launcher contract](../wiki/tools/launchers/SPEC.md) inventories
guided actions, required choices and safety boundaries. Existing CLI arguments
are forwarded for scripts; setup never automatically connects to hardware.

Linux public-source verification and offline preparation:
`python3 src/nand2linux/tools/vendor_inputs.py verify`; see the
[contract](../wiki/tools/n2l-vendor/SPEC.md).

General/shared Python build, test, generation, and developer tools belong here.
Project-specific helpers and their tests belong in `src/<project>/tools/`.
Keep the
public command surface compact, support a non-mutating plan or dry-run for
costly actions, and write every generated artifact below `workdir/`.

Every tool at `tools/<tool>/` has an owning `SPEC.md` under
`wiki/tools/<tool>/`; see the
[wiki BKM](../wiki/bkm/bkm_wiki.md#page-set) for the page set.

Available entry points:

- [`host readiness`](host/host_check.py) reports, read-only, whether this
  native-Linux or WSL2 host can run Verilator simulation and Quartus synthesis
  and prints the fix for each gap. `quartus-shims` forwards a Windows Quartus
  for WSL2. Its [PRD](../wiki/tools/host/PRD.md) and
  [SPEC](../wiki/tools/host/SPEC.md) own the items and resolution order.

- [`CI gate`](ci/ci.py) selects and runs the fast, offline Python suites and
  static checks a change affects (`select|run --diff BASE HEAD [--all]`), as the
  required `ci-gate` check on the self-hosted WSL runners; its
  [PRD](../wiki/tools/ci/PRD.md) and [SPEC](../wiki/tools/ci/SPEC.md) own the
  selection map, checks and timings.

- [`wiki site`](wiki_site/wiki_site.py) builds the README and `wiki/` as the
  Docusaurus-style GitHub Pages site (`build [--strict]`, into
  `workdir/wiki-site/`), with tabs and sidebars from `cfg/wiki_nav.json` and a
  strict link, anchor and nav-drift check; its
  [PRD](../wiki/tools/wiki-site/PRD.md) and [SPEC](../wiki/tools/wiki-site/SPEC.md)
  own the nav file, link rules and the `pages` workflow.

- [`wiki budget`](wiki_budget/wiki_budget.py) reports wiki words and files per
  area against the page-type budgets, legacy pages and dangling wiki citations
  (`[--check] [PATH ...]`); its [SPEC](../wiki/tools/wiki-budget/SPEC.md) owns
  the report and check.

- [`RTL style checker`](style/rtl_style.py) is the seconds-long
  lexical gate for the register-macro RTL style (`check --project ...` fails on
  violations; `inventory` reports every project); its
  [PRD](../wiki/tools/style/PRD.md) and [SPEC](../wiki/tools/style/SPEC.md)
  own the file classes, rules, and resolved-net inventory.

- [`nand2doom play`](../src/nand2doom/tools/n2d_play.py) takes the DE2-115 from
  board check through programming, digest-skipping 3 Mbaud stream load and
  Resume to real-time controls in one command; its
  [PRD](../wiki/tools/n2d-play/PRD.md) and [SPEC](../wiki/tools/n2d-play/SPEC.md)
  own the steps, exclusive-use refusal, skip rules and interrupt recovery.

- [`nand2doom local controls`](../src/nand2doom/tools/n2d_control.py) provides
  explicit-connect Tkinter buttons and keyboard holds for a running game over
  UART or the JTAG keyboard, with terminal controls where Tk is missing; its
  [PRD](../wiki/tools/n2d-control/PRD.md) and [SPEC](../wiki/tools/n2d-control/SPEC.md)
  own input mapping, healthy release, bounded queues and fail-closed behavior.

- [`nand2doom JTAG keyboard`](../src/nand2doom/tools/n2d_jtag_keyboard.py) sends
  Doom actions, raw Set-2 events or text over the USB-Blaster through the shared
  JTAG keyboard host; its [PRD](../wiki/tools/n2d-jtag-keyboard/PRD.md) and
  [SPEC](../wiki/tools/n2d-jtag-keyboard/SPEC.md) own translation, dry run and
  delivery failures.

- [`nand2doom coherent capture`](../src/nand2doom/tools/n2d_capture.py) acquires
  a completed framebuffer and matching palette through the existing UART Client;
  its [PRD](../wiki/tools/n2d-capture/PRD.md) and
  [SPEC](../wiki/tools/n2d-capture/SPEC.md) own bounds and clock-history requirements.
  The separate [offline decoder](../src/nand2doom/tools/n2d_frame_decode.py)
  reconstructs lossless PNGs and explicitly timed sampled GIFs.

- [`nand2mario CPU software`](../src/nand2mario/tools/cpu_sw.py) assembles and
  links original LR35902 programs with a local direct-image packager; its
  [PRD](../wiki/tools/n2m-sw/PRD.md) and [SPEC](../wiki/tools/n2m-sw/SPEC.md)
  own inputs, dry-run, diagnostics and the bounded CPU smoke commands.

- [`nand2doom host UART`](../src/nand2doom/tools/n2d_uart.py) provides bounded
  debug commands and validated manifest loading; its
  [PRD](../wiki/tools/n2d-uart/PRD.md) and [SPEC](../wiki/tools/n2d-uart/SPEC.md)
  own hardware-free planning and the optional native Windows serial transport.

- [`cache_model/cache_model.py`](cache_model/cache_model.py) replays a
  documented binary access trace through parametrized I/D caches (geometry,
  LRU/PLRU, write allocation or a write buffer, next-line prefetch) on one
  memory channel, attributes misses to configured address regions and
  estimates M9K cost; its [PRD](../wiki/tools/cache-model/PRD.md) and
  [SPEC](../wiki/tools/cache-model/SPEC.md) own the trace format and model.
  The nand2doom [cache study](../src/nand2doom/tools/n2d_cache_study.py) is
  its first consumer.

- [`jtag/n2a_jtag_keyboard.py`](jtag/n2a_jtag_keyboard.py) is the host side of
  the common Virtual JTAG keyboard endpoint: explicit-configuration persistent
  `quartus_stp` transport, exactly-once scan-code delivery, the shared Set-2
  translation and `type_text` for polling keyboards; its
  [PRD](../wiki/tools/jtag/PRD.md) and [SPEC](../wiki/tools/jtag/SPEC.md) own
  the contract. Library only; the nand2linux and nand2tetris consoles call it.

- [`evidence/evidence.py`](evidence/evidence.py) checks retained evidence
  under `workdir/evidence/` against the 50 KB budget and the
  `n2a-evidence/1` schema, and prints cross-PR history tables (for example
  Fast IPC by PR); read-only. Its [PRD](../wiki/tools/evidence/PRD.md) and
  [SPEC](../wiki/tools/evidence/SPEC.md) own the contract.
- [`build/build.py`](build/build.py) provides deterministic list, plan,
  compile, native Verilator smoke, and pinned Python/cocotb test actions. Its
  [PRD](../wiki/tools/build/PRD.md) and
  [SPEC](../wiki/tools/build/SPEC.md) own the contract.
- [`nand2doom Quartus launcher`](../src/nand2doom/tools/quartus.py) runs the configured DE10-Lite hardware
  compile with an explicit Quartus executable and all output under `workdir/`.
  The [hardware build contract](../wiki/tools/build/SPEC.md#quartus-hardware-build)
  owns planning, reports, and validation.
- [`rtl_diagram/rtl_diagram.py`](rtl_diagram/rtl_diagram.py) elaborates each
  project's documented profiles through the Verilator front end and writes an
  offline interactive instance-hierarchy diagram plus its provenance model. Its
  [PRD](../wiki/tools/rtl-diagram/PRD.md) and
  [SPEC](../wiki/tools/rtl-diagram/SPEC.md) own the profile configuration,
  metrics, viewer behavior and freshness check.
- [`showcase/showcase.py`](showcase/showcase.py) renders each product project's
  showcase panels (elaborated hierarchy, level0 regression replay and project
  stats) and `check` fails when a committed panel is stale. Its
  [PRD](../wiki/tools/showcase/PRD.md) and [SPEC](../wiki/tools/showcase/SPEC.md)
  own the configuration, counting rules and freshness design.
- [`dashboard/observations.py`](dashboard/observations.py) validates and explicitly
  imports sanitized measured gate history; dry-run by default, no test execution
  or automatic git commit. See the dashboard SPEC for metadata and bounds.
- [`dashboard/runrecord.py`](dashboard/runrecord.py) records local test-run
  results (`unittest` for one Python module, `campaign` for several) that the
  dashboard shows as unpublished local runs; the build tool records its own
  compile/test actions through it. See the dashboard SPEC "Local run records".
- [`dashboard/dashboard.py`](dashboard/dashboard.py) opens the read-only GitHub,
  repository and local agent observatory. Its
  [PRD](../wiki/tools/dashboard/PRD.md) and
  [SPEC](../wiki/tools/dashboard/SPEC.md) own setup, metrics and keyboard controls.

- [`nand2linux software preparation`](../src/nand2linux/tools/linux_software.py)
  plans, validates/imports pinned caches and explicitly builds the pinned
  upstream software for the one canonical recipe. Its
  [PRD](../wiki/tools/n2l-linux/PRD.md) and [SPEC](../wiki/tools/n2l-linux/SPEC.md)
  own the self-contained interface; `linux-shell` runs through the shared builder.

- [`nand2linux boot ROM`](../src/nand2linux/tools/n2l_boot.py) and
  [`Quartus preparation`](../src/nand2linux/tools/n2l_quartus.py) provide the
  DE2-115 boot ROM/DT and synthesis preparation. Their owning specifications are
  [boot](../wiki/tools/n2l-boot/SPEC.md) and
  [synthesis preparation](../wiki/tools/n2l-quartus/SPEC.md). Preparation
  launches neither Quartus nor a physical device.

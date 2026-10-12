# nand2linux

Our RISC-V FPGA platform booting OpenSBI/Linux and real software with MMU/TLBs,
caches, SDRAM controller, text/ASCII-font VGA, UART, PS/2 keyboard and host
GUI/TUI control. The [project architecture](../../project/architecture.md)
separates this destination from implemented checkpoints; nand2linux supports
the DE2-115 only ([owner decision](../../project/architecture.md#nand2linux-board)).
The [field guide](../../presentations/n2l-explorer.html) is a dated navigation
snapshot ([Lavish](../../tools/lavish/SPEC.md) serves it privately).

## Owners

| Area | Pages |
| --- | --- |
| Platform: composition, clocks (25 MHz SoC, 100 MHz SDRAM, 12.5 MHz-unit timebase), evidence | [HAS](platform/HAS.md), [MAS](platform/MAS.md), [DV](platform/DV.md), [100 MHz memory domain](platform/MAS.md#100-mhz-controller-side-crossing) |
| Board pins, clocks, build, fit | [DE2-115](fpga/DE2-115.md) |
| Reset | [HAS](reset/HAS.md), [DV](reset/DV.md); physical reset acceptance not established |
| Bring-up monitor | [HAS](monitor/HAS.md), [DV](monitor/DV.md) |
| Host bridge, shared window, Linux driver/daemon, Files | [HAS](hostbridge/HAS.md), [DV](hostbridge/DV.md) |
| PS/2 and JTAG keyboard input | [HAS](input/HAS.md), [DV](input/DV.md) |
| Performance counters | [HAS](pmon/HAS.md), [DV](pmon/DV.md) |
| Simulation performance regression | [HAS](perf/HAS.md), [DV](perf/DV.md), [decisions and roadmap](perf/decisions.md) |
| IPC history | [perf-history](perf-history.md), [dashboard](https://amichai-bd.github.io/nand2anything/n2l-perf/) |
| CPU benchmark | [benchmark](cpu-benchmark.md), [pipeline and reference DV](cpu-pipeline-dv.md) |
| RTL diagram | [below](#rtl-diagram) |
| Tools | [console](../../tools/n2l-console/SPEC.md), [boot ROM](../../tools/n2l-boot/SPEC.md), [Quartus](../../tools/n2l-quartus/SPEC.md), [Linux software](../../tools/n2l-linux/SPEC.md), [UART tour](../../presentations/uart-tour.html) |

## Evidence boundaries

- The [image003 qualification](../../tools/n2l-linux/SPEC.md#image003-diagnostic-disposition)
  records the supervisor FAIL apart from accepted dispositions. Linux boot and
  the [two font-memory captures](../../showcase/nand2linux/README.md) bind
  their loaded images; memory reconstructions are not photographs.
- Source, driver registration or boot alone do not prove every peripheral,
  physical keyboard→VT delivery (unproven), SDRAM persistence, or final
  TUI/Files/concurrent-input acceptance. A simulated restart is not physical.
- **Path rule:** the bare-metal monitor first for SoC-level debug; the Linux
  image for Linux behaviour and the end-to-end flow.

## RTL layout

One `n2l_` implementation; every module sits one level below
`src/nand2linux/rtl/` (no nesting, no second implementation, no notice file).
Constraints, QSF and SDC live in `src/nand2linux/fpga/`.

| Group | Product files |
| --- | --- |
| `rtl/core/` (pipeline, decode, execute, regfile, M unit, CSR, control, package) | `n2l_{pkg,cpu,ctrl,dec,exe,if,wb,csr,regfile,muldiv}.sv` |
| `rtl/ls/` (memory access, atomics, MMU, TLB, caches, memory and SDRAM controllers, boot DMA) | `n2l_{ma,atomic,mmu,tlb,icache,icache_tq,dcache,dcache_tq,dcache_tq_entry,cache_array,cache_pipe,cache_pipe_wrap,cache_pkg,cache_top,mem_ctrl,sdram_ctrl,sdram_pkg,boot_sdram_mux}.sv`, `n2l_boot_dma_*.sv` |
| `rtl/other/` (peripherals, boot ROM, interconnect, board) | `n2l_{soc,bus,clint,plic,uart16550,uart_phy,uart_mux,hostbridge,hostbridge_pkg,hostwin,jtag_keyboard,jtag_virtual,vga,vga_engine,vga_ram,vga_sync_gen,ps2,boot_rom,boot_uart_handoff,boot_dma_board,reset_sync,warm_reset,de2_115,de2_115_pll}.sv` |

Path consumers: the target registry, board configuration, QSF,
Quartus/display tools and tests, and DV `include` lines;
`src/nand2linux/tools/tests/test_rtl_paths.py` checks the registry, include
closure and QSF closure (source checks, not behaviour). Recorded inventories,
manifests and provenance keep their recorded paths; a changed closure needs
fresh evidence.

**Promotion candidates.** UART16550/PHY already use the common synchronizers.
VGA engine, sync generator and dual-clock RAM may move to common only keeping
their enables, read latency and collision contract; cache arrays and boot ROM
keep reset/clear/read-first semantics; the SDRAM controller keeps its adapters
and phase parameters.

**Style.** `tools/style/rtl_style.py check --project nand2linux` reports no
finding. Product RTL uses only `src/common/rtl/macros.vh` and
`assertion_macros.vh`:

| Construct | Rule |
| --- | --- |
| Registers | `always_comb` next state plus one macro: `N2A_DFF`, `N2A_DFF_EN`, `N2A_DFF_RST`, `N2A_DFF_RST_VAL`, `N2A_DFF_RST_EN`; `N2A_DFF_ARST_VAL` only for asynchronous-by-contract reset (reset synchroniser, behavioural PLL). Arrays (TLB, PLIC, FIFOs, regfile, write buffer) use `N2A_DFF_ARRAY_RST_EN`; unreset I-fetch-buffer and D bypass-latch slots `N2A_DFF_ARRAY_EN`. |
| Memories | `N2A_MEM_*` port macros or common `n2a_*` memories, one process per port, no reset (boot ROM, cache arrays with the clear sweep muxed on one write port, VGA lanes); same-edge collisions read-first. |
| Assertions | `N2A_ASSERT_ERROR*` (disabled only by `N2A_DISABLE_ASSERTIONS`, set by the QSF), `N2A_ASSERT_PARAM`, `N2A_ASSERT_CLOCKED_ARST_FATAL*`. |
| Functions | Pure helpers only in `n2l_pkg` (CLINT/PLIC/16550 decode, bus windows, boot ROM window) and `n2l_sdram_pkg` (MC window, forwarding reference), with explicit arguments. |
| Nets | `logic`; the only `tri` is `DRAM_DQ` (`n2l_de2_115`, `n2l_soc`, `n2l_sdram_ctrl`, DV `n2l_sdram_model.dq`, fixture `dram_dq`), listed in the resolved-net inventory. |
| Identifiers | `N2L_`/`n2l/` prefixes (`CSR_N2L_LFSR*` for CSR `0x7c0`); memory map schema `n2l.memory_map.v1` (platforms `legacy`/`n2l`), hash pinned in `cfg/memory_map_pin.json`. |

No clocked processes, raw nonblocking assignments, module functions/tasks,
`SYNTHESIS` conditionals or ordinary `wire`s; the SoC has no runtime cache or
backend plusargs ([canonical composition](platform/MAS.md#canonical-composition)).
`n2l_de2_115_pll` gives 25 MHz CPU/MC/caches/peripherals, 100 MHz controller/IO,
100 MHz device clock nominally -3 ns, 25 MHz VGA and the 200 MHz UART reference
parameter ([DE2-115 clocks](fpga/DE2-115.md#board-facts)); simulation targets
select the fast or legacy profile. `n2l_reset_sync` qualification proves digital
assertion and two-edge release only.

## RTL diagram

The offline [viewer](rtl-diagram/nand2linux-rtl-diagram.html) draws module instances,
definition-span LOC, hierarchy and source provenance; the
[shared specification](../../tools/rtl-diagram/SPEC.md) owns extraction and
rendering. It is not behavioural, lint, timing, fit or physical proof.

| Profile ([`cfg/rtl_diagram.json`](../../../cfg/rtl_diagram.json)) | Top / source owner | Boundary |
| --- | --- | --- |
| `loader-simulation` | `n2l_loader_fixture`, target `n2l_loader_smoke` | Portable memories, SDRAM model, assertions enabled; must elaborate with no `blocked` exception or assertion-disable macro |
| `de2-115-synthesis` | `n2l_de2_115`, `n2l_de2_115.qsf` sources and macros | Intel backends, `N2A_DISABLE_ASSERTIONS` kept, `altpll`/`altsyncram` opaque; includes the UART mux, host bridge and window |

Both are views of the single implementation. Opaque counts are module
instances, not M9K use; a declared opaque module that is absent fails
extraction. The committed HTML/JSON come from the retired DE10-Lite profile
and are stale until regenerated with a `sld_virtual_jtag` opaque boundary
([#24](https://github.com/amichai-bd/nand2anything/issues/24)).
[`summaries.json`](rtl-diagram/summaries.json) holds reviewed module summaries
([common](../common/rtl-diagram/summaries.json) for shared blocks).

```sh
python3 tools/rtl_diagram/rtl_diagram.py plan nand2linux --workdir workdir/rtl-diagram
python3 tools/rtl_diagram/rtl_diagram.py build nand2linux --workdir workdir/rtl-diagram
python3 tools/rtl_diagram/rtl_diagram.py publish nand2linux --workdir workdir/rtl-diagram
python3 tools/rtl_diagram/rtl_diagram.py check nand2linux
```

`plan` is read-only; each frontend is bounded to 30 s with
`--json-only --timing --assert` (synthesis imports its QSF macros); the
tool-owned `-Wno-fatal` is no warning waiver. Build and publish need separate
authorization and exact-source review; `check` returns 3 for stale source,
profile or rendering inputs.

## Console drop box

`src/nand2linux/sw/dropbox/` is the fixed Host root of the
[Files workspace](../../tools/n2l-console/FILES.md): browse subdirectories,
**Copy to FPGA →** into the FPGA Inbox, **← Copy to Host** back to this root;
existing names offer Replace, Rename or Skip; copies never delete or run.
`/host` is internal staging. Settings show the root read-only (a legacy
`host_directory` is dropped on save); `n2l_console_app.py --host-directory DIR`
redirects it for scripts and tests, confined below that root. Build output goes
to `workdir/host-builds/<uuid>/`. Committed examples (`hello.c`, `hello.txt`)
are owner-authored or compatibly licensed; no unredistributable material.
[Workspace tests](../../../src/nand2linux/tools/tests/test_n2l_files_workspace_ui.py)
cover selection, copy and delete; the
[directory README](../../../src/nand2linux/sw/dropbox/README.md) is the operator
note and the [SPEC](../../tools/n2l-console/SPEC.md) owns intent.

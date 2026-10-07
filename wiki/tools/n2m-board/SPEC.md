# nand2mario board tools specification

Two standard-library commands own the nand2mario DE10-Lite host flow:
[`n2m_quartus.py`](../../../src/nand2mario/tools/n2m_quartus.py) builds and
gates the image, and [`n2m_board.py`](../../../src/nand2mario/tools/n2m_board.py)
is the operator surface for compile, program and joypad input. The board
contract they serve is the [FPGA HAS](../../src/nand2mario/fpga/HAS.md).
The UART image loader joins this surface with the SDRAM configuration.

## Quartus build

```text
python3 src/nand2mario/tools/n2m_quartus.py --plan
python3 src/nand2mario/tools/n2m_quartus.py [--quartus /path/to/quartus_sh]
python3 src/nand2mario/tools/n2m_quartus.py --verify-only
```

The manifest [`n2m_quartus.json`](../../../src/nand2mario/cfg/n2m_quartus.json)
holds exactly these keys: project, top, family, device, `clock_hz` (must be
25,000,000), `timeout_seconds`, `timing_corners`, top-level `parameters`,
reference port, clock module, the JTAG hub hierarchy and its 21 reviewed
unused outputs, `ram_requirements`, `reviewed_warnings`, headers, sources,
settings fragment, SDC, per-pin I/O standards and pins. Loading rejects any
other key, a clock other than 25 MHz, duplicate or malformed pins, escaping
or missing sources, malformed parameters and nonpositive timeouts.

`--plan` validates and prints the device, parameters, source and pin counts,
timeout and output, without discovering tools or writing files. A build
takes an exclusive `workdir/quartus/n2m_de10_lite.lock`, deletes the previous
project directory, stages every source at its repository path with its
SHA-256 in `inputs.json`, writes the QSF (`SYNTHESIS=1`, the fragment, the
SDC, sources, `set_parameter` per manifest parameter, pins and standards),
runs `quartus_sh --flow compile` and then a `quartus_sta` audit, each in its
own process group bounded by `timeout_seconds` (a recommendation: rerun
with a larger value when a progressing run expires). The audit writes
unconstrained, `check_timing`, ignored-constraint, top setup/hold path,
clock and per-corner Fmax reports. `--verify-only` reruns only the report
gate on an existing build. Tool precedence is `--quartus`, `QUARTUS_SH`,
then `quartus_sh` on PATH; the other executables come from its directory.
`TBB_MALLOC_DISABLE_REPLACEMENT=1` is set for the Quartus processes only.

The gate's acceptance is owned by the
[FPGA MAS](../../src/nand2mario/fpga/MAS.md#timing-and-report-gate). On
success `evidence.json` records resources and the RAM table, every corner's
slack per check and clock, Fmax, clocks, `check_timing` counts, connectivity
rows and the warning set; the command prints LEs, M9Ks and the minimum
slack. Any failed check exits 1 with the reason. Databases, reports and the
SOF stay below `workdir/quartus/n2m_de10_lite/` and are never committed.

## Operator commands

```text
python3 src/nand2mario/tools/n2m_board.py compile [--plan] [--quartus PATH]
python3 src/nand2mario/tools/n2m_board.py program [--sof PATH] [--cable NAME] [--quartus-bin DIR] [--yes]
python3 src/nand2mario/tools/n2m_board.py load IMAGE [--port DEVICE] [--baud 115200] [--dump PATH] [--no-verify] [--yes]
python3 src/nand2mario/tools/n2m_board.py joypad BUTTON... [--mode tap|press|release] [--hold S] \
    [--cable NAME --device NAME] [--yes]
```

- `compile` runs the Quartus build above (`--plan` plans only).
- `program` prints JSON with the SOF (default the build's
  `n2m_de10_lite.sof`, which must lie below `workdir/`), whether it exists
  and the exact `quartus_pgm -c CABLE -m jtag -o p;SOF@1` SRAM command.
  Without `--yes` nothing runs. With `--yes` it requires `--cable` and an
  existing SOF and runs the command within `--seconds` (default 120); the
  exit status is the programmer's. Programming the board is a physical
  action that needs owner authorization.
- `load` sends a cartridge image through `cart_loader.py`: HOLD, every
  256-byte WRITE chunk, a readback comparison of every chunk (unless
  `--no-verify`), then RELEASE. Without `--yes` the loader's dump transport
  writes the request frames to `--dump` (default
  `workdir/n2m_board/load_frames.bin`, which must lie below `workdir/`),
  fabricates the responses and opens no port; a dry run cannot verify, so
  it omits the readback. With `--yes` it requires the exact `--port` of the
  3.3 V USB-to-UART adapter on Arduino D0/D1 and loads at `--baud` (default
  115200, the board rate). The board must be programmed first, and every
  programming or KEY0 reset needs a fresh load.
- `joypad` names buttons (`right left up down a b select start`, any case)
  and maps them through the shared JTAG translation to the keys the board
  decodes (arrows, X, Z, Space, Enter). `tap` (default) makes every button in
  order, holds `--hold` seconds (default 0.1) and breaks them in reverse
  order; `press` and `release` send one half. Without `--yes` it prints each
  step's Set-2 bytes and batches of at most four and opens nothing. With
  `--yes`, `--cable` and `--device` are required and validated by the shared
  `settings`; one transport and session deliver every step within
  `--seconds` (default 20) and the transport is closed.

Exit 0 is success; 1 a programmer failure, a JTAG transfer error, an expired
delivery bound or an unconfirmed close (no replay; button state may be
uncertain); 2 a refusal before any device effect (unknown button, missing
cable/device, SOF, port or image, an SOF or dump outside `workdir/`).
A failed load exits 1 with the loader's error.

## Verification

[`test_n2m_board.py`](../../../src/nand2mario/tools/tests/test_n2m_board.py)
covers manifest validation and structure, staging, confinement and both
commands' dry runs and refusals ([FPGA DV](../../src/nand2mario/fpga/DV.md#structural-and-tool-checks)).
The RTL joypad path is the [board smoke](../../src/nand2mario/fpga/DV.md#board-smoke-n2m_de10_lite).

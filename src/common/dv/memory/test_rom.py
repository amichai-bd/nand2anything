"""Contract test for the common synchronous ROM with initial contents.

The oracle is the committed Verilog-hex image parsed in Python under the
exact-representation rule (tools/build/rom_image.py), never the RTL array:
read_data_o shows the word at address_i one edge later, on every edge, with
no enable, hold, write or reset. Widths come from the public ports, which
select the committed image of that geometry, so the same testcase proves the
portable backend and the Intel backend driven through the DV port stub.

Runtime input: the fixture names the image by bare file name and the cocotb
runner executes the simulator in the target's private test directory, so
the target declares the tracked image as a `runtime_inputs` entry and
`build.py test` stages it there before the run, recording both hashes in
runtime_inputs.json. The test fails closed unless the staged bytes equal the
tracked file and the manifest names that source; it never writes the DUT
memory itself.
"""
import json
import os
from pathlib import Path
import sys

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, ReadOnly, RisingEdge

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "tools/build"))
import rom_image  # noqa: E402  (shared exact-image rule, standard library only)

EXPECTED_CLOCK_HZ = 25_000_000
IMAGES = {
    (8, 16): "src/common/dv/memory/rom_images/rom_16x8.hex",
    (32, 4096): "src/common/dv/memory/rom_images/rom_4096x32.hex",
}


@cocotb.test(timeout_time=40, timeout_unit="us")
async def rom_contract(dut) -> None:
    seed = int(os.environ["DV_SEED"])
    clock_hz = int(os.environ["DV_CLOCK_HZ"])
    max_cycles = int(os.environ["DV_MAX_CYCLES"])
    assert seed >= 0, f"seed must be non-negative: {seed}"
    assert clock_hz == EXPECTED_CLOCK_HZ, (
        f"clock contract mismatch: expected={EXPECTED_CLOCK_HZ} observed={clock_hz}"
    )
    assert max_cycles >= 48, f"cycle budget too small: {max_cycles}"
    clock_period_ns = 1_000_000_000 // clock_hz

    data_width = len(dut.read_data_o)
    address_width = len(dut.address_i)
    depth = 1 << address_width
    image_path = IMAGES[(data_width, depth)]
    tracked = ROOT / image_path
    staged = Path.cwd() / tracked.name
    assert staged.is_file(), (
        f"runtime input {tracked.name} was not staged into the simulator directory {Path.cwd()}; "
        f"the target must list {image_path} in runtime_inputs")
    assert staged.read_bytes() == tracked.read_bytes(), (
        f"staged {staged} differs from tracked {image_path}")
    manifest = json.loads((Path.cwd() / "runtime_inputs.json").read_text())
    assert any(entry["source"] == image_path and entry["basename"] == tracked.name
               for entry in manifest["runtime_inputs"]), manifest
    text = rom_image.read_text_exact(tracked)
    image = rom_image.parse_hex_text(text, data_width, depth)
    assert image.words[-1] != 0, "fixture image must prove full depth with a non-zero last word"
    cocotb.log.info("rom seed=%d clock_hz=%d max_cycles=%d geometry=%dx%d image=%s sha256=%s",
                    seed, clock_hz, max_cycles, depth, data_width, image_path,
                    rom_image.sha256_text(text))

    cycle = 0

    async def read(address: int, label: str) -> None:
        nonlocal cycle
        await FallingEdge(dut.clk_i)
        dut.address_i.value = address
        await RisingEdge(dut.clk_i)
        cycle += 1
        await ReadOnly()
        observed = int(dut.read_data_o.value)
        expected = image.words[address]
        assert observed == expected, (
            f"cycle={cycle} {label} address={address} expected=0x{expected:x} observed=0x{observed:x}"
        )

    dut.address_i.value = 0
    cocotb.start_soon(Clock(dut.clk_i, clock_period_ns, unit="ns").start())
    # (e) The output before the first edge is unspecified and not sampled.

    if depth <= 16:
        # (a) Every address once, one edge each, in an order that changes
        #     every edge (also covers (c) back-to-back address changes).
        for address in range(depth):
            await read((address * 7) % depth, "full sweep")
    else:
        # (b) Sparse sweep of the large image: corners, middle, a fixed odd
        #     word and sixteen seeded pseudo-random addresses.
        state = seed & 0xFFFFFFFF
        randoms = []
        for _ in range(16):
            state = (1103515245 * state + 12345) & 0x7FFFFFFF
            randoms.append(state % depth)
        for address in (0, 1, 2, depth - 1, depth - 2, depth // 2, 1234 % depth, *randoms):
            await read(address, "sparse sweep")

    # (c) Back-to-back address changes on every edge follow one edge later.
    for address in (0, depth - 1, 1, depth - 2, 0):
        await read(address, "back-to-back")

    # (d) A constant address keeps its word across edges.
    for _ in range(4):
        await read(depth - 1, "constant address")

    assert cycle <= max_cycles, f"cycle budget exceeded: {cycle}>{max_cycles}"

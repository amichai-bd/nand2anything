"""Two-write/two-read HAS oracle, independent of last-writer implementation."""
import os
import random

import cocotb
from cocotb.triggers import Timer


@cocotb.test(timeout_time=100, timeout_unit="us")
async def edge_tdp_contract(dut):
    seed = int(os.environ["DV_SEED"])
    rng = random.Random(seed)
    width, depth = len(dut.a_write_data_i), 1 << len(dut.a_address_i)
    mask = (1 << width) - 1
    cocotb.log.info("IHP edge TDP seed=%d geometry=%dx%d", seed, depth, width)
    model = {}
    expected = [None, None]
    cycle = 0
    dut.clk_i.value = 0
    for port in ("a", "b"):
        getattr(dut, f"{port}_address_i").value = 0
        getattr(dut, f"{port}_write_enable_i").value = 0
        getattr(dut, f"{port}_write_data_i").value = 0

    def check():
        for port, value in zip(("a", "b"), expected):
            if value is not None:
                actual = int(getattr(dut, f"{port}_read_data_o").value)
                assert actual == value, (
                    f"cycle={cycle} port={port} expected={value:x} actual={actual:x}")

    async def edge(aa, ba, aw=False, bw=False, ad=0, bd=0):
        nonlocal cycle, expected
        assert not (aw and bw and aa == ba)
        await Timer(1, unit="ns")
        for port, address in (("a", aa), ("b", ba)):
            getattr(dut, f"{port}_address_i").value = address ^ (depth - 1)
            getattr(dut, f"{port}_write_enable_i").value = 0
        await Timer(18, unit="ns")
        check()
        dut.clk_i.value = 0
        await Timer(19, unit="ns")
        check()
        for port, address, wr, data in (("a", aa, aw, ad), ("b", ba, bw, bd)):
            getattr(dut, f"{port}_address_i").value = address
            getattr(dut, f"{port}_write_enable_i").value = wr
            getattr(dut, f"{port}_write_data_i").value = data & mask
        await Timer(1, unit="ns")
        expected = [model.get(aa), model.get(ba)]
        if aw:
            model[aa] = ad & mask
        if bw:
            model[ba] = bd & mask
        dut.clk_i.value = 1
        await Timer(1, unit="ns")
        cycle += 1
        check()

    addresses = sorted({0, 1, depth - 1, depth // 2,
                        min(1023, depth - 1), min(1024, depth - 1)} |
                       {a for bank in range(0, depth, 1024)
                        for a in (bank, min(bank + 1023, depth - 1))})
    await edge(0, 0)
    for address in addresses:
        await edge(address, address, aw=True, ad=rng.getrandbits(width))
    # Alternate the writer on the same word every edge while BOTH ports read
    # that word. This distinguishes pre-edge ownership from new ownership.
    for k in range(16):
        await edge(0, 0, aw=k % 2 == 0, bw=k % 2 != 0, ad=k, bd=~k)
    # Simultaneous different-word writes, swap writers and cross-read owners.
    for k in range(16):
        aa, ba = (0, depth - 1) if k % 2 == 0 else (depth - 1, 0)
        await edge(aa, ba, aw=True, bw=True, ad=k, bd=~k)
    for _ in range(700):
        aa, ba = rng.choice(addresses), rng.choice(addresses)
        aw, bw = bool(rng.getrandbits(1)), bool(rng.getrandbits(1))
        if aa == ba and aw and bw:
            bw = False
        await edge(aa, ba, aw, bw, rng.getrandbits(width), rng.getrandbits(width))
    for address in addresses:
        await edge(address, address)
    assert cycle <= int(os.environ["DV_MAX_CYCLES"])

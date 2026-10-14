"""Edge-sampled HAS oracle; no observation of backend state or vendor internals."""
import os
import random

import cocotb
from cocotb.triggers import Timer


@cocotb.test(timeout_time=100, timeout_unit="us")
async def edge_ram_contract(dut):
    seed = int(os.environ["DV_SEED"])
    rng = random.Random(seed)
    width = len(dut.write_data_i)
    depth = 1 << len(dut.write_address_i)
    mask = (1 << width) - 1
    cocotb.log.info("IHP edge seed=%d geometry=%dx%d", seed, depth, width)
    model = {}
    expected = {name: None for name in ("enabled", "always", "sync", "held")}
    cycle = 0
    dut.clk_i.value = 0
    dut.read_enable_i.value = 0
    dut.write_enable_i.value = 0
    dut.read_address_i.value = 0
    dut.write_address_i.value = 0
    dut.write_data_i.value = 0

    def check():
        for name, value in expected.items():
            if value is not None:
                actual = int(getattr(dut, f"{name}_data_o").value)
                assert actual == value, (
                    f"cycle={cycle} port={name} expected={value:x} actual={actual:x}")

    async def edge(ra, wa, data=0, wr=False, rd=True):
        nonlocal cycle
        # Poison every address and control through the falling edge, then
        # present the legal transaction only 1 ns before the rising edge.
        # This catches falling-edge prefetch and live bank-selector bugs.
        await Timer(1, unit="ns")
        dut.read_address_i.value = ra ^ (depth - 1)
        dut.write_address_i.value = wa ^ (depth - 1)
        dut.write_data_i.value = (data ^ mask) & mask
        dut.read_enable_i.value = not rd
        dut.write_enable_i.value = not wr
        await Timer(18, unit="ns")
        check()
        dut.clk_i.value = 0
        await Timer(19, unit="ns")
        check()
        dut.read_address_i.value = ra
        dut.write_address_i.value = wa
        dut.write_data_i.value = data & mask
        dut.read_enable_i.value = rd
        dut.write_enable_i.value = wr
        await Timer(1, unit="ns")
        check()
        expected["always"] = model.get(ra)
        expected["sync"] = model.get(wa)
        if rd:
            expected["enabled"] = model.get(ra)
            expected["held"] = model.get(wa)
        if wr:
            model[wa] = data & mask
        dut.clk_i.value = 1
        await Timer(1, unit="ns")
        cycle += 1
        check()

    addresses = sorted({0, 1, depth - 1, depth // 2,
                        min(1023, depth - 1), min(1024, depth - 1)} |
                       {a for bank in range(0, depth, 1024)
                        for a in (bank, min(bank + 1023, depth - 1))})
    # No assumptions about startup storage/output. Begin with reads before
    # writing, then establish known words with uninterrupted writes.
    await edge(0, 0, rd=False)
    for address in addresses:
        await edge(address, address, rng.getrandbits(width), wr=True, rd=False)
    for address in addresses:
        await edge(address, address)
    # Current collision returns old; prior-edge write collision bypasses.
    for k in range(12):
        await edge(0, 0, k & mask, wr=True)
    # Disabled output holds across physical commits to the held word and
    # across bank/address changes, then resumes with the current edge's word.
    for k in range(12):
        await edge(addresses[k % len(addresses)], 0, (~k) & mask, wr=True, rd=False)
    await edge(0, 0)
    # Isolated write must not be lost when write_enable drops (or the read
    # stays disabled); subsequent idle cycles must not replay it.
    await edge(0, depth - 1, mask, wr=True, rd=False)
    for _ in range(4):
        await edge(0, 0, 0, wr=False, rd=False)
    await edge(depth - 1, depth - 1)
    for _ in range(700):
        ra, wa = rng.choice(addresses), rng.choice(addresses)
        await edge(ra, wa, rng.getrandbits(width), wr=rng.randrange(4) != 0,
                   rd=rng.randrange(3) != 0)
    for address in addresses:
        await edge(address, address)
    assert cycle <= int(os.environ["DV_MAX_CYCLES"])

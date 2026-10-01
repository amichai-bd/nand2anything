"""Public tag sweep/data retention/read-first; no ROM or firmware dependency."""
import random
import cocotb
from cocotb.triggers import Timer


@cocotb.test()
async def cached_array_contract(dut):
    rng = random.Random(85)
    cycles = 0

    async def edge():
        nonlocal cycles
        cycles += 1
        assert cycles <= 1024
        dut.clk.value = 0
        await Timer(40, unit="ns")
        dut.clk.value = 1
        await Timer(40, unit="ns")

    for name in ("clk", "rst", "clear", "wr_en", "wr_address", "rd_address", "tag_wr_data", "data_wr_data"):
        getattr(dut, name).value = 0
    dut.rst.value = 1
    await edge()
    assert int(dut.tag_init_done.value) == 0
    assert int(dut.data_init_done.value) == 0
    dut.rst.value = 0
    for index in range(64):
        await edge()
        assert int(dut.tag_init_done.value) == int(index == 63)
        assert int(dut.data_init_done.value) == 1
    for index in range(64):
        dut.rd_address.value = index
        await edge()
        assert int(dut.tag_q.value) == 0

    data = [rng.getrandbits(128) for _ in range(64)]
    tags = [rng.getrandbits(100) for _ in range(64)]
    for index in range(64):
        dut.wr_address.value = index
        dut.tag_wr_data.value = tags[index]
        dut.data_wr_data.value = data[index]
        dut.wr_en.value = 1
        await edge()
    dut.wr_en.value = 0
    for index in range(64):
        dut.rd_address.value = index
        await edge()
        assert int(dut.tag_q.value) == tags[index]
        assert int(dut.data_q.value) == data[index]

    dut.rd_address.value = 7
    dut.wr_address.value = 7
    dut.wr_en.value = 1
    dut.tag_wr_data.value = tags[7] ^ 1
    dut.data_wr_data.value = data[7] ^ 1
    await edge()
    assert int(dut.tag_q.value) == tags[7], "read-first tag collision"
    assert int(dut.data_q.value) == data[7], "read-first data collision"
    tags[7] ^= 1
    data[7] ^= 1
    dut.wr_en.value = 0
    await edge()
    assert int(dut.tag_q.value) == tags[7]
    assert int(dut.data_q.value) == data[7]

    # Explicit invalidation sweeps tags, without clearing data arrays.
    dut.clear.value = 1
    await edge()
    assert int(dut.tag_init_done.value) == 0
    dut.clear.value = 0
    for index in range(64):
        await edge()
        assert int(dut.tag_init_done.value) == int(index == 63)
    for index in range(64):
        dut.rd_address.value = index
        await edge()
        assert int(dut.tag_q.value) == 0
        assert int(dut.data_q.value) == data[index]
    dut.rst.value = 1
    await edge()
    dut.rst.value = 0
    for _ in range(64):
        await edge()
    dut.rd_address.value = 7
    await edge()
    assert int(dut.data_q.value) == data[7], "reset must retain data array"
    assert int(dut.tag_q.value) == 0

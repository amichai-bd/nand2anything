"""Independent enabled-read/independent-write/OLD_DATA contract oracle.

Widths come from the public ports, so one testcase covers the 256 x 128
portable and Intel-stub fixture and the 2048 x 16 IHP fixture. Inputs change
1 ns after a rising edge, as from registers: the IHP backend samples the read
address on the falling edge, so a falling-edge drive would race it.
"""
import os
import cocotb
from cocotb.clock import Clock
from cocotb.triggers import RisingEdge, ReadOnly, Timer


@cocotb.test(timeout_time=20, timeout_unit="us")
async def enabled_sdp_contract(dut):
    seed = int(os.environ["DV_SEED"])
    data_width = len(dut.write_data_i)
    address_width = len(dut.write_address_i)
    assert len(dut.read_address_i) == address_width
    assert len(dut.read_data_o) == data_width
    depth = 1 << address_width
    mask = (1 << data_width) - 1
    last = depth - 1
    cocotb.log.info("enabled SDP seed=%d geometry=%dx%d", seed, depth, data_width)
    dut.read_enable_i.value = 0
    dut.write_enable_i.value = 0
    dut.read_address_i.value = 0
    dut.write_address_i.value = 0
    dut.write_data_i.value = 0
    cocotb.start_soon(Clock(dut.clk_i, 40, unit="ns").start())
    await RisingEdge(dut.clk_i)
    model = {}
    expected = None
    cycle = 0

    async def edge(rd, addr, wr=False, wa=0, data=0):
        nonlocal expected, cycle
        await Timer(1, unit="ns")
        dut.read_enable_i.value = rd
        dut.read_address_i.value = addr
        dut.write_enable_i.value = wr
        dut.write_address_i.value = wa
        dut.write_data_i.value = data
        # Read sees pre-write contents; disabled read retains prior result.
        if rd:
            expected = model[addr]
        if wr:
            model[wa] = data
        await RisingEdge(dut.clk_i)
        await ReadOnly()
        cycle += 1
        if expected is not None:
            assert int(dut.read_data_o.value) == expected, (
                f"cycle={cycle} rd={rd} addr={addr} wr={wr} wa={wa} "
                f"expected={expected:x} actual={int(dut.read_data_o.value):x}")

    a = 0x0123456789ABCDEF_FEDCBA9876543210 & mask
    b = 0xDEADBEEFCAFEBABE_1234567890ABCDEF & mask
    for addr, value in ((0, a), (1, b), (last, a ^ b)):
        await edge(0, addr, True, addr, value)
    await edge(1, 0)
    # Address toggles and writes to the last-read cell must not change q.
    await edge(0, last, True, 0, b)
    await edge(0, 1, True, last, b ^ a)
    await edge(0, 0)
    await edge(1, 0)
    await edge(1, 1, True, 1, a)  # OLD_DATA collision
    await edge(0, last, True, 1, a ^ b)  # Hold old result despite second write
    await edge(1, 1)
    await edge(1, last, True, 0, a)
    await edge(1, 0)
    assert cycle <= int(os.environ["DV_MAX_CYCLES"])

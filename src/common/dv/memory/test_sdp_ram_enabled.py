"""Independent enabled-read/independent-write/OLD_DATA contract oracle."""
import os
import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, RisingEdge, ReadOnly


@cocotb.test(timeout_time=20, timeout_unit="us")
async def enabled_sdp_contract(dut):
    seed = int(os.environ["DV_SEED"])
    cocotb.log.info("enabled SDP seed=%d geometry=256x128", seed)
    dut.read_enable_i.value = 0
    dut.write_enable_i.value = 0
    dut.read_address_i.value = 0
    dut.write_address_i.value = 0
    dut.write_data_i.value = 0
    cocotb.start_soon(Clock(dut.clk_i, 40, unit="ns").start())
    model = {}
    expected = None
    cycle = 0

    async def edge(rd, addr, wr=False, wa=0, data=0):
        nonlocal expected, cycle
        await FallingEdge(dut.clk_i)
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
                f"expected={expected:032x} actual={int(dut.read_data_o.value):032x}")

    a = 0x0123456789ABCDEF_FEDCBA9876543210
    b = 0xDEADBEEFCAFEBABE_1234567890ABCDEF
    for addr, value in ((0, a), (1, b), (255, a ^ b)):
        await edge(0, addr, True, addr, value)
    await edge(1, 0)
    # Address toggles and writes to the last-read cell must not change q.
    await edge(0, 255, True, 0, b)
    await edge(0, 1, True, 255, b ^ a)
    await edge(0, 0)
    await edge(1, 0)
    await edge(1, 1, True, 1, a)  # OLD_DATA collision
    await edge(0, 255, True, 1, a ^ b)  # Hold old result despite second write
    await edge(1, 1)
    await edge(1, 255, True, 0, a)
    await edge(1, 0)
    assert cycle <= int(os.environ["DV_MAX_CYCLES"])

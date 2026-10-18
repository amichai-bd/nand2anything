"""A blocked endpoint response must not silently consume queued console bytes."""
import cocotb
from cocotb.triggers import Timer


@cocotb.test()
async def console_backpressure(dut):
    for name in ("clk", "rst", "wr_valid", "wr_word", "wr_lanes", "phy_ready"):
        getattr(dut, name).value = 0
    received = []
    cycles = 0

    async def tick(**values):
        nonlocal cycles
        cycles += 1
        assert cycles <= 10000
        dut.clk.value = 0
        for name, value in values.items():
            getattr(dut, name).value = value
        await Timer(20, unit="ns")
        if dut.tx_valid.value:
            assert dut.phy_ready.value, "console popped while endpoint owned TX"
            received.append(int(dut.tx_byte.value))
        assert int(dut.dropped.value) == 0
        dut.clk.value = 1
        await Timer(20, unit="ns")

    async def write(value, lane):
        await tick(wr_valid=1, wr_word=value << (8 * lane), wr_lanes=1 << lane)
        await tick(wr_valid=0, wr_lanes=0)

    await tick(rst=1)
    await tick(rst=0)
    await write(0x83, 3)
    await write(6, 0)
    await write(0, 1)
    await write(3, 3)
    await write(1, 2)  # FIFO enable
    expected = list(range(0x40, 0x50))
    for byte in expected:
        await write(byte, 0)
    for _ in range(2500):
        await tick()
    assert not received and not dut.console_ready.value
    # Resume with repeated downstream stalls: preserve every byte and order.
    for index in range(6000):
        await tick(phy_ready=int(index % 317 >= 80))
        if len(received) == len(expected):
            break
    assert received == expected
    for _ in range(300):
        await tick(phy_ready=1)
    assert received == expected, "duplicate console byte after drain"

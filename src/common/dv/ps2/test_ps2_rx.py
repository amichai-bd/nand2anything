"""Public-pin boundary vectors; separately scheduled HDL execution required."""
import os
import cocotb
from cocotb.triggers import Timer
from src.common.dv.ps2.timing import contract_timing


@cocotb.test()
async def raw_frames(dut):
    clock_hz = int(os.environ["DV_CLOCK_HZ"])
    half_period_ns, timeout = contract_timing(clock_hz)
    await Timer(1, unit="ns")  # settle the fixture's public configuration output
    assert int(dut.configured_clock_hz_o.value) == clock_hz
    limit = int(os.environ.get("DV_MAX_CYCLES", "250000"))
    cycles, events = 0, []

    async def cycle(n=1, pins=None, phase=3):
        nonlocal cycles
        assert n >= 0
        assert 0 < phase < half_period_ns
        for i in range(n):
            cycles += 1
            assert cycles <= limit, f"cycle budget {cycles}/{limit}"
            dut.clk_i.value = 0
            await Timer(phase, unit="ns")
            if i == 0 and pins:
                for name, value in pins.items():
                    getattr(dut, name).value = value
            await Timer(half_period_ns - phase, unit="ns")
            event = tuple(int(getattr(dut, name).value) for name in
                          ("activity_o", "byte_valid_o", "byte_o", "parity_error_o",
                           "frame_error_o", "timeout_o"))
            if event[0] or event[1] or event[4] or event[5]:
                events.append((cycles, *event))
            dut.clk_i.value = 1
            await Timer(half_period_ns, unit="ns")

    async def reset():
        dut.reset_i.value = 1
        dut.enable_i.value = 1
        dut.abort_i.value = 0
        dut.ps2_clk_i.value = 1
        dut.ps2_data_i.value = 1
        await cycle(4)
        dut.reset_i.value = 0
        await cycle(4)
        events.clear()

    async def bit(value, phase=3):
        await cycle(8, {"ps2_clk_i": 1, "ps2_data_i": value}, phase)
        await cycle(8, {"ps2_clk_i": 0}, phase)

    def bits(value):
        data = [(value >> i) & 1 for i in range(8)]
        return [0, *data, 1 ^ (sum(data) & 1), 1]

    def received():
        return [(e[3], e[4], e[5]) for e in events if e[2]]

    await reset()
    for phase in (1, 7, 19):
        events.clear()
        for value in (0xe0, 0xf0, 0x75, 0, 255):
            for value_bit in bits(value):
                await bit(value_bit, phase)
        assert received() == [(v, 0, 0) for v in (0xe0, 0xf0, 0x75, 0, 255)]

    for parity_bad, stop in ((True, 1), (False, 0), (True, 0)):
        await reset()
        frame = bits(0x1c)
        frame[9] ^= int(parity_bad)
        frame[10] = stop
        for value in frame:
            await bit(value)
        assert received() == [(0x1c, int(parity_bad), 1 - stop)]

    await reset()
    await bit(1)
    assert not received() and sum(e[5] for e in events) == 1

    await reset()
    await bit(0)
    start = next(e[0] for e in events if e[1])
    await cycle(timeout - (cycles - start) - 1)
    assert not any(e[6] for e in events)
    await cycle()
    assert [e[0] for e in events if e[6]] == [start + timeout]
    assert not received()

    # Two synchronizer stages plus edge consumption: raw falling edge N-2
    # is consumed at N. At the deadline it must win over missing-edge timeout.
    await reset()
    await bit(0)
    start = next(e[0] for e in events if e[1])
    await cycle(8, {"ps2_clk_i": 1, "ps2_data_i": 0})
    await cycle(start + timeout - 3 - cycles)
    await cycle(3, {"ps2_clk_i": 0})
    assert events[-1][0] == start + timeout and events[-1][1]
    assert not any(e[6] for e in events)
    for value in [0] * 7 + [1, 1]:
        await bit(value)
    assert received() == [(0, 0, 0)]

    for boundary in range(11):
        for action in ("reset_i", "abort_i", "enable_i"):
            await reset()
            for value in bits(0x5a)[:boundary]:
                await bit(value, phase=7)
            events.clear()
            await cycle(4, {action: int(action != "enable_i"),
                            "ps2_clk_i": 1, "ps2_data_i": 1})
            await cycle(4, {action: int(action == "enable_i")})
            await cycle(timeout + 4)
            assert not any(e[2] or e[4] or e[5] or e[6] for e in events), (boundary, action, events)
            for value in bits(0xa5):
                await bit(value)
            assert received() == [(0xa5, 0, 0)], (boundary, action, events)
    dut._log.info("receiver boundary matrix PASS cycles=%d limit=%d clock_hz=%d period_ns=%d timeout_cycles=%d",
                  cycles, limit, clock_hz, 2 * half_period_ns, timeout)

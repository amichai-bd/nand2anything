"""Contract test for the common same-clock simple-dual-port RAM.

The oracle is the common memory HAS cycle contract, not either backend: every
rising edge captures the pre-edge word at the read address, an enabled write
lands after that sample, and a same-edge same-address read/write therefore
returns the complete old word. Widths come from the public ports so one
testcase covers the default geometry, the nand2doom geometry fixtures and the
Intel wrapper driven through the DV port stub.
"""
import os

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ReadOnly, RisingEdge, Timer


EXPECTED_CLOCK_HZ = 25_000_000


async def _cycle(dut, *, read_address: int, write_enable: bool = False,
                 write_address: int = 0, write_data: int = 0) -> int:
    # Inputs change just after the previous rising edge, as from registers.
    # The IHP backend samples the read address on the falling edge, so a
    # falling-edge drive would race it; every backend sees the same cycle.
    await Timer(1, unit="ns")
    dut.read_address_i.value = read_address
    dut.write_enable_i.value = int(write_enable)
    dut.write_address_i.value = write_address
    dut.write_data_i.value = write_data
    await RisingEdge(dut.clk_i)
    await ReadOnly()
    return int(dut.read_data_o.value)


@cocotb.test(timeout_time=40, timeout_unit="us")
async def sdp_ram_contract(dut) -> None:
    seed = int(os.environ["DV_SEED"])
    clock_hz = int(os.environ["DV_CLOCK_HZ"])
    max_cycles = int(os.environ["DV_MAX_CYCLES"])
    assert seed >= 0, f"seed must be non-negative: {seed}"
    assert clock_hz == EXPECTED_CLOCK_HZ, (
        f"clock contract mismatch: expected={EXPECTED_CLOCK_HZ} observed={clock_hz}"
    )
    assert max_cycles >= 24, f"cycle budget too small: {max_cycles}"
    clock_period_ns = 1_000_000_000 // clock_hz

    data_width = len(dut.write_data_i)
    address_width = len(dut.write_address_i)
    assert len(dut.read_address_i) == address_width
    assert len(dut.read_data_o) == data_width
    depth = 1 << address_width
    data_mask = (1 << data_width) - 1
    cocotb.log.info(
        "sdp_ram seed=%d clock_hz=%d max_cycles=%d geometry=%dx%d",
        seed, clock_hz, max_cycles, depth, data_width,
    )

    # Deterministic wide patterns that differ in every lane of a 141-bit word.
    def pattern(index: int) -> int:
        value = 0
        for lane in range(0, data_width, 8):
            value |= ((0xA5 + 0x37 * (lane // 8) + 0x59 * index) & 0xFF) << lane
        return value & data_mask

    model: dict[int, int] = {}
    cycle = 0

    def check(label: str, observed: int, expected: int, address: int) -> None:
        assert observed == expected, (
            f"cycle={cycle} {label} address={address} "
            f"expected=0x{expected:x} observed=0x{observed:x}"
        )

    a_min, a_max, a_one = 0, depth - 1, 1 % depth

    dut.read_address_i.value = 0
    dut.write_enable_i.value = 0
    dut.write_address_i.value = 0
    dut.write_data_i.value = 0
    cocotb.start_soon(Clock(dut.clk_i, clock_period_ns, unit="ns").start())

    # 1. Initialize three addresses; the read port looks elsewhere meanwhile.
    for index, address in enumerate((a_min, a_max, a_one)):
        other = a_max if address != a_max else a_min
        await _cycle(dut, read_address=other, write_enable=True,
                     write_address=address, write_data=pattern(index))
        cycle += 1
        model[address] = pattern(index)

    # 2. Independent registered reads of every initialized word, one per edge.
    for address in (a_min, a_max, a_one, a_min):
        observed = await _cycle(dut, read_address=address)
        cycle += 1
        check("registered read", observed, model[address], address)

    # 3. A write to a different address on the same edge does not disturb the
    #    read and lands for the next read of its own address.
    observed = await _cycle(dut, read_address=a_min, write_enable=True,
                            write_address=a_max, write_data=pattern(3))
    cycle += 1
    check("read beside distinct write", observed, model[a_min], a_min)
    model[a_max] = pattern(3)
    observed = await _cycle(dut, read_address=a_max)
    cycle += 1
    check("distinct write landed", observed, model[a_max], a_max)

    # 4. Same-edge same-address collision returns the complete old word; the
    #    new word is visible on the following read.
    old_value = model[a_one]
    new_value = pattern(4) ^ data_mask  # differs from the old word in every bit
    assert new_value != old_value
    observed = await _cycle(dut, read_address=a_one, write_enable=True,
                            write_address=a_one, write_data=new_value)
    cycle += 1
    check("read-first collision", observed, old_value, a_one)
    model[a_one] = new_value
    observed = await _cycle(dut, read_address=a_one)
    cycle += 1
    check("post-collision read", observed, model[a_one], a_one)

    # 5. write_enable low: write data and address are ignored.
    observed = await _cycle(dut, read_address=a_max, write_enable=False,
                            write_address=a_min, write_data=pattern(5))
    cycle += 1
    check("read during disabled write", observed, model[a_max], a_max)
    observed = await _cycle(dut, read_address=a_min)
    cycle += 1
    check("disabled write ignored", observed, model[a_min], a_min)

    # 6. No read enable exists: the output follows the read address on every
    #    edge, so alternating addresses alternate the output each edge.
    for address in (a_one, a_min, a_one, a_max):
        observed = await _cycle(dut, read_address=address)
        cycle += 1
        check("every-edge read", observed, model[address], address)

    # 7. A stable read address keeps reporting the stored word across edges
    #    while unrelated writes proceed (stable value, not a hold).
    for index in range(3):
        observed = await _cycle(dut, read_address=a_max, write_enable=True,
                                write_address=a_min, write_data=pattern(6 + index))
        cycle += 1
        check("stable address", observed, model[a_max], a_max)
        model[a_min] = pattern(6 + index)
    observed = await _cycle(dut, read_address=a_min)
    cycle += 1
    check("last unrelated write", observed, model[a_min], a_min)

    assert cycle <= max_cycles, f"cycle budget exceeded: {cycle}>{max_cycles}"

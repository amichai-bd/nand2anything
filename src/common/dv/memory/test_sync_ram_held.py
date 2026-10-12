"""Contract test for the common held-read RAM composition.

The oracle is the common memory HAS enabled-read-with-hold contract, not the
wrapper structure: at edge N with read_enable high the output after edge N
is the pre-edge word at address(N) (one-edge latency, read-first against a
same-edge write); with read_enable low the output after edge N equals the
output after edge N-1. Writes land whenever write_enable is high regardless
of read_enable. Startup output is unspecified until the first enabled read
has completed an edge. Widths come from the public ports so the same
testcase covers the default geometry, the 1024x8 Linux lane fixture and the
composition over the Intel backend through the DV port stub.
"""
import os

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, ReadOnly, RisingEdge


EXPECTED_CLOCK_HZ = 25_000_000


@cocotb.test(timeout_time=40, timeout_unit="us")
async def sync_ram_held_contract(dut) -> None:
    seed = int(os.environ["DV_SEED"])
    clock_hz = int(os.environ["DV_CLOCK_HZ"])
    max_cycles = int(os.environ["DV_MAX_CYCLES"])
    assert seed >= 0, f"seed must be non-negative: {seed}"
    assert clock_hz == EXPECTED_CLOCK_HZ, (
        f"clock contract mismatch: expected={EXPECTED_CLOCK_HZ} observed={clock_hz}"
    )
    assert max_cycles >= 40, f"cycle budget too small: {max_cycles}"
    clock_period_ns = 1_000_000_000 // clock_hz

    data_width = len(dut.write_data_i)
    address_width = len(dut.address_i)
    assert len(dut.read_data_o) == data_width
    depth = 1 << address_width
    data_mask = (1 << data_width) - 1
    cocotb.log.info("sync_ram_held seed=%d clock_hz=%d max_cycles=%d geometry=%dx%d",
                    seed, clock_hz, max_cycles, depth, data_width)

    def pattern(index: int) -> int:
        value = 0
        for lane in range(0, data_width, 8):
            value |= ((0x3C + 0x4D * (lane // 8) + 0x71 * index) & 0xFF) << lane
        return value & data_mask

    memory: dict[int, int] = {}
    held: int | None = None  # oracle output after the last edge; None = unspecified
    cycle = 0

    async def edge(*, address: int, write_enable: bool = False, write_data: int = 0,
                   read_enable: bool = False, label: str) -> int:
        """Drive one edge, apply the oracle, compare when the oracle is known."""
        nonlocal held, cycle
        await FallingEdge(dut.clk_i)
        dut.address_i.value = address
        dut.write_enable_i.value = int(write_enable)
        dut.write_data_i.value = write_data
        dut.read_enable_i.value = int(read_enable)
        await RisingEdge(dut.clk_i)
        cycle += 1
        # Oracle: enabled read samples the PRE-edge word; the write lands after.
        if read_enable:
            assert address in memory, f"cycle={cycle} {label}: read of uninitialized address {address}"
            held = memory[address]
        if write_enable:
            memory[address] = write_data & data_mask
        await ReadOnly()
        observed = int(dut.read_data_o.value)
        if held is not None:
            assert observed == held, (
                f"cycle={cycle} {label} address={address} read_enable={int(read_enable)} "
                f"write_enable={int(write_enable)} expected=0x{held:x} observed=0x{observed:x}"
            )
        return observed

    a_min, a_max, a_one, a_two = 0, depth - 1, 1 % depth, 2 % depth

    dut.address_i.value = 0
    dut.write_enable_i.value = 0
    dut.write_data_i.value = 0
    dut.read_enable_i.value = 0
    cocotb.start_soon(Clock(dut.clk_i, clock_period_ns, unit="ns").start())

    # (h) Startup: writes with the read disabled; the output is unspecified
    #     and the oracle stays None, so nothing is compared yet.
    for index, address in enumerate((a_min, a_max, a_one)):
        await edge(address=address, write_enable=True, write_data=pattern(index),
                   label="initializing write")

    # (a) Enabled reads of the three words, one edge each.
    for address in (a_min, a_max, a_one):
        await edge(address=address, read_enable=True, label="enabled read")

    # (b) Disabled for five edges while the address AND write traffic change:
    #     the output stays frozen at the last enabled value (a_one's word).
    frozen = held
    for index in range(5):
        address = (a_two + index) % depth
        await edge(address=address, write_enable=True, write_data=pattern(10 + index),
                   label="disabled read during traffic")
        assert held == frozen
    # (f) Also write the frozen address itself while disabled: the hold is a
    #     register, not a live read, so the output must not change.
    await edge(address=a_one, write_enable=True, write_data=pattern(15),
               label="disabled read, frozen address written")
    assert held == frozen
    await edge(address=a_max, label="idle disabled edge")

    # (c) Re-enable: the new word (written in (f)) appears one edge later.
    await edge(address=a_one, read_enable=True, label="re-enabled read")
    assert held == pattern(15)

    # (d) Enabled read plus same-address write on one edge: OLD word now,
    #     the new word on the next enabled read.
    await edge(address=a_max, read_enable=True, write_enable=True,
               write_data=pattern(20), label="enabled read-first collision")
    assert held == pattern(1)
    await edge(address=a_max, read_enable=True, label="post-collision enabled read")
    assert held == pattern(20)

    # (e) Disabled read plus same-address write: output unchanged, then an
    #     enabled read returns the new word.
    await edge(address=a_min, write_enable=True, write_data=pattern(21),
               label="disabled read with same-address write")
    assert held == pattern(20)
    await edge(address=a_min, read_enable=True, label="enabled read after disabled write")
    assert held == pattern(21)

    # (g) read_enable toggling every edge over changing addresses.
    for index, address in enumerate((a_one, a_two, a_max, a_min, a_one, a_two)):
        await edge(address=address, read_enable=(index % 2 == 0), label="toggling read enable")

    # Every enabled read of the traffic addresses returns what was written.
    for index in range(5):
        address = (a_two + index) % depth
        await edge(address=address, read_enable=True, label="readback of traffic writes")
        assert held == memory[address]

    assert cycle <= max_cycles, f"cycle budget exceeded: {cycle}>{max_cycles}"

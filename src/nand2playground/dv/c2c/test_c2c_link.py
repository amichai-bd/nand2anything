"""Full-duplex stress of two crossed c2c links on independent clocks."""
import os
import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge, Timer

# (clock A ps, clock B ps, B start offset ps): equal-but-shifted, slightly
# slower, slightly faster and much slower peers.
CLOCK_PLANS = ((40_000, 40_000, 13_000), (40_000, 41_334, 0),
               (40_000, 38_462, 7_000), (40_000, 97_000, 21_000))
BYTES_PER_DIRECTION = 600
UP_TIMEOUT_CYCLES = 200


class Side:
    """Byte-stream driver and monitor for one link instance."""

    def __init__(self, dut, name, rng):
        self.clk = getattr(dut, f"clk_{name}")
        self.rst = getattr(dut, f"rst_{name}")
        self.tx_valid = getattr(dut, f"tx_valid_{name}")
        self.tx_byte = getattr(dut, f"tx_byte_{name}")
        self.tx_ready = getattr(dut, f"tx_ready_{name}")
        self.rx_valid = getattr(dut, f"rx_valid_{name}")
        self.rx_byte = getattr(dut, f"rx_byte_{name}")
        self.rx_ready = getattr(dut, f"rx_ready_{name}")
        self.link_up = getattr(dut, f"link_up_{name}")
        self.rng = rng
        self.to_send = []
        self.received = []
        self.running = False
        self.hold_rx = False

    def idle(self):
        self.tx_valid.value = 0
        self.tx_byte.value = 0
        self.rx_ready.value = 0

    async def run(self):
        """Offer bytes and accept bytes with random gaps on this clock."""
        while self.running:
            await FallingEdge(self.clk)
            offer = bool(self.to_send) and self.rng.random() < 0.7
            self.tx_valid.value = int(offer)
            self.tx_byte.value = self.to_send[0] if offer else 0
            self.rx_ready.value = int(not self.hold_rx and self.rng.random() < 0.6)
            await ReadOnly()
            if offer and int(self.tx_ready.value):
                self.to_send.pop(0)
            if int(self.rx_valid.value) and int(self.rx_ready.value):
                self.received.append(int(self.rx_byte.value))
        await FallingEdge(self.clk)
        self.idle()


async def wait_up(side, other):
    for _ in range(UP_TIMEOUT_CYCLES):
        await RisingEdge(side.clk)
        if int(side.link_up.value) and int(other.link_up.value):
            return
    raise AssertionError("link did not come up")


async def transfer(dut, a, b, rng, label):
    """Send random bytes both ways at once and require exact, ordered delivery."""
    a_data = [rng.randrange(256) for _ in range(BYTES_PER_DIRECTION)]
    b_data = [rng.randrange(256) for _ in range(BYTES_PER_DIRECTION)]
    a.to_send, b.to_send = list(a_data), list(b_data)
    a.received, b.received = [], []
    a.running = b.running = True
    tasks = [cocotb.start_soon(a.run()), cocotb.start_soon(b.run())]
    cycles = 0
    while len(a.received) < len(b_data) or len(b.received) < len(a_data):
        await RisingEdge(a.clk)
        cycles += 1
        assert cycles < 60 * BYTES_PER_DIRECTION, f"{label}: transfer stalled"
        assert int(a.link_up.value) and int(b.link_up.value), f"{label}: link dropped"
    a.running = b.running = False
    for task in tasks:
        await task
    assert b.received == a_data, f"{label}: A->B stream corrupted"
    assert a.received == b_data, f"{label}: B->A stream corrupted"
    dut._log.info("%s: %d bytes each way in %d A-cycles (%.1f cycles/byte)",
                  label, BYTES_PER_DIRECTION, cycles, cycles / BYTES_PER_DIRECTION)


async def interrupted(dut, a, b, rng, label, victim, stall):
    """Reset one side while bytes are in flight, then require a clean restart.

    With ``stall`` set, B stops accepting, so A holds a back-pressured high
    nibble (REQ toggled, ACK withheld) and B a full byte register at reset.
    Without it the reset lands at a random point of a running full-duplex
    stream, between nibbles, with a buffered low nibble or a pending toggle.
    """
    a.to_send = [rng.randrange(256) for _ in range(BYTES_PER_DIRECTION)]
    b.to_send = [rng.randrange(256) for _ in range(BYTES_PER_DIRECTION)]
    a.received, b.received = [], []
    b.hold_rx = stall
    a.running = b.running = True
    tasks = [cocotb.start_soon(a.run()), cocotb.start_soon(b.run())]
    await ClockCycles(dut.clk_a, rng.randrange(40, 4000))
    assert a.to_send and b.to_send, f"{label}: stream ended before the reset"
    hit, other = (a, b) if victim == "a" else (b, a)
    await FallingEdge(hit.clk)
    hit.rst.value = 1
    for _ in range(UP_TIMEOUT_CYCLES):
        await RisingEdge(other.clk)
        if not int(other.link_up.value):
            break
    else:
        raise AssertionError(f"{label}: peer kept the link up through a reset")
    a.running = b.running = False
    for task in tasks:
        await task
    b.hold_rx = False
    await ClockCycles(hit.clk, rng.randrange(1, 6))
    hit.rst.value = 0
    await wait_up(a, b)
    await transfer(dut, a, b, rng, label)


@cocotb.test()
async def link_stress(dut):
    seed = int(os.environ.get("DV_SEED", "1"))
    rng = random.Random(seed)
    dut._log.info("c2c link stress seed=%d", seed)
    a, b = Side(dut, "a", rng), Side(dut, "b", rng)
    dut.absent_a.value = 0
    dut.absent_b.value = 0

    for period_a, period_b, offset in CLOCK_PLANS:
        label = f"A={period_a}ps B={period_b}ps"
        a.idle()
        b.idle()
        dut.rst_a.value = 1
        dut.rst_b.value = 1
        clocks = [cocotb.start_soon(Clock(dut.clk_a, period_a, unit="ps").start())]
        await Timer(offset + 1, unit="ps")
        clocks.append(cocotb.start_soon(Clock(dut.clk_b, period_b, unit="ps").start()))
        await ClockCycles(dut.clk_b, 4)
        await ClockCycles(dut.clk_a, 4)
        assert not int(dut.link_up_a.value) and not int(dut.link_up_b.value)
        dut.rst_a.value = 0
        await ClockCycles(dut.clk_a, 3)
        dut.rst_b.value = 0
        await wait_up(a, b)
        await transfer(dut, a, b, rng, label)

        # A peer reset drops the link on both sides; the link comes back with
        # fresh handshake state and carries a new exact stream.
        dut.rst_b.value = 1
        for _ in range(UP_TIMEOUT_CYCLES):
            await RisingEdge(dut.clk_a)
            if not int(dut.link_up_a.value):
                break
        else:
            raise AssertionError(f"{label}: A kept the link up while B was in reset")
        await ClockCycles(dut.clk_b, 2)
        dut.rst_b.value = 0
        await wait_up(a, b)
        await transfer(dut, a, b, rng, label + " after B reset")

        # An unconfigured peer (pins at pull-up) is absent, not a stream of
        # ones; reconfiguring it brings the link back.
        dut.absent_b.value = 1
        dut.rst_b.value = 1
        await ClockCycles(dut.clk_a, 20)
        assert not int(dut.link_up_a.value), f"{label}: link up with absent peer"
        dut.absent_b.value = 0
        dut.rst_b.value = 0
        await wait_up(a, b)
        await transfer(dut, a, b, rng, label + " after B absent")

        for victim, stall in (("b", False), ("a", False), ("a", True), ("b", True)):
            await interrupted(dut, a, b, rng,
                              f"{label} after {victim.upper()} reset mid-stream"
                              f"{' with stalled receiver' if stall else ''}",
                              victim, stall)

        for clock in clocks:
            clock.cancel()

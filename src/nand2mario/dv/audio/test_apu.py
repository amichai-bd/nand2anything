"""Public-port checks of the powered-off APU gateway against the model."""
import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, ReadOnly, RisingEdge

from .apu_model import REGISTER_START, WAVE_END, WAVE_START, ApuModel

CLOCK_PERIOD_NS = 40
DATA_KIND = 1
UNCLAIMED = (0xFF00, 0xFF0F, 0xFF40, 0xFF46, 0xFF7F, 0xFE9F, 0x0000, 0xFFFF)


def request_word(valid, write, address, data):
    return (valid << 27) | (write << 26) | (DATA_KIND << 24) | (address << 8) | data


def response_fields(word):
    return (word >> 9) & 1, (word >> 8) & 1, word & 0xFF


class Bench:
    def __init__(self, dut):
        self.dut = dut
        self.model = ApuModel()

    async def access(self, write, address, data=0):
        d = self.dut
        await FallingEdge(d.clk_i)
        d.io_request_i.value = request_word(1, write, address, data)
        await ReadOnly()
        valid, fault, read = response_fields(int(d.io_response_o.value))
        selected = int(d.io_selected_o.value)
        want_selected = self.model.selected(address)
        assert selected == want_selected, (hex(address), selected)
        if want_selected:
            assert valid == 1 and fault == 0, (hex(address), valid, fault)
            if not write:
                assert read == self.model.read(address), (hex(address), hex(read), hex(self.model.read(address)))
        else:
            assert valid == 0, (hex(address), 'unclaimed address answered')
        await RisingEdge(d.clk_i)
        if write and want_selected:
            self.model.write(address, data)
        await FallingEdge(d.clk_i)
        d.io_request_i.value = 0
        return read

    async def read_all(self):
        for address in range(REGISTER_START, WAVE_END + 1):
            await self.access(0, address)


@cocotb.test()
async def apu_contract(dut):
    rng = random.Random(int(cocotb.RANDOM_SEED))
    cocotb.start_soon(Clock(dut.clk_i, CLOCK_PERIOD_NS, unit='ns').start())
    bench = Bench(dut)
    dut.io_request_i.value = 0
    dut.reset_i.value = 1
    for _ in range(2):
        await RisingEdge(dut.clk_i)
    await FallingEdge(dut.clk_i)
    dut.reset_i.value = 0

    # Reset state: masks, NR52 power off, wave RAM cleared.
    await bench.read_all()
    assert bench.model.read(0xFF26) == 0x70
    # Register writes are ignored with power off: $00 then $FF everywhere.
    for value in (0x00, 0xFF, 0x80):
        for address in range(REGISTER_START, WAVE_START):
            await bench.access(1, address, value)
        await bench.read_all()
    # Wave RAM: two full patterns, then random byte writes.
    for pattern in ([i * 0x11 for i in range(16)], [0xFF - 0x10 * i for i in range(16)]):
        for i, value in enumerate(pattern):
            await bench.access(1, WAVE_START + i, value)
        for i, value in enumerate(pattern):
            assert await bench.access(0, WAVE_START + i) == value
    for _ in range(200):
        address = rng.randrange(REGISTER_START, WAVE_END + 1)
        await bench.access(rng.random() < 0.5, address, rng.randrange(256))
    # Outside the range: never selected, never answered.
    for address in UNCLAIMED:
        await bench.access(rng.random() < 0.5, address, 0x5A)
    # A write without valid does not land.
    await FallingEdge(dut.clk_i)
    dut.io_request_i.value = request_word(0, 1, WAVE_START, 0xA5)
    await RisingEdge(dut.clk_i)
    await FallingEdge(dut.clk_i)
    dut.io_request_i.value = 0
    await bench.access(0, WAVE_START)
    # Reset clears wave RAM again.
    dut.reset_i.value = 1
    await RisingEdge(dut.clk_i)
    await FallingEdge(dut.clk_i)
    dut.reset_i.value = 0
    bench.model.reset()
    await bench.read_all()

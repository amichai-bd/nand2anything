"""Directed checks of the on-chip cartridge backing on its public ports: the
load port, ROM reads, cartridge RAM writes and reads, address truncation to
the parameterized sizes, the one-edge response, reset behavior, and the
rejection of a ROM write through the port (expected-fatal testcase)."""
import os
import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, ReadOnly, RisingEdge

CLOCK_PERIOD_NS = 40
ROM_BYTES, RAM_BYTES = 65536, 16384   # the registry's parameters for this target


def request_word(valid, write, ram, address, data):
    return (valid << 31) | (write << 30) | (ram << 29) | (address << 8) | data


def response_fields(word):
    return (word >> 8) & 1, word & 0xFF


class Bench:
    def __init__(self, dut, seed):
        self.dut = dut
        self.rng = random.Random(seed)
        self.bound = int(os.environ['DV_MAX_CYCLES'])
        self.cycles = 0
        self.rom = {}
        self.ram = {}

    def idle(self):
        d = self.dut
        d.request_i.value = 0
        d.load_write_i.value = 0
        d.load_address_i.value = 0
        d.load_data_i.value = 0

    def power_up(self):
        """Stores have no power-up value: seeded nonzero garbage everywhere."""
        for store in (self.dut.u_rom.memory, self.dut.u_ram.memory):
            for index in range(len(store)):
                store[index].value = self.rng.randrange(1, 256)

    async def edge(self):
        self.cycles += 1
        assert self.cycles <= self.bound, 'finite simulation bound exceeded'
        await RisingEdge(self.dut.clk_i)

    async def reset(self, cycles=2):
        d = self.dut
        await FallingEdge(d.clk_i)
        d.reset_i.value = 1
        d.request_i.value = 0
        for _ in range(cycles):
            await self.edge()
        await FallingEdge(d.clk_i)
        d.reset_i.value = 0

    async def load(self, address, byte):
        d = self.dut
        await FallingEdge(d.clk_i)
        d.load_write_i.value = 1
        d.load_address_i.value = address
        d.load_data_i.value = byte
        await self.edge()
        await FallingEdge(d.clk_i)
        d.load_write_i.value = 0
        self.rom[address % ROM_BYTES] = byte

    async def transact(self, address, ram=False, write=False, data=0):
        """One backing request; returns (read_data, latency) and checks that
        ready is high, exactly one response arrives, and nothing follows."""
        d = self.dut
        await FallingEdge(d.clk_i)
        d.request_i.value = request_word(1, int(write), int(ram), address, data)
        await ReadOnly()
        assert int(d.ready_o.value) == 1, 'the on-chip backing is always ready'
        valid, _ = response_fields(int(d.response_o.value))
        assert not valid, 'no response before acceptance'
        await self.edge()
        await FallingEdge(d.clk_i)
        d.request_i.value = 0
        await ReadOnly()
        valid, read_data = response_fields(int(d.response_o.value))
        assert valid, f'response must follow one edge after acceptance ({address:06x})'
        await self.edge()
        await FallingEdge(d.clk_i)
        await ReadOnly()
        valid, _ = response_fields(int(d.response_o.value))
        assert not valid, 'exactly one response per request'
        await self.edge()
        if write:
            self.ram[address % RAM_BYTES] = data
        return read_data, 1

    async def read_rom(self, address):
        data, _ = await self.transact(address)
        expected = self.rom[address % ROM_BYTES]
        assert data == expected, f'ROM {address:06x} observed {data:02x} expected {expected:02x}'
        return data

    async def read_ram(self, address):
        data, _ = await self.transact(address, ram=True)
        expected = self.ram[address % RAM_BYTES]
        assert data == expected, f'RAM {address:06x} observed {data:02x} expected {expected:02x}'
        return data

    async def write_ram(self, address, data):
        await self.transact(address, ram=True, write=True, data=data)


@cocotb.test(timeout_time=20, timeout_unit='ms')
async def backing_contract(dut):
    seed = int(os.environ['DV_SEED'])
    assert int(os.environ['DV_CLOCK_HZ']) == 25_000_000
    cocotb.log.info('nand2mario cartridge backing seed=%d (directed)', seed)
    b = Bench(dut, seed)
    b.idle()
    b.power_up()
    cocotb.start_soon(Clock(dut.clk_i, CLOCK_PERIOD_NS, unit='ns').start())
    await b.reset()

    # Load: a seeded sparse set of ROM bytes including both ends, the first
    # ones while reset is held (the load port ignores reset).
    addresses = sorted({0, 1, 0x147, 0x3FFF, 0x4000, 0x7FFF, 0x8000, ROM_BYTES - 1}
                       | {b.rng.randrange(ROM_BYTES) for _ in range(400)})
    await FallingEdge(dut.clk_i)
    dut.reset_i.value = 1
    for address in addresses[:8]:
        await b.load(address, b.rng.randrange(256))
    await FallingEdge(dut.clk_i)
    dut.reset_i.value = 0
    for address in addresses[8:]:
        await b.load(address, b.rng.randrange(256))
    for address in addresses:
        await b.read_rom(address)
    # Address bits above the store size are ignored (the mapper may present a
    # 2 MiB address to a smaller backing).
    for address in (0, 0x7FFF, ROM_BYTES - 1):
        for alias in (ROM_BYTES, 3 * ROM_BYTES, (1 << 21) - ROM_BYTES):
            assert await b.read_rom(alias + address) == b.rom[address]

    # A load write and a read of the same byte on one edge: the read returns
    # the old byte (store port B is read-first against port A).
    target, old, new = addresses[5], b.rom[addresses[5]], b.rom[addresses[5]] ^ 0x5A
    await FallingEdge(dut.clk_i)
    dut.load_write_i.value = 1
    dut.load_address_i.value = target
    dut.load_data_i.value = new
    dut.request_i.value = request_word(1, 0, 0, target, 0)
    await b.edge()
    await FallingEdge(dut.clk_i)
    dut.load_write_i.value = 0
    dut.request_i.value = 0
    await ReadOnly()
    valid, data = response_fields(int(dut.response_o.value))
    assert (valid, data) == (1, old), ('read-first collision', valid, data, old)
    await b.edge()
    b.rom[target] = new
    assert await b.read_rom(target) == new

    # Cartridge RAM: writes answered one edge later, read back at both ends
    # and at random offsets; the ROM is untouched; address bits above the RAM
    # size are ignored.
    ram_addresses = sorted({0, 1, RAM_BYTES - 1, 0x1FFF, 0x2000} | {b.rng.randrange(RAM_BYTES) for _ in range(64)})
    for address in ram_addresses:
        await b.write_ram(address, (address * 13 + 7) & 0xFF)
    for address in ram_addresses:
        await b.read_ram(address)
    await b.write_ram(RAM_BYTES + 5, 0xA5)
    assert await b.read_ram(5) == 0xA5
    await b.write_ram(5, 0x3C)
    assert await b.read_ram((1 << 15) - RAM_BYTES + 5) == 0x3C
    for address in addresses[:16]:
        await b.read_rom(address)
    # Back-to-back write then read of one byte observes the new value.
    await b.write_ram(0x123, 0x11)
    await b.write_ram(0x123, 0x22)
    assert await b.read_ram(0x123) == 0x22

    # Reset: a pending response is dropped; both stores keep their contents;
    # a load during reset lands.
    await FallingEdge(dut.clk_i)
    dut.request_i.value = request_word(1, 0, 0, addresses[3], 0)
    await b.edge()
    await FallingEdge(dut.clk_i)
    dut.request_i.value = 0
    dut.reset_i.value = 1
    await b.edge()
    await ReadOnly()
    assert not response_fields(int(dut.response_o.value))[0], 'reset drops the response'
    await b.load(addresses[7], 0x99)
    await FallingEdge(dut.clk_i)
    dut.reset_i.value = 0
    assert await b.read_rom(addresses[7]) == 0x99
    for address in addresses[:4] + ram_addresses[:0]:
        await b.read_rom(address)
    for address in ram_addresses[:8]:
        await b.read_ram(address)
    cocotb.log.info('cartridge backing checks passed seed=%d cycles=%d', seed, b.cycles)


@cocotb.test(timeout_time=2, timeout_unit='ms')
async def rom_write_is_rejected(dut):
    """Expected failure: a ROM write through the backing port trips the
    `rom_write_rejected` assertion. Acceptance is the named fatal."""
    seed = int(os.environ['DV_SEED'])
    cocotb.log.info('nand2mario cartridge backing negative control seed=%d', seed)
    b = Bench(dut, seed)
    b.idle()
    cocotb.start_soon(Clock(dut.clk_i, CLOCK_PERIOD_NS, unit='ns').start())
    await b.reset()
    await FallingEdge(dut.clk_i)
    dut.request_i.value = request_word(1, 1, 0, 0x1234, 0x56)
    for _ in range(4):
        await b.edge()
    raise AssertionError('the ROM write through the backing port was not rejected by the RTL assertion')

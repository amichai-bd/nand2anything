"""Public-port checks of the nand2mario memory map against the Python model."""
import os
import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, ReadOnly, RisingEdge

from .memory_model import OPEN_BUS, REGIONS, GameBoyMemory, boundaries, destination

CLOCK_PERIOD_NS = 40
FETCH, DATA, STACK = 0, 1, 2


def request_word(valid, write, kind, address, data):
    return (valid << 27) | (write << 26) | (kind << 24) | (address << 8) | data


def response_fields(word):
    return (word >> 9) & 1, (word >> 8) & 1, word & 0xFF


class Bench:
    """Drives one requester, observes one response per request, and plays the
    peripheral port responder with a programmable delay and fault."""

    def __init__(self, dut, seed):
        self.dut = dut
        self.rng = random.Random(seed)
        self.bound = int(os.environ['DV_MAX_CYCLES'])
        self.cycles = 0
        self.io_delay = 0
        self.io_fault = False
        self.io_data = OPEN_BUS
        self.io_requests = []
        self.io_writes = []
        self.model = GameBoyMemory(io_read=lambda a: self.io_data,
                                   io_write=lambda a, v: self.io_writes.append((a, v)), strict=False)
        self.undefined_reads = 0

    def power_up(self):
        """Stores have no power-up value: fill every byte with seeded garbage
        through the simulator before the first edge so the checks cannot rely
        on the simulator's default zeros."""
        for store in (self.dut.u_rom, self.dut.u_vram, self.dut.u_wram, self.dut.u_oam, self.dut.u_hram):
            for index in range(len(store.memory)):
                store.memory[index].value = self.rng.randrange(1, 256)

    def idle(self):
        d = self.dut
        d.request_i.value = 0
        d.io_response_i.value = 0
        d.rom_load_write_i.value = 0
        d.rom_load_address_i.value = 0
        d.rom_load_data_i.value = 0
        d.ppu_vram_read_i.value = 0
        d.ppu_vram_address_i.value = 0
        d.vram_blocked_i.value = 0
        d.oam_blocked_i.value = 0

    async def ppu_read(self, offset):
        """One PPU VRAM port read: sampled on an edge, data valid the next cycle."""
        d = self.dut
        await FallingEdge(d.clk_i)
        d.ppu_vram_read_i.value = 1
        d.ppu_vram_address_i.value = offset
        await self.edge()
        await FallingEdge(d.clk_i)
        d.ppu_vram_read_i.value = 0
        await ReadOnly()
        assert int(d.ppu_vram_valid_o.value) == 1, 'PPU read must be answered on the next cycle'
        data = int(d.ppu_vram_data_o.value)
        await self.edge()
        await ReadOnly()
        assert int(d.ppu_vram_valid_o.value) == 0, 'PPU valid must fall without a read'
        return data

    async def edge(self):
        """Advance one system edge within the finite bound."""
        self.cycles += 1
        assert self.cycles <= self.bound, 'finite simulation bound exceeded'
        await RisingEdge(self.dut.clk_i)

    async def reset(self, cycles=2):
        d = self.dut
        await FallingEdge(d.clk_i)
        d.reset_i.value = 1
        self.idle()
        for _ in range(cycles):
            await self.edge()
        await FallingEdge(d.clk_i)
        d.reset_i.value = 0
        self.model.ie = 0

    async def load_rom(self, image):
        d = self.dut
        for address, byte in enumerate(image):
            await FallingEdge(d.clk_i)
            d.rom_load_write_i.value = 1
            d.rom_load_address_i.value = address
            d.rom_load_data_i.value = byte
            await self.edge()
        await FallingEdge(d.clk_i)
        d.rom_load_write_i.value = 0
        self.model.load_rom(image)

    async def transact(self, address, write=False, data=0, kind=None, hold_after=1,
                       expect_blocked=False):
        """One request; returns (read_data, latency) and checks the protocol.

        Values are sampled in the read-only phase before each rising edge,
        exactly what the requester sees at that edge. Latency counts edges
        after the acceptance edge until the edge that samples the response.
        A PPU-blocked access reads open bus and leaves the model unchanged.
        """
        d = self.dut
        if kind is None:
            kind = STACK if write and self.rng.random() < 0.3 else (DATA if write else self.rng.choice((FETCH, DATA, STACK)))
        word = request_word(1, int(write), kind, address, data)
        name, _ = destination(address)
        await FallingEdge(d.clk_i)
        d.request_i.value = word
        d.io_response_i.value = 0
        edges, io_seen, io_wait = 0, False, self.io_delay
        for _ in range(16):
            await ReadOnly()
            valid, fault, read_data = response_fields(int(d.response_o.value))
            await self.edge()
            edges += 1
            if valid:
                break
            await FallingEdge(d.clk_i)
            io_request = int(d.io_request_o.value)
            if (io_request >> 27) & 1:
                assert io_request & ((1 << 27) - 1) == word & ((1 << 27) - 1), 'peripheral port must forward the held request'
                io_seen = True
                # Play the peripheral: respond io_delay cycles after the forward.
                if io_wait == 0:
                    d.io_response_i.value = (1 << 9) | (int(self.io_fault) << 8) | self.io_data
                else:
                    io_wait -= 1
        else:
            raise AssertionError(f'no response within 16 edges for address {address:04x}')
        assert io_seen == (name == 'io'), f'peripheral forward mismatch for {address:04x}'
        if io_seen:
            self.io_requests.append((address, int(write), data))
        # The requester withdraws after the sampling edge; no second response
        # and no peripheral forward may follow while the bus is idle.
        await FallingEdge(d.clk_i)
        d.request_i.value = 0
        d.io_response_i.value = 0
        for _ in range(hold_after):
            await ReadOnly()
            spurious, _, _ = response_fields(int(d.response_o.value))
            assert not spurious, f'response without a request after {address:04x}'
            assert not (int(d.io_request_o.value) >> 27) & 1, 'peripheral forward without a request'
            await self.edge()
            await FallingEdge(d.clk_i)
        expected_fault = int(name == 'io' and self.io_fault)
        assert fault == expected_fault, (f'fault {fault} expected {expected_fault} at {address:04x}')
        if expect_blocked:
            assert write or read_data == OPEN_BUS, f'blocked read {address:04x} returned {read_data:02x}'
        elif write:
            self.model[address] = data
        elif self.model.is_defined(address):
            expected = self.model[address]
            assert read_data == expected, (
                f'read {address:04x} ({name}) observed {read_data:02x} expected {expected:02x}')
        else:
            # Undefined store byte: protocol and latency are checked, the value
            # is not; the HAS gives it no power-up contract.
            self.undefined_reads += 1
        return read_data, edges - 1

    async def read(self, address, **kw):
        data, _ = await self.transact(address, **kw)
        return data

    async def write(self, address, data, **kw):
        await self.transact(address, write=True, data=data, **kw)


@cocotb.test(timeout_time=10, timeout_unit='ms')
async def memory_map_contract(dut):
    seed = int(os.environ['DV_SEED'])
    assert int(os.environ['DV_CLOCK_HZ']) == 25_000_000
    cocotb.log.info('nand2mario memory map seed=%d', seed)
    b = Bench(dut, seed)
    b.idle()
    b.power_up()
    cocotb.start_soon(Clock(dut.clk_i, CLOCK_PERIOD_NS, unit='ns').start())
    await b.reset()

    # ROM arrives through the load port: a seeded image, loaded partly during
    # reset to show the port ignores reset, is read back at both ends.
    image = bytes(b.rng.randrange(256) for _ in range(32768))
    await FallingEdge(dut.clk_i)
    dut.reset_i.value = 1
    await b.load_rom(image[:256])
    await FallingEdge(dut.clk_i)
    dut.reset_i.value = 0
    await b.load_rom(image)
    for address in (0x0000, 0x0001, 0x00FF, 0x0100, 0x3FFF, 0x4000, 0x7FFE, 0x7FFF):
        data, latency = await b.transact(address)
        assert latency == 1, f'internal latency {latency} at {address:04x}'
        assert data == image[address]

    # ROM writes are ignored; the response still arrives exactly once.
    await b.write(0x0000, image[0] ^ 0xFF)
    await b.write(0x7FFF, image[0x7FFF] ^ 0xFF)
    assert await b.read(0x0000) == image[0] and await b.read(0x7FFF) == image[0x7FFF]

    # Every region boundary: write a distinct byte, read it back through the
    # model's expectation (stores keep it, open-bus/ROM destinations do not).
    for address in boundaries():
        value = (address * 7 + 3) & 0xFF
        await b.write(address, value)
        data, latency = await b.transact(address)
        assert latency == 1, f'latency {latency} at boundary {address:04x}'
        name, _ = destination(address)
        if name in ('cart_ram', 'unusable', 'io'):
            assert data == OPEN_BUS
        elif name != 'rom':
            assert data == value
    for address in (0xA000, 0xB123, 0xBFFF, 0xFEA0, 0xFEC7, 0xFEFF):
        assert await b.read(address) == OPEN_BUS

    # Echo aliasing in both directions and at both ends of the window.
    await b.write(0xC000, 0x11)
    assert await b.read(0xE000) == 0x11
    await b.write(0xFDFF, 0x22)
    assert await b.read(0xDDFF) == 0x22
    await b.write(0xE5A5, 0x33)
    assert await b.read(0xC5A5) == 0x33
    await b.write(0xDE00, 0x44)   # beyond the echo window: no alias exists
    assert await b.read(0xC000) == 0x11 and await b.read(0xDE00) == 0x44

    # IE keeps all eight bits for readback; the CPU sees the low five.
    for value in (0xFF, 0x00, 0xE5, 0x1F, 0xA0):
        await b.write(0xFFFF, value)
        assert await b.read(0xFFFF) == value
        assert int(dut.interrupt_enable_o.value) == value & 0x1F
    await b.write(0xFF80, 0x5A)
    await b.write(0xFFFE, 0xA5)
    assert await b.read(0xFF80) == 0x5A and await b.read(0xFFFE) == 0xA5
    assert await b.read(0xFFFF) == 0xA0

    # OAM and VRAM ends; the unusable window never aliases OAM.
    await b.write(0xFE00, 0x01)
    await b.write(0xFE9F, 0x9F)
    await b.write(0xFEA0, 0xAA)
    assert await b.read(0xFE00) == 0x01 and await b.read(0xFE9F) == 0x9F
    await b.write(0x8000, 0x80)
    await b.write(0x9FFF, 0x9F)
    assert await b.read(0x8000) == 0x80 and await b.read(0x9FFF) == 0x9F

    # PPU VRAM read port: the same bytes through port B, including one read
    # that coincides with a CPU write of another address.
    assert await b.ppu_read(0x0000) == 0x80 and await b.ppu_read(0x1FFF) == 0x9F
    await b.write(0x8123, 0x5C)
    assert await b.ppu_read(0x0123) == 0x5C

    # PPU blocking: a blocked VRAM/OAM read returns open bus and a blocked
    # write is dropped, each still answered once with one edge of latency;
    # the other store and the rest of the map are unaffected, and lifting the
    # level restores access to unchanged contents.
    await FallingEdge(dut.clk_i)
    dut.vram_blocked_i.value = 1
    data, latency = await b.transact(0x8000, expect_blocked=True)
    assert (data, latency) == (OPEN_BUS, 1), ('blocked VRAM read', data, latency)
    await b.write(0x8000, 0x3E, expect_blocked=True)
    assert await b.read(0xFE00) == 0x01 and await b.read(0xC000) == 0x11
    await FallingEdge(dut.clk_i)
    dut.vram_blocked_i.value = 0
    assert await b.read(0x8000) == 0x80, 'a blocked VRAM write must be dropped'
    await FallingEdge(dut.clk_i)
    dut.oam_blocked_i.value = 1
    data, latency = await b.transact(0xFE9F, expect_blocked=True)
    assert (data, latency) == (OPEN_BUS, 1), ('blocked OAM read', data, latency)
    await b.write(0xFE9F, 0x77, expect_blocked=True)
    assert await b.read(0x9FFF) == 0x9F
    await FallingEdge(dut.clk_i)
    dut.oam_blocked_i.value = 0
    assert await b.read(0xFE9F) == 0x9F, 'a blocked OAM write must be dropped'
    assert await b.ppu_read(0x0000) == 0x80

    # Peripheral port: forwarded request fields, pass-through data, a slow
    # responder, writes reaching the peripheral, and a fault passed through.
    b.io_data = 0x42
    b.io_writes.clear()
    b.io_requests.clear()
    assert await b.read(0xFF00, kind=DATA) == 0x42
    assert await b.read(0xFF7F, kind=DATA) == 0x42
    await b.write(0xFF44, 0x99, kind=DATA)
    assert b.io_writes == [(0xFF44, 0x99)]
    b.io_delay = 3
    data, latency = await b.transact(0xFF05, kind=DATA)
    assert (data, latency) == (0x42, 4), ('slow peripheral', data, latency)
    b.io_delay = 0
    b.io_fault = True
    await b.read(0xFF0F, kind=DATA)
    b.io_fault = False
    b.io_data = OPEN_BUS
    assert await b.read(0xFF7F, kind=DATA) == OPEN_BUS
    assert b.io_requests[0] == (0xFF00, 0, 0) and b.io_requests[2] == (0xFF44, 1, 0x99)

    # Reset clears IE and any pending request, but keeps store contents.
    await b.write(0xFFFF, 0x1F)
    await FallingEdge(dut.clk_i)
    dut.request_i.value = request_word(1, 0, DATA, 0xC000, 0)
    await b.edge()
    await b.reset()
    await ReadOnly()
    assert not response_fields(int(dut.response_o.value))[0], 'reset must drop the pending response'
    await b.edge()
    assert int(dut.interrupt_enable_o.value) == 0
    assert await b.read(0xFFFF) == 0 and await b.read(0xC000) == 0x11
    assert await b.read(0x0000) == image[0]

    # Seeded random traffic over the whole space against the model. Reads of
    # store bytes nothing has defined check protocol only; most reads land on
    # defined bytes (ROM, hot addresses written first) and compare values.
    hot = [b.rng.randrange(0x10000) for _ in range(32)]
    for address in hot:
        await b.write(address, b.rng.randrange(256))
    checked = b.undefined_reads
    for index in range(600):
        address = b.rng.choice(hot) if b.rng.random() < 0.5 else b.rng.randrange(0x10000)
        if b.rng.random() < 0.5:
            await b.write(address, b.rng.randrange(256), hold_after=b.rng.randrange(3))
        else:
            await b.read(address, hold_after=b.rng.randrange(3))
    assert b.undefined_reads - checked < 150, 'random phase must mostly read defined bytes'
    cocotb.log.info('memory map checks passed seed=%d cycles=%d undefined_reads=%d',
                    seed, b.cycles, b.undefined_reads)

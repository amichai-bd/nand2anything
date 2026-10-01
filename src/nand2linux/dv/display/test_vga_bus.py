"""C6 public bus/VGA boundary; manual25MHz clock, no raster wait or CPU."""
import json
import os
from pathlib import Path
import cocotb
from cocotb.triggers import Timer
from .vga_bus_oracle import (BASE, TEXT, FONT, END, READ, WRITE, SENTINELS,
                             Memory, extract, check_request, check_response)

OUTPUTS = ('response_valid', 'response_error', 'read_data', 'host_status',
           'host_read_data', 'host_ready', 'vga_read', 'vga_write',
           'vga_word_index', 'vga_write_data', 'vga_lanes', 'other_core_select',
           'other_host_select', 'fetch_fault', 'data_fault', 'hsync', 'vsync',
           'red', 'green', 'blue')
DEFAULTS = dict(rst=0, valid=0, advance=1, signed_read=0, command=READ,
                address=BASE, write_data=0, byte_enable=15, lookup_address=BASE,
                host_command=0, host_address=BASE, host_data=0, host_mask=15)


class Driver:
    def __init__(self, dut):
        self.dut, self.model = dut, Memory()
        self.inputs = dict(DEFAULTS)
        self.response = (0, 0, 0)
        self.pending_response = (0, 0, 0)
        self.cycles = 0
        self.reads = self.writes = self.holds = self.resets = self.hosts = 0
        self.trace = []
        dut.clk.value = 0
        for key, value in self.inputs.items():
            getattr(dut, key).value = value

    def sample(self):
        return {key: int(getattr(self.dut, key).value) for key in OUTPUTS}

    async def edge(self, **changes):
        assert self.cycles < 2000, 'C6 bus cycle ceiling'
        self.inputs.update(changes)
        p = self.inputs
        assert not (p['valid'] and p['host_command']), 'host only with core idle'
        self.dut.clk.value = 0
        for key, value in p.items():
            getattr(self.dut, key).value = value
        await Timer(20, unit='ns')
        pre = self.sample()
        assert pre['other_host_select'] == 0, pre
        check_request(pre, valid=p['valid'], address=p['address'], command=p['command'],
                      data=p['write_data'], mask=p['byte_enable'])
        host_expected = (0, 0)
        if p['rst']:
            # Producer withdrawn at reset, not a claim that reset gates RAM ports.
            assert not p['valid'] and not p['host_command']
            self.model.reset()
            self.response = (0, 0, 0)
            self.pending_response = (0, 0, 0)
            self.resets += 1
        else:
            if p['advance']:
                value = None
                if p['valid'] and p['command'] == READ:
                    value = extract(self.model.read(p['address']), p['address'],
                                    p['byte_enable'], p['signed_read'])
                    self.reads += 1
                elif p['valid'] and p['command'] == WRITE:
                    self.model.write(p['address'], p['write_data'], p['byte_enable'])
                    self.writes += 1
                self.response, self.pending_response = self.pending_response, (p['valid'], 0, value)
            else:
                self.holds += 1
            if p['host_command']:
                self.hosts += 1
                if BASE <= p['host_address'] < END:
                    value = self.model.read(p['host_address']) if p['host_command'] == READ else 0
                    if p['host_command'] == WRITE:
                        self.model.write(p['host_address'], p['host_data'], p['host_mask'])
                    host_expected = (1, value)
                else:
                    host_expected = (2, 0)
        self.dut.clk.value = 1
        await Timer(20, unit='ns')
        self.cycles += 1
        post = self.sample()
        got = (post['response_valid'], post['response_error'], post['read_data'])
        # Store response data and invalid slots have no data-value obligation.
        check_response(got[:2], self.response[:2])
        if self.response[2] is not None:
            check_response(got, self.response)
        check_response((post['host_status'], post['host_read_data']), host_expected)
        # Standalone host operations must be admitted; ready during an idle
        # host slot may be low while the core owns the VGA read latch.
        if p['host_command']:
            assert pre['host_ready'] == 1
        assert (post['hsync'], post['vsync'], post['red'], post['green'], post['blue']) == (1, 1, 0, 0, 0)
        self.trace.append({'cycle': self.cycles, 'inputs': dict(p), 'pre': pre, 'post': post})
        return post

    async def read(self, address, mask=15, signed=0):
        return await self.edge(valid=1, command=READ, address=address,
                               lookup_address=address, byte_enable=mask, signed_read=signed,
                               host_command=0, advance=1)

    async def write(self, address, data, mask=15):
        return await self.edge(valid=1, command=WRITE, address=address,
                               lookup_address=address, write_data=data, byte_enable=mask,
                               signed_read=0, host_command=0, advance=1)


@cocotb.test()
async def canonical_vga_bus(dut):
    assert (int(os.environ['DV_CLOCK_HZ']), int(os.environ['DV_MAX_CYCLES']),
            int(os.environ['DV_SEED'])) == (25000000, 2000, 85)
    d = Driver(dut)
    await d.edge(rst=1)
    await d.edge(rst=1)
    await d.edge(rst=0)
    # Decode-only negatives never issue an illegal request into the core port.
    for address, mapped, fetchable in ((BASE-1, False, False), (BASE, True, False),
            (END-1, True, False), (END, False, False), (0x80000000, True, True)):
        s = await d.edge(valid=0, lookup_address=address)
        assert (s['data_fault'], s['fetch_fault']) == (not mapped, not fetchable)
    for address in (BASE, BASE+4, BASE+8, BASE+12, BASE+16, BASE+0x3000, END-4):
        await d.read(address)
    # Every window uses a distinct response sentinel; none can replace VGA.
    for address in SENTINELS:
        await d.read(address)
    for base in (TEXT, FONT):
        for address in (base, base+0xffc):
            await d.write(address, 0x80ff7f01)
            await d.read(address)
        for mask in range(1, 16):
            address = base + 4 * mask
            await d.write(address, 0x81fe7f01)
            await d.write(address, 0x72635445, mask)
            await d.read(address)
        # Position each scalar byte/halfword; check sign extension both ways.
        address = base + 0x80
        await d.write(address, 0x80ff7f81)
        for offset in range(4):
            for signed in (0, 1):
                await d.read(address+offset, 1, signed)
        for offset in (0, 2):
            for signed in (0, 1):
                await d.read(address+offset, 3, signed)
        for offset in range(4):
            await d.write(address+offset, 0xa0 + offset, 1)
            await d.read(address)
        for offset in (0, 2):
            await d.write(address+offset, 0x8172 + offset, 3)
            await d.read(address)
    # Control masks/read-only and page isolation; no retired frame/age API.
    await d.write(BASE, 0xffffffff)
    await d.read(BASE)
    await d.write(BASE+5, 0xaa, 1)  # non-writable color lane
    await d.read(BASE+4)
    await d.write(BASE+4, 0xe1, 1)
    await d.read(BASE+4)
    for address in (BASE+8, BASE+12, BASE+16, BASE+0x3000):
        await d.write(address, 0xffffffff)
        await d.read(address)
    # Distinct held-only words preserve evidence of premature writes: the
    # final accepted word cannot overwrite and conceal earlier bad side effects.
    held_addresses = (FONT+0x90, FONT+0x94, FONT+0x98)
    for address in held_addresses:
        await d.write(address, 0x55667788)
    # Hold a Q105 TEXT response while FONT writes remain unaccepted.
    await d.read(TEXT)
    await d.edge(valid=0)  # Q104 -> Q105 alignment
    held_writes = d.writes
    for address, value in zip(held_addresses, (0xdeadbeef, 0xfeedface, 0x31415926)):
        await d.edge(valid=1, advance=0, address=address, command=WRITE, write_data=value,
                     byte_enable=15, signed_read=0)
    assert d.writes == held_writes
    await d.edge(advance=1)  # only the last offered write is accepted
    assert d.writes == held_writes + 1
    for address in held_addresses:
        await d.read(address)  # first two unchanged, last equals released data
    await d.read(FONT)
    await d.read(TEXT)
    # Hold shaped byte response across changed live width/address/sign controls.
    await d.read(TEXT+3, 1, 1)
    await d.edge(valid=0)  # align the shaped byte before freezing response
    for address in (BASE+12, FONT, 0x02000000):
        await d.edge(valid=1, advance=0, address=address, byte_enable=15, signed_read=0)
    # Cancel held response on synchronous reset; no storage reset/rollback claim.
    await d.edge(rst=1, valid=0, advance=0)
    await d.edge(rst=1)
    await d.edge(rst=0)
    await d.read(TEXT)
    await d.read(FONT)
    await d.read(BASE+4)
    await d.write(TEXT+4, 0xabcdef12)
    await d.read(TEXT+4)
    # Host raw word path and positioned write lanes, only while core is idle.
    await d.edge(valid=0, host_command=READ, host_address=TEXT+4)
    await d.edge(host_command=0)
    await d.edge(host_command=WRITE, host_address=TEXT+5, host_data=0x45, host_mask=1)
    await d.edge(host_command=0)
    await d.read(TEXT+4)
    for address in (BASE-4, END):
        await d.edge(valid=0, host_command=READ, host_address=address)
        await d.edge(host_command=0)
    await d.edge(valid=0, advance=1)
    assert (d.cycles, d.reads, d.writes, d.holds, d.resets, d.hosts) == (219, 101, 90, 7, 4, 4), (
        d.cycles, d.reads, d.writes, d.holds, d.resets, d.hosts)
    Path('vga-bus.json').write_text(json.dumps(dict(cycles=d.cycles, seed=85,
        reads=d.reads, writes=d.writes, holds=d.holds, resets=d.resets,
        hosts=d.hosts, trace=d.trace), indent=2) + '\n')
    dut._log.info('C6_VGA_BUS PASS cycles=%d reads=%d writes=%d holds=%d resets=%d hosts=%d seed=85',
                  d.cycles, d.reads, d.writes, d.holds, d.resets, d.hosts)

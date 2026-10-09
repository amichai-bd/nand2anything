"""Public halt/host/retirement experiment; no internal mutation or preload write."""
import json
import os
from pathlib import Path
import cocotb
from cocotb.triggers import FallingEdge, RisingEdge, ReadOnly, Timer
from src.nand2linux.dv.platform.cpu_source import launch as launch_cpu_source
from .linux_driver import initialize, load_hex, retire
from .host_write_rejection import program, check, WORD, POISON, UNMAPPED


class Driver:
    def __init__(self, dut):
        self.dut = dut
        self.rows = []
        self.calls = []
        self.cycles = 0
        self.host_trace = []
        self.host_active = False
        self.host_sample = None

    async def edge(self):
        d = self.dut
        await FallingEdge(d.clk)
        await Timer(1, unit='ns')
        await ReadOnly()
        before = int(d.retire_count.value)
        row = retire(d) if int(d.retire_valid.value) else None
        host_pre = dict(status=int(d.host_status.value), value=int(d.host_read_data.value))
        reservation_pre = int(d.warm_live.value) & 1
        command = dict(cmd=int(d.host_cmd.value), address=int(d.host_address.value),
                       data=int(d.host_data.value), mask=int(d.host_mask.value))
        await RisingEdge(d.clk)
        await ReadOnly()
        self.cycles += 1
        self.host_sample = dict(cycle=self.cycles, command=command, pre=host_pre,
                                post=dict(status=int(d.host_status.value), value=int(d.host_read_data.value)),
                                reservation_pre=reservation_pre,
                                reservation_post=int(d.warm_live.value) & 1,
                                halted=int(d.halted.value))
        if self.host_active:
            self.host_trace.append(self.host_sample)
            assert len(self.host_trace) <= 26500
        assert self.cycles <= 26490
        assert int(d.retire_count.value) == before + (row is not None)
        if row is not None:
            assert not row['trap'], row
            self.rows.append(dict(row, cycle=self.cycles))
        return row

    async def drive(self, **values):
        if values.get('rst')==1:
            await Timer(1,unit='ps')
            self.dut.rst.value=1
        source={key:value for key,value in values.items() if key in
                ('halt','host_cmd','host_address','host_data','host_mask')}
        if source:await launch_cpu_source(self.dut,**source)
        other={key:value for key,value in values.items() if key not in source}
        if other:
            await Timer(1,unit='ns')
            for key,value in other.items():getattr(self.dut,key).value=value

    def reservation(self):
        return int(self.dut.warm_live.value) & 1

    async def halted(self, live):
        for _ in range(1000):
            await self.edge()
            if int(self.dut.halted.value):
                if live:
                    assert self.reservation() == 1
                return
        raise AssertionError('halt acknowledgement missing')

    async def host(self, cmd, address, mask=15, live=True):
        d = self.dut
        await self.halted(live)
        before = self.reservation()
        await self.drive(host_cmd=cmd, host_address=address, host_data=POISON, host_mask=mask)
        self.host_active = True
        hold_read = cmd == 1 and 0x80000000 <= address < 0x84000000
        status = 0
        value = 0
        for attempt in range(1000):
            await self.edge()
            pre, post = self.host_sample['pre'], self.host_sample['post']
            # Status and data must come from the same phase. A response that
            # disappears at the edge still belongs to this outstanding call.
            if pre['status'] and post['status']:
                assert pre == post, 'conflicting host response phases'
            response = pre if pre['status'] else post
            status, value = response['status'], response['value']
            if status or (not hold_read and attempt == 0):
                # No next-edge re-admission: while DONE is high pending still
                # blocks a probe; after consuming DONE withdraw at rising+1ns.
                await self.drive(host_cmd=0)
            if status:
                break
        self.host_active = False
        assert status in (1, 2), (cmd, address, status)
        self.calls.append(dict(cmd=cmd, address=address, mask=mask, data=POISON,
                               status=status, value=value, cycle=self.cycles,
                               reservation_before=before, reservation_after=self.reservation()))

    async def release_after_host(self, sc_pc):
        # Consume the final registered response with requests withdrawn while
        # the hart is still halted. Release is a distinct, later device edge.
        # drive() has queued a cocotb deposit; its value need not be readable
        # until the simulator write phase. Check the settled pre-edge sample.
        self.host_active = True
        await self.edge()
        self.host_active = False
        assert self.cycles > self.calls[-1]['cycle']
        assert self.host_sample['command']['cmd'] == 0
        assert self.host_sample['post']['status'] == 0
        assert int(self.dut.halted.value) == 1 and self.reservation() == 1
        assert all(r['pc'] < sc_pc for r in self.rows), 'SC preceded host release'
        released = self.cycles
        await self.drive(halt=0)
        return released


async def exercise(dut, driver):
    assert (int(os.environ['DV_MAX_CYCLES']), int(os.environ['DV_CLOCK_HZ']),
            int(os.environ['DV_SEED'])) == (26500, 25000000, 85)
    words, labels = program()
    image = Path('host-write-rejection.hex')
    assert not image.exists()
    image.write_text('@0\n' + ''.join(f'{w:08x}\n' for w in words))
    await initialize(dut)
    await load_hex(dut, image)
    while True:
        row = await driver.edge()
        if row is not None and row['pc'] == labels['lr']:
            break
    assert driver.reservation() == 1
    await driver.drive(halt=1)
    await driver.halted(True)
    held = dict(cycle=driver.cycles, halted=int(dut.halted.value), reservation=driver.reservation())
    await driver.host(1, WORD)
    for mask in range(16):
        await driver.host(2, WORD, mask)
        await driver.host(1, WORD)
    await driver.host(1, UNMAPPED)
    await driver.host(2, UNMAPPED)
    assert all(r['pc'] < labels['sc'] for r in driver.rows), 'SC preceded host checks'
    assert driver.reservation() == 1
    released = await driver.release_after_host(labels['sc'])
    while True:
        row = await driver.edge()
        if row is not None and row['pc'] == labels['stop']:
            break
    # Freeze observation at the first terminal instruction; later terminal-loop
    # retirements are not part of the finite architectural sequence.
    architectural = list(driver.rows)
    await driver.drive(halt=1)
    await driver.host(1, WORD, live=False)
    record = dict(seed=85, retire=architectural, host=driver.calls, held=held,
                  released=released, cycles=driver.cycles)
    Path('host-write-rejection.json').write_text(json.dumps(record, indent=2) + '\n')
    witness = check(record)
    Path('host-write-rejection-witness.json').write_text(json.dumps(witness, indent=2) + '\n')
    dut._log.info('HOST_WRITE_REJECTION PASS seed=85 masks=16 unchanged_reads=17 error_controls=2 sc=0 final=27 cycles=%d', driver.cycles)


@cocotb.test(timeout_time=1060, timeout_unit='us')
async def rejected_host_write_preserves_reservation(dut):
    driver = Driver(dut)
    try:
        await exercise(dut, driver)
    finally:
        # Failure evidence is bounded independently of reaching the oracle.
        Path('host-write-rejection-trace.json').write_text(json.dumps(dict(
            cycles=driver.cycles, retire=driver.rows, host=driver.calls,
            samples=driver.host_trace), indent=2) + '\n')

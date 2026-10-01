"""Fixed-pipeline canonical atomic ports, <=2000 cycles; no backend-wait fiction."""
import json
import os
from pathlib import Path
import cocotb
from cocotb.triggers import Timer
from src.nand2linux.dv.memory.atomic_boundary_oracle import (
    READ, WRITE, LR, SC, SWAP, ADD, MASK, expected, check_events, check_result, check_reset)

FIELDS = ('busy', 'done', 'request_valid', 'request_command', 'request_address',
          'request_data', 'request_bytes', 'request_signed', 'result',
          'effect_command', 'effect_address', 'effect_data', 'effect_bytes', 'effect_signed')


class Driver:
    def __init__(self, dut):
        self.dut = dut
        self.memory = {0x80002000: 7, 0x80002004: 19}
        self.events = []
        self.cycles = 0
        self.cases = []
        self.pending_read = None
        for key in ('clk', 'rst', 'start', 'advance', 'clear_reservation',
                    'operation', 'address', 'vaddr', 'operand', 'loaded_word'):
            getattr(dut, key).value = 0

    def sample(self):
        return {key: int(getattr(self.dut, key).value) for key in FIELDS}

    async def edge(self, **inputs):
        assert self.cycles < 2000, 'atomic boundary cycle ceiling'
        self.dut.clk.value = 0
        for key, value in inputs.items():
            getattr(self.dut, key).value = value
        await Timer(20, unit='ns')
        before = self.sample()
        # The fixed bus accepts the pre-edge offer only outside synchronous
        # reset. No raw post-edge state is counted as an earlier transaction.
        read_value = None
        if not int(self.dut.rst.value) and before['request_valid']:
            event = {k: before['request_' + k] for k in ('command', 'address', 'data', 'bytes', 'signed')}
            assert event['command'] in (READ, WRITE), event
            assert event['address'] in self.memory, event
            self.events.append(event)
            if event['command'] == READ:
                read_value = self.memory[event['address']]
            else:
                self.memory[event['address']] = event['data']
        self.dut.clk.value = 1
        await Timer(20, unit='ns')
        self.cycles += 1
        after = self.sample()
        # Accepted read E returns after E+1; MODIFY consumes it at E+2.
        if int(self.dut.rst.value):
            self.pending_read = None
        else:
            if self.pending_read is not None:
                self.dut.loaded_word.value = self.pending_read
            self.pending_read = read_value
        return after

    async def reset(self):
        # Two active reset edges cover arbitrary prior offers, then release.
        # Memory is intentionally not rolled back or cleared by atomic reset.
        for _ in range(2):
            check_reset(await self.edge(rst=1, start=0, advance=0, clear_reservation=0))
        check_reset(await self.edge(rst=0))

    async def operation(self, label, op, *, address=0x80002000, operand=27,
                        hold=0, success=False, clear_on_lr=False):
        assert not self.sample()['busy'], label
        old = self.memory[address]
        vaddr = address ^ 0x40000000
        start = len(self.events)
        await self.edge(start=1, operation=op, address=address, vaddr=vaddr,
                        operand=operand, advance=0, clear_reservation=0)
        # Exercise changing live inputs after acceptance: captured context owns
        # both memory requests and the virtual-address completion record.
        if op != SC:
            await self.edge(start=0, operation=SWAP, address=address ^ 4,
                            vaddr=0x12345678, operand=0xdeadbeef)
            waiting = self.sample()
            assert waiting['busy'] and not waiting['done'] and not waiting['request_valid'], waiting
            await self.edge(start=0)  # response alignment edge, then MODIFY
        final = await self.edge(start=0, clear_reservation=int(clear_on_lr))
        data = operand if op in (SC, SWAP) else (old + operand) & MASK
        check_result(final, op, old, vaddr, data, success)
        for _ in range(hold):
            held = await self.edge(clear_reservation=0, loaded_word=0xa5a5a5a5,
                                   operand=0xeeeeeeee, start=1, operation=ADD)
            check_result(held, op, old, vaddr, data, success)
        released = await self.edge(start=0, advance=1, clear_reservation=0)
        assert not released['busy'] and not released['done'], released
        check_events(self.events[start:], expected(op, address, operand, old, success))
        self.cases.append(label)


@cocotb.test()
async def atomic_boundary(dut):
    seed = int(os.environ['DV_SEED'])
    assert seed == 85, seed
    assert int(os.environ['DV_CLOCK_HZ']) == 25000000
    assert int(os.environ['DV_MAX_CYCLES']) == 2000
    d = Driver(dut)
    await d.reset()
    for hold in (0, 1, 7):
        await d.operation(f'add-hold{hold}', ADD, hold=hold)
        await d.operation(f'lr-hold{hold}', LR, hold=hold)
        await d.operation(f'sc-success-hold{hold}', SC, hold=hold, success=True)
        await d.operation(f'sc-consumed-hold{hold}', SC, hold=hold)
    await d.operation('lr-before-clear', LR)
    await d.edge(clear_reservation=1)
    await d.edge(clear_reservation=0)
    await d.operation('sc-after-clear', SC, hold=7)
    await d.operation('lr-set-wins-older-clear', LR, clear_on_lr=True)
    await d.operation('sc-after-lr-priority', SC, success=True)
    await d.operation('lr-before-reset', LR)
    await d.reset()
    await d.operation('sc-after-reset', SC)

    # Reset at three distinct public boundaries. A write already accepted is
    # retained in the memory model, and never repeated as a stale completion.
    for boundary in ('before-read', 'after-read', 'after-write'):
        old = d.memory[0x80002000]
        first = len(d.events)
        await d.edge(start=1, operation=ADD, address=0x80002000,
                     vaddr=0x40002000, operand=5, advance=0)
        if boundary != 'before-read':
            await d.edge(start=0)
        if boundary == 'after-write':
            await d.edge(start=0)  # response alignment
            await d.edge(start=0)  # accepted modify/write
        accepted = [] if boundary == 'before-read' else [(READ, 0x80002000, None)]
        if boundary == 'after-write':
            accepted.append((WRITE, 0x80002000, (old + 5) & MASK))
        await d.reset()
        check_events(d.events[first:], accepted)
        assert d.memory[0x80002000] == ((old + 5) & MASK if boundary == 'after-write' else old)
        await d.operation('fresh-owner-' + boundary, SWAP, address=0x80002004,
                          operand=0x12340000 + len(d.cases), hold=7)
    assert len(d.cases) == 21, d.cases
    record = {'seed': seed, 'cycles': d.cycles, 'cases': d.cases,
              'events': d.events, 'memory': d.memory}
    Path('atomic-boundary.json').write_text(json.dumps(record, indent=2) + '\n')
    dut._log.info('ATOMIC_BOUNDARY PASS cases=%d cycles=%d seed=%d', len(d.cases), d.cycles, seed)

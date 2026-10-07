"""Adversarial transaction oracle tests; no simulator imported or launched."""
import hashlib
import asyncio
import json
from pathlib import Path
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from .mc_g3_oracle import CHANNELS, MAX_WAIT, Contract, merge
from .sdram_g3_oracle import Operation, pattern


class ContractTests(unittest.TestCase):
    def test_actual_driver_samples_preedge_and_exact_40ns(self):
        from . import test_mc_g3 as driver
        elapsed, edges, observations, accepted, responses = 0, [], [], [], []
        values = dict(request_valid=1, request_ready=1, request_write=0,
                      request_address=16, request_data=0, request_mask=65535,
                      response_valid=1, response_data=123, data_late=1,
                      data_line=123, data_resp=(1 << 128) | 123,
                      wr_ready=1, pmon_events=34, dram_cke=1, dram_ras_n=1, dram_cas_n=1, dram_we_n=1)

        class Signal:
            def __init__(self, name):
                self.name = name
                self.current = values.get(name, 0)

            @property
            def value(self):
                return self.current

            @value.setter
            def value(self, value):
                self.current = value
                if self.name == 'clk':
                    edges.append((elapsed, value))
                    if value:
                        # The accepting edge changes ready/response: post-edge
                        # sampling would lose both observed events.
                        dut.request_ready.current = 0
                        dut.response_valid.current = 0

        names = ('clk mc_reset line_req word_req request_valid request_ready request_write request_address '
                 'request_data request_mask response_valid response_data idle initialized wr_ready '
                 'pmon_events resp_same_cycle dram_ras_n dram_cas_n dram_we_n dram_cke dram_cs_n dram_addr '
                 'dram_bank dram_data dram_dqml dram_dqmh fill_req_demand fetch_req_demand').split()
        names += [c+s for c in CHANNELS for s in ('_req', '_resp', '_late', '_line')]
        dut = SimpleNamespace(**{n: Signal(n) for n in names})
        d = driver.Driver(dut)
        d.contract = SimpleNamespace(choice=lambda: ('data', 16), choice_at=lambda *a: ('data', 16), busy=('data', 16), buffer=[], edge=lambda cycle, **kw: observations.append((elapsed, cycle, kw)))
        d.pins = SimpleNamespace(response=lambda raw: responses.append((elapsed, raw)),
                                 accept=lambda op: accepted.append((elapsed, op)),
                                 pins=lambda *args: None, mode_cycle=None, last_refresh=None)

        async def timer(delay, unit):
            nonlocal elapsed
            self.assertEqual(unit, 'ns')
            elapsed += delay

        with patch.object(driver, 'Timer', timer):
            asyncio.run(d.step({'fetch': 32}, Operation(0, True, 0xbbaa, 3), word=True))
        self.assertEqual(edges, [(19, 1), (39, 0)])
        self.assertEqual(elapsed, 40)
        self.assertEqual(responses, [(19, 123)])
        self.assertEqual(accepted, [(19, Operation(16))])
        self.assertTrue(observations[0][2]['ready'])
        self.assertEqual(observations[0][2]['raw'], 123)
        self.assertEqual(dut.fetch_req.value, (1 << 28) | ((0x80000000 + 32) >> 4))
        self.assertEqual(dut.word_req.value, (1 << 68) | (0x20000000 << 36) | (3 << 32) | 0xbbaa)

    def primed(self):
        c = Contract()
        c.memory = {i: (i*17) & 255 for i in range(256)}
        return c

    def test_exact_priority_and_owner(self):
        c = self.primed()
        c.edge(1, reads={'fetch': 0, 'data': 16, 'fill': 32})
        line = lambda a: int.from_bytes(bytes(c.memory[a+i] for i in range(16)), 'little')
        c.edge(2, op=Operation(32), ready=True)
        # Each response cycle is also the next grant (capture point)
        c.edge(3, raw=line(32), op=Operation(16), ready=True)
        c.edge(4, replies={'fill': line(32)})
        c.edge(5, raw=line(16), op=Operation(0), ready=True)
        c.edge(6, replies={'data': line(16)})
        c.edge(7, raw=line(0))
        c.edge(8, replies={'fetch': line(0)})
        self.assertEqual([a[0] for a in c.accepts], [2, 3, 5])
        c.finish()

    def test_bad_priority_and_duplicated_or_dropped_response(self):
        c = self.primed()
        c.edge(1, reads={'fetch': 0, 'fill': 16})
        with self.assertRaises(AssertionError):
            c.edge(2, op=Operation(0), ready=True)
        c.edge(2, op=Operation(16), ready=True)
        with self.assertRaises(AssertionError):
            c.edge(3, raw=0, replies={'fetch': 0})
        with self.assertRaises(AssertionError):
            c.edge(MAX_WAIT+2)
        with self.assertRaises(AssertionError):
            c.finish()
        c = self.primed()
        with self.assertRaises(AssertionError):
            c.edge(1, replies={'data': 0})

    def test_held_lower_priority_survives_younger_fill(self):
        c = self.primed()
        c.edge(1, reads={'fetch': 0})
        c.edge(2, op=Operation(0), reads={'fill': 16})
        self.assertEqual(c.choice(), ('fetch', 0))
        with self.assertRaises(AssertionError):
            c.edge(3, op=Operation(16), ready=True)
        c.edge(3, op=Operation(0), ready=True)
        self.assertEqual(c.busy, ('fetch', 0))

    def test_forwarding_overlapping_bytes_and_same_edge_exclusion(self):
        c = self.primed()
        original = int.from_bytes(bytes(c.memory[i] for i in range(16)), 'little')
        c.edge(1, reads={'data': 0})
        c.edge(2, op=Operation(0), ready=True)
        c.edge(3, post=Operation(0, True, 0xbbaa, 3))
        c.edge(4, post=Operation(0, True, 0xddcc00, 6))
        want = merge(merge(original, 0xbbaa, 3), 0xddcc00, 6)
        with self.assertRaises(AssertionError):
            c.edge(5, raw=original, replies={'data': original})
        c.edge(5, raw=original, post=Operation(0, True, 0xee, 1), op=c.buffer[0])
        c.edge(6, replies={'data': want}, op=c.buffer[0])
        self.assertEqual(c.forwarded, 1)
        self.assertEqual(c.memory[0], 0xee)
        self.assertEqual(c.responses[-1][4], want)

    def test_demand_first_write_drain_and_ready_headroom(self):
        c = self.primed()
        line = int.from_bytes(bytes(c.memory[32+i] for i in range(16)), 'little')
        c.edge(1, post=Operation(0, True, pattern(1)), reads={'fetch': 32})
        # One buffered write waits behind a demand read
        self.assertEqual(c.choice(), ('fetch', 32))
        with self.assertRaises(AssertionError):
            c.edge(2, op=c.buffer[0], post=Operation(16, True, pattern(2)))
        c.edge(2, op=Operation(32), post=Operation(16, True, pattern(2)))
        # Two buffered writes start the drain; a held read is never replaced
        self.assertEqual(c.held, ('fetch', 32))
        c.edge(3, op=Operation(32), ready=True, post=Operation(64, True, pattern(3)))
        self.assertTrue(c.drain)
        with self.assertRaises(AssertionError):
            c.edge(4, raw=line, op=c.buffer[0], ready=True, wr_ready=True)
        c.edge(4, raw=line, op=c.buffer[0], ready=True, wr_ready=False)
        c.edge(5, replies={'fetch': line}, reads={'fill': 48}, idle=True, op=c.buffer[0], ready=True)
        # The drain empties the buffer before the waiting read is served
        self.assertEqual(c.choice_at(idle=True), ('write', 64))
        c.edge(6, idle=True, op=c.buffer[0], ready=True)
        self.assertFalse(c.buffer)
        c.edge(7, idle=True, op=Operation(48), ready=True)
        self.assertFalse(c.drain)
        self.assertEqual([a[1] for a in c.accepts], ['fetch', 'write', 'write', 'write', 'fill'])

    def test_background_after_demand_and_starvation_guard(self):
        c = self.primed()
        c.edge(1, reads={'fill': 16, 'fetch': 32}, demand={'fill': False})
        self.assertEqual(c.choice(), ('fetch', 32))  # demand fetch before a store fill
        c.age['fill'] = 64
        self.assertEqual(c.choice(), ('fill', 16))  # an aged class goes first
        c.age['fill'] = 0
        c.buffer.append(Operation(0, True, pattern(5)))
        self.assertEqual(c.choice(), ('fetch', 32))  # one write waits behind reads
        c.age['write'] = 64
        self.assertEqual(c.choice(), ('write', 0))

    def test_no_same_cycle_admission_or_duplicate_channel(self):
        c = self.primed()
        with self.assertRaises(AssertionError):
            c.edge(1, reads={'data': 0}, op=Operation(0), ready=True)
        c.edge(1, reads={'data': 0})
        with self.assertRaises(AssertionError):
            c.edge(2, op=Operation(0), reads={'data': 16})

    def test_uninitialized_read_cannot_pass_by_fabrication(self):
        c = Contract()
        c.edge(1, reads={'data': 0})
        c.edge(2, op=Operation(0), ready=True)
        with self.assertRaises(KeyError):
            c.edge(3, raw=0)

    def test_registry_controlled_closure_and_unchanged_children(self):
        root = Path(__file__).resolve().parents[4]
        t = json.loads((root/'src/nand2linux/cfg/targets.json').read_text())['targets']['n2l_mc_g3_directed']
        self.assertEqual((t['max_cycles'], t['timeout_seconds'], t['default_seed']), (20000, 60, 102))
        self.assertEqual(t['clock_hz'], 25_000_000)
        self.assertEqual(t['sources'], [
            'src/nand2linux/dv/memory/n2l_mc_g3_lint.v',
            'src/nand2linux/rtl/core/n2l_pkg.sv', 'src/nand2linux/rtl/ls/n2l_sdram_pkg.sv',
            'src/nand2linux/rtl/ls/n2l_mc_read_queue.sv',
            'src/nand2linux/rtl/ls/n2l_mem_ctrl.sv', 'src/nand2linux/rtl/ls/n2l_sdram_ctrl.sv',
            'src/nand2linux/dv/memory/n2l_sdram_model.sv',
            'src/nand2linux/dv/memory/n2l_sdram_g3_fixture.sv',
            'src/nand2linux/dv/memory/n2l_mc_g3_fixture.sv'])
        # Current canonical45db child: warm-engine inputs explicitly tied low;
        # unchanged by this MC-only fixture extension. Not lint requalification.
        self.assertEqual(hashlib.sha256((root/t['sources'][-2]).read_bytes()).hexdigest(),
                         '1037dca6547afccba09c52248fa4ed1a3914b15cab83298cdf620e54c6863d52')
        self.assertEqual(t['public_depth'], 1)

    def test_reset_requires_pending_unaccepted_read_and_buffer(self):
        c = self.primed()
        with self.assertRaises(AssertionError): c.cancel_held_epoch()
        c.edge(1, reads={'fetch': 160})
        c.edge(2, op=Operation(160), ready=False, post=Operation(160, True, pattern(50)))
        witness = c.cancel_held_epoch()
        self.assertEqual(witness['held'], ('fetch', 160))
        self.assertEqual(c.cancelled, {'fetch': 1})
        self.assertFalse(c.pending or c.buffer or c.memory or c.held)
        with self.assertRaises(AssertionError): c.edge(3, replies={'fetch': pattern(50)})
        with self.assertRaises(AssertionError): c.edge(3, raw=pattern(50))
        c.edge(3, post=Operation(160, True, pattern(51)))
        c.edge(4, op=c.buffer[0], ready=True)
        c.edge(5, idle=True)
        c.edge(6, reads={'data': 160})
        c.edge(7, op=Operation(160), ready=True)
        for replies in ({'fetch': pattern(51)}, {'data': pattern(50)}):
            with self.assertRaises(AssertionError): c.edge(8, raw=pattern(51), replies=replies)
        c.edge(8, raw=pattern(51))
        c.edge(9, replies={'data': pattern(51)})
        self.assertEqual(c.admitted, c.completed + c.cancelled)
        busy = self.primed();busy.edge(1, reads={'fetch': 0})
        busy.edge(2, op=Operation(0), ready=True, post=Operation(16,True,pattern(1)))
        with self.assertRaises(AssertionError): busy.cancel_held_epoch()

    def test_full_forward_snapshot_and_once_only_response(self):
        c = self.primed()
        old = Operation(0, True, pattern(60))
        new = Operation(0, True, pattern(61))
        c.edge(1, post=old)
        c.edge(2, op=old, reads={'fill': 0})
        # Held write cannot accept yet. Snapshot the older registered bytes;
        # the younger same-edge post must not modify the queued response.
        c.edge(3, op=old, post=new)
        self.assertEqual(c.full_forwards, 1)
        self.assertFalse(c.accepts)
        with self.assertRaises(AssertionError):
            c.edge(4, op=new, replies={'fill': new.data})
        c.edge(4, op=new, replies={'fill': old.data})
        with self.assertRaises(AssertionError):
            c.edge(5, op=new, replies={'fill': old.data})
        c.edge(5, op=new, ready=True)
        c.edge(6, idle=True)
        self.assertEqual(c.admitted, c.completed)
        self.assertIsNone(c.reply_due)

    def test_accepted_write_blocks_full_forward_until_completion(self):
        c = self.primed()
        old = Operation(0, True, pattern(62))
        # The read arrives as the write is accepted (a waiting demand read
        # would otherwise be served first, from the full buffered line)
        c.edge(1, post=old)
        c.edge(2, op=old, ready=True, reads={'data': 0})
        self.assertEqual(c.full_forwards, 0)
        with self.assertRaises(AssertionError):
            c.edge(3, replies={'data': old.data})
        c.edge(3)
        self.assertEqual(c.busy, ('write', 0))
        # The write's completion cycle grants the read, which must use the
        # device: the popped write is no longer forwardable
        c.edge(4, idle=True, op=Operation(0), ready=True)
        self.assertEqual(c.full_forwards, 0)
        c.edge(5, raw=old.data)
        c.edge(6, replies={'data': old.data})
        self.assertEqual(c.admitted, c.completed)

    def test_exact_edge_pop_alloc_same_line_replacement(self):
        for old_address, new_address in ((0, 0), (0, 16)):
            c=self.primed();old=Operation(old_address,True,pattern(40));new=Operation(new_address,True,pattern(41))
            c.edge(1,post=old)
            c.edge(2,op=old,ready=True,post=new)
            self.assertEqual(c.concurrent,1)
            self.assertEqual(c.buffer,[new])
            self.assertEqual(c.concurrent_events[0][1:3],(old_address,new_address))
            c.edge(3,idle=True,op=new)
            with self.assertRaises(AssertionError):c.edge(4,op=old,ready=True)
            c.edge(4,op=new,ready=True);c.edge(5,idle=True)
            c.edge(6,reads={'data':new_address});c.edge(7,op=Operation(new_address),ready=True)
            with self.assertRaises(AssertionError):c.edge(8,raw=pattern(40),replies={'data':pattern(40)})
            c.edge(8,raw=pattern(41))
            c.edge(9,replies={'data':pattern(41)})


if __name__ == '__main__':
    unittest.main()

"""Host adversaries for actual engine-test handshake/sample helpers."""
import asyncio
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from src.nand2linux.dv.reset import test_sdram_warm_engine as driver
from src.nand2linux.dv.reset.test_sdram_warm_engine import (
    before_optional_refresh, check_periodic_count, registered_commit, reinit_samples)


class EngineSampleTiming(unittest.TestCase):
    def test_actual_device_cycle_samples_before_host_consumption(self):
        for command, initialized, reset in ((1,1,0),(7,1,0),(1,0,0),(1,1,1)):
            async def scenario(delta_error=0):
                names = ('clk rst dram_cke dram_cs_n dram_addr dram_ba initialized '
                         'reinit_done reset_commit commit_pending refresh_count '
                         'dram_ras_n dram_cas_n dram_we_n').split()
                dut=SimpleNamespace(**{k:SimpleNamespace(value=0) for k in names})
                events=[]
                async def falling(_):
                    events.append('device')
                    dut.rst.value=reset;dut.initialized.value=initialized
                    dut.dram_cs_n.value=0;dut.dram_cke.value=1
                    dut.refresh_count.value=7;dut.dram_addr.value=1024
                    dut.dram_ras_n.value=(command>>2)&1
                    dut.dram_cas_n.value=(command>>1)&1;dut.dram_we_n.value=command&1
                async def rising(_):
                    events.append('host')
                    dut.refresh_count.value=(0 if reset else 7+int(command==1 and initialized))+delta_error
                    # A changed post-edge command/address must not replace device evidence.
                    dut.dram_ras_n.value=1;dut.dram_cas_n.value=1;dut.dram_we_n.value=1
                    dut.dram_addr.value=0
                async def readonly(): pass
                with patch.object(driver,'FallingEdge',falling),patch.object(driver,'RisingEdge',rising),patch.object(driver,'ReadOnly',readonly):
                    sample=await driver.device_cycle(dut)
                self.assertEqual(events,['device','host'])
                self.assertEqual((sample['command'],sample['address']),(command,1024))
            asyncio.run(scenario())
            for error in (-1,1):
                with self.assertRaises(AssertionError):asyncio.run(scenario(error))

    def test_registered_drive_settles_before_device_edge(self):
        async def scenario():
            dut=SimpleNamespace(commit_pending=SimpleNamespace(value=1))
            events=[]
            async def timer(delay,unit):
                self.assertEqual((delay,unit,dut.commit_pending.value),(1,'ns',1))
                events.append('after-host-before-device')
            with patch.object(driver,'get_sim_time',return_value=400),patch.object(driver,'Timer',timer):
                await driver.registered_drive(dut,40,commit_pending=0)
            self.assertEqual((events,dut.commit_pending.value),(['after-host-before-device'],0))
            for wrong_time in (401,420):
                with patch.object(driver,'get_sim_time',return_value=wrong_time),self.assertRaises(AssertionError):
                    await driver.registered_drive(dut,40,commit_pending=1)
        asyncio.run(scenario())

    def test_reinit_device_nop_then_precharge_and_wrong_address(self):
        samples=[dict(command=cmd,address=addr,bank=0) for cmd,addr in [(7,0),(2,1024)]+[(1,0)]*8+[(0,0x22)]]
        decoded=[driver.reinit_command(s,0x22) for s in samples]
        self.assertEqual([x for x in decoded if x is not None],['P']+['R']*8+['M'])
        for sample in (dict(command=2,address=0,bank=0),dict(command=0,address=0x22,bank=1)):
            with self.assertRaises(AssertionError):driver.reinit_command(sample,0x22)

    def test_pending_boundary_precedes_direct_optional_refresh(self):
        for interval in (62, 160):
            async def scenario():
                age = -1
                commands = []
                async def edge():
                    nonlocal age
                    age += 1
                    if age == interval:
                        commands.append('REFRESH')
                        age = -1
                await before_optional_refresh(edge, lambda: age, interval)
                self.assertEqual(age, interval-1)
                self.assertEqual(commands, [])
            asyncio.run(scenario())

    def test_pending_boundary_stall_or_missed_age_rejected(self):
        for age in (-1, 62):
            async def scenario():
                async def edge(): pass
                with self.assertRaises(AssertionError):
                    await before_optional_refresh(edge, lambda: age, 62)
            asyncio.run(scenario())

    def test_periodic_count_missing_duplicate_and_init_increment(self):
        check_periodic_count(7, True, 8)
        check_periodic_count(7, False, 7)
        check_periodic_count(0xffffffff, True, 0)
        for previous, periodic, count in ((7, True, 7), (7, True, 9), (7, False, 8)):
            with self.assertRaises(AssertionError):
                check_periodic_count(previous, periodic, count)

    def check_source(self, source, decode):
        # Structural guard only: independent pin campaigns own behavior.
        branch = source.split('n2l_sdram_pkg::SDRAM_SAFE_HOLD: begin',1)[1].split(
            "// A read's response",1)[0]
        self.assertLess(branch.index('if (reset_commit)'),branch.index('else if (command =='))
        for binding in (
            'else if (command == n2l_sdram_pkg::SDRAM_REFRESH_CMD)',
            "next_state.refresh_age = '0;",
            "next_state.count       = 16'(TRC - 1);",
            'next_state.phase       = n2l_sdram_pkg::SDRAM_WAIT;',
            'next_state.after_wait  = n2l_sdram_pkg::SDRAM_SAFE_HOLD;'):
            self.assertIn(binding,branch)
        self.assertNotIn('next_state.phase = n2l_sdram_pkg::SDRAM_REFRESH;',branch)
        counter=source.split('assign refresh_issued =',1)[1].split(';',1)[0]
        self.assertEqual(' '.join(counter.split()),
            '(state_Q1H.phase == n2l_sdram_pkg::SDRAM_REFRESH) || '
            '((state_Q1H.phase == n2l_sdram_pkg::SDRAM_SAFE_HOLD) && '
            '(command == n2l_sdram_pkg::SDRAM_REFRESH_CMD))')
        pins=decode.split('SDRAM_SAFE_HOLD: begin',1)[1].split('default:',1)[0]
        self.assertIn("if (!commit && ((int'(refresh_age) >= safe_threshold) || "
                      "((int'(refresh_age) >= interval_cycles) && !pending)))",' '.join(pins.split()))
        self.assertIn('pins.command = SDRAM_REFRESH_CMD;',pins)
        self.assertIn('sdram_decode_pins(next_state.phase',source)
        self.assertIn('sdram_decode_pins(state_Q1H.phase',source)

    def test_parked_refresh_source_binding_and_adversaries(self):
        root=Path(__file__).resolve().parents[4]
        source=(root/'src/nand2linux/rtl/ls/n2l_sdram_ctrl.sv').read_text()
        decode=(root/'src/nand2linux/rtl/ls/n2l_sdram_pkg.sv').read_text()
        self.check_source(source,decode)
        for before,after in (
            ('else if (command == n2l_sdram_pkg::SDRAM_REFRESH_CMD)',
             'else if (command == n2l_sdram_pkg::SDRAM_NOP_CMD)'),
            ("next_state.refresh_age = '0;","next_state.refresh_age = state_Q1H.refresh_age;"),
            ("next_state.count       = 16'(TRC - 1);","next_state.count = '0;"),
            ('next_state.after_wait  = n2l_sdram_pkg::SDRAM_SAFE_HOLD;',
             'next_state.after_wait  = n2l_sdram_pkg::SDRAM_IDLE;'),
            ('if (reset_commit) begin',"if (1'b0) begin"),
            ('assign refresh_issued = (state_Q1H.phase == n2l_sdram_pkg::SDRAM_REFRESH)',
             'assign refresh_issued = (state_Q1H.phase == n2l_sdram_pkg::SDRAM_INIT_REFRESH)'),
            ('sdram_decode_pins(next_state.phase','sdram_decode_pins(state_Q1H.phase')):
            self.assertIn(before,source)
            with self.subTest(before=before),self.assertRaises((AssertionError,ValueError)):
                self.check_source(source.replace(before,after),decode)
        for before,after in (
            ('pins.command = SDRAM_REFRESH_CMD;','pins.command = SDRAM_NOP_CMD;'),
            ('if (!commit &&','if (commit &&'),
            ('>= safe_threshold) ||','>= safe_threshold) &&'),
            ('&& !pending)))','&& pending)))')):
            self.assertIn(before,decode)
            with self.subTest(decode=before),self.assertRaises((AssertionError,ValueError)):
                self.check_source(source,decode.replace(before,after))

    def test_registered_acceptance_edge_precedes_commit(self):
        async def scenario():
            dut = SimpleNamespace(**{k: SimpleNamespace(value=v) for k,v in
                                  dict(memory_safe=1, commit_pending=1, reset_commit=0).items()})
            events = []
            async def edge():
                values = tuple(int(getattr(dut,k).value) for k in
                               ('memory_safe','commit_pending','reset_commit'))
                self.assertEqual(values, (1,1,0) if not events else (1,0,1))
                events.append('edge')
                return 7 if len(events)==1 else 2
            async def drive(**values):
                self.assertEqual(events, ['edge'], 'early commit')
                events.append('drive')
                for k,v in values.items(): getattr(dut,k).value=v
            self.assertEqual(await registered_commit(dut,edge,drive),2)
            self.assertEqual(events,['edge','drive','edge'])
        asyncio.run(scenario())

    def test_invalid_offer_pending_or_existing_commit_rejected(self):
        for change in ({'memory_safe':0},{'commit_pending':0},{'reset_commit':1}):
            async def scenario():
                values=dict(memory_safe=1,commit_pending=1,reset_commit=0)|change
                dut=SimpleNamespace(**{k:SimpleNamespace(value=v) for k,v in values.items()})
                async def forbidden(*args,**kwargs): self.fail('invalid handshake advanced')
                with self.assertRaises(AssertionError):
                    await registered_commit(dut,forbidden,forbidden)
            asyncio.run(scenario())

    def test_first_precharge_preserved_never_invented(self):
        async def collect(first):
            remaining=iter([1]*8+[0]+[7]*54)
            edges=0
            async def edge():
                nonlocal edges
                edges+=1
                return next(remaining)
            samples=[cmd async for cmd in reinit_samples(first,edge)]
            self.assertEqual((len(samples),edges),(64,63))
            return [cmd for cmd in samples if cmd!=7]
        required=[2]+[1]*8+[0]
        self.assertEqual(asyncio.run(collect(2)),required)
        self.assertNotEqual(asyncio.run(collect(7)),required)
        self.assertNotEqual(asyncio.run(collect(1)),required)


if __name__=='__main__': unittest.main()

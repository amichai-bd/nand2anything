"""Host-only adversaries: nonvacuous consumers, exact reset and clock phases."""
import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from .warm_consumers_oracle import (DEFAULTS,BOUNDS,FRAME_PIXELS,FRAME_WAIT,CASE_BUDGET,MAX_CYCLES,
    reset_defaults,seeded,pixel_step,acceptance,byte_deadline,StartupObservation,ROM_STARTUP_WORK,
    refresh_tx_delay)

def boundary_contract(fixture,wrapper):
    for line in ("parameter bit DV_CONSUMER_PORTS = 1'b0",
        "DV_CONSUMER_PORTS ? consumer_host_request : '0",
        "DV_CONSUMER_PORTS ? consumer_halt : 1'b0",
        "DV_CONSUMER_PORTS ? consumer_ps2_clk : 1'b1",
        "DV_CONSUMER_PORTS ? consumer_ps2_data : 1'b1"):
        assert line in fixture,line
    for line in ('.DV_CONSUMER_PORTS(1\'b1)', '.SOC_CLK_HZ(12_500_000)',
                 '.REFRESH_INTERVAL(62)', '.REFRESH_DEADLINE(97)',
                 'u_n2l_vga.pix_rst', 'u_n2l_vga.pix_rst_meta_Q1H',
                 'u_n2l_ps2.q.count','u_rv_clint.mtimecmp',
                 'u_n2l_vga_engine.active_settings_Q3H',
                 "{u_loader.u_n2l_soc.u_rv_plic.claimed_q,1'b0}"):
        assert line in wrapper,line
    assert 'force ' not in wrapper and 'always ' not in wrapper

def positive_seed():
    return dict(DEFAULTS,uart_rx_count=2,uart_tx_count=6,phy_tx_count=1,
        phy_tx_busy=1,ps2_count=1,ps2_enabled=1,ps2_pending=1,ps2_diagnostics=16,
        clint_msip=1,clint_mtime=0x10001,clint_compare=0,plic_priority=3,
        plic_enable=6,plic_threshold=1,plic_enable_s=6,plic_threshold_s=1,
        plic_claimed=4,plic_pending=2,pixel_settings_sync=0x2e,pixel_settings_active=0x2e,
        pixel_x=3,pixel_y=0,
        vga_ctrl=0,vga_color=0x2e,host_status=1,host_read_data=0x2e,
        host_inflight=1,producers_stopped=0,warm_request_accept=1,
        platform_ready=1,rst_func=0,warm_phase=0,warm_busy=0,warm_accept_count=0)

class Consumers(unittest.TestCase):
    def test_refresh_alignment_is_event_relative_not_boot_phase(self):
        # Both old and current physical cadences, including a non-divisor of
        # the 250-clock mux slot. Calibrated latency may change independently.
        for period in (32,64,97):
            for latency in (1,3,7):
                delay=refresh_tx_delay(period,latency,25)
                self.assertTrue(1<=delay<=period)
                for anchor in (0,210060,210302):
                    queued=anchor+delay+latency+250+1
                    self.assertEqual((queued-anchor)%period,0)
                    for wrong_edge in (-1,1):
                        self.assertNotEqual((queued+wrong_edge-anchor)%period,0)
        self.assertEqual(refresh_tx_delay(32,5,25),32)  # not the past anchor edge
        for args in ((0,3,25),(98,3,25),(32,0,25),(32,32,25),(32,3,1)):
            with self.subTest(args=args),self.assertRaises(AssertionError):refresh_tx_delay(*args)

    def test_recurrent_empty_fifo_acceptance_is_rejected(self):
        # d9721a05 seed88: queued at210302, actual REFRESH/acceptance210316.
        # A prior seeded sample and a busy PHY cannot credit an empty FIFO.
        pre=positive_seed();seeded(pre)
        post=dict(pre,warm_accept_count=1,warm_phase=1,warm_busy=1)
        acceptance(pre,post,'refresh',True)
        with self.assertRaises(AssertionError):
            acceptance(dict(pre,phy_tx_count=0),post,'refresh',True)
        with self.assertRaises(AssertionError):
            acceptance(pre,post,'refresh',False)  # queued byte at the wrong edge

    def test_both_entrypoints_select_full_exact_scenarios(self):
        from . import test_warm_consumers as t
        calls=[];dut=object()
        async def run_case(actual,offset,kind):
            self.assertIs(actual,dut);calls.append((offset,kind))
        with patch.object(t,'run_case',run_case):
            asyncio.run(t.warm_consumers_response.func(dut))
            asyncio.run(t.warm_consumers_refresh.func(dut))
        self.assertEqual(calls,[(1,'response'),(21,'refresh')])
        for offset,kind in ((1,'refresh'),(21,'response'),(0,'response')):
            with self.assertRaises(AssertionError):asyncio.run(t.run_case(dut,offset,kind))

    def test_actual_cold_release_avoids_both_pixel_edges(self):
        from . import test_warm_consumers as t
        for offset in (1,21):
            now=[0];writes=[];events=[]
            class Reset:
                @property
                def value(self):return 1 if not writes else writes[-1][1]
                @value.setter
                def value(self,value):writes.append((now[0],value))
            dut=SimpleNamespace(clk=object(),rst=Reset())
            async def cycles(clock,count):
                self.assertIs(clock,dut.clk);self.assertEqual(count,5);now[0]=360;events.append('five')
            async def falling(clock):now[0]=400;events.append('falling')
            async def timer(delay,unit):
                self.assertEqual(unit,'ns');now[0]+=delay;events.append(delay)
            with patch.object(t,'ClockCycles',cycles),patch.object(t,'FallingEdge',falling),patch.object(t,'Timer',timer):
                asyncio.run(t.release_cold_reset(dut))
            self.assertEqual((events,writes),(['five','falling',2],[(402,0)]))
            rise=offset+20+40*9  # first nearby pixel rising edge
            if rise<400:rise+=40
            self.assertNotEqual(writes[0][0],rise)
            # Reset is identical one ns before and at the consuming edge.
            self.assertEqual(int(rise-1<402),int(rise<402))
        self.assertNotEqual(int(400<401),int(401<401))  # rejected old21ns phase

    def test_actual_clock_owner_stops_children_before_next_case(self):
        from . import test_warm_consumers as t
        async def exercise():
            active=set();events=[]
            class FakeClock:
                def __init__(self,signal,period,unit):self.signal=signal;self.period=period
                def start(self,start_high):
                    self.assert_low=start_high
                    assert not start_high and self.signal not in active
                    active.add(self.signal);events.append(('start',self.period))
                    return object()  # independent child, not the offset starter
                def stop(self):
                    assert self.signal in active
                    active.remove(self.signal);events.append(('stop',self.period))
            async def timer(delay,unit):await asyncio.sleep(0)
            dut=SimpleNamespace(clk=object(),pixel_clk=object())
            with patch.object(t,'Clock',FakeClock),patch.object(t,'Timer',timer), \
                 patch.object(t.cocotb,'start_soon',asyncio.create_task):
                for offset in (1,21):
                    clocks=t.CaseClocks(dut,offset);clocks.start();starter=clocks.starter
                    await asyncio.sleep(0);await asyncio.sleep(0)
                    self.assertEqual(active,{dut.clk,dut.pixel_clk})
                    clocks.stop();self.assertFalse(active)
                    await asyncio.gather(starter,return_exceptions=True)
                    clocks.stop();self.assertFalse(active)  # idempotent cleanup
                # Cancellation before the offset must never start a pixel child.
                clocks=t.CaseClocks(dut,21);clocks.start();starter=clocks.starter
                clocks.stop();await asyncio.gather(starter,return_exceptions=True)
                self.assertFalse(active)
                self.assertEqual(events.count(('start',40)),2)
                self.assertEqual(events.count(('stop',40)),2)
        asyncio.run(exercise())

    def test_cleanup_does_not_yield_or_swallow_cancellation(self):
        import ast
        from . import test_warm_consumers as t
        source=Path(t.__file__).read_text();tree=ast.parse(source)
        for node in ast.walk(tree):
            if isinstance(node,ast.Try):
                self.assertFalse(any(isinstance(n,ast.Await) for stmt in node.finalbody for n in ast.walk(stmt)))
        async def exercise():
            stopped=[];event=asyncio.Event()
            async def task():
                try:await event.wait()
                finally:stopped.append(True)
                await asyncio.sleep(0)  # normal-only separation is unreachable
            running=asyncio.create_task(task());await asyncio.sleep(0);running.cancel()
            with self.assertRaises(asyncio.CancelledError):await running
            self.assertEqual(stopped,[True])
        asyncio.run(exercise())

    def test_actual_expect_known_startup_and_late_failure(self):
        from collections import deque
        from .test_warm_consumers import expect_bytes
        async def run(arrival,startup):
            cycle=[5040];rx=deque();evidence={} if startup else None
            async def wait():
                cycle[0]+=8
                if cycle[0]>=arrival and not rx:rx.append(13)
            await expect_bytes(b'\r',rx,cycle,wait,evidence)
            return evidence
        self.assertEqual(byte_deadline(5040),22504)
        self.assertEqual(byte_deadline(5040,True),38888)
        with self.assertRaises(AssertionError):asyncio.run(run(29694,False))
        evidence=asyncio.run(run(29694,True))
        self.assertEqual(evidence,dict(expect_start=5040,deadline=38888))
        for arrival in (38888,38889,40000):
            with self.subTest(arrival=arrival),self.assertRaises(AssertionError):
                asyncio.run(run(arrival,True))
        self.assertEqual(ROM_STARTUP_WORK,32768)
        async def late_second():
            cycle=[5040];rx=deque();sent=[False,False]
            async def wait():
                cycle[0]+=8
                for i,(arrival,value) in enumerate(((29694,13),(48000,10))):
                    if cycle[0]>=arrival and not sent[i]:rx.append(value);sent[i]=True
            await expect_bytes(b'\r\n',rx,cycle,wait,{})
        with self.assertRaises(AssertionError):asyncio.run(late_second())

    def test_startup_diagnostics_are_bounded_and_latch_first_evidence(self):
        observation=StartupObservation()
        pre=dict(retire_valid=1,rst_func=0,retire_pc=0x80000000,
                 retire_instruction=0x110117,retire_trap=0)
        post=dict(rst_func=0,platform_ready=1,phy_tx=1,phy_tx_busy=0,console_bit_clks=108)
        observation.step(76,pre,post)
        for cycle in range(2048,2048*41,2048):
            observation.step(cycle,dict(pre,retire_pc=0x800002b4),post)
        self.assertEqual(len(observation.record['checkpoints']),32)
        self.assertEqual(observation.record['first_rom_retire']['cycle'],76)
        observation=StartupObservation()
        observation.step(76,pre,post)
        frame=dict(start=28668,finish=29694,period=108,index=8,value=13)
        observation.step(29694,pre,post,frame)
        frozen=json.loads(json.dumps(observation.record))
        observation.step(30775,pre,post,dict(frame,value=10))
        self.assertEqual(observation.record,frozen)
        frame['value']=99
        self.assertEqual(observation.record['first_phy_byte']['value'],13)

    def test_all_reset_defaults_and_each_stale_consumer(self):
        good=dict(DEFAULTS,phy_tx=1)
        reset_defaults(good)
        for k,v in good.items():
            with self.subTest(field=k),self.assertRaises(AssertionError):
                reset_defaults(dict(good,**{k:v^1}))

    def test_seeded_state_cannot_be_vacuous(self):
        good=positive_seed();seeded(good)
        for k in ('uart_rx_count','uart_tx_count','phy_tx_count','phy_tx_busy',
                  'ps2_count','ps2_enabled','ps2_pending','clint_msip','clint_mtime',
                  'plic_claimed','plic_pending','plic_priority','plic_enable','plic_threshold',
                  'plic_enable_s','plic_threshold_s','ps2_diagnostics','pixel_settings_sync',
                  'pixel_settings_active','pixel_x'):
            with self.subTest(field=k),self.assertRaises(AssertionError):seeded(dict(good,**{k:0}))
        for k,v in [('clint_compare',1),('vga_ctrl',1),('vga_color',0x70)]:
            with self.assertRaises(AssertionError):seeded(dict(good,**{k:v}))
        with self.assertRaises(AssertionError):
            seeded(dict(good,pixel_settings_active=0x170))  # old vacuous reset-value setup

    def test_actual_acceptance_not_nearby_phase(self):
        pre=positive_seed();post=dict(pre,warm_accept_count=1,warm_phase=1,warm_busy=1)
        acceptance(pre,post,'response',False);acceptance(pre,post,'refresh',True)
        with self.assertRaises(AssertionError):acceptance(pre,post,'refresh',False)
        for k,v in [('host_status',0),('host_read_data',0x70),('host_inflight',0),
                    ('producers_stopped',1),('warm_request_accept',0),('platform_ready',0),
                    ('rst_func',1),('warm_phase',1),('warm_busy',1)]:
            with self.subTest(field=k),self.assertRaises(AssertionError):
                acceptance(dict(pre,**{k:v}),post,'response',False)
        for k,v in [('warm_accept_count',0),('warm_accept_count',2),('warm_phase',0),('warm_busy',0)]:
            with self.assertRaises(AssertionError):acceptance(pre,dict(post,**{k:v}),'response',False)

    def test_pixel_old_reset_and_two_edge_release(self):
        pre=dict(rst_func=0,pixel_meta=1,pixel_reset=1,pixel_x=700,pixel_y=20,
                 pixel_settings_meta=0x2e,pixel_settings_sync=0x2e,
                 pixel_settings_active=0x2e,vga_ctrl=1,vga_color=0x70)
        post=dict(pre,pixel_meta=0,pixel_reset=1,pixel_x=0,pixel_y=0,
                  pixel_settings_meta=0x170,pixel_settings_sync=0x170,pixel_settings_active=0x170)
        pixel_step(pre,post)
        third=dict(post,pixel_reset=0)
        pixel_step(post,third)  # consuming old high reset still clears counters
        pixel_step(third,dict(third,pixel_x=1))
        for k,v in [('pixel_meta',1),('pixel_reset',0),('pixel_x',701),('pixel_y',21),
                    ('pixel_settings_meta',0x2e),('pixel_settings_sync',0x2e),
                    ('pixel_settings_active',0x2e)]:
            with self.assertRaises(AssertionError):pixel_step(pre,dict(post,**{k:v}))
        wrap=dict(third,pixel_x=799,pixel_y=524)
        pixel_step(wrap,dict(wrap,pixel_x=0,pixel_y=0))
        run=dict(third,pixel_x=2,vga_ctrl=0,vga_color=0x2e,
                 pixel_settings_meta=0x2e,pixel_settings_sync=0x170)
        good=dict(run,pixel_x=3,pixel_settings_sync=0x2e)
        pixel_step(run,good)
        for field,value in [('pixel_settings_meta',0x170),('pixel_settings_sync',0x170),
                            ('pixel_settings_active',0x2e)]:
            with self.assertRaises(AssertionError):pixel_step(run,dict(good,**{field:value}))
        origin=dict(good,pixel_x=0,pixel_y=0)
        latched=dict(origin,pixel_x=1,pixel_settings_active=0x2e)
        pixel_step(origin,latched)
        with self.assertRaises(AssertionError):
            pixel_step(origin,dict(latched,pixel_settings_active=0x170))

    def test_actual_sampling_helpers_keep_pre_and_post_distinct(self):
        from . import test_warm_consumers as t
        for helper,clock,delay in ((t.host_edge,'clk',39),(t.pixel_edge,'pixel_clk',19)):
            dut=SimpleNamespace(clk=object(),pixel_clk=object(),
                **{k:SimpleNamespace(value=0) for k in t.SAMPLES})
            dut.rst_func.value=1;dut.pixel_meta.value=1
            events=[]
            async def falling(_):events.append('falling')
            async def timer(n,unit):events.append(n)
            async def readonly():pass
            async def rising(_):
                events.append('rising');dut.rst_func.value=0;dut.pixel_meta.value=0
            with patch.object(t,'FallingEdge',falling),patch.object(t,'RisingEdge',rising), \
                 patch.object(t,'Timer',timer),patch.object(t,'ReadOnly',readonly):
                a,b=asyncio.run(helper(dut))
            self.assertEqual((a['rst_func'],b['rst_func']),(1,0))
            self.assertEqual(events,['falling',delay,'rising'])

    def test_budget_registry_and_source_boundary(self):
        root=Path(__file__).resolve().parents[4]
        targets=json.loads((root/'src/nand2linux/cfg/targets.json').read_text())['targets']
        target=targets['n2l_warm_consumers_response']
        self.assertEqual((FRAME_PIXELS,FRAME_WAIT),(420000,210003))
        self.assertEqual((CASE_BUDGET,MAX_CYCLES),(320599,641198))
        self.assertEqual((target['clock_hz'],target['max_cycles'],target['timeout_seconds'],target['default_seed']),
                         (12500000,CASE_BUDGET,120,88))
        other=targets['n2l_warm_consumers_refresh']
        self.assertEqual(other['sources'],target['sources'])
        self.assertEqual((other['clock_hz'],other['max_cycles'],other['timeout_seconds'],other['default_seed']),
                         (12500000,CASE_BUDGET,120,88))
        self.assertEqual((target['testcase'],other['testcase']),('warm_consumers_response','warm_consumers_refresh'))
        self.assertNotIn('n2l_warm_consumers',targets)
        self.assertEqual([p for p in target['sources'] if p.endswith('_lint.v')],
                         ['src/nand2linux/dv/reset/n2l_warm_consumers_lint.v',
                          'src/nand2linux/dv/input/n2l_jtag_soc_lint.v'])
        fixture=(root/'src/nand2linux/dv/fpga/n2l_loader_fixture.sv').read_text()
        wrapper=(root/'src/nand2linux/dv/reset/n2l_warm_consumers_fixture.sv').read_text()
        boundary_contract(fixture,wrapper)
        for old,new in [("parameter bit DV_CONSUMER_PORTS = 1'b0","parameter bit DV_CONSUMER_PORTS = 1'b1"),
                        ('consumer_host_request',"'0"),('consumer_halt',"1'b0"),
                        ('consumer_ps2_clk',"1'b1"),('consumer_ps2_data',"1'b1")]:
            with self.assertRaises(AssertionError):boundary_contract(fixture.replace(old,new),wrapper)
        for old,new in [('12_500_000','25_000_000'),('INTERVAL(62)','INTERVAL(160)'),
                        ('DEADLINE(97)','DEADLINE(195)'),('q.count','q.rd_ptr'),
                        ('mtimecmp','mtime'),('active_settings_Q3H','settings_sync_Q2H'),
                        ("claimed_q,1'b0","claimed_q,1'b1")]:
            with self.assertRaises(AssertionError):boundary_contract(fixture,wrapper.replace(old,new))
        old=(root/'src/nand2linux/dv/reset/n2l_warm_rom_fixture.sv').read_text()
        self.assertIn(".consumer_host_request('0)",old)
        source=(root/'src/nand2linux/dv/reset/test_warm_consumers.py').read_text()
        self.assertIn("if post['rst_func']:rx.clear()",source)
        self.assertEqual(source.count('rx.clear()'),1)
        self.assertLess(source.index("await wait('pixel_settings_active',0x2e,FRAME_WAIT)"),
                        source.index('for value in range(8):await host(UART'))

if __name__=='__main__':unittest.main()

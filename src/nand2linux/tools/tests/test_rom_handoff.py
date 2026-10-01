"""Adversarial source-only checks for real-ROM handoff and stream boundaries."""
import asyncio
import copy
import hashlib
import json
from pathlib import Path
import struct
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from src.nand2linux.dv.platform import rom_handoff as rom
from src.nand2linux.dv.platform import test_linux_rom_shell as driver


def pins():
    return json.loads(rom.CONTRACT.read_text())


def event(pc, instruction, rd=0, data=0):
    return dict(pc=pc, instruction=instruction, rf_write_en=bool(rd), rf_rd=rd,
                rf_data=data, trap=0)


def stream(p):
    values = {0: (5, p['entry']), 1: (11, p['dtb']), 4: (10, 0)}
    return [event(p['rom_base'], 0x00110117)] + [
        event(p['jump_pc'] + 4*i, word, *values.get(i, (0, 0)))
        for i, word in enumerate(p['jump_words'])] + [event(p['entry'], 0)]


class WitnessTests(unittest.TestCase):
    def test_complete_exact_fences_registers_zero_hart_and_bounded_storage(self):
        p = pins(); w = rom.HandoffWitness(p)
        for count, r in enumerate(stream(p), 1):
            if count == 2: w.arm(4)
            w.observe(count*3, count, r)
            w.observe(count*3+1, count, None)
        self.assertTrue(w.done)
        self.assertEqual(len(w.jump), 7)
        for i in range(100):
            w.observe(100+i, 100+i, event(0x80200004, 0))
        self.assertEqual(len(w.jump), 7)

    def test_missing_wrong_registers_fence_trap_reset_target_and_gap_rejected(self):
        p = pins()
        for index, field, value in [(0,'pc',p['entry']), (1,'rf_write_en',False),
                                   (1,'rf_data',0), (2,'rf_data',p['dtb']+4),
                                   (3,'instruction',0x13), (4,'pc',p['jump_pc']+20),
                                   (5,'rf_data',1), (6,'trap',1), (7,'pc',p['entry']+4)]:
            rs=stream(p); rs[index][field]=value; w=rom.HandoffWitness(p)
            with self.subTest(index=index, field=field), self.assertRaises(AssertionError):
                for count,r in enumerate(rs,1):
                    if count == 2: w.arm(2)
                    w.observe(count,count,r)
        w=rom.HandoffWitness(p)
        for count,r in enumerate(stream(p)[:2],1):
            if count == 2: w.arm(2)
            w.observe(count,count,r)
        with self.assertRaisesRegex(AssertionError,'gap'):
            w.observe(10,4,stream(p)[2])
        with self.assertRaisesRegex(AssertionError,'bound'):
            rom.HandoffWitness(p).observe(p['handoff_max_cycles'],0,None)

    def test_protocol_prefix_preserves_all_early_linux_bytes(self):
        prefix=rom.BANNER+rom.ACK*2
        for following in ('', '\r\nOpenSBI v1.3\x00early'):
            text=list(prefix+following)
            self.assertEqual(''.join(text[rom.protocol_end(text):]),following)
        for bad in (rom.BANNER, rom.BANNER+'\x15'+rom.ACK, 'extra'+prefix):
            with self.assertRaises(AssertionError): rom.protocol_end(list(bad))

    def test_unarmed_jump_or_nonfirst_reset_retirement_rejected(self):
        p=pins(); w=rom.HandoffWitness(p)
        w.observe(1,1,stream(p)[0])
        with self.assertRaisesRegex(AssertionError,'before G'):
            w.observe(2,2,stream(p)[1])
        with self.assertRaisesRegex(AssertionError,'real ROM reset'):
            rom.HandoffWitness(p).observe(1,2,stream(p)[0])

    def test_unmodified_linux_oracle_after_exact_prefix(self):
        from src.nand2linux.tools.tests.test_linux_shell import transcript
        from src.nand2linux.dv.platform.shell_oracle import verify_transcript
        text=list(rom.BANNER+rom.ACK*2+transcript())
        self.assertEqual(verify_transcript(''.join(text[rom.protocol_end(text):])),13)
        for extra in ('!', '\x06', '\0'):
            bad=list(rom.BANNER+rom.ACK*2+extra+transcript())
            with self.assertRaises(AssertionError):
                verify_transcript(''.join(bad[rom.protocol_end(bad):]))


class CoroutineTests(unittest.TestCase):
    def test_shared_shell_callback_single_load_no_reset_and_final_pin_failure(self):
        from src.nand2linux.dv.platform import test_linux_shell as shell
        from src.nand2linux.tools.tests.test_linux_shell import transcript
        root=Path(__file__).resolve().parents[4]/'workdir/unit-tests'
        root.mkdir(parents=True,exist_ok=True)
        for fail in (False, True):
            with tempfile.TemporaryDirectory(dir=root) as tmp:
                directory=Path(tmp); calls=[]
                dut=SimpleNamespace(clk=object(),cycles=SimpleNamespace(value=20),
                    retire_count=SimpleNamespace(value=10),rx_valid=SimpleNamespace(value=0),
                    rx_byte=SimpleNamespace(value=0))
                async def initialize(d): calls.append('initialize')
                async def load(d,p): calls.append('load')
                async def tick(*args,**kwargs): pass
                def reader(coro):
                    calls.append('collector'); coro.close()
                    return SimpleNamespace(cancel=lambda: calls.append('cancel'))
                async def prepare(d,text):
                    calls.append('prepare')
                    text.extend(rom.BANNER+rom.ACK*2+transcript())
                    return rom.protocol_end(text)
                def final():
                    calls.append('final')
                    if fail: raise ValueError('changed input')
                with patch.object(shell,'initialize',initialize),patch.object(shell,'load_hex',load), \
                     patch.object(shell.cocotb,'start_soon',reader),patch.object(shell,'Timer',tick), \
                     patch.object(shell,'FallingEdge',tick),patch.object(shell,'tail',lambda _:[]), \
                     patch.object(shell.Path,'cwd',return_value=directory), \
                     patch.object(shell.cocotb,'log',SimpleNamespace(info=lambda *args:None),create=True):
                    action=shell.shell_checks(dut,directory,{},1000,boot_prepare=prepare,final_check=final)
                    if fail:
                        with self.assertRaisesRegex(ValueError,'changed input'): asyncio.run(action)
                    else: asyncio.run(action)
                self.assertEqual(calls,['initialize','collector','load','prepare','final','cancel'])
                evidence=directory/'linux-shell.json'
                self.assertEqual(evidence.exists(),not fail)
                if not fail:
                    self.assertEqual(json.loads(evidence.read_text())['checkpoints'],13)
                    self.assertEqual(json.loads(evidence.read_text())['linux_stream_offset'],len(rom.BANNER)+2)

    def phase_harness(self, gaps=False, fault=None, observer=None):
        p=pins(); records=stream(p); w=rom.HandoffWitness(p)
        sequence=[item for r in records for item in ([r,None,None] if gaps else [r])]
        dut=SimpleNamespace(**{name:SimpleNamespace(value=0) for name in
                              ('rst','clk','cycles','retire_count','retire_valid','retire_tail')})
        current=None; position=0
        async def falling(signal):
            if signal is dut.rst:
                if fault=='early_count':dut.retire_count.value=1
                return
            dut.clk.value=0
            if current and current['pc']==p['jump_pc'] and w.g_cycle is None:
                w.arm(dut.cycles.value)
            if fault=='missed' and w.first is not None: dut.retire_count.value+=1
        async def rising(signal):
            nonlocal current,position
            self.assertIs(signal,dut.clk)
            dut.clk.value=1
            dut.cycles.value+=2 if fault=='cycle' else 1
            # Faithful fixture phase: count/tail consume PRE-edge record;
            # combinational WB exposes a different NEXT record after the edge.
            if current is not None:
                if fault!='count':dut.retire_count.value+=1
                dut.retire_tail.value=(current['pc']<<32)|current['instruction']
                if fault=='tail':dut.retire_tail.value^=1
                if fault=='reset':dut.rst.value=1
            elif fault=='invalid_commit':dut.retire_count.value+=1
            current=(sequence[position] if position<len(sequence) else
                     dict(event(0xdeadbeec,0xffffffff),trap=1))
            dut.retire_valid.value=current is not None
            position+=1
        async def readonly(): pass
        async def timer(ns,unit):
            self.assertEqual((ns,unit),(19,'ns'))
            self.assertEqual(dut.clk.value,0)
        with patch.object(driver,'FallingEdge',falling),patch.object(driver,'RisingEdge',rising), \
             patch.object(driver,'ReadOnly',readonly),patch.object(driver,'Timer',timer), \
             patch.object(driver,'retire',lambda _:copy.deepcopy(current)):
            asyncio.run((observer or driver.observe_handoff)(dut,w))
        return dut,w,position

    def test_actual_observer_committed_phase_dense_gapped_and_postedge_poison(self):
        for gaps in (False,True):
            dut,w,position=self.phase_harness(gaps)
            self.assertTrue(w.done)
            self.assertEqual((dut.retire_count.value,w.first['count']),(8,1))
            self.assertEqual([item['count'] for item in w.jump],list(range(2,9)))
            self.assertEqual(len(w.jump),7)
            self.assertEqual(position,23 if gaps else 9)

    def test_phase_harness_rejects_original_actual_observer_algorithm(self):
        # Exact pre-fix algorithm: its first post-edge valid is still count0.
        async def original(dut,witness):
            await driver.FallingEdge(dut.rst)
            while not witness.done:
                await driver.RisingEdge(dut.clk)
                await driver.ReadOnly()
                witness.observe(int(dut.cycles.value),int(dut.retire_count.value),
                                driver.retire(dut) if int(dut.retire_valid.value) else None)
        with self.assertRaisesRegex(AssertionError,'not real ROM reset'):
            self.phase_harness(observer=original)

    def test_phase_mismatch_reset_missed_count_and_tail_cannot_be_corrected(self):
        for fault in ('early_count','count','tail','reset','cycle','missed','invalid_commit'):
            with self.subTest(fault=fault),self.assertRaises(AssertionError):
                self.phase_harness(fault=fault)

    def run_prepare(self, bad_ack=False, stuck_divisor=False, absent_banner=False):
        p=pins(); p['handoff_max_cycles']=50_000
        text=[] if absent_banner else list(rom.BANNER)
        dut=SimpleNamespace(clk=object(),cycles=SimpleNamespace(value=0),
            boot_rom_enabled=SimpleNamespace(value=1),console_bit_clks=SimpleNamespace(value=1728),
            rx_valid=SimpleNamespace(value=0),rx_byte=SimpleNamespace(value=0))
        sent=[]
        async def edge(_):
            dut.cycles.value+=1
            if dut.rx_valid.value: sent.append(dut.rx_byte.value)
        async def timer(ns,unit):
            dut.cycles.value+=ns//40
            if len(sent)==3 and len(text)==len(rom.BANNER):
                text.append('\x15' if bad_ack else rom.ACK)
                if not stuck_divisor: dut.console_bit_clks.value=208
            if len(sent)==12 and len(text)==len(rom.BANNER)+1:
                text.extend(rom.ACK+'\r\nOpenSBI v1.3\x00early')
        witness=SimpleNamespace(done=True, arm=lambda cycle: None)
        class Observer:
            def __await__(self):
                async def complete(): return None
                return complete().__await__()
        with patch.object(driver,'FallingEdge',edge), patch.object(driver,'Timer',timer):
            offset=asyncio.run(driver.prepare_rom(dut,text,p,witness,Observer()))
        return sent,''.join(text[offset:])

    def test_actual_prepare_b_g_little_endian_and_early_output(self):
        sent,linux=self.run_prepare(); p=pins()
        self.assertEqual(bytes(sent),b'B\r\0G'+struct.pack('<II',p['entry'],p['dtb']))
        self.assertEqual(linux,'\r\nOpenSBI v1.3\x00early')

    def test_actual_prepare_bad_ack_absent_banner_and_stuck_divisor_fail_bounded(self):
        for flag in ('bad_ack','stuck_divisor','absent_banner'):
            with self.subTest(flag=flag), self.assertRaises(AssertionError):
                self.run_prepare(**{flag:True})


class BindingTests(unittest.TestCase):
    def test_required_reservation_and_synthetic_artifact_bindings(self):
        # Synthetic files are unit-test wire fixtures, never a runnable image.
        root=Path(__file__).resolve().parents[4]/'workdir/unit-tests'
        root.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=root) as tmp:
            d=Path(tmp); p=pins(); binary=bytearray(128)
            struct.pack_into('<6I',binary,0x50,*p['jump_words'])
            elf=bytearray(0x1000); elf[:7]=b'\x7fELF\x01\x01\x01'
            struct.pack_into('<I',elf,24,p['rom_base']); elf+=binary
            blobs={'n2l_boot_rom.hex':rom.pack_rom(binary).encode(),
                   'boot_loader.bin':bytes(binary),'boot_loader.elf':bytes(elf)}
            for name,key in [('n2l_boot_rom.hex','rom_hex_sha256'),('boot_loader.bin','rom_bin_sha256'),('boot_loader.elf','rom_elf_sha256')]:
                (d/name).write_bytes(blobs[name]); p[key]=hashlib.sha256(blobs[name]).hexdigest()
            (d/'nand2linux.dtb').write_bytes(b'dtb-wire-fixture')
            contract=d/'contract.json'; contract.write_text(json.dumps(p))
            with patch.object(rom,'CONTRACT',contract), patch.object(rom,'check_dtb') as dtb:
                rom.checked_rom(d,d,d/'n2l_boot_rom.hex')
                self.assertEqual(dtb.call_args.args[1],pins()['dtb_properties'])
                for name in blobs:
                    (d/name).write_bytes(blobs[name]+b'!')
                    with self.subTest(name=name),self.assertRaisesRegex(ValueError,'hash'):
                        rom.checked_rom(d,d)
                    (d/name).write_bytes(blobs[name])
                with self.assertRaisesRegex(ValueError,'staged'):
                    rom.checked_rom(d,d,d/'missing.hex')
                with self.assertRaisesRegex(ValueError,'absolute'):
                    rom.checked_rom('relative',d)
                # Matching external pins do not override packing/ELF/code semantics.
                for name,key in [('n2l_boot_rom.hex','rom_hex_sha256'),('boot_loader.elf','rom_elf_sha256')]:
                    bad=blobs[name][:-1]+b'!'; (d/name).write_bytes(bad)
                    changed=copy.deepcopy(p);changed[key]=hashlib.sha256(bad).hexdigest()
                    contract.write_text(json.dumps(changed))
                    with self.assertRaisesRegex(ValueError,'packing|binding'):
                        rom.checked_rom(d,d)
                    (d/name).write_bytes(blobs[name]);contract.write_text(json.dumps(p))
                changed=copy.deepcopy(p);changed['jump_words'][2]^=1
                contract.write_text(json.dumps(changed))
                with self.assertRaisesRegex(ValueError,'instruction binding'):
                    rom.checked_rom(d,d)

    def test_reservation_missing_no_map_size_and_cells_fail(self):
        from src.nand2linux.dv.platform.shell_image import check_dtb
        expected=pins()['dtb_properties']
        good={k:struct.pack('>'+'I'*len(v),*v) for k,v in expected.items()}
        for key in good:
            for value in (None,b'wrong'):
                observed=good.copy()
                if value is None: del observed[key]
                else: observed[key]=value
                with patch('src.nand2linux.dv.platform.shell_image.dtb_properties',return_value=observed), \
                     self.subTest(key=key),self.assertRaisesRegex(ValueError,'fixture mismatch'):
                    check_dtb(b'',expected)

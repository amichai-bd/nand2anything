"""Host byte-memory/adversarial source checks; not behavioral HDL evidence."""
import json
from pathlib import Path
import unittest
from unittest.mock import patch, Mock
from types import SimpleNamespace
from .vga_bus_oracle import (BASE, TEXT, FONT, END, READ, WRITE, Memory,
                             extract, lanes, check_request, check_response)
from .test_vga_bus import Driver, OUTPUTS, DEFAULTS, canonical_vga_bus


class Oracle(unittest.TestCase):
    def test_every_lane_mask_and_independent_pages(self):
        for mask in range(1, 16):
            m = Memory()
            m.write(TEXT, 0x44332211, 15)
            m.write(FONT, 0x88776655, 15)
            m.write(TEXT, 0xddccbbaa, mask)
            expected = bytes([new if mask & (1 << i) else old
                              for i, (old, new) in enumerate(zip(b'\x11\x22\x33\x44', b'\xaa\xbb\xcc\xdd'))])
            self.assertEqual(m.read(TEXT), int.from_bytes(expected, 'little'))
            self.assertEqual(m.read(FONT), 0x88776655)
            m.reset()
            self.assertEqual(m.read(TEXT), int.from_bytes(expected, 'little'))

    def test_scalar_lane_positions_and_sign_extension(self):
        for offset in range(4):
            self.assertEqual(lanes(TEXT+offset, 0x81, 1), (1 << offset, 0x81 << (8*offset)))
        for offset in (0, 2):
            self.assertEqual(lanes(TEXT+offset, 0x8172, 3), (3 << offset, 0x8172 << (8*offset)))
        for offset, byte in enumerate((0x81, 0x7f, 0xff, 0x80)):
            self.assertEqual(extract(0x80ff7f81, TEXT+offset, 1), byte)
            self.assertEqual(extract(0x80ff7f81, TEXT+offset, 1, True), byte if byte < 128 else byte | 0xffffff00)
        self.assertEqual(extract(0x80ff7f81, TEXT+2, 3, True), 0xffff80ff)
        self.assertEqual(extract(0x80ff7f81, TEXT, 3, True), 0x7f81)

    def test_reset_control_reserved_and_unknown_storage(self):
        m = Memory()
        with self.assertRaises(AssertionError): m.read(TEXT)
        m.write(BASE, 0xffffffff, 15)
        m.write(BASE+4, 0xaa, 1)
        m.write(BASE+5, 0x11, 1)
        self.assertEqual((m.read(BASE), m.read(BASE+4)), (1, 0xaa))
        for address in (BASE+8, BASE+12, BASE+16, BASE+0x3000, END-4):
            old = m.read(address)
            m.write(address, 0xffffffff, 15)
            self.assertEqual(m.read(address), old)
        m.reset()
        self.assertEqual(m.read(BASE+4), 0x70)

    def test_wrong_routing_mask_address_data_and_response_rejected(self):
        sample = dict(vga_read=0, vga_write=1, vga_word_index=0x400,
                      vga_write_data=0xaa00, vga_lanes=2, other_core_select=0)
        args = dict(valid=1, address=TEXT+1, command=WRITE, data=0xaa, mask=1)
        check_request(sample, **args)
        for key, value in (('vga_read',1), ('vga_write',0), ('vga_word_index',0x800),
                            ('vga_write_data',0xaa), ('vga_lanes',1), ('other_core_select',1)):
            with self.assertRaises(AssertionError): check_request(dict(sample, **{key:value}), **args)
        for bad in ((0,0,0x1234), (1,1,0x1234), (1,0,0x4321)):
            with self.assertRaises(AssertionError): check_response(bad, (1,0,0x1234))

    def test_source_scope_registry_and_no_retired_interface(self):
        root = Path(__file__).resolve().parents[4]
        t = json.loads((root/'src/nand2linux/cfg/targets.json').read_text())['targets']['n2l_vga_bus_contract']
        self.assertEqual((t['max_cycles'], t['timeout_seconds'], t['clock_hz'], t['default_seed']), (2000,60,25000000,85))
        self.assertEqual(len(t['sources']),11)
        self.assertEqual(t['sources'][0], 'src/nand2linux/dv/display/n2l_vga_bus_lint.v')
        self.assertFalse(any('lint' in p or 'retained' in p for p in t['sources'][1:]))
        fixture = (root/t['sources'][-1]).read_text()
        self.assertIn('n2l_bus u_bus', fixture)
        self.assertIn("n2l_vga #(.SCANOUT_ENABLE(1'b0))", fixture)
        self.assertIn('.vga_rd_word_Q104H(vga_response)', fixture)
        self.assertNotIn('u_bus.', fixture)
        self.assertNotIn('u_vga.', fixture)
        self.assertNotIn('.DISPLAY(', fixture)


class Signal:
    value = 0


class Dut:
    def __getattr__(self, name):
        signal = Signal()
        setattr(self, name, signal)
        return signal


class ActualDriver(unittest.IsolatedAsyncioTestCase):
    async def test_actual_scenario_finite_operation_inventory(self):
        # This checks stimulus traversal, not RTL behavior or the data oracle.
        class Inventory:
            def __init__(self, dut):
                self.inputs = dict(DEFAULTS)
                self.cycles = self.reads = self.writes = self.holds = self.resets = self.hosts = 0
                self.trace = []
            async def edge(self, **changes):
                self.inputs.update(changes)
                p = self.inputs
                self.cycles += 1
                if p['rst']: self.resets += 1
                else:
                    if not p['advance']: self.holds += 1
                    elif p['valid']:
                        self.reads += p['command'] == READ
                        self.writes += p['command'] == WRITE
                    self.hosts += bool(p['host_command'])
                address = p['lookup_address']
                mapped = BASE <= address < END or 0x80000000 <= address < 0x84000000
                return {'data_fault': not mapped, 'fetch_fault': address != 0x80000000}
            async def read(self, address, mask=15, signed=0):
                return await self.edge(valid=1, advance=1, command=READ, host_command=0,
                                       address=address, lookup_address=address)
            async def write(self, address, data, mask=15):
                return await self.edge(valid=1, advance=1, command=WRITE, host_command=0,
                                       address=address, lookup_address=address)
        with patch('src.nand2linux.dv.display.test_vga_bus.Driver', Inventory), \
             patch('src.nand2linux.dv.display.test_vga_bus.Path.write_text') as write, \
             patch.dict('os.environ', DV_CLOCK_HZ='25000000', DV_MAX_CYCLES='2000', DV_SEED='85'):
            await canonical_vga_bus.func(SimpleNamespace(_log=Mock()))
        result = json.loads(write.call_args.args[0])
        # Two idle alignment edges place the TEXT word and signed-byte
        # responses in Q105 before their respective hold windows. They add
        # no read/write/hold/reset/host operation to the retained inventory.
        self.assertEqual([result[k] for k in ('cycles','reads','writes','holds','resets','hosts')],
                         [219,101,90,7,4,4])

    async def test_held_response_does_not_accept_live_write(self):
        dut = Dut()
        driver = Driver(dut)
        driver.model.write(TEXT, 0x12345678, 15)
        driver.response = (1,0,0x12345678)
        async def timer(*args, **kw):
            for field in OUTPUTS: getattr(dut, field).value = 0
            for field,value in dict(response_valid=1, read_data=0x12345678, host_ready=1,
                                    hsync=1, vsync=1, vga_write=1, vga_word_index=0x400,
                                    vga_write_data=0xabcdef12, vga_lanes=15).items():
                getattr(dut, field).value = value
        with patch('src.nand2linux.dv.display.test_vga_bus.Timer', timer):
            await driver.edge(valid=1, advance=0, address=TEXT, command=WRITE, write_data=0xabcdef12)
        self.assertEqual(driver.writes,0)
        self.assertEqual(driver.holds,1)
        self.assertEqual(driver.model.read(TEXT),0x12345678)
        driver.cycles=2000
        with self.assertRaises(AssertionError): await driver.edge()


if __name__ == '__main__': unittest.main()

"""Pure wire tests; no files, UART, compiler or guest process."""
from dataclasses import replace
import unittest

from src.nand2linux.tools import n2l_live as p
from src.nand2linux.tools import n2l_workbench_wire as w


class FileWireTests(unittest.TestCase):
    def test_typed_begin_mode_stat(self):
        value = w.Begin(1, 12, 256, 0, bytes(range(32)))
        self.assertEqual(len(value.encode()), 56)
        self.assertEqual(value.encode()[:24].hex(), '00000001' '0000000c' '00000100' '00000000' '0000000000000000')
        self.assertEqual(w.Begin.parse(value.encode()), value)
        for mode in (0o600, 0o700):
            self.assertEqual(w.parse_mode(w.encode_mode(mode)), mode)
        self.assertEqual(w.encode_mode(0o700).hex(), '000001c0')
        stat = w.Stat(2**64-1, 3, 4, 0o100700)
        self.assertEqual(len(stat.encode()), 32)
        self.assertEqual(w.Stat.parse(stat.encode()), stat)
        self.assertIn('#define W_OP_CANCEL 11\n', w.c_definitions())
        self.assertIn('#define W_EVENT_BYTES 29\n', w.c_definitions())

    def test_typed_payload_rejections(self):
        begin = w.Begin(1, 2)
        for changes in ({'kind':0}, {'kind':8}, {'path_bytes':1}, {'path_bytes':4097},
                        {'length':w.LIMIT+1}, {'sha256':b'x'},
                        {'kind':2,'length':0}, {'kind':2,'length':1,'offset':2**63-1},
                        {'kind':5,'length':1}, {'kind':5,'offset':1},
                        {'kind':6,'length':1}, {'kind':7,'offset':1}):
            with self.assertRaises(p.ProtocolError):
                replace(begin, **changes).encode()
        self.assertEqual(w.Begin.parse(replace(begin, kind=5).encode()).kind, 5)
        self.assertEqual(w.Begin.parse(replace(begin, kind=6).encode()).kind, 6)
        self.assertEqual(w.Begin.parse(replace(begin, kind=7).encode()).kind, 7)
        bad = bytearray(begin.encode()); bad[15] = 1
        with self.assertRaises(p.ProtocolError): w.Begin.parse(bytes(bad))
        for bad in (b'', begin.encode()+b'x', bytearray(begin.encode())):
            with self.assertRaises(p.ProtocolError): w.Begin.parse(bad)
        for mode in (0, 0o644, 0o755, True):
            with self.assertRaises(p.ProtocolError): w.encode_mode(mode)
        with self.assertRaises(p.ProtocolError): w.parse_mode(b'\0'*3)
        stat = w.Stat(1,2,3,4).encode()
        with self.assertRaises(p.ProtocolError): w.Stat.parse(stat[:-1]+b'\x01')

    def test_request_golden_and_roundtrip(self):
        value = w.Request(w.Operation.CHUNK, 3, 0x102030405060708, b'abc')
        frame = value.frame(1, 2, 3)
        self.assertEqual(frame.data.hex(), '04000000030102030405060708616263')
        self.assertEqual(w.Request.parse(p.Frame.decode(frame.encode(), 1, version=2), 1, 2, 3), value)

    def test_event_roundtrip_all_states_and_max_payload(self):
        for state in range(11):
            value = w.Event(w.Operation.NEXT, 3, state, 3, 14, 5, -1,
                            2**32-1, 2**64-1, bytes(range(128)), generation=19)
            frame = value.frame(1, 2, 3)
            self.assertLessEqual(len(frame.encode()), p.MAX_WIRE)
            self.assertEqual(w.Event.parse(p.Frame.decode(frame.encode(), 1, version=2), 1, 2, 3), value)

    def test_cross_identity_and_shapes(self):
        frame = w.Request(w.Operation.BEGIN).frame(1, 2, 3)
        for change in ({'session': 4}, {'base': 4}, {'seq': 4}, {'kind': p.FILE_EVENT},
                       {'offset': 1, 'total': frame.total+1}, {'total': frame.total+1},
                       {'version': 1}):
            with self.subTest(change=change), self.assertRaises(p.ProtocolError):
                w.Request.parse(replace(frame, **change), 1, 2, 3)
        for args in ((0,2,3),(1,0,3),(1,2,0),(True,2,3)):
            with self.assertRaises(p.ProtocolError):
                w.Request(w.Operation.BEGIN).frame(*args)

    def test_legacy_rejects_service_kind_and_revision(self):
        frame = w.Request(w.Operation.PATH, data=b'x').frame(1, 2, 3)
        with self.assertRaises(p.ProtocolError):
            p.Frame.decode(frame.encode(), 1)
        with self.assertRaises(p.ProtocolError):
            replace(frame, version=1).encode()
        self.assertEqual(p.Decoder(1).feed(frame.encode()), [None])

    def test_invalid_operation_length_and_scalar(self):
        for op in (0, 12, True, 1.0, '1'):
            with self.assertRaises(p.ProtocolError):
                w.Request(op).frame(1,2,3)
        for data in (b'x'*129, bytearray(b'x')):
            with self.assertRaises(p.ProtocolError):
                w.Request(w.Operation.CHUNK, data=data).frame(1,2,3)
        frame = w.Request(w.Operation.CHUNK).frame(1,2,3)
        for data in (b'', b'\xff'+frame.data[1:], frame.data+b'x'*129):
            with self.assertRaises(p.ProtocolError):
                w.Request.parse(replace(frame, data=data, total=len(data)), 1,2,3)
        event = w.Event(w.Operation.BEGIN, 1, 0, 0, 0, generation=1)
        for change in ({'outcome': 0}, {'outcome': 4}, {'state': 11}, {'cleanup':4},
                       {'phase':15}, {'error':-1}, {'error':4096}, {'count':2**31},
                       {'sequence':-1}, {'offset':2**64}, {'generation':0}, {'generation':2**32}):
            with self.subTest(change=change), self.assertRaises(p.ProtocolError):
                replace(event, **change).frame(1,2,3)

    def test_ack_only_exact_receipt(self):
        frame = w.acknowledge(1,2,3,7)
        w.check_ack(frame,1,2,3,7)
        with self.assertRaises(p.ProtocolError):
            w.check_ack(frame,1,2,3,8)  # late ACK cannot consume newer UNKNOWN
        for change in ({'seq':4}, {'base':4}, {'session':4}, {'kind':p.LEASE_ACK},
                       {'data':b'x','total':1}):
            with self.assertRaises(p.ProtocolError):
                w.check_ack(replace(frame,**change),1,2,3,7)


if __name__ == '__main__':
    unittest.main()

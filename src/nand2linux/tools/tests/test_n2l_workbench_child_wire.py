"""Child descriptor and receipt goldens; no process launch or device access."""
import dataclasses
import struct
import unittest

from src.nand2linux.tools import n2l_live as p
from src.nand2linux.tools import n2l_workbench_child_wire as c


class ChildWireTests(unittest.TestCase):
    def test_literal_descriptor_golden_and_empty_argument(self):
        value = c.Descriptor((b'/host/hello', b'a;$(touch x)', b''), b'/host')
        expected = (b'\x00\x03\x00\x05/host\x00\x0b/host/hello'
                    b'\x00\x0ca;$(touch x)\x00\x00')
        self.assertEqual(value.encode(), expected)
        self.assertEqual(c.Descriptor.parse(expected), value)

    def test_descriptor_maximum_and_overflow(self):
        args = (b'/'+b'a'*4063,) + (b'',)*31
        value = c.Descriptor(args, b'/'+b'd'*4094)
        self.assertEqual(len(value.encode()), c.DESCRIPTOR_LIMIT)
        self.assertEqual(c.Descriptor.parse(value.encode()), value)
        with self.assertRaises(p.ProtocolError): c.Descriptor((args[0]+b'x',)+args[1:], value.cwd).encode()
        for bad in (c.Descriptor((b'hello',), b'/'), c.Descriptor((b'/x',), b'rel'),
                    c.Descriptor((b'/x\0bad',), b'/'), c.Descriptor((b'/x',), b'/\0'),
                    c.Descriptor([b'/x'], b'/'), c.Descriptor((), b'/'),
                    c.Descriptor((b'/x',)*33, b'/')):
            with self.assertRaises(p.ProtocolError): bad.encode()

    def test_descriptor_truncation_trailing_and_invalid_counts(self):
        raw = c.Descriptor((b'/host/hello', b'world'), b'/host').encode()
        for size in range(len(raw)):
            with self.assertRaises(p.ProtocolError): c.Descriptor.parse(raw[:size])
        for bad in (raw+b'x', b'\0\0'+raw[2:], b'\0\x21'+raw[2:], raw[:2]+b'\xff\xff'+raw[4:]):
            with self.assertRaises(p.ProtocolError): c.Descriptor.parse(bad)

    def test_request_segmentation_and_revision_identity(self):
        descriptor = c.Descriptor((b'/host/hello', b'x'*300), b'/host').encode()
        requests = [c.Request(c.Operation.BEGIN, data=struct.pack('>I', len(descriptor)))]
        requests += [c.Request(c.Operation.DATA, i+1, offset, descriptor[offset:offset+128])
                     for i, offset in enumerate(range(0, len(descriptor), 128))]
        requests += [c.Request(c.Operation.COMMIT), c.Request(c.Operation.RUN),
                     c.Request(c.Operation.CANCEL), c.Request(c.Operation.CLEANUP)]
        for number, value in enumerate(requests, 1):
            frame = value.frame(17, 2, number)
            self.assertLessEqual(len(frame.encode()), p.MAX_WIRE)
            self.assertEqual(c.Request.parse(p.Frame.decode(frame.encode(), 17, version=2),17,2,number), value)
            with self.assertRaises(p.ProtocolError): p.Frame.decode(frame.encode(), 17)
            with self.assertRaises(p.ProtocolError): c.Request.parse(frame,17,3,number)
        self.assertEqual(requests[0].frame(17,2,1).data, b'\x01'+b'\0'*8+len(descriptor).to_bytes(4,'big'))

    def test_bad_request_fields(self):
        for value in (c.Request(c.Operation.BEGIN), c.Request(c.Operation.RUN, data=b'x'),
                      c.Request(c.Operation.COMMIT, sequence=1), c.Request(c.Operation.DATA,0,0,b'x'),
                      c.Request(c.Operation.DATA,1,0,b''), c.Request(c.Operation.DATA,1,c.DESCRIPTOR_LIMIT,b'x'),
                      c.Request(c.Operation.BEGIN,data=struct.pack('>I',c.DESCRIPTOR_LIMIT+1)),
                      c.Request(c.Operation.RUN,offset=True), c.Request(True)):
            with self.assertRaises(p.ProtocolError): value.frame(17,2,1)

    def test_event_exit_and_errno_goldens(self):
        values = [c.Event(1,c.Operation.RUN,c.State.EXITED,code=0),
                  c.Event(2,c.Operation.RUN,c.State.EXITED,signal=2),
                  c.Event(3,c.Operation.RUN,c.State.LAUNCH_ERROR,error=2),
                  c.Event(4,c.Operation.RUN,c.State.UNKNOWN,error=5)]
        for value in values:
            frame = value.frame(17,2,9)
            self.assertEqual(c.Event.parse(frame,17,2,9), value)
            self.assertEqual(len(frame.data), 18)
        self.assertEqual(values[0].frame(17,2,9).data,
                         b'\0\0\0\1\x04\x04'+b'\0'*12)
        for value in (c.Event(1,c.Operation.RUN,c.State.EXITED),
                      c.Event(1,c.Operation.RUN,c.State.EXITED,code=0,signal=2),
                      c.Event(1,c.Operation.RUN,c.State.LAUNCH_ERROR),
                      c.Event(1,c.Operation.RUN,c.State.RUNNING,code=0),
                      c.Event(1,c.Operation.RUN,c.State.RUNNING,error=5),
                      c.Event(True,c.Operation.RUN,c.State.RUNNING)):
            with self.assertRaises(p.ProtocolError): value.frame(17,2,9)

    def test_exact_generation_receipt_and_kind_separation(self):
        frame = c.acknowledge(17,2,9,3)
        self.assertEqual(frame.data,b'\0\0\0\3')
        c.check_ack(frame,17,2,9,3)
        for changed in (dataclasses.replace(frame,seq=8),dataclasses.replace(frame,base=1),
                        dataclasses.replace(frame,data=b'\0\0\0\2'),
                        dataclasses.replace(frame,kind=p.FILE_EVENT_ACK)):
            with self.assertRaises(p.ProtocolError): c.check_ack(changed,17,2,9,3)
        self.assertIn('#define C_DESCRIPTOR_LIMIT 8227\n', c.c_definitions())


if __name__ == '__main__': unittest.main()

"""Fake-clock host file lifecycle, no transport or guest execution."""
import unittest
from unittest.mock import patch
from src.nand2linux.tools import n2l_live as p
from src.nand2linux.tools import n2l_workbench_wire as w
from src.nand2linux.tools import n2l_workbench_channel as c


class ChannelTests(unittest.TestCase):
    def test_hash_capability_exact_and_immutable(self):
        for data in (c.READY, c.READY.replace(b'\0IDLE', b';file-burst-v1/4\0IDLE'), c.HASH_READY, c.DELETE_READY):
            for op in w.Operation:
                value=c.FileChannel(1)
                self.assertFalse(value.delete)
                value.accept_ready(p.Frame(p.READY,1,total=len(data),data=data,version=2))
                self.assertEqual(value.delete, data==c.DELETE_READY)
                self.assertEqual(value.window, 1)
                value.job=1;value.terminal=False
                if op==w.Operation.BEGIN:value.terminal=True
                request=w.Request(op)
                # BEGIN/MODE have validated payload contracts on encode.
                if op==w.Operation.BEGIN:request=w.Request(op,data=w.Begin(1,2,0).encode())
                if op==w.Operation.MODE:request=w.Request(op,data=(0o600).to_bytes(4,'big'))
                if op in (w.Operation.PATH,w.Operation.CHUNK,w.Operation.RETARGET):request=w.Request(op,data=b'x')
                value.start(2 if op==w.Operation.BEGIN else 1,request,10)
                seconds=60 if data in (c.HASH_READY,c.DELETE_READY) and op in c.HASH_OPERATIONS else 7
                self.assertEqual(value.deadline,10+seconds)
                value.check(10+seconds-.001)
                with self.assertRaises(p.ProtocolError):value.check(10+seconds)
                with self.assertRaises(p.ProtocolError):value.start(3,request,100)
        for data in (c.HASH_READY.replace(b'55/60',b'30/35'),
                     c.HASH_READY.replace(b'55/60',b'55/61'),
                     c.HASH_READY.replace(b'\0IDLE',b';file-hash-v1/55/60\0IDLE'),
                     c.DELETE_READY.replace(b'file-delete-v1',b'file-delete-v2'),
                     c.READY.replace(b'\0IDLE',b';file-delete-v1\0IDLE')):
            value=c.FileChannel(1)
            with self.assertRaises(p.ProtocolError):value.accept_ready(p.Frame(p.READY,1,total=len(data),data=data,version=2))
        value=c.FileChannel(1)
        value.accept_ready(p.Frame(p.READY,1,total=len(c.READY),data=c.READY,version=2))
        with self.assertRaises(p.ProtocolError):value.accept_ready(p.Frame(p.READY,1,total=len(c.HASH_READY),data=c.HASH_READY,version=2))
        with patch.object(c, 'DEPLOYED_WINDOW', 8):
            burst = c.READY.replace(b'\0IDLE', b';file-burst-v1/8\0IDLE')
            value = c.FileChannel(1)
            value.accept_ready(p.Frame(p.READY, 1, total=len(burst), data=burst, version=2))
            self.assertEqual(value.window, c.BURST_WINDOW)

    def test_hash_reply_does_not_renew_receipt_deadline(self):
        for late in (60,60.001):
            value=c.FileChannel(1)
            value.accept_ready(p.Frame(p.READY,1,total=len(c.HASH_READY),data=c.HASH_READY,version=2))
            value.job=1;value.terminal=False
            value.start(1,w.Request(w.Operation.CANCEL),0)
            value.receive(self.event(value,1,state=8),59)
            ack=value.acknowledgement(59)
            self.assertEqual(value.deadline,60)
            with self.assertRaises(p.ProtocolError):value.ack_sent(ack,late)

    def test_hash_profile_asynchronous_loss_remains_seven_seconds(self):
        value=c.FileChannel(1)
        value.accept_ready(p.Frame(p.READY,1,total=len(c.HASH_READY),data=c.HASH_READY,version=2))
        value.job=1;value.terminal=False
        value.start(1,w.Request(w.Operation.SEAL),0)
        value.receive(self.event(value,1,state=3),59)
        value.ack_sent(value.acknowledgement(59),59)
        value.receive(self.event(value,2,outcome=3,state=10,cleanup=3),100)
        self.assertEqual(value.deadline,107)
        with self.assertRaises(p.ProtocolError):value.ack_sent(value.acknowledgement(106),107)

    def channel(self):
        value = c.FileChannel(1)
        value.accept_ready(p.Frame(p.READY, 1, total=len(c.READY), data=c.READY, version=2))
        return value

    def event(self, channel, generation, *, outcome=1, state=1, cleanup=0):
        return w.Event(channel.operation, outcome, state, cleanup, 0,
                       generation=generation).frame(1, channel.job, channel.request_id)

    def test_explicit_ready_and_no_downgrade(self):
        value = c.FileChannel(1)
        with self.assertRaises(p.ProtocolError): value.start(1, w.Request(w.Operation.BEGIN), 0)
        with self.assertRaises(p.ProtocolError): value.accept_ready(p.Frame(p.READY, 1))
        with self.assertRaises(p.ProtocolError):
            value.accept_ready(p.Frame(p.READY, 1, total=len(c.READY), data=c.READY, version=2))

    def test_one_credit_only_after_ack_written(self):
        value = self.channel()
        frame = value.start(1, w.Request(w.Operation.BEGIN), 0)
        self.assertEqual(frame.seq, 1)
        with self.assertRaises(p.ProtocolError): value.start(1, w.Request(w.Operation.PATH), 1)
        value.receive(self.event(value,1), 2)
        ack = value.acknowledgement(2)
        with self.assertRaises(p.ProtocolError): value.start(1, w.Request(w.Operation.PATH), 2)
        value.ack_sent(ack, 3)
        self.assertEqual(value.start(1, w.Request(w.Operation.PATH), 4).seq, 2)

    def test_deadline_equality_and_ack_cannot_extend(self):
        for late_reply in (True, False):
            value = self.channel(); value.start(1, w.Request(w.Operation.BEGIN), 0)
            if late_reply:
                with self.assertRaises(p.ProtocolError): value.receive(self.event(value,1), c.OP_SECONDS)
            else:
                value.receive(self.event(value,1), c.OP_SECONDS-1)
                ack = value.acknowledgement(c.OP_SECONDS-1)
                with self.assertRaises(p.ProtocolError): value.ack_sent(ack, c.OP_SECONDS)
            with self.assertRaises(p.ProtocolError): value.start(2,w.Request(w.Operation.BEGIN),100)

    def test_late_worker_loss_new_generation_and_old_ack_rejected(self):
        value = self.channel(); value.start(1,w.Request(w.Operation.BEGIN),0)
        value.receive(self.event(value,1,state=2),1)
        old = value.acknowledgement(1); value.ack_sent(old,1)
        value.receive(self.event(value,2,outcome=3,state=10,cleanup=3),20)
        self.assertEqual(value.event.outcome,3)
        with self.assertRaises(p.ProtocolError): value.ack_sent(old,20)
        self.assertEqual(value.event.outcome,3)

    def test_unknown_receipt_does_not_restore_credit(self):
        value=self.channel();value.start(1,w.Request(w.Operation.BEGIN),0)
        value.receive(self.event(value,1,outcome=3,state=10,cleanup=3),1)
        with self.assertRaises(p.ProtocolError): value.ack_sent(value.acknowledgement(1),1)
        with self.assertRaises(p.ProtocolError): value.start(2,w.Request(w.Operation.BEGIN),2)

    def test_terminal_job_new_id_and_generation(self):
        value=self.channel();value.start(1,w.Request(w.Operation.BEGIN),0)
        value.receive(self.event(value,1,state=7),1);value.ack_sent(value.acknowledgement(1),1)
        with self.assertRaises(p.ProtocolError): value.start(1,w.Request(w.Operation.BEGIN),2)
        value.start(2,w.Request(w.Operation.BEGIN),2)
        with self.assertRaises(p.ProtocolError): value.receive(self.event(value,1),3)

    def test_stop_and_nonfinite_clock(self):
        value=self.channel();value.stop()
        with self.assertRaises(p.ProtocolError): value.start(1,w.Request(w.Operation.BEGIN),0)
        for now in (True, float('nan'), float('inf'), -1):
            with self.assertRaises(p.ProtocolError): self.channel().start(1,w.Request(w.Operation.BEGIN),now)


if __name__ == '__main__':unittest.main()

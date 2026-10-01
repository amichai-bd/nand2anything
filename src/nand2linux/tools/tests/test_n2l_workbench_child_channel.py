"""Fake-clock explicit Run, descriptor and terminal-receipt lifecycle."""
import unittest

from src.nand2linux.tools import n2l_live as p
from src.nand2linux.tools import n2l_workbench_child_wire as w
from src.nand2linux.tools.n2l_workbench_child_channel import ChildChannel
from src.nand2linux.tools.tests import test_n2l_workbench_session as session_tests


class ChildChannelTests(unittest.TestCase):
    def reply(self, channel, state, now=0, **kw):
        event = w.Event(channel.generation+1, channel.operation, state, **kw)
        channel.receive(event.frame(1,channel.reservation,channel.request_id),now)
        return channel.acknowledgement(now)

    def reserve(self):
        c = ChildChannel(1)
        data = w.Descriptor((b'/host/hello',), b'/host').encode()
        for request, state in (
            (w.Request(w.Operation.BEGIN,data=len(data).to_bytes(4,'big')),w.State.PREPARING),
            (w.Request(w.Operation.DATA,1,0,data),w.State.PREPARING),
            (w.Request(w.Operation.COMMIT),w.State.RESERVED)):
            c.start(1,request,0)
            c.ack_sent(self.reply(c,state),0)
        return c

    def test_commit_never_runs_and_final_ack_owns_reuse(self):
        c=self.reserve();self.assertEqual(c.state,w.State.RESERVED)
        c.start(1,w.Request(w.Operation.RUN),0)
        c.ack_sent(self.reply(c,w.State.RUNNING),0)
        self.assertIsNone(c.deadline)
        c.check(10000)  # child runtime is not a seven-second operation
        ack=self.reply(c,w.State.EXITED,10000,code=0)
        with self.assertRaises(p.ProtocolError):
            c.start(2,w.Request(w.Operation.BEGIN,data=(8).to_bytes(4,'big')),10000)
        c.ack_sent(ack,10000)
        self.assertIsNone(c.state)
        with self.assertRaises(p.ProtocolError):
            c.start(1,w.Request(w.Operation.BEGIN,data=(8).to_bytes(4,'big')),10000)
        c.start(2,w.Request(w.Operation.BEGIN,data=(8).to_bytes(4,'big')),10000)
        self.assertEqual(c.request_id,5)

    def test_running_or_fast_exit_and_launch_error_are_distinct(self):
        for state, kwargs in ((w.State.EXITED,dict(code=127)),(w.State.LAUNCH_ERROR,dict(error=2))):
            c=self.reserve();c.start(1,w.Request(w.Operation.RUN),0)
            ack=self.reply(c,state,**kwargs)
            result=c.ack_sent(ack,0)
            self.assertEqual(result.state,state)
            self.assertIsNone(c.state)

    def test_descriptor_deadline_cannot_be_extended(self):
        c=ChildChannel(1)
        c.start(1,w.Request(w.Operation.BEGIN,data=(20).to_bytes(4,'big')),0)
        c.ack_sent(self.reply(c,w.State.PREPARING),0)
        c.start(1,w.Request(w.Operation.DATA,1,0,b'a'),29)
        with self.assertRaisesRegex(p.ProtocolError,'deadline'):c.check(30)
        with self.assertRaises(p.ProtocolError):c.check(29)

    def test_unknown_old_ack_and_late_ack_cannot_reopen(self):
        c=self.reserve();c.start(1,w.Request(w.Operation.RUN),0)
        old=self.reply(c,w.State.RUNNING);c.ack_sent(old,0)
        self.reply(c,w.State.UNKNOWN,1)
        with self.assertRaises(p.ProtocolError):c.ack_sent(old,1)
        self.assertEqual(c.event.state,w.State.UNKNOWN)
        c=self.reserve();c.start(1,w.Request(w.Operation.RUN),0)
        ack=self.reply(c,w.State.RUNNING,6)
        with self.assertRaises(p.ProtocolError):c.ack_sent(ack,7)
        c=self.reserve();c.start(1,w.Request(w.Operation.RUN),0)
        with self.assertRaisesRegex(p.ProtocolError,'UNKNOWN'):
            c.ack_sent(self.reply(c,w.State.UNKNOWN),0)

    def test_bad_order_and_incomplete_commit_do_not_allocate(self):
        c=ChildChannel(1)
        with self.assertRaises(p.ProtocolError):c.start(1,w.Request(w.Operation.RUN),0)
        self.assertEqual(c.request_id,0)
        c.start(1,w.Request(w.Operation.BEGIN,data=(20).to_bytes(4,'big')),0)
        c.ack_sent(self.reply(c,w.State.PREPARING),0)
        for request in (w.Request(w.Operation.COMMIT),w.Request(w.Operation.RUN),
                        w.Request(w.Operation.DATA,2,0,b'x'),w.Request(w.Operation.DATA,1,1,b'x')):
            with self.assertRaises(p.ProtocolError):c.start(1,request,0)
            self.assertEqual(c.request_id,1)
        c.start(1,w.Request(w.Operation.CANCEL),0)
        c.ack_sent(self.reply(c,w.State.CANCELLED),0)
        self.assertIsNone(c.state)


class ChildPumpTests(unittest.TestCase):
    @staticmethod
    def records(session, kind):
        return [data for args, data in session.events if args == (kind,)]

    def test_persisted_clean_exit_and_replacement_without_input(self):
        s,c,pump,events=self.running()
        received=self.records(s,'child-event-received')
        receipts=self.records(s,'child-receipt-sent')
        self.assertEqual(len(received),4)
        self.assertEqual(len(receipts),4)
        self.assertEqual(receipts[-1]['state'],w.State.RUNNING)
        self.assertTrue(receipts[-1]['input_active'])
        self.assertEqual(receipts[-1]['owner'],'0000000000000001')
        terminal=w.Event(5,w.Operation.RUN,w.State.EXITED,code=0).frame(1,1,4)
        pump.receive(terminal)
        self.assertEqual(self.records(s,'child-event-received')[-1],dict(
            owner='0000000000000001',reservation=1,request=4,generation=5,
            op='RUN',state=w.State.EXITED,error=0,code=0,signal=0))
        self.assertEqual(len(self.records(s,'child-receipt-sent')),4)
        pump.after_read()
        self.assertFalse(self.records(s,'child-receipt-sent')[-1]['input_active'])
        self.assertFalse(self.records(s,'child-exit-unsent'))
        c.submit_child(2,w.Request(w.Operation.BEGIN,data=(8).to_bytes(4,'big')))
        pump.after_read()
        request=self.records(s,'child-request-sent')[-1]
        self.assertEqual((request['reservation'],request['request'],request['op']),(2,5,'BEGIN'))
        pump.receive(w.Event(6,w.Operation.BEGIN,w.State.PREPARING).frame(1,2,5))
        pump.after_read()
        self.assertEqual(self.records(s,'child-receipt-sent')[-1]['reservation'],2)
        self.assertFalse(self.records(s,'child-receipt-sent')[-1]['input_active'])
        for record in received+receipts+[request]:
            self.assertFalse({'data','argv','cwd','descriptor'} & record.keys())

    def test_invalid_child_event_never_gets_accepted_record(self):
        for owner,reservation,request,generation in ((2,1,4,5),(1,2,4,5),(1,1,5,5),(1,1,4,9)):
            with self.subTest(owner=owner,reservation=reservation,request=request,generation=generation):
                s,c,pump,events=self.running()
                before=list(s.events)
                frame=w.Event(generation,w.Operation.RUN,w.State.EXITED,code=0).frame(owner,reservation,request)
                with self.assertRaises(RuntimeError):pump.receive(frame)
                self.assertEqual(s.events,before)

    def test_child_receipt_short_or_late_write_is_not_logged_as_sent(self):
        for late in (False,True):
            s,c,pump,events=self.running()
            pump.receive(w.Event(5,w.Operation.RUN,w.State.EXITED,code=0).frame(1,1,4))
            def failed_write(data):
                if late:s.now+=.5
                return len(data) if late else len(data)-1
            s.write=failed_write
            with self.assertRaisesRegex(RuntimeError,'short/late'):pump.after_read()
            self.assertEqual(len(self.records(s,'child-event-received')),5)
            self.assertEqual(len(self.records(s,'child-receipt-sent')),4)

    def test_cleanup_running_receipt_records_input_disabled(self):
        s,c,pump,events=self.running()
        self.step(s,c,pump,w.Request(w.Operation.CLEANUP),w.State.RUNNING)
        record=self.records(s,'child-receipt-sent')[-1]
        self.assertEqual((record['op'],record['state']),('CLEANUP',w.State.RUNNING))
        self.assertFalse(record['input_active'])

    def test_receiver_binding_preserves_sequence_and_blocks_pending_rebind(self):
        sender = p.InputSender(1, version=2)
        receiver = p.InputReceiver(1, version=2)
        sender.bind(1); receiver.bind(1)
        sender.enqueue(b'x')
        frame = sender.next()
        receiver.accept(frame)
        with self.assertRaises(p.ProtocolError):receiver.bind(2)
        with self.assertRaises(p.ProtocolError):sender.bind(2)
        ack = receiver.delivered(1)
        sender.ack(ack)
        sender.bind(2); receiver.bind(2)
        sender.enqueue(b'y')
        frame = sender.next()
        self.assertEqual((frame.seq, frame.base), (2, 2))
        receiver.accept(frame)
        sender.ack(receiver.delivered(1))
        with self.assertRaises(p.ProtocolError):p.InputSender(1).bind(1)
        with self.assertRaises(p.ProtocolError):p.InputReceiver(1).bind(1)

    def make(self):
        return session_tests.WorkbenchPumpTests().make()

    def step(self, s, controls, pump, request, state, **kwargs):
        controls.submit_child(1,request)
        pump.after_read()
        frame=w.Event(pump.child.generation+1,pump.child.operation,state,**kwargs).frame(
            1,1,pump.child.request_id)
        pump.receive(frame)
        pump.after_read()

    def running(self):
        s,controls,pump,events=self.make()
        data=w.Descriptor((b'/host/hello',),b'/host').encode()
        for request,state in (
            (w.Request(w.Operation.BEGIN,data=len(data).to_bytes(4,'big')),w.State.PREPARING),
            (w.Request(w.Operation.DATA,1,0,data),w.State.PREPARING),
            (w.Request(w.Operation.COMMIT),w.State.RESERVED)):
            self.step(s,controls,pump,request,state)
            self.assertFalse(controls.active)
        self.step(s,controls,pump,w.Request(w.Operation.RUN),w.State.RUNNING)
        return s,controls,pump,events

    def test_input_bound_to_running_reservation_and_no_migration(self):
        s,c,pump,events=self.running()
        self.assertTrue(c.active)
        c.put(b'x');pump.keys.enqueue(c.take(4096))
        key=pump.keys.next()
        self.assertEqual(key.base,1)
        pump.key_times[key.seq]=s.now
        pump.receive(pump.frame(p.INPUT_ACK,key.seq,base=1,total=2,data=b'\0\1'))
        c.put(b'unsent')
        event=w.Event(pump.child.generation+1,w.Operation.RUN,w.State.EXITED,code=0).frame(1,1,4)
        pump.receive(event)
        self.assertFalse(c.active)
        self.assertFalse(c.data or pump.keys.pending)
        pump.after_read()
        self.assertIsNone(pump.child.state)
        self.assertEqual(pump.keys.seq,1)
        self.assertEqual(pump.keys.reservation,0)
        self.assertIn(('discarded',6),events)
        with self.assertRaises(ValueError):c.put(b'not a new shell')

    def test_terminal_with_unacked_input_is_uncertain(self):
        s,c,pump,events=self.running()
        pump.keys.enqueue(b'x');pump.keys.next()
        event=w.Event(pump.child.generation+1,w.Operation.RUN,w.State.EXITED,code=0).frame(1,1,4)
        with self.assertRaisesRegex(RuntimeError,'unacknowledged input'):pump.receive(event)
        self.assertFalse(c.active or c.child_ready or c.file_ready)
        self.assertEqual(events[-1][0],'child-event')

    def test_cleanup_receipt_does_not_reenable_keyboard(self):
        s,c,pump,events=self.running()
        self.step(s,c,pump,w.Request(w.Operation.CLEANUP),w.State.RUNNING)
        self.assertFalse(c.active)
        self.assertTrue(pump.child.cleanup_requested)

    def test_old_reservation_ack_retains_inflight(self):
        s,c,pump,events=self.running()
        pump.keys.enqueue(b'x');key=pump.keys.next()
        wrong=pump.frame(p.INPUT_ACK,key.seq,base=2,total=2,data=b'\0\1')
        with self.assertRaises(p.ProtocolError):pump.receive(wrong)
        self.assertEqual(pump.keys.inflight,{1:b'x'})


if __name__ == '__main__':unittest.main()

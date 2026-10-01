"""Host v3 negotiation and refusal accounting against scripted daemons.

The v2 fallback is permitted by exactly one verified answer; everything else
fails closed after a single HELLO commit, with no retry.
"""
import unittest

from src.nand2linux.tools import n2l_live as live
from src.nand2linux.tools import n2l_mailbox_wire as wire
from src.nand2linux.tools import n2l_mailbox_transport as transport
from src.nand2linux.tools import n2l_workbench_wire as files
from src.nand2linux.tools.tests.test_n2l_mailbox_host import Memory
from src.nand2linux.tools.tests.test_n2l_console import Clock


class Guard:
    def __init__(self):
        self.updates = []

    def update(self, **fields):
        self.updates.append(fields)


def answer(request, status=wire.OK, body=b'', *, version=None, epoch=123, digest_ok=True):
    raw = wire.Record(request.opcode, request.transaction, epoch, request.nonce,
                      status.to_bytes(4, 'little')+body, True,
                      request.version if version is None else version).encode()
    if not digest_ok:
        raw = raw[:40] + bytes([raw[40] ^ 1]) + raw[41:]
    return raw


def v3_daemon(request):
    body = {wire.HELLO: wire.CAPABILITY_V3, wire.EXCHANGE: b'\0\0'}.get(request.opcode, b'')
    return answer(request, body=body)


def v2_only_daemon(request):
    if request.version != 2:
        return answer(request, wire.MALFORMED, version=2)
    return answer(request, body={wire.HELLO: wire.CAPABILITY, wire.EXCHANGE: b'\0\0'}.get(request.opcode, b''))


class NegotiationTests(unittest.TestCase):
    def mailbox(self, daemon):
        memory = Memory()
        self.requests = []
        def reply(raw):
            request = wire.Record.decode(raw, response=False)
            self.requests.append(request)
            return daemon(request)
        memory.reply = reply
        clock = Clock()
        self.guard = Guard()
        self.memory = memory
        return transport.Mailbox(memory, self.guard, nonce=8, clock=clock, sleep=clock.sleep, offer_v3=True)

    def commits(self):
        return [value for address, value in self.memory.writes if address == transport.MAILBOX+8]

    def test_v3_daemon_negotiates_v3_with_one_hello(self):
        mailbox = self.mailbox(v3_daemon)
        mailbox.open()
        self.assertEqual(mailbox.version, 3)
        self.assertEqual([(r.opcode, r.version) for r in self.requests], [(wire.HELLO, 3), (wire.OPEN, 3)])

    def test_v2_only_daemon_gets_exactly_one_v2_retry_without_quarantine(self):
        mailbox = self.mailbox(v2_only_daemon)
        mailbox.open()
        self.assertEqual(mailbox.version, 2)
        self.assertFalse(mailbox.failed)
        self.assertEqual([(r.opcode, r.version) for r in self.requests],
                         [(wire.HELLO, 3), (wire.HELLO, 2), (wire.OPEN, 2)])
        # Each HELLO is one committed transaction with a fresh ID; nothing else was written.
        self.assertEqual(self.commits(), [1, 2, 3])
        self.assertEqual(self.memory.registers[4], 0)
        self.assertEqual(mailbox.exchange(), [])

    def test_every_other_hello_outcome_fails_closed_without_retry(self):
        cases = {
            'v2 OK capability': lambda r: answer(r, body=wire.CAPABILITY, version=2),
            'v3 MALFORMED': lambda r: answer(r, wire.MALFORMED),
            'v2 MALFORMED with body': lambda r: answer(r, wire.MALFORMED, b'x', version=2),
            'v2 BUSY': lambda r: answer(r, wire.BUSY, version=2),
            'v2 UNSUPPORTED': lambda r: answer(r, wire.UNSUPPORTED, version=2),
            'v3 wrong capability': lambda r: answer(r, body=wire.CAPABILITY),
            'corrupt MALFORMED': lambda r: answer(r, wire.MALFORMED, version=2, digest_ok=False),
            'other transaction': lambda r: answer(wire.Record(r.opcode, r.transaction+1, 0, r.nonce, version=3),
                                                  wire.MALFORMED, version=2),
            'no response': lambda r: None,
        }
        for name, daemon in cases.items():
            with self.subTest(name):
                mailbox = self.mailbox(daemon)
                with self.assertRaises(live.ProtocolError):
                    mailbox.open()
                self.assertTrue(mailbox.failed)
                self.assertEqual([(r.opcode, r.version) for r in self.requests], [(wire.HELLO, 3)])
                self.assertEqual(self.commits(), [1])
                with self.assertRaises(live.ProtocolError):
                    mailbox.request(wire.HELLO, version=2)
                self.assertEqual(self.commits(), [1])

    def test_a_second_malformed_is_not_retried_again(self):
        mailbox = self.mailbox(lambda r: answer(r, wire.MALFORMED, version=2))
        with self.assertRaises(live.ProtocolError):
            mailbox.open()
        self.assertTrue(mailbox.failed)
        self.assertEqual([(r.opcode, r.version) for r in self.requests], [(wire.HELLO, 3), (wire.HELLO, 2)])

    def test_v3_refusal_reports_the_applied_prefix_and_latches(self):
        def daemon(request):
            if request.opcode == wire.EXCHANGE:
                return answer(request, wire.PROTOCOL, (1).to_bytes(4, 'little'))
            return v3_daemon(request)
        mailbox = self.mailbox(daemon)
        mailbox.open()
        ack = files.acknowledge(8, 1, 1, 1)
        request = files.Request(files.Operation.COMMIT).frame(8, 1, 2, block=True)
        with self.assertRaisesRegex(live.ProtocolError, '1 leading frames applied'):
            mailbox.exchange([ack, request], wait=wire.WAIT_ALL)
        self.assertEqual((mailbox.applied, mailbox.failed), (1, True))
        writes = len(self.memory.writes)
        with self.assertRaises(live.ProtocolError):
            mailbox.exchange()
        self.assertEqual(len(self.memory.writes), writes)

    def test_v3_batches_order_receipts_first_and_bound_the_record(self):
        ack = files.acknowledge(8, 1, 1, 1)
        request = files.Request(files.Operation.COMMIT).frame(8, 1, 2, block=True)
        body = wire.batch([ack, request], 8, version=3, wait=wire.WAIT_ALL)
        self.assertEqual(body[:2], bytes((2, wire.WAIT_ALL)))
        self.assertEqual(transport.request_label(wire.EXCHANGE, body, 3), 'file-ack+file-commit')
        with self.assertRaises(live.ProtocolError):
            wire.batch([request, ack], 8, version=3)
        with self.assertRaises(live.ProtocolError):
            wire.batch([ack]*5, 8, version=3)
        with self.assertRaises(live.ProtocolError):
            wire.batch([ack, ack], 8)  # v2 stays one frame
        chunk = files.Request(files.Operation.CHUNK, 0, 0, bytes(65400)).frame(8, 1, 3, block=True)
        self.assertEqual(64+len(wire.batch([ack, chunk], 8, version=3)), 65535)
        with self.assertRaises(live.ProtocolError):
            wire.batch([chunk, chunk], 8, version=3)


if __name__ == '__main__':
    unittest.main()

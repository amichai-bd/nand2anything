"""Host v4 negotiation, record/descriptor digests and receipts against scripted daemons.

Each downward step (v4 to v3, v3 to v2) is permitted by exactly one verified
bare version-2 MALFORMED; everything else fails closed with no retry.
"""
import hashlib
import unittest

from src.nand2linux.tools import n2l_digest as digests
from src.nand2linux.tools import n2l_live as live
from src.nand2linux.tools import n2l_mailbox_wire as wire
from src.nand2linux.tools import n2l_workbench_wire as files
from src.nand2linux.tools.n2l_workbench_channel import Stream
from src.nand2linux.tools.tests.test_n2l_mailbox_v3_host import Guard, answer, v3_daemon, v2_only_daemon
from src.nand2linux.tools import n2l_mailbox_transport as transport
from src.nand2linux.tools.tests.test_n2l_mailbox_host import Memory
from src.nand2linux.tools.tests.test_n2l_console import Clock


def v4_daemon(request):
    body = {wire.HELLO: wire.CAPABILITY_V4, wire.EXCHANGE: b'\0\0'}.get(request.opcode, b'')
    return answer(request, body=body)


def v3_only_daemon(request):
    if request.version not in (2, 3):
        return answer(request, wire.MALFORMED, version=2)
    return v3_daemon(request)


class V4NegotiationTests(unittest.TestCase):
    def commits(self):
        return [value for address, value in self.memory.writes if address == transport.MAILBOX+8]

    def mailbox(self, daemon):
        memory = Memory()
        self.requests, self.descriptors = [], []
        def reply(raw):
            request = wire.Record.decode(raw, response=False)
            self.requests.append(request)
            self.descriptors.append(memory.descriptor())
            return daemon(request)
        memory.reply = reply
        clock = Clock()
        self.memory = memory
        return transport.Mailbox(memory, Guard(), nonce=8, clock=clock, sleep=clock.sleep, offer_v3=True, offer_v4=True)

    def test_each_daemon_generation_gets_its_own_version(self):
        for daemon, version, hellos in ((v4_daemon, 4, [4]), (v3_only_daemon, 3, [4, 3]), (v2_only_daemon, 2, [4, 3, 2])):
            with self.subTest(version=version):
                mailbox = self.mailbox(daemon)
                mailbox.open()
                self.assertEqual((mailbox.version, mailbox.failed), (version, False))
                self.assertEqual(mailbox.capability, wire.CAPABILITIES[version])
                self.assertEqual([(r.opcode, r.version) for r in self.requests],
                                 [(wire.HELLO, v) for v in hellos] + [(wire.OPEN, version)])
                self.assertEqual(self.commits(), list(range(1, len(hellos)+2)))

    def test_v4_digests_hello_stays_sha256_and_the_guard_keeps_sha256(self):
        mailbox = self.mailbox(v4_daemon)
        mailbox.open()
        mailbox.exchange()
        raw = [wire.Record(r.opcode, r.transaction, r.epoch, r.nonce, r.body, version=r.version).encode()
               for r in self.requests]
        for record, descriptor, request in zip(raw, self.descriptors, self.requests):
            kind = digests.SHA256 if request.opcode == wire.HELLO else digests.XXH32
            self.assertEqual(record[32:64], digests.field(kind, record[:32]+record[64:]), request.opcode)
            self.assertEqual(descriptor, digests.field(kind, record))
        # The ownership guard binds the host's SHA-256 of each request in every version.
        self.assertEqual([u['mailbox_request_sha256'] for u in mailbox.guard.updates],
                         [hashlib.sha256(r).hexdigest() for r in raw])

    def test_response_digest_corruption_or_the_wrong_kind_is_unresolved(self):
        def sha_response(request):
            if request.opcode != wire.OPEN:
                return v4_daemon(request)
            good = answer(request)
            return good[:32] + hashlib.sha256(good[:32]+good[64:]).digest() + good[64:]
        for name, daemon in (('flipped digest byte', lambda r: v4_daemon(r) if r.opcode == wire.HELLO else
                                                     answer(r, digest_ok=False)),
                             ('sha256 on a v4 OPEN', sha_response)):
            with self.subTest(name):
                mailbox = self.mailbox(daemon)
                with self.assertRaisesRegex(live.ProtocolError, 'digest mismatch'):
                    mailbox.open()
                self.assertTrue(mailbox.failed)

    def test_other_v4_hello_outcomes_fail_closed_without_retry(self):
        cases = {
            'v4 MALFORMED': lambda r: answer(r, wire.MALFORMED),
            'v3 capability to v4': lambda r: answer(r, body=wire.CAPABILITY_V3),
            'v4 capability without digest': lambda r: answer(r, body=wire.CAPABILITY_V4.rsplit(b';', 1)[0]),
            'v3 MALFORMED to v4': lambda r: answer(r, wire.MALFORMED, version=3),
            'no response': lambda r: None,
        }
        for name, daemon in cases.items():
            with self.subTest(name):
                mailbox = self.mailbox(daemon)
                with self.assertRaises(live.ProtocolError):
                    mailbox.open()
                self.assertTrue(mailbox.failed)
                self.assertEqual([(r.opcode, r.version) for r in self.requests], [(wire.HELLO, 4)])
                self.assertEqual(self.commits(), [1])

    def test_v4_uses_the_v3_batch_shape_and_refusal_prefix(self):
        ack = files.acknowledge(8, 1, 1, 1)
        request = files.Request(files.Operation.COMMIT).frame(8, 1, 2, block=True)
        self.assertEqual(wire.batch([ack, request], 8, version=4, wait=wire.WAIT_ALL),
                         wire.batch([ack, request], 8, version=3, wait=wire.WAIT_ALL))
        with self.assertRaises(live.ProtocolError):
            wire.batch([request, ack], 8, version=4)
        def daemon(r):
            return answer(r, wire.PROTOCOL, (1).to_bytes(4, 'little')) if r.opcode == wire.EXCHANGE else v4_daemon(r)
        mailbox = self.mailbox(daemon)
        mailbox.open()
        with self.assertRaisesRegex(live.ProtocolError, '1 leading frames applied'):
            mailbox.exchange([ack, request], wait=wire.WAIT_ALL)


class V4StreamTests(unittest.TestCase):
    def terminal(self, data, digest):
        stream = Stream(files.Operation.NEXT, length=len(data))
        stream.digest = digest
        stream.collected += data
        stream.events = stream.fragments - 1
        return stream

    def event(self, field):
        return files.Event(files.Operation.NEXT, 1, 7, 0, 0, 0, 0, 1, 5, field, generation=2)

    def test_download_terminal_uses_the_session_digest_and_keeps_host_sha256(self):
        data = b'hello'
        stream = self.terminal(data, digests.XXH32)
        self.assertTrue(stream.accept(self.event(digests.field(digests.XXH32, data))))
        self.assertEqual(stream.sha256, hashlib.sha256(data).hexdigest())
        for field in (digests.field(digests.SHA256, data), digests.field(digests.XXH32, data + b'!'),
                      digests.field(digests.XXH32, data)[:4] + b'\1' + bytes(27)):
            with self.subTest(field=field.hex()), self.assertRaisesRegex(live.ProtocolError, 'digest mismatch'):
                self.terminal(data, digests.XXH32).accept(self.event(field))
        with self.assertRaisesRegex(live.ProtocolError, 'digest mismatch'):
            self.terminal(data, digests.SHA256).accept(self.event(digests.field(digests.XXH32, data)))


if __name__ == '__main__':
    unittest.main()

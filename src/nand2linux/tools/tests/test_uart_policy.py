"""Current UART source closure and retired-policy refusal; no device access."""
import hashlib
import json
from pathlib import Path
import unittest
from unittest.mock import patch
from src.nand2linux.tools import n2l1 as n
from src.nand2linux.tools.tests import test_loader_replay_binding as fixtures


class UartPolicyTests(unittest.TestCase):
    setUp = fixtures.ReplayBindingTests.setUp
    save_original = fixtures.ReplayBindingTests.save_original
    save = fixtures.ReplayBindingTests.save
    profile = fixtures.ReplayBindingTests.profile

    def test_current_policy_requires_matching_rom_and_approved_profile(self):
        profile = self.profile()
        self.assertEqual(profile['fast_divisor'], 25)
        self.assertEqual(profile['uart']['console_baud'], 500000)
        for key, value in (('sha256', '0'*64), ('path', 'src/nand2linux/sw/firmware/other.c')):
            original = dict(self.value['provenance']['qualified_protocol'])
            self.value['provenance']['qualified_protocol'][key] = value
            self.save()
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, 'current canonical ROM source'):
                self.profile()
            self.value['provenance']['qualified_protocol'] = original
        self.save()
        with self.assertRaisesRegex(ValueError, 'approved'):
            n.load_profile(self.profile_path)

    def test_mixed_or_retired_policy_refused(self):
        original = json.loads(json.dumps(self.value['uart']))
        for edit in ({'console_baud': 115200},                                   # mixed
                     {'control_baud': 115200, 'console_baud': 115200}):           # the retired v1 rates
            self.value['uart'] = dict(original, **edit)
            self.save()
            with self.subTest(edit=edit), self.assertRaisesRegex(ValueError, 'unsupported UART policy'):
                self.profile()

    def test_multi_rate_contract_refused_even_if_declared_current(self):
        # The host codec has no rate-switch path, so even a contract file that
        # declared distinct rates must be refused rather than half-honored.
        original = json.loads(json.dumps(self.value['uart']))
        split = dict(original, console_baud=115200)
        self.value['uart'] = split
        self.save()
        with patch.object(n, 'current_uart', return_value=split), \
             self.assertRaisesRegex(ValueError, 'single-rate'):
            self.profile()

    def test_identify_admits_only_the_single_contract_rate(self):
        from src.nand2linux.tools.tests import test_n2l1 as codec_tests
        clock = codec_tests.Clock(); peer = codec_tests.Peer(clock)
        codec = n.N2L1(codec_tests.image(), peer, clock=clock, deadline=1000, profile=self.profile())
        for baud in (115200, 2000000):
            with self.subTest(baud=baud), self.assertRaisesRegex(ValueError, 'unsupported admitted baud'):
                codec.identify(baud)
        self.assertEqual(peer.tx, b'')
        codec.identify(500000)
        self.assertEqual((peer.tx, codec.state), (b'P', 'fast'))

    def test_current_source_baud_still_checked_after_hash_validation(self):
        source = n.ROOT/self.value['provenance']['current_protocol']['path']
        original = n._read
        def changed(path, *args, **kwargs):
            raw = original(path, *args, **kwargs)
            if Path(path) == source:
                return raw.replace(b'#define LOADER_BAUD         500000u', b'#define LOADER_BAUD         500001u')
            return raw
        with patch.object(n, '_read', changed), self.assertRaisesRegex(ValueError, 'control baud'):
            self.profile()


class RuntimeAdmissionTests(unittest.TestCase):
    def test_mailbox_admits_only_checked_matching_supported_owner(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        from src.nand2linux.tools import n2l_mailbox_session as mailbox, n2l_console as core
        for baud in (500000, 115200, 2000000):
            # run() times its phases from the Session clock and event log.
            session = SimpleNamespace(status=SimpleNamespace(mode='linux', baud=baud),
                                      t=SimpleNamespace(baudrate=baud),
                                      clock=lambda: 0.0, event=lambda *args, **fields: None)
            session._operation = lambda operation, admission: admission()
            with patch.object(mailbox, 'preflight', return_value=1) as preflight:
                mailbox.run(session, mailbox.MailboxControls(), lambda *args: None)
                preflight.assert_called_once_with(session)
            session.status.baud = 115200 if baud == 500000 else 500000
            with patch.object(mailbox, 'preflight') as preflight, self.assertRaises(core.WrongMode):
                mailbox.run(session, mailbox.MailboxControls(), lambda *args: None)
            preflight.assert_not_called()
        session.status.baud = session.t.baudrate = 9600
        with patch.object(mailbox, 'preflight') as preflight, self.assertRaises(core.WrongMode):
            mailbox.run(session, mailbox.MailboxControls(), lambda *args: None)
        preflight.assert_not_called()

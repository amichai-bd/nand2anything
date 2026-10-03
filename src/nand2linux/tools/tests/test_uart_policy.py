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
        self.assertEqual((profile['control_divisor'], profile['fast_divisor']), (25, 25))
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

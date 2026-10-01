"""Current UART source closure and frozen legacy admission; no device access."""
import hashlib
import json
import unittest
from src.nand2linux.tools import n2l1 as n
from src.nand2linux.tools.tests import test_loader_replay_binding as fixtures


class UartPolicyTests(unittest.TestCase):
    setUp = fixtures.ReplayBindingTests.setUp
    save_original = fixtures.ReplayBindingTests.save_original
    save = fixtures.ReplayBindingTests.save
    profile = fixtures.ReplayBindingTests.profile
    def test_current_policy_requires_matching_rom_and_approved_profile(self):
        self.value['uart'] = n.current_uart()
        current = self.value['provenance']['current_protocol']
        current['sha256'] = hashlib.sha256((n.ROOT/current['path']).read_bytes()).hexdigest()
        self.value['provenance']['qualified_protocol']['sha256'] = current['sha256']
        self.save()
        profile = self.profile()
        self.assertEqual((profile['control_divisor'], profile['fast_divisor']), (25, 25))
        self.assertEqual(profile['uart']['console_baud'], 500000)
        self.value['provenance']['qualified_protocol']['sha256'] = '0'*64
        self.save()
        with self.assertRaisesRegex(ValueError, 'matching qualified ROM'):
            self.profile()

    def test_legacy_bytes_and_protocol_are_frozen(self):
        self.assertEqual(hashlib.sha256(n.CONFIG.read_bytes()).hexdigest(),
                         'a954b5827927f7277fc28897665a0f5b7330202349148f56b67fcaa1efe8485a')
        self.assertEqual(n.PROFILE['uart']['control_baud'], 115200)
        self.assertEqual(n.PROFILE['uart']['console_baud'], 115200)
        self.assertEqual(n.PROFILE['control_divisor'], 108)
        self.value['provenance']['current_protocol']['sha256'] = '0'*64
        self.save()
        with self.assertRaisesRegex(ValueError, 'frozen legacy protocol'):
            self.profile()

    def test_mixed_policy_refused(self):
        self.value['uart']['console_baud'] = 500000
        self.save()
        with self.assertRaisesRegex(ValueError, 'unsupported UART policy'):
            self.profile()

    def test_legacy_policy_cannot_bind_current_500k_qualified_source(self):
        self.value['provenance']['qualified_protocol']['sha256'] = hashlib.sha256(
            (n.ROOT/self.value['provenance']['current_protocol']['path']).read_bytes()).hexdigest()
        self.save()
        with self.assertRaisesRegex(ValueError, 'qualified ROM source hash mismatch'):
            self.profile()

    def test_exact_qualified_source_baud_rejects_even_valid_hash_at_new_head(self):
        from unittest.mock import patch
        source = (n.ROOT/self.value['provenance']['current_protocol']['path']).read_bytes()
        self.value['provenance']['qualified_protocol'].update(source_head='a'*40,
            sha256=hashlib.sha256(source).hexdigest())
        self.save()
        self.value['hardware']['source_head'] = 'a'*40
        self.save()
        original = n._git_source
        def read(head, path):
            return source if head == 'a'*40 else original(head, path)
        with patch.object(n, '_git_source', side_effect=read), self.assertRaisesRegex(ValueError, 'qualified ROM baud'):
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

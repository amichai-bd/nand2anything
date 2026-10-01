"""Per-file Files limit: 1 MiB only for a session whose v3 HELLO names it, else 256 KiB."""
import hashlib
from pathlib import Path
import tempfile
import unittest
from types import SimpleNamespace

from src.nand2linux.tools import n2l_files_workspace as workspace
from src.nand2linux.tools import n2l_live as live
from src.nand2linux.tools import n2l_mailbox_wire as wire
from src.nand2linux.tools.n2l_files_store import HostStore
from src.nand2linux.tools.n2l_mailbox_session import MailboxControls

ROOT = Path(__file__).resolve().parents[4]
KIB256, MIB = 256 * 1024, 1024 * 1024


class LimitTests(unittest.TestCase):
    def setUp(self):
        (ROOT/'workdir').mkdir(exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=ROOT/'workdir', prefix='files-limit-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def test_limit_comes_only_from_a_negotiated_session(self):
        self.assertEqual(wire.capability_limit(wire.CAPABILITY_V3), MIB)
        with self.assertRaises(live.ProtocolError):
            wire.capability_limit(wire.CAPABILITY)
        self.assertEqual(workspace.file_limit(None), KIB256)          # relay or no session
        self.assertEqual(workspace.file_limit(MailboxControls()), KIB256)  # before/without v3
        self.assertEqual(workspace.file_limit(SimpleNamespace(file_limit=MIB)), MIB)
        for bogus in (2*MIB, KIB256-1, str(MIB), None):
            self.assertEqual(workspace.file_limit(SimpleNamespace(file_limit=bogus)), KIB256)

    def test_snapshot_ceiling_then_active_limit_names_itself(self):
        (self.root/'one-mib').write_bytes(bytes(MIB))
        (self.root/'over-v2').write_bytes(bytes(KIB256+1))
        (self.root/'over-v3').write_bytes(bytes(MIB+1))
        v2, v3 = workspace.file_limit(MailboxControls()), workspace.file_limit(SimpleNamespace(file_limit=MIB))
        files, _ = workspace.host_tree(self.root, ('one-mib',), workspace.MAX_NEGOTIATED_FILE_BYTES)
        workspace.check_limit((f.size for f in files), v3)            # 1 MiB accepted on v3
        with self.assertRaisesRegex(workspace.WorkspaceError, 'active 256 KiB Files limit'):
            workspace.check_limit((f.size for f in files), v2)
        files, _ = workspace.host_tree(self.root, ('over-v2',), workspace.MAX_NEGOTIATED_FILE_BYTES)
        with self.assertRaisesRegex(workspace.WorkspaceError, 'active 256 KiB Files limit'):
            workspace.check_limit((f.size for f in files), v2)        # 256 KiB + 1 refused on v2
        with self.assertRaisesRegex(workspace.WorkspaceError, 'within 1 MiB'):
            workspace.host_tree(self.root, ('over-v3',), workspace.MAX_NEGOTIATED_FILE_BYTES)
        with self.assertRaisesRegex(workspace.WorkspaceError, 'active 1 MiB Files limit'):
            workspace.check_limit((MIB+1,), v3)                       # 1 MiB + 1 refused on v3
        with self.assertRaisesRegex(workspace.WorkspaceError, 'within 256 KiB'):
            workspace.host_tree(self.root, ('over-v2',))              # default stays 256 KiB

    def test_host_copy_checks_the_session_limit_before_any_guest_request(self):
        """Non-TUI ordering check; the Textual test drives the same stage end to end."""
        source = (ROOT/'src/nand2linux/tools/n2l_console_app.py').read_text()
        self.assertEqual(source.count("'stage': 'await-files'"), 2)  # folder/file Copy and Build Copy
        block = source.split("if stage == 'await-files':", 1)[1].split('\n                elif stage', 1)[0]
        check = block.index('workspace.check_limit(')
        guest = [block.index(call) for call in ('remote.inspect(', 'remote.browse(')]
        self.assertTrue(all(check < at for at in guest), block)
        self.assertIn('workspace.file_limit(remote.controls)', block[check:min(guest)])

    def test_store_installs_and_reviews_within_the_given_limit(self):
        data = bytes(range(256)) * (MIB // 256)
        digest = hashlib.sha256(data).hexdigest()
        with HostStore(self.root) as store:
            with self.assertRaises(workspace.WorkspaceError):
                store.install('big', data, digest)
            store.install('big', data, digest, limit=MIB)
            self.assertEqual(store.kind('big')[0], 'large-file')
            self.assertEqual(store.kind('big', MIB)[0], 'file')
        self.assertEqual((self.root/'big').read_bytes(), data)


if __name__ == '__main__':
    unittest.main()

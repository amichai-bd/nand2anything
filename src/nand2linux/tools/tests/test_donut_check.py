"""Input-integrity gates for the restored Linux donut check; no simulator needed."""
import argparse
import copy
import hashlib
import json
import re
from pathlib import Path
import tempfile
import struct
import subprocess
import unittest

from src.nand2linux.dv.performance import perf_snapshot
from src.nand2linux.tools import n2l_donut_check as check
from . import test_n2l_perf


class DonutCheckTests(unittest.TestCase):
    def setUp(self):
        work = check.ROOT / 'workdir/donut-check-unit'
        work.mkdir(parents=True, exist_ok=True)
        self.tmp = tempfile.TemporaryDirectory(dir=work)
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name)
        self.identity = {'image': 'image', 'workload': 'workload', 'phase_table': 'phases'}
        state = test_n2l_perf.SnapshotTest().state()
        (self.path / 'snap_1.state').write_text(''.join(f'{k} {v:x}\n' for k, v in state.items()))
        (self.path / 'snap_1.mem').write_bytes(b'memory fixture')
        (self.path / 'snap_1.console').write_text('# ')
        words, _ = perf_snapshot.build_stub(state)
        perf_snapshot.write_records(self.path / 'snap_1.stub', words)
        self.meta = perf_snapshot.bundle(self.path, 1, dict(identity=self.identity, phase_name='shell',
                    capture={'phase': 7, 'next_command': 5}))
        self.write_metadata()

    def write_metadata(self):
        (self.path / 'snap_1.json').write_text(json.dumps(self.meta))
        (self.path / 'index.json').write_text(json.dumps({'snapshots': [self.meta]}))

    def test_run_limits_accept_only_finite_positive_bounded_decimal_integers(self):
        for maximum in (21_600, 400_000_000):
            for value in (1, maximum):
                self.assertEqual(check.bounded_positive(str(value), maximum), value)
            for value in ('0', '-1', str(maximum+1), '1.5', 'NaN', 'inf', '-inf', '1e8', '9'*500):
                with self.subTest(value=value), self.assertRaises(argparse.ArgumentTypeError):
                    check.bounded_positive(value, maximum)

    def test_startup_retire_flags_use_the_packed_30_bit_schema(self):
        record = lambda instruction, flags: struct.pack('<IIIII', 23, 0xc01fc8a0, instruction, flags, 0)
        data = record(0x10615073, 1 << 28) + record(0x10615073, (1 << 28) | (1 << 27))
        data += record(0x00000013, 3 << 28)
        self.assertEqual(check.startup_writes(data), [dict(cycle=23, pc=0xc01fc8a0,
                          instruction=0x10615073, privilege=1)])
        with self.assertRaises(struct.error):
            check.startup_writes(data + b'partial')

    def test_negative_probe_encodes_the_six_read_only_csr_operations(self):
        source = (check.ROOT / 'src/nand2linux/dv/pmon/counter_access.c').read_text()
        words = [int(x, 16) for x in re.findall(r'\.word (0x[0-9a-f]+)', source)]
        # Independent I-format encoding: CSRRS t0, CSR, x0 (never writes CSR).
        csrs = [0xc00, 0xc80, 0xc02, 0xc82, 0x306, 0x106]
        self.assertEqual(words, [(csr << 20) | (2 << 12) | (5 << 7) | 0x73 for csr in csrs])

    def test_policy_reply_requires_all_three_named_values(self):
        fields = dict(perf_event_paranoid=2, perf_user_access=1, n2l_coherent=1)
        reply = '\r\n'.join(f'N2L_POLICY:{k}={v}' for k, v in fields.items()) + '\r\n'
        for prefix in ('', '# ', 'old output\r\n# '):
            self.assertEqual(check.policy_values(prefix + reply + 'N2L_DONE_1:0\r\n'), fields)
        for broken in (reply.split('\r\n', 1)[1], reply + 'N2L_POLICY:n2l_coherent=1\n',
                       reply.replace('perf_event_paranoid', 'unexpected'),
                       reply.replace('perf_user_access=1', 'perf_user_access=bad'), '# 2\n1\n1\n'):
            with self.subTest(reply=broken), self.assertRaises(ValueError):
                check.policy_values(broken)
        self.assertNotIn('>', check.POLICY_COMMAND)
        for name, path in check.POLICY_FILES.items():
            self.assertIn(f'N2L_POLICY:{name}=', check.POLICY_COMMAND)
            self.assertIn('cat ' + path, check.POLICY_COMMAND)

    def test_completion_ignores_echo_and_requires_complete_status_line(self):
        echo = '# stty -echo; r=$?; printf "\\nN2L_DONE_0:%s\\n" "$r"\r\n'
        self.assertIsNone(check.command_completion(echo, 0))
        self.assertIsNone(check.command_completion(echo + '\r\nN2L_DONE_0:0', 0))
        for status in (0, 1, 127):
            reply = echo + f'\r\nN2L_DONE_0:{status}\r\n# '
            end, actual = check.command_completion(reply, 0)
            self.assertEqual((reply[end:], actual), ('# ', status))
            self.assertIsNone(check.command_completion(reply, 1))
        with self.assertRaises(ValueError):
            check.command_completion('N2L_DONE_0:0\nN2L_DONE_0:1\n', 0)

    def test_late_prompt_digest_transcript_is_not_silently_accepted(self):
        # Actual failed combined run: both correct hashes arrived, but the first
        # line was prefixed by a prompt that completed after the reply boundary.
        hashes = {'/tmp/n2l-donut': '3a9a023612a6f0ec7e75914771eda9cfd792ff0072c2186617dee84ea90011d9',
                  '/tmp/n2l-access': '9344a6f24acbdf396f06281a32f95a009cb313d1e43224fb7faec1d9758d1eb0'}
        raw = '# ' + ''.join(f'{digest}  {path}\r\n' for path, digest in hashes.items()) + '\r\nN2L_DONE_2:0\r\n'
        with self.assertRaises(ValueError):
            check.check_upload_sha(raw, '/tmp/n2l-donut', hashes['/tmp/n2l-donut'])
        delimited = raw.replace('# ', '# \r\n', 1)
        for path, digest in hashes.items():
            check.check_upload_sha(delimited, path, digest)
        for malformed in (delimited.replace(hashes['/tmp/n2l-donut'], '0' * 64),
                          delimited + f"{hashes['/tmp/n2l-donut']}  /tmp/n2l-donut\n",
                          delimited.replace('  /tmp/n2l-donut', '  /tmp/other')):
            with self.assertRaises(ValueError):
                check.check_upload_sha(malformed, '/tmp/n2l-donut', hashes['/tmp/n2l-donut'])

    def test_guest_hash_command_separates_late_prompt_with_real_shell_output(self):
        files = [self.path / 'first file', self.path / 'second']
        for index, path in enumerate(files):
            path.write_bytes(bytes([index, 0, 255]))
        command = check.guest_sha_command(tuple(str(p) for p in files))
        output = subprocess.check_output(['sh', '-c', command], text=True)
        self.assertTrue(output.startswith('\n'))
        # Upload composes this after gunzip/chmod with &&. A prior failure must
        # not fall through to hash an older file or turn the command status0.
        failed = subprocess.run(['sh', '-c', 'false && ' + command], text=True, capture_output=True)
        self.assertNotEqual(failed.returncode, 0)
        self.assertEqual(failed.stdout, '')
        for prefix in ('', '# ', 'previous status\n# '):
            for path in files:
                check.check_upload_sha(prefix + output, str(path), hashlib.sha256(path.read_bytes()).hexdigest())
        with self.assertRaises(ValueError):
            check.guest_sha_command(())

    def test_valid_input_is_read_only_and_uses_original_paths(self):
        before = {p.name: p.read_bytes() for p in self.path.iterdir()}
        spec = check.snapshot_spec(self.path, 1, self.identity)
        self.assertEqual(spec['next_command'], 5)
        self.assertEqual(spec['snapshot_mem'], str(self.path / 'snap_1.mem'))
        self.assertEqual(before, {p.name: p.read_bytes() for p in self.path.iterdir()})

    def test_wrong_identity_or_missing_catalog_member_is_refused(self):
        for key in self.identity:
            wrong = dict(self.identity, **{key: 'different'})
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, 'identity mismatch'):
                check.snapshot_spec(self.path, 1, wrong)
        (self.path / 'index.json').write_text('{"snapshots": []}')
        with self.assertRaisesRegex(ValueError, 'complete calibration index'):
            check.snapshot_spec(self.path, 1, self.identity)

    def test_wrong_memory_or_stub_is_refused(self):
        for suffix, message in (('mem', 'memory checksum'), ('stub', 'restore contract')):
            target = self.path / f'snap_1.{suffix}'
            before = target.read_bytes()
            target.write_bytes(before + b'changed')
            with self.subTest(suffix=suffix), self.assertRaisesRegex(ValueError, message):
                check.snapshot_spec(self.path, 1, self.identity)
            target.write_bytes(before)

    def test_non_shell_and_mismatched_state_are_refused(self):
        original = copy.deepcopy(self.meta)
        for key, value, message in (('phase_name', 'initramfs', 'shell snapshot'),
                                     ('pc', self.meta['pc'] + 4, 'state/metadata')):
            self.meta = dict(original, **{key: value})
            self.write_metadata()
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, message):
                check.snapshot_spec(self.path, 1, self.identity)


if __name__ == '__main__':
    unittest.main()

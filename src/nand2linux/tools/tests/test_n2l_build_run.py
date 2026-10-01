"""Run planning never touches the board; the attached app tests own admission and bytes sent."""
import hashlib
import os
from pathlib import Path
import shlex
import stat
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from src.nand2linux.tools.n2l_build_run import command, preparation
from src.nand2linux.tools import n2l_build_run as run


class CommandTests(unittest.TestCase):
    def test_plain_launch_and_quoted_arguments(self):
        digest = 'a' * 64
        line, payload = command('/tmp/n2l-inbox/a b.elf', digest, "plain 'two words' '$HOME'")
        self.assertEqual(line, "'/tmp/n2l-inbox/a b.elf' plain 'two words' '$HOME'")
        self.assertEqual(payload, line.encode() + b'\n')

    def test_rejects_non_inbox_changed_identity_or_untypable_line(self):
        digest = 'b' * 64
        for path, sha, args in (('/host/tool', digest, ''),
                                ('/tmp/n2l-inbox/../tool', digest, ''),
                                ('/tmp/n2l-inbox/tool', '0' * 63, ''),
                                ('/tmp/n2l-inbox/tool', digest, 'x\ny'),
                                ('/tmp/n2l-inbox/tool', digest, 'é')):
            with self.subTest(path=path, sha=sha, args=args), self.assertRaises(ValueError):
                command(path, sha, args)

    def test_argument_count_is_bounded(self):
        with self.assertRaisesRegex(ValueError, '16 arguments'):
            command('/tmp/n2l-inbox/tool', 'c' * 64, 'x ' * 17)

    def test_real_shell_helper_and_inline_check_report_each_failure_identically(self):
        # Actual shell/filesystem: catches masked hash failures, escaped
        # filenames, chmod ordering and argument injection without any board I/O.
        Path('workdir').mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir='workdir') as directory:
            inbox = Path(directory).absolute() / 'inbox'
            inbox.mkdir()
            bindir = install_run_helper(inbox)
            program = inbox / "a b'\\$;.elf"
            script = '#!/bin/sh\nprintf "%s\\n" "$@"\n'
            program.write_text(script)
            digest = hashlib.sha256(program.read_bytes()).hexdigest()
            with patch.object(run, 'FPGA_INBOX', str(inbox)):
                steps = {kind: preparation(str(program), digest, inline=kind == 'inline')
                         for kind in ('helper', 'inline')}
                self.assertEqual(len(steps['helper']), 1, 'Run is one check command plus the launch line')
                self.assertEqual(steps['helper'][0][1], steps['inline'][0][1], 'one success output for both')
                line, payload = command(str(program), digest, "plain 'two words' '$HOME' 'a;false' ''")
                self.assertEqual(shlex.split(line), [str(program), 'plain', 'two words', '$HOME', 'a;false', ''])
                for case, reason in (('good', None), ('changed', 'SHA-256 differs'), ('missing', 'missing or not a regular'),
                                     ('directory', 'missing or not a regular'), ('link', 'symlink'),
                                     ('directory-link', 'Inbox'), ('chmod', 'chmod 0700')):
                    outcomes = {}
                    for kind, ((check, expected),) in steps.items():
                        with self.subTest(case=case, kind=kind):
                            program.write_text(script)
                            program.chmod(0o600)
                            if case == 'changed': program.write_text('changed')
                            elif case in ('missing', 'directory'):
                                program.unlink()
                                if case == 'directory': program.mkdir()
                            elif case == 'link':
                                target = inbox / 'other'
                                target.write_text(script)
                                target.chmod(0o600)
                                program.unlink(); program.symlink_to(target)
                            elif case == 'directory-link':
                                inbox.rename(inbox.with_name('real'))
                                inbox.symlink_to(inbox.with_name('real'), target_is_directory=True)
                            done = guest_shell(check, bindir, fail_chmod=case == 'chmod')
                            self.assertEqual(done.returncode, 0, 'failures are reported, not a shell status')
                            files = [p for p in (program, inbox / 'other') if p.is_file()]
                            outcomes[kind] = (done.stdout, done.stderr, [p.stat().st_mode & 0o777 for p in files])
                            if reason is None:
                                self.assertEqual(done.stdout, expected)
                                self.assertEqual(program.stat().st_mode & 0o777, 0o700)
                                done = subprocess.run(line, shell=True, capture_output=True, timeout=3)
                                self.assertEqual((done.returncode, done.stdout), (0, b'plain\ntwo words\n$HOME\na;false\n\n'))
                            else:
                                self.assertNotEqual(done.stdout, expected)
                                self.assertIn(reason, run.check_failure(done.stdout, digest))
                                if case != 'chmod':
                                    self.assertTrue(all(p.stat().st_mode & 0o777 != 0o700 for p in files),
                                                    'a failed condition stops before chmod')
                            if case == 'directory': program.rmdir()
                            if case == 'link': program.unlink(); (inbox / 'other').unlink()
                            if case == 'directory-link':
                                inbox.unlink(); inbox.with_name('real').rename(inbox)
                            if not program.exists(): program.touch()
                    self.assertEqual(outcomes['helper'], outcomes['inline'], f'{case}: helper differs from inline')
                self.assertTrue(payload.endswith(b'\n'))
                self.assertIn('unexpected', run.check_failure(b'garbage\n', digest))

    def test_helper_line_is_short_and_absence_is_only_the_shells_not_found_reply(self):
        digest = 'a' * 64
        (line, _), = preparation('/tmp/n2l-inbox/hello.elf', digest)
        self.assertEqual(line, f'n2l-run-check hello.elf {digest};:')
        self.assertLessEqual(len(line), 90)
        (inline, _), = preparation('/tmp/n2l-inbox/hello.elf', digest, inline=True)
        self.assertGreater(len(inline), 300)
        self.assertTrue(run.helper_absent(b'-sh: n2l-run-check: not found\n', run.HELPER))
        for body in (b'', b'N2LRUN:inbox\n', b'-sh: n2l-run-check: not found\nN2LRUN:ok\n',
                     b'-sh: n2l-run-check: Permission denied\n', b'-sh: n2l-files-preflight: not found\n', None):
            with self.subTest(body=body):
                self.assertFalse(run.helper_absent(body, run.HELPER))

    def test_helper_rejects_malformed_arguments_without_touching_files(self):
        Path('workdir').mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir='workdir') as directory:
            inbox = Path(directory).absolute() / 'inbox'
            inbox.mkdir()
            bindir = install_run_helper(inbox)
            (inbox / 'x').write_text('x'); (inbox / 'x').chmod(0o600)
            digest = hashlib.sha256(b'x').hexdigest()
            self.assertEqual(guest_shell(f'n2l-run-check x {digest}', bindir).stdout, f'{digest}  -\nN2LRUN:ok\n'.encode())
            (inbox / 'x').chmod(0o600)
            for arguments in ('', 'x', f'x {digest} extra', f'x {digest[:-1]}', f'x {digest.upper()}',
                              f'x {digest}0', f'"" {digest}', f'. {digest}', f'.. {digest}', f'a/x {digest}'):
                with self.subTest(arguments=arguments):
                    done = guest_shell('n2l-run-check ' + arguments, bindir)
                    self.assertEqual((done.returncode, done.stdout, done.stderr), (0, b'N2LRUN:usage\n', b''))
                    self.assertIn('rejected its arguments', run.check_failure(done.stdout, digest))
            self.assertEqual((inbox / 'x').stat().st_mode & 0o777, 0o600)

    def test_real_shell_present_check_prints_the_digest_only_for_a_same_size_regular_file(self):
        Path('workdir').mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir='workdir') as directory:
            inbox = Path(directory).absolute() / 'inbox'
            inbox.mkdir()
            program, data = inbox / "a b'.elf", b'program bytes'
            digest = hashlib.sha256(data).hexdigest()
            with patch.object(run, 'FPGA_INBOX', str(inbox)):
                line, expected = run.present_check(program.name, len(data), digest)
                self.assertIsNone(run.present_check('big.elf', run.PRESENT_MAX_BYTES + 1, digest))
            self.assertEqual(expected, f'{digest}  -\n'.encode())
            self.assertLess(len(run.present_check('donut-ee59becc.elf', 1, digest)[0]), 160)
            for case in ('same', 'changed', 'longer', 'missing', 'directory', 'link', 'inbox-link'):
                with self.subTest(case=case):
                    program.write_bytes(b'program BYTES' if case == 'changed' else
                                        data + b'!' if case == 'longer' else data)
                    if case in ('missing', 'directory', 'link'):
                        program.unlink()
                        if case == 'directory': program.mkdir()
                        if case == 'link':
                            (inbox / 'other').write_bytes(data); program.symlink_to(inbox / 'other')
                    if case == 'inbox-link':
                        inbox.rename(inbox.with_name('real')); inbox.symlink_to(inbox.with_name('real'))
                    done = subprocess.run(['sh', '-c', line], capture_output=True, timeout=3)
                    self.assertEqual(done.returncode, 0)
                    identity = run.present_identity(done.stdout, expected, str(program), len(data))
                    self.assertEqual(identity is not None, case == 'same', done)
                    if identity: self.assertEqual(identity, (program.stat().st_ino, stat.filemode(program.stat().st_mode), len(data)))
                    if case == 'changed': self.assertTrue(done.stdout.startswith(hashlib.sha256(b'program BYTES').hexdigest().encode()))
                    if case == 'inbox-link': inbox.unlink(); inbox.with_name('real').rename(inbox)
                    if case == 'directory': program.rmdir()
                    if case == 'link': program.unlink(); (inbox / 'other').unlink()

    def test_real_shell_hostd_check_proves_only_the_same_bytes(self):
        from src.nand2linux.tools import n2l_digest as digests
        Path('workdir').mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir='workdir') as directory:
            inbox = Path(directory).absolute() / 'inbox'
            inbox.mkdir()
            bindir = inbox.with_name('bin'); bindir.mkdir()
            program, data = inbox / "a b'.elf", b'program bytes' * 99
            xxh32 = digests.value(digests.XXH32, data)
            line = run.hostd_present_check(program.name, len(data), xxh32)
            self.assertIsNone(run.hostd_present_check('big.elf', run.HOSTD_CHECK_MAX_BYTES + 1, xxh32))
            self.assertEqual(run.hostd_present_check('donut-ee59becc.elf', 33632, xxh32),
                             'n2l-hostd --check donut-ee59becc.elf 33632 </dev/null;:')
            self.assertNotIn(inbox.name, line)
            path = f'{inbox}/{program.name}'
            for case in ('same', 'mode', 'changed', 'longer', 'shorter', 'missing', 'directory', 'link', 'hardlink',
                         'inbox-link'):
                with self.subTest(case=case):
                    program.write_bytes(data[:-1] + b'!' if case == 'changed' else data + b'!' if case == 'longer'
                                        else data[:-1] if case == 'shorter' else data)
                    program.chmod(0o4755 if case == 'mode' else 0o600)
                    if case in ('missing', 'directory', 'link'):
                        program.unlink()
                        if case == 'directory': program.mkdir()
                        if case == 'link':
                            (inbox / 'other').write_bytes(data); program.symlink_to(inbox / 'other')
                    if case == 'hardlink':
                        os.link(program, inbox / 'second')
                    if case == 'inbox-link':
                        inbox.rename(inbox.with_name('real')); inbox.symlink_to(inbox.with_name('real'))
                    done = hostd_shell(line, inbox, bindir)
                    self.assertEqual((done.returncode, done.stderr), (0, b''))
                    identity = run.hostd_present_identity(done.stdout, xxh32, path, len(data))
                    if case in ('same', 'mode'):
                        info = program.stat()
                        self.assertEqual(identity, (info.st_ino, stat.filemode(info.st_mode), len(data)))
                    else:
                        self.assertIsNone(identity, done.stdout)
                    if case == 'changed':
                        self.assertTrue(done.stdout.startswith(
                            f'N2LCHECK:xxh32={digests.value(digests.XXH32, data[:-1] + b"!")} '.encode()))
                    if case in ('longer', 'shorter', 'missing', 'directory', 'link', 'inbox-link'):
                        self.assertEqual(done.stdout, b'N2LCHECK:absent\n')
                    if case == 'inbox-link': inbox.unlink(); inbox.with_name('real').rename(inbox)
                    if case == 'directory': program.rmdir()
                    if case == 'link': program.unlink(); (inbox / 'other').unlink()
                    if case == 'hardlink': (inbox / 'second').unlink()
            # Any argument selects check mode; bad ones open nothing and print the probe's marker.
            for arguments in ('--check', '--check x', '--check a/b 1', '--check .. 1', '--check x 01',
                              '--check x 1048577', '--check .n2l-x 1', '--other x 1', '--check x 1 extra'):
                with self.subTest(arguments=arguments):
                    done = guest_shell(f'{native_hostd()} {arguments}', bindir,
                                       env={'N2L_HOSTD_CHECK_INBOX': str(inbox)})
                    self.assertEqual((done.returncode, done.stdout, done.stderr),
                                     (0, b'N2LCHECK:usage n2l-hostd-check-v1\n', b''))

    def test_real_shell_receipt_check_types_no_digest_and_accepts_only_the_recorded_identity(self):
        Path('workdir').mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir='workdir') as directory:
            inbox = Path(directory).absolute() / 'inbox'
            inbox.mkdir()
            program, data = inbox / "a b'.elf", b'program bytes'
            with patch.object(run, 'FPGA_INBOX', str(inbox)):
                ((line, _),) = run.receipt_preparation(str(program))
            self.assertLess(len(run.receipt_preparation('/tmp/n2l-inbox/donut-ee59becc.elf')[0][0]), 90)
            self.assertNotRegex(line, '[0-9a-f]{64}')
            for case in ('same', 'replaced', 'longer', 'mode', 'link', 'hardlink', 'missing'):
                with self.subTest(case=case):
                    program.unlink(missing_ok=True)
                    program.write_bytes(data); program.chmod(0o600)
                    identity = (program.stat().st_ino, '-rw-------', len(data))
                    if case == 'replaced':
                        program.rename(inbox / 'old'); program.write_bytes(data); program.chmod(0o600)
                    elif case == 'longer': program.write_bytes(data + b'!')
                    elif case == 'mode': program.chmod(0o644)
                    elif case == 'link':
                        program.rename(inbox / 'old'); program.symlink_to(inbox / 'old')
                    elif case == 'hardlink': os.link(program, inbox / 'old')  # same inode, two links
                    elif case == 'missing': program.unlink()
                    done = subprocess.run(['sh', '-c', line], capture_output=True, timeout=3)
                    self.assertEqual(done.returncode, 0)
                    self.assertEqual(run.receipt_identity_matches(done.stdout + done.stderr, str(program), identity),
                                     case == 'same', done)
                    if case == 'same':
                        self.assertEqual(program.stat().st_mode & 0o777, 0o700)
                        for extra in (done.stdout * 2, done.stdout + b'chmod: extra line\n'):
                            self.assertFalse(run.receipt_identity_matches(extra, str(program), identity),
                                             'exactly one output line')
                    (inbox / 'old').unlink(missing_ok=True)

    def test_printable_and_expanded_quote_bounds(self):
        for name, args in (("'" * 255, ''), ('bad\nname', ''), ('ok', "'a\tb'")):
            with self.subTest(name=name), self.assertRaises(ValueError):
                command('/tmp/n2l-inbox/' + name, 'a' * 64, args)


OVERLAY_BIN = Path(__file__).resolve().parents[4] / 'src/nand2linux/sw/linux/buildroot/rootfs_overlay/usr/bin'


def install_helper(name, bindir, replacements):
    """The image's overlay helper with its fixed guest paths redirected to private test paths."""
    text = (OVERLAY_BIN / name).read_text()
    for old, new in replacements:
        if old not in text:
            raise AssertionError(f'{name} no longer contains {old!r}')
        text = text.replace(old, new)
    bindir.mkdir(exist_ok=True)
    (bindir / name).write_text(text)
    (bindir / name).chmod(0o755)
    return bindir


def install_run_helper(inbox):
    return install_helper(run.HELPER, inbox.with_name(inbox.name + '-bin'), (('/tmp/n2l-inbox', str(inbox)),))


def guest_shell(command, bindir, *, fail_chmod=False, env=None):
    """`sh -c` with the helper directory first on PATH; optionally a chmod that always fails."""
    if fail_chmod:
        (bindir / 'chmod').write_text('#!/bin/sh\necho "chmod: $2: Operation not permitted" >&2\nexit 1\n')
        (bindir / 'chmod').chmod(0o755)
    else:
        (bindir / 'chmod').unlink(missing_ok=True)
    environment = dict(os.environ, PATH=f'{bindir}:{os.environ["PATH"]}', **(env or {}))
    return subprocess.run(['sh', '-c', command], capture_output=True, timeout=3, env=environment)


_NATIVE_HOSTD = []


def native_hostd():
    """The real n2l-hostd sources built natively with the check-mode inbox test seam."""
    if not _NATIVE_HOSTD:
        from src.nand2linux.tools import n2l_hostd_build as build
        root = Path(__file__).resolve().parents[4]
        output = root / f'workdir/hostd-check-{os.getpid()}'
        output.mkdir(parents=True, exist_ok=True)
        for name, text in build.generated_headers().items():
            (output / name).write_text(text)
        target = output / 'n2l-hostd'
        compiled = subprocess.run(['cc', '-std=c11', '-D_GNU_SOURCE', '-DN2L_MAILBOX_BLOCK', '-DN2L_HOSTD_CHECK_TEST',
                                   '-O2', '-Wall', '-Wextra', '-Werror', '-I' + str(output),
                                   '-I' + str(root / build.INCLUDE_DIR), *[str(root / p) for p in build.SOURCES],
                                   '-o', str(target)], capture_output=True, text=True, timeout=60)
        if compiled.returncode:
            raise AssertionError(compiled.stderr)
        _NATIVE_HOSTD.append(target)
    return _NATIVE_HOSTD[0]


def hostd_shell(line, inbox, bindir):
    """The present check line on a guest whose n2l-hostd (the real sources, built natively) has check mode."""
    (bindir / 'n2l-hostd').unlink(missing_ok=True)
    (bindir / 'n2l-hostd').symlink_to(native_hostd())
    return guest_shell(line, bindir, env={'N2L_HOSTD_CHECK_INBOX': str(inbox)})


def shell_preparation(shell, inbox, *, guest_inbox='/tmp/n2l-inbox', helper=True):
    """Run only preparation against a private test directory; raw launches stay fake.

    ``helper`` models an image with /usr/bin/n2l-run-check; without it the fake
    shell's not-found reply drives the host's inline fallback."""
    execute = shell.execute
    bindir = install_run_helper(inbox)
    def local(command):
        if command.startswith('n2l-hostd --check '):
            done = hostd_shell(command, inbox, bindir)
            return (done.stdout + done.stderr).replace(b'\n', b'\r\n'), str(done.returncode).encode()
        if (guest_inbox in command and command.startswith(('d=', 'p='))) or (helper and command.startswith(run.HELPER + ' ')):
            done = guest_shell(command.replace(guest_inbox, str(inbox)), bindir)
            return (done.stdout + done.stderr).replace(b'\n', b'\r\n'), str(done.returncode).encode()
        return execute(command)
    return local


BUSYBOX_SHA256 = '3311dff32e746499f4df0d5df04d7eb396382d7e108bb9250e7b519b837043a4'  # software.json busybox-1.37.0
# The probe the host typed until local-N2L-FILES-CRC-02; it hung the board's Build Copy.
PRE_CRC02_PROBE = 'grep -qF n2l-hostd-check-v1 {hostd}'
# Allocator calls a typed present-check line may make in BusyBox grep/tr. The
# old probe made 48,160 over image-v3-009's hostd (three per NUL-ended line);
# even a NUL-stripped scan (2,005 calls) took 12 s on the board, so no line scans.
PROBE_ALLOCATION_BOUND = 5000
ALLOCATION_COUNTER = r'''
#define _GNU_SOURCE
#include <dlfcn.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
static unsigned long calls;
static void *(*real_malloc)(size_t), *(*real_realloc)(void *, size_t); static void (*real_free)(void *);
void *malloc(size_t n){if(!real_malloc)real_malloc=dlsym(RTLD_NEXT,"malloc");calls++;return real_malloc(n);}
void *realloc(void *p,size_t n){if(!real_realloc)real_realloc=dlsym(RTLD_NEXT,"realloc");calls++;return real_realloc(p,n);}
void free(void *p){if(!real_free)real_free=dlsym(RTLD_NEXT,"free");if(p)calls++;real_free(p);}
__attribute__((destructor)) static void report(void){
    char exe[256]={0},line[320];const char *log=getenv("N2L_ALLOC_LOG");
    if(!log||readlink("/proc/self/exe",exe,sizeof exe-1)<0||!strstr(exe,"/busybox"))return;
    int fd=open(log,O_WRONLY|O_APPEND|O_CREAT,0600);if(fd<0)return;
    int n=snprintf(line,sizeof line,"%lu\n",calls);if(write(fd,line,(size_t)n)){}close(fd);}
'''


def busybox_tarball():
    """The pinned BusyBox 1.37.0 download, from N2L_BUSYBOX_TARBALL or a checkout's vendor cache."""
    root = Path(__file__).resolve().parents[4]
    common = Path(subprocess.check_output(['git', 'rev-parse', '--git-common-dir'], cwd=root, text=True).strip())
    candidates = [Path(os.environ['N2L_BUSYBOX_TARBALL'])] if os.environ.get('N2L_BUSYBOX_TARBALL') else []
    for base in (root, (root / common).resolve().parent):
        candidates.append(base / 'workdir/vendor-offline-verification-001/downloads/busybox/busybox-1.37.0.tar.bz2')
    return next((c for c in candidates if c.is_file() and hashlib.sha256(c.read_bytes()).hexdigest() == BUSYBOX_SHA256),
                None)


class BusyboxProbeTests(unittest.TestCase):
    """The guest's BusyBox grep and tr, built natively from the pinned 1.37.0 source.

    The image's busybox.config leaves EXTRA_COMPAT unset, so grep reads lines with
    bb_get_chunk_from_file, which also ends a line at every NUL byte and allocates
    per line. An allocator-call count is the host-independent cost of a probe."""

    @classmethod
    def setUpClass(cls):
        tarball = busybox_tarball()
        if tarball is None:
            raise unittest.SkipTest('pinned busybox-1.37.0 tarball unavailable')
        root = Path(__file__).resolve().parents[4]
        (root / 'workdir').mkdir(exist_ok=True)
        cls.temp = tempfile.TemporaryDirectory(dir=root / 'workdir', prefix='busybox-probe-')
        work = Path(cls.temp.name)
        subprocess.run(['tar', '-xjf', str(tarball), '-C', str(work)], check=True, timeout=120)
        source = work / 'busybox-1.37.0'
        subprocess.run(['make', 'allnoconfig'], cwd=source, check=True, capture_output=True, timeout=120)
        config = (source / '.config').read_text()
        for option in ('GREP', 'FGREP', 'FEATURE_GREP_CONTEXT', 'TR', 'FEATURE_TR_CLASSES', 'FEATURE_TR_EQUIV',
                       'ASH', 'SH_IS_ASH'):
            config = config.replace(f'# CONFIG_{option} is not set', f'CONFIG_{option}=y')
        (source / '.config').write_text(config)
        subprocess.run(['make', 'oldconfig'], cwd=source, input=b'\n' * 200, check=True, capture_output=True, timeout=120)
        assert '# CONFIG_EXTRA_COMPAT is not set' in (source / '.config').read_text()
        subprocess.run(['make', '-j8', 'busybox'], cwd=source, check=True, capture_output=True, timeout=600)
        cls.bindir = work / 'bin'; cls.bindir.mkdir()
        for applet in ('grep', 'tr'):
            (cls.bindir / applet).symlink_to(source / 'busybox')
        cls.busybox = source / 'busybox'
        counter = work / 'count.c'; counter.write_text(ALLOCATION_COUNTER)
        cls.counter = work / 'count.so'
        subprocess.run(['cc', '-shared', '-fPIC', '-O2', str(counter), '-o', str(cls.counter), '-ldl'],
                       check=True, capture_output=True, timeout=60)
        # A stand-in hostd for the check step: reports whether its stdin is a terminal.
        (cls.bindir / 'n2l-hostd').write_text('#!/bin/sh\n[ -t 0 ] && echo STDIN-TTY\necho N2LCHECK:absent\n')
        (cls.bindir / 'n2l-hostd').chmod(0o755)
        cls.image = native_hostd()   # the real sources, carrying the probe marker

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def allocations(self, line):
        log = Path(self.temp.name) / 'alloc.log'
        log.unlink(missing_ok=True)
        done = subprocess.run(['sh', '-c', line], capture_output=True, timeout=60,
                              env=dict(os.environ, PATH=f'{self.bindir}:{os.environ["PATH"]}',
                                       LD_PRELOAD=str(self.counter), N2L_ALLOC_LOG=str(log)))
        return done, sum(int(x) for x in log.read_text().split()) if log.exists() else 0

    def test_no_present_check_line_greps_the_hostd_binary(self):
        # The regression this guards: the old probe's cost on the guest's own grep.
        old, before = self.allocations(PRE_CRC02_PROBE.format(hostd=self.image))
        self.assertEqual(old.returncode, 0, 'old probe must still find the marker')
        self.assertGreater(before, 4 * PROBE_ALLOCATION_BOUND, 'the old probe reproduces the per-NUL cost')
        # Every line the host can type for the check: the v4 hostd check and the legacy one.
        lines = {'hostd': run.hostd_present_check('donut-ee59becc.elf', 33632, '0' * 8),
                 'legacy': run.present_check('donut-ee59becc.elf', 33632, '0' * 64)[0]}
        costs = {}
        for name, line in lines.items():
            with self.subTest(line=name):
                self.assertNotIn(run.HOSTD, line, 'the check must not read the hostd binary')
                _, costs[name] = self.allocations(line)
                self.assertLess(costs[name], PROBE_ALLOCATION_BOUND)
        print(f'\nBusyBox allocator calls: old probe {before}, typed lines {costs} (bound {PROBE_ALLOCATION_BOUND})',
              flush=True)

    def test_the_hostd_check_line_parses_as_intended_in_the_guest_ash(self):
        # The guest shell is BusyBox ash, which reads multi-digit fds: `33632</dev/null` there is a
        # redirect of fd 33632 (dup2 fails and nothing runs); dash and bash parse it differently.
        # ash's own stdin is a terminal, as on the guest console, so the stand-in's `[ -t 0 ]`
        # shows whether the typed redirect reached fd 0.
        import pty
        argv_dir = Path(self.temp.name) / 'argv-bin'
        argv_dir.mkdir(exist_ok=True)
        (argv_dir / 'n2l-hostd').write_text('#!/bin/sh\necho "ARGV:$*"\n[ -t 0 ] && echo STDIN-TTY || echo STDIN-NOT-TTY\n')
        (argv_dir / 'n2l-hostd').chmod(0o755)
        master, terminal = pty.openpty()
        self.addCleanup(os.close, master); self.addCleanup(os.close, terminal)

        import resource
        guest_nofile = 1024  # the guest's default soft RLIMIT_NOFILE; a multi-digit fd at or above it fails dup2

        def guest_limits():
            resource.setrlimit(resource.RLIMIT_NOFILE, (guest_nofile, resource.getrlimit(resource.RLIMIT_NOFILE)[1]))

        def ash(line):
            return subprocess.run([str(self.busybox), 'ash', '-c', line], stdin=terminal, capture_output=True,
                                  timeout=10, preexec_fn=guest_limits,
                                  env=dict(os.environ, PATH=f'{argv_dir}:{os.environ["PATH"]}'))
        for size in (1, 33632, run.HOSTD_CHECK_MAX_BYTES):
            line = run.hostd_present_check('donut-ee59becc.elf', size, '0' * 8)
            with self.subTest(size=size):
                done = ash(line)
                self.assertEqual((done.returncode, done.stdout, done.stderr),
                                 (0, f'ARGV:--check donut-ee59becc.elf {size}\nSTDIN-NOT-TTY\n'.encode(), b''))
            with self.subTest(size=size, control='the pre-CRC-03 line fails in ash as on the board'):
                old = line.replace(' </dev/null', '</dev/null')
                self.assertNotEqual(old, line)
                done = ash(old)
                if size >= guest_nofile:
                    self.assertEqual(done.stdout, b'', 'the old line runs nothing')
                    self.assertRegex(done.stderr, rb'^ash: dup2\(\d+,' + str(size).encode() + rb'\): Bad file descriptor\n$')
                else:
                    # A small size names an open fd instead (1 is stdout): still never `--check NAME SIZE`.
                    self.assertNotIn(f'--check donut-ee59becc.elf {size}\n'.encode(), done.stdout)
            with self.subTest(size=size, control='without the redirect the stand-in sees the terminal'):
                done = ash(line.replace(' </dev/null', ''))
                self.assertEqual(done.stdout, f'ARGV:--check donut-ee59becc.elf {size}\nSTDIN-TTY\n'.encode())

    def test_typed_into_an_interactive_shell_on_a_pty_it_returns_with_stdin_off_the_terminal(self):
        import pty
        import select
        import time
        line = run.hostd_present_check('donut-ee59becc.elf', 33632, '0' * 8)
        pid, fd = pty.fork()
        if pid == 0:
            os.environ['PATH'] = f'{self.bindir}:{os.environ["PATH"]}'
            os.environ['PS1'] = '$ '
            os.execvp('sh', ['sh', '-i'])
        try:
            os.write(fd, (line + "; echo N2L-DONE:$?\n").encode())
            output, deadline = b'', time.monotonic() + 10
            while b'N2L-DONE:0' not in output.split(b'echo N2L-DONE')[-1] and time.monotonic() < deadline:
                if select.select([fd], [], [], .2)[0]:
                    output += os.read(fd, 4096)
            reply = output.split(b'echo N2L-DONE')[-1]
            self.assertIn(b'N2L-DONE:0', reply, output)
            self.assertIn(b'N2LCHECK:absent', reply)
            self.assertNotIn(b'STDIN-TTY', reply, 'the check must not see the console as stdin')
        finally:
            os.kill(pid, 9)
            os.waitpid(pid, 0)
            os.close(fd)

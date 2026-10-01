"""Local-only preview fixtures: no serial, compiler or target process."""
import curses
import hashlib
import os
from pathlib import Path
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from src.nand2linux.tools import n2l_workbench as host
from src.nand2linux.tools import n2l_workbench_preview as preview
from src.nand2linux.tools.n2l_workbench_ui import Workbench


class PreviewTests(unittest.TestCase):
    def setUp(self):
        host.WORKDIR.mkdir(exist_ok=True)
        self.temp=tempfile.TemporaryDirectory(dir=host.WORKDIR,prefix='preview107-')
        self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name)
        self.path=self.root/'hello.c';self.path.write_bytes(b'hello from HOST\n')
        self.ui=Workbench(self.root);self.addCleanup(self.ui.close)

    def finish(self):
        end=time.monotonic()+2
        while self.ui.busy and time.monotonic()<end:self.ui.poll();time.sleep(.001)
        self.assertFalse(self.ui.busy)

    def open_host(self):
        self.ui.action('cycle');self.finish();self.ui.action('preview');self.finish()

    def test_text_utf8_invalid_controls_empty_and_hex(self):
        for data in (b'',b'hello\nworld', 'café\u202e'.encode()+b'\xff\x1b[31m\x00\t\r'):
            with self.subTest(data=data):
                self.path.write_bytes(data);p=preview.load(self.path)
                text='\n'.join(p.lines(24,90))
                self.assertNotIn('\x1b',text);self.assertNotIn('\x00',text);self.assertNotIn('\u202e',text)
                if not data:self.assertIn('(empty file)',text)
                p.key('h',curses);text='\n'.join(p.lines(24,90))
                self.assertIn('HEX',text)
                if data:self.assertIn(data[:8].hex(' '),text)

    def test_large_prefix_long_line_scroll_and_small_terminal(self):
        self.path.write_bytes(b'x'*(preview.LIMIT+100))
        p=preview.load(self.path)
        self.assertEqual(len(p.data),65536);self.assertEqual(p.size,65636)
        self.assertIn('TRUNCATED','\n'.join(p.lines(15,90)))
        p.key(curses.KEY_END,curses);self.assertEqual(p.top,p.last)
        p.key(curses.KEY_HOME,curses);self.assertEqual(p.top,0)
        p.key(curses.KEY_NPAGE,curses);self.assertGreater(p.top,0)
        for height,width in ((1,1),(3,8),(8,25),(30,100)):
            lines=p.lines(height,width)
            self.assertLessEqual(len(lines),height)
            self.assertTrue(all(len(x)<=max(1,width-1) for x in lines))

    def test_ranges_special_files_and_replacement(self):
        self.assertEqual(host.regular_slice(self.path,6,4),(b'from',16))
        for offset,length in ((-1,1),(True,1),(17,1),(0,0),(0,65537)):
            with self.assertRaises(ValueError):host.regular_slice(self.path,offset,length)
        symlink=self.root/'link';symlink.symlink_to(self.path)
        fifo=self.root/'pipe';os.mkfifo(fifo)
        for path in (symlink,fifo,self.root):
            with self.assertRaises((OSError,ValueError)):preview.load(path)
        # Descriptor is still readable, but leaf replacement must not be labelled
        # as a coherent snapshot of the newly named file.
        actual=os.fstat;calls=0
        def replace_leaf(fd):
            nonlocal calls
            calls+=1
            if calls==2:
                self.path.rename(self.root/'original');self.path.write_bytes(b'different')
            return actual(fd)
        with patch.object(host.os,'fstat',side_effect=replace_leaf):
            with self.assertRaisesRegex(ValueError,'changed'):preview.load(self.path)

    def test_mutation_during_read_rejected(self):
        actual=os.fstat;calls=0
        def mutate(fd):
            nonlocal calls
            calls+=1
            if calls==2:self.path.write_bytes(b'changed while open')
            return actual(fd)
        with patch.object(host.os,'fstat',side_effect=mutate):
            with self.assertRaisesRegex(ValueError,'changed'):preview.load(self.path)

    def test_verified_download_identity_and_origin(self):
        data=self.path.read_bytes()
        receipt=dict(path=str(self.path),bytes=len(data),sha256=hashlib.sha256(data).hexdigest(),
                     guest_path='/host/note',offset=123)
        p=preview.load(self.path,receipt)
        self.assertIn('Verified guest download: /host/note',p.origin)
        self.assertIn('guest offset 123',p.origin)
        self.path.write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError,'changed since'):preview.load(self.path,receipt)

    def test_preview_preserves_build_selection_and_result_on_success_failure_cancel(self):
        self.ui.action('cycle');self.finish()
        self.ui.browser.select('hello.c');plan=object();result={'artifact':'unchanged'}
        self.ui.plan=plan;self.ui.result=result;self.ui.diagnostics='preserve diagnostics'
        self.ui.action('preview');self.finish();self.assertEqual(self.ui.preview.data,b'hello from HOST\n')
        self.assertIs(self.ui.plan,plan);self.assertIs(self.ui.result,result)
        self.assertEqual(self.ui.diagnostics,'preserve diagnostics')
        self.ui.key('\x1b',curses)
        with patch.object(self.ui.browser,'read',side_effect=OSError('read failed')):
            self.ui.action('preview');self.finish();self.assertIn('read failed',self.ui.preview.error)
        self.ui.key('\x1b',curses)
        entered=threading.Event();release=threading.Event()
        def delayed(*args):entered.set();release.wait(1);return b'late',4
        with patch.object(self.ui.browser,'read',side_effect=delayed):
            self.ui.action('preview');self.assertTrue(entered.wait(1))
            self.ui.key('\x1b',curses);release.set();self.finish()
        self.assertIsNone(self.ui.preview)
        self.assertIs(self.ui.plan,plan);self.assertIs(self.ui.result,result)
        self.assertEqual(self.ui.browser.selected,self.path)

    def test_files_preview_requires_current_completed_receipt_and_never_submits(self):
        self.ui.tab='Files';self.ui.remote=SimpleNamespace(download=None)
        self.ui.key('v',curses);self.assertIsNone(self.ui.preview)
        self.assertIn('No completed',self.ui.message)
        data=self.path.read_bytes()
        self.ui.remote.download=dict(path=str(self.path),bytes=len(data),sha256=host.digest(data),
                                     guest_path='/host/note',offset=0)
        self.ui.key('v',curses);self.finish()
        self.assertIn('Verified guest download',self.ui.preview.origin)

    def test_modal_keys_do_not_dispatch_or_switch(self):
        self.open_host();tab=self.ui.tab
        for key in ('b','p','r','c','\x1c','\x11','\x1d',':',curses.KEY_MOUSE,curses.KEY_RESIZE,
                    curses.KEY_F2,curses.KEY_F3,curses.KEY_F4,curses.KEY_F5,curses.KEY_F10):
            self.assertTrue(self.ui.key(key,curses));self.assertEqual(self.ui.tab,tab)
            self.assertIsNotNone(self.ui.preview)
        self.assertTrue(self.ui.key('\n',curses));self.assertIsNone(self.ui.preview)

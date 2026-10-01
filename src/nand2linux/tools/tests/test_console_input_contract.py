"""Offline launch contract, using the actual checked-shell Session parser."""
import hashlib
import io
import unittest
from src.nand2linux.tools import n2l_console as core, n2l_live_session as live
from src.nand2linux.tools import n2l_console_tui as ui
from src.nand2linux.tools.tests.test_n2l_console import Shell, Clock, PROMPT
from src.nand2linux.tools.tests.test_n2l_console_upload import elf


class Contract(unittest.TestCase):
    def test_plan_confirmation_binds_known_contract(self):
        data=elf();digest=hashlib.sha256(data).hexdigest()
        a=live.plan(core,data,digest,'/tmp/a/relay')
        b=live.plan(core,data,digest,'/tmp/a/relay',console_input='persistent-v1')
        self.assertEqual(a['console_input'],'legacy')
        self.assertNotEqual(a['confirmation'],b['confirmation'])
        with self.assertRaises(ValueError):live.plan(core,data,digest,'/tmp/a/relay',console_input='auto')

    def test_bad_exact_capability_never_enters_framing(self):
        for body,status in ((b'',b'0'),(b'N2L-CONSOLE-INPUT/2\n',b'0'),
                            (b'N2L-CONSOLE-INPUT/1\nextra\n',b'0'),(b'',b'2')):
            with self.subTest(body=body,status=status):
                class Peer(Shell):
                    def execute(self,cmd):
                        if '--console-input-contract' in cmd:return body,status
                        return b'',b'0'
                clock=Clock();peer=Peer(clock)
                session=core.Session(peer,rx=io.BytesIO(),tx=io.BytesIO(),events=io.BytesIO(),
                    clock=clock,sleep=clock.sleep,prompt=PROMPT,nonce='85ca002a')
                session.sync_linux();data=elf();digest=hashlib.sha256(data).hexdigest()
                plan=live.plan(core,data,digest,'/tmp/a/relay',console_input='persistent-v1')
                with self.assertRaises(core.ConsoleError):
                    session.live(data,digest,'/tmp/a/relay',confirmation=plan['confirmation'],
                        controls=live.Controls(),publish=lambda *x:None,console_input='persistent-v1')
                self.assertNotIn(b'n2l_saved=',session.tx.getvalue())

    def test_probe_binds_identity_markers_and_socket(self):
        command,output=live.input_probe('VERIFIED_IDENTITY','/tmp/a/relay','persistent-v1')
        self.assertTrue(command.startswith('VERIFIED_IDENTITY && '))
        self.assertIn('test -S /run/n2l-console/input.sock',command)
        self.assertIn('test "$N2L_CONSOLE_CONTRACT" = persistent-v1',command)
        self.assertTrue(command.endswith('/tmp/a/relay --console-input-contract'))
        self.assertEqual(output,b'N2L-CONSOLE-INPUT/1\n')
        legacy,output=live.input_probe('ID','/tmp/a/relay','legacy')
        self.assertIn('${N2L_CONSOLE_INPUT+x}',legacy)
        self.assertIn('${N2L_CONSOLE_CONTRACT+x}',legacy)
        self.assertNotIn('--console-input-contract',legacy);self.assertEqual(output,b'')

    def test_tui_explicit_choice_invalidates_pending_plan(self):
        controller=ui.Controller()
        controller.pending_program=(b'',{'confirmation':'old'})
        controller.command('/console-input persistent-v1')
        self.assertEqual(controller.console_input,'persistent-v1')
        self.assertIsNone(controller.pending_program)
        with self.assertRaises(ValueError):controller.command('/console-input auto')


if __name__=='__main__':unittest.main()

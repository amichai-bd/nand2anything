"""Transcript fault injection, independent of RTL execution."""
import unittest
from src.nand2linux.dv.platform.shell_oracle import BOOT, COMMANDS, HANDOVER, BOOT_DISABLED, terminal_text, verify_handover, verify_reply, verify_transcript

# Selected BANNER fixture from OpenSBI lib/sbi/sbi_init.c at
# 057eb10b6d523540012e6947d5c9f63e95244e94, source SHA-256
# 79ff8cd783f7a044fe55d735462de71e8ec11828b307139d3d20c2fdaf1ec030.
# SPDX-License-Identifier: BSD-2-Clause (selected upstream fixture)
# Copyright (c) 2019 Western Digital Corporation or its affiliates.
# Author: Anup Patel <anup.patel@wdc.com>
#
# Redistribution and use in source and binary forms, with or without
# modification, are permitted provided that the following conditions are met:
# 1. Redistributions of source code must retain the above copyright notice,
#    this list of conditions and the following disclaimer.
# 2. Redistributions in binary form must reproduce the above copyright notice,
#    this list of conditions and the following disclaimer in the documentation
#    and/or other materials provided with the distribution.
# THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS"
# AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE
# IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE
# ARE DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT HOLDER OR CONTRIBUTORS BE
# LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR
# CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF
# SUBSTITUTE GOODS OR SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS
# INTERRUPTION) HOWEVER CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN
# CONTRACT, STRICT LIABILITY, OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE)
# ARISING IN ANY WAY OUT OF THE USE OF THIS SOFTWARE, EVEN IF ADVISED OF THE
# POSSIBILITY OF SUCH DAMAGE.
SOURCE_BANNER = (
    "   ____                    _____ ____ _____\n"
    "  / __ \\                  / ____|  _ \\_   _|\n"
    " | |  | |_ __   ___ _ __ | (___ | |_) || |\n"
    " | |  | | '_ \\ / _ \\ '_ \\ \\___ \\|  _ < | |\n"
    " | |__| | |_) |  __/ | | |____) | |_) || |_\n"
    "  \\____/| .__/ \\___|_| |_|_____/|____/_____|\n"
    "        | |\n"
    "        |_|\n\n"
)
# Independent effect of printc's reserved terminator and print's full-buffer
# flush in the same pinned lib/sbi/sbi_console.c: character 256 becomes NUL.
PINNED_PREFIX = '\nOpenSBI v1.3\n'+SOURCE_BANNER[:255]+'\0'+SOURCE_BANNER[256:]


def transcript():
    replies=['/\n','bin dev etc host init lib lib32 linuxrc media mnt opt proc root run sbin sys tmp usr var\n','','n2a  n2lwb06\n','','/tmp/n2a\n',
             'drwxr-xr-x 2 root root 40 Sep 18 00:00 .\ndrwxrwxrwt 3 root root 60 Sep 18 00:00 ..\n']
    boot=PINNED_PREFIX+'\n'.join(BOOT[1:]).replace(HANDOVER, '\n'.join((HANDOVER,HANDOVER,BOOT_DISABLED,BOOT_DISABLED)))
    return boot+'\n# '+''.join(c+'\n'+r+'# ' for c,r in zip(COMMANDS,replies))

class ShellOracleTests(unittest.TestCase):
    def test_exact_sequence(self):
        self.assertEqual(13,verify_transcript(transcript()))
        verify_transcript(transcript().replace('\n','\r\n'))
        verify_transcript(transcript().replace('\n','\r\r\n'))
        verify_transcript(transcript().replace('bin ', '\x1b[1;34mbin\x1b[m '))
        verify_transcript(transcript().replace(' .\n', ' \x1b[1;34m.\x1b[0m\n'))

    def test_corruption_rejected(self):
        good=transcript()
        cases=[good.replace(BOOT[0],''),good.replace(BOOT[1],BOOT[1]*2),
               good.replace(BOOT[0],'SWAP').replace(BOOT[1],BOOT[0]).replace('SWAP',BOOT[1]),
               good.replace('/tmp/n2a\n# ','/\n# '),
               good.replace('n2a\n# ','\n# '),good.replace(' ..\n',' .\n'),
               good[:-2],good+'# ',good.replace('mkdir /tmp/n2a\n','mkdir /tmp/n2a\nerror\n'),
               good.replace('cd /tmp/n2a\n','cd /tmp/n2a\ncd /tmp/n2a\n'),
               good.replace(HANDOVER+'\n','',1),
               good.replace(HANDOVER+'\n',HANDOVER+'\n'+HANDOVER+'\n',1),
               good.replace(HANDOVER+'\n'+HANDOVER,HANDOVER+'\nnoise\n'+HANDOVER),
               good.replace(BOOT_DISABLED,BOOT_DISABLED+' altered',1),
               good.replace('bin ', '\x1b[2Jbin '),
               good.replace('bin ', '\x1b[999mbin '),
               good.replace('bin ', '\x1b[1Abin '),
               good.replace('bin ', '\bbin '),
               good.replace('bin ', 'bin\r '),
               good.replace('bin ', ''),good.replace('bin ', 'bin bin '),
               good.replace('ls\n','ls\nls: failure\n'),
               good.replace('n2a\n# ','n2a error\n# ')]
        for i,bad in enumerate(cases):
            with self.subTest(case=i),self.assertRaises(AssertionError):verify_transcript(bad)

    def test_reply_and_transcript_reject_control_domain(self):
        good=transcript()
        reply=good[good.index('ls -la\n'):]
        for byte in (0,8,11,12,27,127,*range(128,160),255):
            malformed=reply.replace('root root', 'root'+chr(byte)+' root',1)
            with self.subTest(byte=byte,entry='reply'),self.assertRaises(AssertionError):
                verify_reply(6,malformed)
            with self.subTest(byte=byte,entry='transcript'),self.assertRaises(AssertionError):
                verify_transcript(good[:-len(reply)]+malformed)
        for count in (3,4,5):
            malformed=reply.replace('\n','\r'*count+'\n',1)
            with self.subTest(crs=count,entry='reply'),self.assertRaises(AssertionError):
                verify_reply(6,malformed)
            with self.subTest(crs=count,entry='transcript'),self.assertRaises(AssertionError):
                verify_transcript(good[:-len(reply)]+malformed)

    def test_boot_handover_trailer_domain_and_exact_banner(self):
        good=transcript()
        verify_handover(good)
        for char in ('\0','\a','\b','\v','\f','\r','\x7f','\x80','\x85','\x9b'):
            for malformed in (good[:1]+char+good[1:],good+char,good.replace(BOOT[1],char+BOOT[1]),good.replace('\n',char)):
                for check in (verify_handover,verify_transcript):
                    with self.subTest(char=repr(char),check=check.__name__),self.assertRaises(AssertionError):
                        check(malformed)
            with self.subTest(normalizer=repr(char)),self.assertRaises(AssertionError):
                terminal_text('x'+char)
        for malformed in (good.replace('\0',''), good.replace('\0','_'),
                          good.replace('\0','\0\0'), good.replace('\0','',1)+'\0',
                          good.replace('   ____','   ___X'), good.replace('\0/','/\0')):
            for check in (verify_handover,verify_transcript):
                with self.assertRaises(AssertionError):check(malformed)
        for suffix in (' ', '\t', '\n'):
            with self.assertRaises(AssertionError):verify_transcript(good+suffix)

    def test_rendition_cannot_hide_post_prompt_output(self):
        good=transcript()
        replies=[part+'# ' for part in good.split('# ')[1:-1]]
        self.assertEqual(len(replies),7)
        for code in ('','0',*(f'1;3{i}' for i in range(8))):
            sgr='\x1b['+code+'m'
            verify_transcript(good.replace('bin ',sgr+'bin\x1b[m '))
            with self.subTest(code=code,entry='transcript'),self.assertRaises(AssertionError):
                verify_transcript(good+sgr)
            for index,reply in enumerate(replies):
                with self.subTest(code=code,entry=index),self.assertRaises(AssertionError):
                    verify_reply(index,reply+sgr)

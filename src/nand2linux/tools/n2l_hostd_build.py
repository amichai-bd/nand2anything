"""The n2l-hostd build facts (issue #162): the repository sources the Buildroot package
`package/n2l-hostd/n2l-hostd.mk` compiles and the exact RV32 static argv it uses.

`linux_software.stage_hostd_sources` copies SOURCES + HEADERS (repo-relative layout) into
`<output>/hostd-source/` and passes `N2L_HOSTD_SOURCE=<that directory>` to make; a unit test
holds the .mk's N2L_HOSTD_CFLAGS to FLAGS and its N2L_HOSTD_SOURCES to SOURCES. The native
logic test (`src/nand2linux/sw/hostd/hostd_test.c`) is run by
`src/nand2linux/tools/tests/test_n2l_hostd.py` with the host compiler and TEST_DEFINE.
"""
SOURCES = ('src/nand2linux/sw/hostd/hostd.c', 'src/nand2linux/sw/hostd/mailbox.c',
           'src/nand2linux/sw/hostd/readiness.c', 'src/nand2linux/sw/hostd/inbox_check.c',
           'src/nand2linux/sw/workbench/sha256.c', 'src/nand2linux/sw/workbench/digest.c',
           'src/nand2linux/sw/workbench/service.c',
           'src/nand2linux/sw/workbench/worker_files.c', 'src/nand2linux/sw/workbench/child_reaper.c',
           'src/nand2linux/sw/workbench/wire_adapter.c', 'src/nand2linux/sw/workbench/child_adapter.c')
HEADERS = ('src/nand2linux/sw/hostd/hostd.h', 'src/nand2linux/sw/hostd/mailbox.h',
           'src/nand2linux/sw/hostd/readiness.h', 'src/nand2linux/sw/hostd/inbox_check.h',
           'src/nand2linux/sw/live/frame_codec.h',
           'src/nand2linux/sw/linux/buildroot/package/n2l-hostwin/src/n2l_hostwin_uapi.h',
           *('src/nand2linux/sw/workbench/'+name for name in
             ('sha256.h', 'digest.h', 'service.h', 'worker_files.h', 'fd_close.h', 'wire_adapter.h',
              'child_adapter.h')))


def generated_headers():
    from .n2l_console_relay import generated_headers as relay_headers
    return relay_headers()


TEST_SOURCE = 'src/nand2linux/sw/hostd/hostd_test.c'
TEST_DEFINE = '-DN2L_HOSTD_TEST'   # drops main() from hostd.c so the test's main drives the logic
INCLUDE_DIR = 'src/nand2linux/sw/workbench'
FLAGS = ('-march=rv32ima_zicsr_zifencei', '-mabi=ilp32', '-std=c11', '-Os', '-static', '-fno-pie', '-no-pie',
         '-mno-relax', '-Wl,--no-relax,--build-id=none,-z,noexecstack', '-Wall', '-Wextra', '-Werror',
         '-D_GNU_SOURCE', '-DN2L_MAILBOX_BLOCK')
IMAGE_PATH = '/usr/bin/n2l-hostd'
DEVICE = '/dev/n2l_hostwin'
ROOT = '/.host-rw'

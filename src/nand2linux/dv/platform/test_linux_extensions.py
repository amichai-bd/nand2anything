"""Compiled architectural vectors for atomics, privilege and Sv32."""
from pathlib import Path
import re
import subprocess
import cocotb
from .linux_driver import initialize, load_words, until_pc
from src.nand2linux.tools.linux_software import check_tool

BASE=0x80000000


def compile_program(body, symbols=(), *, strict_log=None):
    """Assemble `body` before the shared pass/fail/signature tail; returns (words, stop)
    or, with `symbols`, (words, stop, {name: address}) from the linked ELF."""
    out=Path.cwd()/'extension';out.mkdir(exist_ok=True)
    source=out/'test.S';elf=out/'test.elf';binary=out/'test.bin'
    source.write_text('.section .text\n.global _start\n_start:\n'+body+'''
pass:
    li t6, 0x600d0060
    j finish
fail:
    li t6, 0xbad00060
finish:
    li t5, 0x80003000
    sw t6, 0(t5)
stop:
    j stop
''')
    gcc='riscv64-unknown-elf-gcc'
    check_tool(gcc,'13.2.0')
    def run(command, timeout):
        # Existing callers retain their exact compiler/options/oracle. G2 opts
        # into retained output and fatal diagnostics; never hide compiler text.
        result = subprocess.run(command, check=False, timeout=timeout, capture_output=True, text=True)
        if strict_log is not None:
            with Path(strict_log).open('a') as log:
                log.write(repr(command) + '\n' + result.stdout + result.stderr)
        result.check_returncode()
        if strict_log is not None:
            assert not result.stderr.strip() and not re.search(r'\b(?:warning|error):', result.stdout, re.I), 'compiler diagnostics: see strict log'
        return result
    run([gcc,'-march=rv32ima_zicsr_zifencei','-mabi=ilp32','-nostdlib','-nostartfiles',
         '-mno-relax','-Wl,--build-id=none','-Wl,-Ttext=0x80000000',str(source),'-o',str(elf)],20)
    run(['riscv64-unknown-elf-objcopy','-O','binary',str(elf),str(binary)],10)
    symbols_out=run(['riscv64-unknown-elf-nm',str(elf)],10).stdout
    table={line.split()[-1]:int(line.split()[0],16) for line in symbols_out.splitlines() if len(line.split())==3}
    stop=table['stop']
    data=binary.read_bytes();words=[int.from_bytes(data[i:i+4],'little') for i in range(0,len(data),4)]
    if symbols:return words,stop,{name:table[name] for name in symbols}
    return words,stop


RETIRE_BOUND=20000      # retained per-program cycle bound (flat platform)
PROGRAM_COUNT=25        # 1 AMO bundle + 3 misaligned/illegal + 1 M/S/U + 1 legal WFI
                        # + 5 U-mode negatives + 6 S-mode policy + 1 Sv32 + 7 PTE negatives


async def execute(dut,body,*,traps=(),bound=RETIRE_BOUND):
    """One compiled program: load under reset, run to `stop` within `bound`
    cycles, exactly one signature store of 0x600d0060 and exactly the expected
    trap causes. `bound` is the retained 20000 plus a platform start-up
    allowance where the load restarts an SDRAM power-up."""
    words,stop=compile_program(body)
    await load_words(dut,words)
    events=await until_pc(dut,stop,bound)
    stores=[x for x in events if x['mem_valid'] and x['mem_write'] and x['mem_addr']==0x80003000]
    assert len(stores)==1 and stores[0]['mem_wdata']==0x600d0060,events[-12:]
    assert [r['trap_cause'] for r in events if r['trap']]==list(traps)
    return events


@cocotb.test()
async def linux_extensions(dut):
    await initialize(dut)
    count=await linux_extensions_vectors(dut)
    assert count==PROGRAM_COUNT,(count,PROGRAM_COUNT)
    cocotb.log.info('Linux AMO/LRSC, negative atomic, M/S/U delegation and Sv32 vectors PASS (%d programs)',count)


async def linux_extensions_vectors(dut,*,startup=0):
    """The ISA/privilege/Sv32 oracle as an ordinary shared coroutine (no cocotb
    decoration): every program's signature and trap expectation is unchanged;
    `startup` extends each program's cycle bound by the platform's start-up
    allowance (0 on the flat retained platform). Returns the number of
    programs executed so a skipped loop cannot pass silently."""
    executed=0
    async def run(body,**kw):
        nonlocal executed
        executed+=1
        return await execute(dut,body,bound=RETIRE_BOUND+startup,**kw)
    # Each AMO is checked against the ISA operation on independent constants.
    ops=[('amoswap.w',9),('amoadd.w',16),('amoxor.w',14),('amoand.w',1),
         ('amoor.w',15),('amomin.w',7),('amomax.w',9),('amominu.w',7),('amomaxu.w',9)]
    body='li s0,0x80001000\nli t0,7\nsw t0,0(s0)\nlr.w t1,(s0)\nbne t1,t0,fail\nli t2,9\nsc.w t3,t2,(s0)\nbnez t3,fail\nsc.w t3,t0,(s0)\nbeqz t3,fail\nlw t4,0(s0)\nbne t4,t2,fail\n'
    for op,result in ops:
        body+=f'li t0,7\nsw t0,0(s0)\nli t2,9\n{op} t1,t2,(s0)\nbne t1,t0,fail\nlw t4,0(s0)\nli t5,{result}\nbne t4,t5,fail\n'
    # Signed min/max disagree with unsigned at the sign boundary.
    body+='li t0,-1\nsw t0,0(s0)\nli t2,1\namomin.w t1,t2,(s0)\nlw t4,0(s0)\nbne t4,t0,fail\namominu.w t1,t2,(s0)\nlw t4,0(s0)\nbne t4,t2,fail\nj pass\n'
    await run(body)
    # Misaligned LR/AMO and an unsupported AMO funct5 must trap with no store.
    for insn,cause in [('lr.w t1,(s0)',4),('amoadd.w t1,t2,(s0)',6),('.word 0xf005252f',2)]:
        body=f'''la t0,handler
csrw mtvec,t0
li s0,0x80001001
li s1,0
{insn}
li t0,{cause}
bne s1,t0,fail
j pass
handler:
csrr s1,mcause
csrr t0,mepc
addi t0,t0,4
csrw mepc,t0
mret
'''
        await run(body,traps=(cause,))
    # Enter S then U. U ECALL delegates to S; S ECALL goes to M.
    body='''la t0,mhandler
csrw mtvec,t0
la t0,shandler
csrw stvec,t0
li t0,256
csrw medeleg,t0
li t0,0x800
csrw mstatus,t0
la t0,supervisor
csrw mepc,t0
mret
supervisor:
la t0,user
csrw sepc,t0
csrw sstatus,zero
sret
user:
ecall
j fail
shandler:
csrr t0,scause
li t1,8
bne t0,t1,fail
ecall
j fail
mhandler:
csrr t0,mcause
li t1,9
bne t0,t1,fail
j pass
'''
    events=await run(body,traps=(8,9))
    assert {r['priv'] for r in events}>={0,1,3}
    # U-mode privileged instructions/CSR accesses trap; legal WFI in M
    # resumes immediately when no interrupt enables could wake a wait.
    await run('wfi\nj pass\n')
    for operation in ('sret','wfi','csrr t0,mstatus','mret','sfence.vma'):
        body=f"""la t0,handler
csrw mtvec,t0
la t0,user
csrw mepc,t0
csrw mstatus,zero
mret
user:
{operation}
j fail
handler:
csrr t0,mcause
li t1,2
bne t0,t1,fail
j pass
"""
        await run(body,traps=(2,))
    # MSTATUS.TSR/TW/TVM independently prohibit the corresponding S-mode
    # operation. CSR privilege also prevents an S-mode machine CSR read.
    for policy, operation in ((1 << 22, 'sret'), (1 << 21, 'wfi'),
                              (1 << 20, 'csrr t0,satp'),
                              (1 << 20, 'csrw satp,zero'),
                              (1 << 20, 'sfence.vma'), (0, 'csrr t0,mstatus')):
        body=f'''la t0,handler
csrw mtvec,t0
la t0,supervisor
csrw mepc,t0
li t0,{policy | (1 << 11)}
csrw mstatus,t0
mret
supervisor:
{operation}
j fail
handler:
csrr t0,mcause
li t1,2
bne t0,t1,fail
j pass
'''
        await run(body,traps=(2,))
    # Sv32 megapage translation, store/load, and an unmapped load page fault.
    body='''la t0,handler
csrw mtvec,t0
li t0,0x80004c00
li t1,0x200000cf
sw t1,0(t0)
li t0,0x80080004
csrw satp,t0
sfence.vma
la t0,supervisor
li t1,0x40000000
add t0,t0,t1
csrw mepc,t0
li t0,0x800
csrw mstatus,t0
mret
supervisor:
li s0,0xc0005000
li t0,0x12345
sw t0,0(s0)
lw t1,0(s0)
bne t0,t1,fail
li s1,0
li t0,0x40000000
lw t1,0(t0)
li t0,13
bne s1,t0,fail
ecall
j fail
handler:
csrr s1,mcause
li t0,9
beq s1,t0,pass
li t0,13
bne s1,t0,fail
csrr t0,mtval
li t1,0x40000000
bne t0,t1,fail
csrr t0,mepc
addi t0,t0,4
csrw mepc,t0
mret
'''
    await run(body,traps=(13,9))
    # Independent Sv32 permission/PTE negatives on a second megapage. The
    # executing supervisor page remains valid, so each fault is attributable
    # to the selected access rather than an accidental instruction fault.
    for pte,operation,cause in (
        (0, 'lw t1,0(s0)', 13),                 # invalid PTE
        (0x201000c5, 'lw t1,0(s0)', 13),        # W without R
        (0x2010008f, 'lw t1,0(s0)', 13),        # A clear
        (0x2010004f, 'sw t1,0(s0)', 15),        # D clear
        (0x201000df, 'lw t1,0(s0)', 13),        # U leaf, SUM clear in S
        (0x201004cf, 'lw t1,0(s0)', 13),        # misaligned megapage PPN
        (0x201000c7, 'jalr zero,0(s0)', 12),    # instruction fetch without X
    ):
        body=f'''la t0,handler
csrw mtvec,t0
li t0,0x80004c00
li t1,0x200000cf
sw t1,0(t0)
li t1,{pte:#x}
sw t1,4(t0)
li t0,0x80080004
csrw satp,t0
sfence.vma
la t0,supervisor
li t1,0x40000000
add t0,t0,t1
csrw mepc,t0
li t0,0x800
csrw mstatus,t0
mret
supervisor:
li s0,0xc0400000
{operation}
j fail
handler:
csrr t0,mcause
li t1,{cause}
bne t0,t1,fail
csrr t0,mtval
li t1,0xc0400000
bne t0,t1,fail
j pass
'''
        await run(body,traps=(cause,))
    return executed

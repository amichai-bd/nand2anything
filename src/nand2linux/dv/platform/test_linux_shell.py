"""Asserted Linux filesystem shell: Python stimulus/oracle, public UART events."""
import json
import os
from pathlib import Path
import cocotb
from cocotb.triggers import ValueChange, ReadOnly, Timer, FallingEdge
from .linux_driver import initialize, load_hex, tail, host
from .shell_oracle import BOOT, COMMANDS, PROMPT, verify_reply, verify_transcript
from src.nand2linux.tools.linux_software import DEFAULT_OUTPUT, sha

@cocotb.test()
async def filesystem_shell(dut):
    assert int(os.environ['DV_CLOCK_HZ'])==25_000_000
    limit=int(os.environ['DV_MAX_CYCLES'])
    images=DEFAULT_OUTPUT/'images'
    manifest=json.loads((images/'manifest.json').read_text())
    assert sha(images/'memory.hex')==manifest['memory_sha256']
    assert manifest['clock_hz']==25_000_000
    await shell_checks(dut, images, manifest, limit)


async def shell_checks(dut, images, manifest, limit, composition='retained', final_check=None,
                       boot_prepare=None):
    """Shared stimulus and unchanged transcript oracle for both compositions."""
    await initialize(dut)
    text=[]; stamps=[]
    log=Path.cwd()/'linux-shell.uart.log'
    stream=log.open('w',buffering=1)
    async def collect():
        previous=0
        while True:
            await ValueChange(dut.console_count);await ReadOnly()
            count=int(dut.console_count.value)
            assert count==previous+1, f'lost console event: {previous}->{count}'
            previous=count
            char=chr(int(dut.console_byte.value));text.append(char);stream.write(char);stream.flush()
    reader=cocotb.start_soon(collect())
    async def expect(marker,start):
        while True:
            content=''.join(text)
            pos=content.find(marker,start)
            if pos>=0:
                stamps.append({'marker':marker,'cycle':int(dut.cycles.value),'offset':pos})
                cocotb.log.info('checkpoint %r at cycle %d',marker,int(dut.cycles.value))
                return pos+len(marker)
            if int(dut.cycles.value)>=limit:
                raise AssertionError(f'cycle timeout marker={marker!r} tail={tail(dut)} console={content[-600:]!r}')
            await Timer(40_000,unit='ns') # 1000 cycles; UART capture is event-driven.
    try:
        await load_hex(dut,images/'memory.hex')
        # The ROM callback returns the exact end of its checked binary protocol
        # prefix. Raw UART evidence retains that prefix; the unchanged Linux
        # oracle receives every subsequent byte, including early OpenSBI output.
        shell_start = 0 if boot_prepare is None else await boot_prepare(dut, text)
        assert 0 <= shell_start <= len(text)
        cursor=shell_start
        for marker in (*BOOT,PROMPT):cursor=await expect(marker,cursor)
        for index,command in enumerate(COMMANDS):
            for byte in (command+'\n').encode():
                await FallingEdge(dut.clk)
                dut.rx_byte.value=byte;dut.rx_valid.value=1
                await FallingEdge(dut.clk);dut.rx_valid.value=0
                await Timer(40_000,unit='ns')
            end=await expect(PROMPT,cursor)
            verify_reply(index,''.join(text)[cursor:end])
            cursor=end
        await Timer(40_000,unit='ns')
        count=verify_transcript(''.join(text)[shell_start:])
        if final_check is not None:
            final_check()
        (Path.cwd()/'linux-shell.json').write_text(json.dumps({
            'composition':composition,
            'linux_stream_offset':shell_start,
            'checkpoints':count,'stamps':stamps,'cycles':int(dut.cycles.value),
            'retired':int(dut.retire_count.value),'assertions':True,'clock_hz':25_000_000,
            'uart_sha256':sha(log),'image_manifest':manifest,'retire_tail':tail(dut)},indent=2)+'\n')
        cocotb.log.info('filesystem shell PASS: %d checkpoints cycles=%d',count,int(dut.cycles.value))
    finally:
        reader.cancel();stream.close()

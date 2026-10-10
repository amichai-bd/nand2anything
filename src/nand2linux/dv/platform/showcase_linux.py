"""Simulation showcase run (#435): not a test, not board evidence.

Drives the SDRAM-preloaded Linux shell on n2l_halt_fixture (public ports only)
with scripted UART input and records every console byte with its cycle stamp,
so tools/n2l_sim_showcase.py can render time-compressed terminal animations.
Shortcuts (all labelled in the media): the whole SDRAM image (OpenSBI, kernel
with built-in initramfs, DTB) is preloaded by the fixture, so the boot ROM
loader/DMA stage is skipped; SDRAM_FAST uses the fast SDRAM controller
crossing. The donut ELF ships in an external newc initramfs preloaded at
0x83000000 and named by the DTB's /chosen linux,initrd-start/end; the kernel
unpacks it to /usr/bin/donut and the guest prints its sha256 before it runs.
"""
import json
import os
from pathlib import Path
import cocotb
from cocotb.triggers import ValueChange, ReadOnly, Timer, FallingEdge
from .linux_driver import initialize, load_hex

PROMPT = '# '


@cocotb.test()
async def showcase(dut):
    plan = json.loads(Path(os.environ['N2L_SHOWCASE_PLAN']).read_text())
    limit = int(os.environ['DV_MAX_CYCLES'])
    out = Path(os.environ['N2L_SHOWCASE_OUT'])
    await initialize(dut)
    events = []          # [cycle, char]
    text = []
    marks = []
    stream = (out / 'uart.log').open('w', buffering=1)

    async def collect():
        while True:
            await ValueChange(dut.console_count); await ReadOnly()
            ch = chr(int(dut.console_byte.value))
            text.append(ch); events.append([int(dut.cycles.value), ch]); stream.write(ch)

    def dump():
        (out / 'events.json').write_text(json.dumps({'events': events, 'marks': marks}))

    async def expect(marker, start):
        while True:
            pos = ''.join(text).find(marker, start)
            if pos >= 0:
                return pos + len(marker)
            if int(dut.cycles.value) >= limit:
                dump()
                raise AssertionError(f'cycle limit waiting for {marker!r}')
            await Timer(40_000, unit='ns')

    reader = cocotb.start_soon(collect())
    await load_hex(dut, plan['memory_hex'])
    cursor = 0
    for marker in plan['boot_markers']:
        cursor = await expect(marker, cursor)
        marks.append({'marker': marker, 'cycle': int(dut.cycles.value)})
        cocotb.log.info('marker %r at cycle %d', marker, int(dut.cycles.value))
        dump()
    for step in plan['steps']:
        marks.append({'step': step['id'], 'cycle': int(dut.cycles.value), 'offset': len(text)})
        for byte in (step['type'] + '\n').encode():
            # Paced typing: wait for the shell's echo of each byte (or 200k cycles)
            # plus 20k idle cycles, so the UART receiver is never overrun.
            seen = len(text)
            await FallingEdge(dut.clk)
            dut.rx_byte.value = byte; dut.rx_valid.value = 1
            await FallingEdge(dut.clk); dut.rx_valid.value = 0
            for _ in range(200):
                if len(text) > seen:
                    break
                await Timer(40_000, unit='ns')
            await Timer(800_000, unit='ns')
        cursor = await expect(step['done'], cursor)
        cursor = await expect(PROMPT, cursor)
        marks.append({'step_end': step['id'], 'cycle': int(dut.cycles.value), 'offset': len(text)})
        cocotb.log.info('step %s done at cycle %d', step['id'], int(dut.cycles.value))
        dump()
    await Timer(40_000, unit='ns')
    reader.cancel(); dump(); stream.close()

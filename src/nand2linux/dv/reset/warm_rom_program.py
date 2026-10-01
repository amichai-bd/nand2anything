"""Literal guest software: ready poll, real UART TX, then one REQUEST store."""
from .rv32_words import assemble, li32, lw, andi, beq, addi, sb, sw, nop, jal

ENTRY = 0x80400000
WARM = 0x20000100
UART = 0x10000000
KEY = 0x5741524d

def program():
    words = assemble([li32('s0', WARM), li32('s1', UART), li32('t1', KEY)])
    poll = len(words)
    words += [lw('a0','s0',4), andi('a0','a0',64), beq('a0','zero',-8)]
    words += [addi('t0','zero',0x55)]
    tx = len(words)
    # THR is byte lane0; SW would also change IER/FCR/LCR and clear the FIFO.
    words += [sb('t0','s1',0)]
    # Let the registered 16550→PHY FIFO→shifter path start. The test MUST
    # observe actual tx_busy at acceptance/reset; NOPs alone are no witness.
    words += [nop() for _ in range(32)]
    request = len(words)
    words += [sw('t1','s0',8), jal('zero',0)]
    return words, dict(poll=ENTRY+4*poll, tx=ENTRY+4*tx,
                       request=ENTRY+4*request, stop=ENTRY+4*(len(words)-1))

def check_tx_store(store, names):
    """Actual retirement must write only THR, never adjacent FCR/LCR lanes."""
    assert (store['pc'], store['instruction'], store['address'], store['data'],
            store['mask']) == (names['tx'], 0x00548023, UART, 0x55, 1)

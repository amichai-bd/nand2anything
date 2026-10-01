"""Independent architectural/public-host oracle for unsupported RAM writes."""
from src.nand2linux.dv.reset import rv32_words as rv

BASE = 0x80000000
WORD = 0x80104000
INITIAL = 7
FINAL = 27
POISON = 0xDEADBEEF
UNMAPPED = 0x20001000


def program():
    words = [rv.lui(5, WORD >> 12), rv.addi(6, 0, INITIAL),
             rv.addi(8, 0, FINAL), rv.sw(6, 5, 0), rv.lr_w(7, 5)]
    labels = {'store': BASE + 12, 'lr': BASE + 16}
    words += [rv.nop()] * 64
    labels['sc'] = BASE + 4 * len(words)
    words += [rv.sc_w(9, 8, 5), rv.lw(10, 5, 0), rv.jal(0, 0)]
    labels.update(load=labels['sc'] + 4, stop=labels['sc'] + 8)
    return words, labels


def check(record):
    words, labels = program()
    rows = record['retire']
    assert [r['pc'] for r in rows] == [BASE + 4*i for i in range(len(words))]
    for r, word in zip(rows, words):
        assert r['instruction'] == word and r['trap'] == 0, r
        if r['rf_write_en']:
            assert r['rf_rd'] == (word >> 7) & 31, r
    bypc = {r['pc']: r for r in rows}
    for name, rd, value in [('lr', 7, INITIAL), ('sc', 9, 0), ('load', 10, FINAL)]:
        r = bypc[labels[name]]
        assert (r['rf_write_en'], r['rf_rd'], r['rf_data']) == (1, rd, value), r
    effects = [r for r in rows if r['mem_valid']]
    assert [r['pc'] for r in effects] == [labels[n] for n in ('store', 'lr', 'sc', 'load')]
    for r, writing, value in zip(effects, (1, 0, 1, 0), (INITIAL, INITIAL, FINAL, FINAL)):
        assert (r['mem_write'], r['mem_addr'], r['mem_byte_en']) == (writing, WORD, 15), r
        assert r['mem_wdata' if writing else 'mem_rdata'] == value, r
    held = record['held']
    assert held['halted'] == 1 and held['reservation'] == 1
    assert bypc[labels['lr']]['cycle'] <= held['cycle'] < record['released'] < bypc[labels['sc']]['cycle']
    calls = record['host']
    expected = [(1, WORD, 15, 1, INITIAL)]
    for mask in range(16):
        expected += [(2, WORD, mask, 2, None), (1, WORD, 15, 1, INITIAL)]
    expected += [(1, UNMAPPED, 15, 2, None), (2, UNMAPPED, 15, 2, None)]
    assert len(calls) == len(expected) + 1
    for call, (cmd, addr, mask, status, value) in zip(calls, expected):
        assert (call['cmd'], call['address'], call['mask'], call['status']) == (cmd, addr, mask, status), call
        assert call['reservation_before'] == call['reservation_after'] == 1, call
        assert held['cycle'] < call['cycle'] < record['released'], call
        if cmd == 2:
            assert call['data'] == POISON
        if value is not None:
            assert call['value'] == value, call
    final = calls[-1]
    assert (final['cmd'], final['address'], final['status'], final['value']) == (1, WORD, 1, FINAL)
    assert final['cycle'] > bypc[labels['sc']]['cycle']
    assert 0 < record['cycles'] <= 26500
    return dict(rejected_masks=16, unchanged_reads=17, error_controls=2, sc_success=1, final=FINAL)

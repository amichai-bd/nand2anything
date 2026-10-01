"""Bounded public-retirement observations, never an execution oracle.

Every window starts with unknown registers. Only observed retired writes make
values known; no register or call state is carried across sampling gaps.
"""
from collections import deque
import hashlib
import json
from pathlib import Path
import struct

CONFIG = Path(__file__).resolve().parents[2] / 'cfg/memset_probe.json'
MASK32 = (1 << 32) - 1


def decode_shadow(values, known, names):
    """Never publish reset placeholders as known architectural values."""
    return {name: ((values >> (32 * index)) & MASK32) if known & (1 << index) else None
            for index, name in enumerate(names)}


def shadow_snapshot(dut, pins):
    def port(name):
        return int(getattr(dut, 'memset_' + name).value)
    if port('code_base') != pins['entry_pc'] or port('code_end') != pins['entry_pc'] + pins['code_bytes']:
        raise ValueError('fixture memset range does not match pinned ELF')
    registers = ('ra', 't0', 'a0', 'a1', 'a2', 'a3')
    result = {'source': 'continuous public-retirement fixture shadow; post-edge state',
              'registers': decode_shadow(port('registers'), port('known'), registers),
              'known_mask': port('known'), 'entry': None, 'last_inside': None}
    if port('entry_seen'):
        result['entry'] = {'cycle': port('entry_cycle'), 'retire_count': port('entry_count'),
                           'operand_phase': 'before entry instruction commits',
                           'known_mask': port('entry_known'),
                           'registers': decode_shadow(port('entry_registers'), port('entry_known'), ('ra', 'a0', 'a1', 'a2'))}
    if port('inside_seen'):
        result['last_inside'] = {'cycle': port('inside_cycle'), 'retire_count': port('inside_count'),
                                 'pc': port('inside_pc'), 'known_mask': port('inside_known'),
                                 'registers': decode_shadow(port('inside_registers'), port('inside_known'), registers)}
    return result


def next_probe_cycle(cycle, limit, period, window_cycles=0):
    """Fixed cadence plus a full pre-timeout window; no catch-up storm."""
    final_start = max(0, limit - 1 - window_cycles)
    if cycle >= final_start:
        return None
    return min((cycle // period + 1) * period, final_start)


def checked_code(filename, image_manifest):
    if not filename or not Path(filename).is_absolute():
        raise ValueError('N2L_SHELL_VMLINUX must explicitly name an absolute pinned ELF')
    path = Path(filename)
    if path.is_symlink() or not path.is_file():
        raise ValueError('missing/nonregular diagnostic ELF')
    pins = json.loads(CONFIG.read_text())
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != pins['vmlinux_sha256']:
        raise ValueError('diagnostic vmlinux hash mismatch')
    kernel = [c for c in image_manifest['components'] if c['file'] == 'Image']
    if len(kernel) != 1 or kernel[0]['sha256'] != pins['kernel_image_sha256']:
        raise ValueError('diagnostic ELF/kernel image binding mismatch')
    offset, size = pins['code_file_offset'], pins['code_bytes']
    code = data[offset:offset + size]
    if len(code) != size or hashlib.sha256(code).hexdigest() != pins['code_sha256']:
        raise ValueError('diagnostic memset code pin mismatch')
    return pins, struct.unpack('<' + 'I' * (size // 4), code)


class MemsetProbe:
    """Retain fixed-size rings and at most window_cycles+1 events per window."""
    def __init__(self, pins, words):
        self.pins = pins
        self.words = words
        self.base = pins['entry_pc']
        self.windows = deque(maxlen=pins['retained_windows'])
        self.probes = deque(maxlen=pins['retained_probes'])
        self.window_count = self.probe_count = self.sample_count = 0
        self.active = None
        self.registers = {}
        self.end_bound = None
        self.last_count = None
        self.return_seen = False

    def contains(self, pc):
        return self.base <= pc < self.base + 4 * len(self.words) and (pc - self.base) % 4 == 0

    def probe(self, cycle, count, observation):
        self.probe_count += 1
        self.probes.append({'cycle': cycle, 'retire_count': count,
                            'pc': None if observation is None else observation['pc']})

    def begin(self, cycle, reason='periodic'):
        self.window_count += 1
        self.active = {'index': self.window_count, 'start_cycle': cycle,
                       'reason': reason, 'incoming_registers': 'unknown', 'events': []}
        self.windows.append(self.active)
        self.registers = {}
        self.end_bound = self.last_count = None
        self.return_seen = False

    def observe(self, cycle, count, r):
        self.sample_count += 1
        if self.active is None or cycle - self.active['start_cycle'] > self.pins['window_cycles']:
            return False
        events = self.active['events']
        if len(events) >= self.pins['window_cycles'] + 1:
            return False
        if count == self.last_count:
            return True  # no new retirement; never count one event twice
        gap = self.last_count is not None and count != self.last_count + 1
        if gap:
            self.registers = {}
            self.end_bound = None
            self.return_seen = False
        self.last_count = count
        event = {'cycle': cycle, 'retire_count': count, 'gap_before': gap,
                 **{key: r[key] for key in ('pc', 'instruction', 'trap', 'rf_write_en', 'rf_rd', 'rf_data',
                                            'mem_valid', 'mem_write', 'mem_addr', 'mem_wdata', 'mem_byte_en')}}
        events.append(event)
        if r['trap']:
            event['attribution'] = 'trap; call continuity unknown'
            return False
        if self.return_seen:
            event['observed_return_target'] = r['pc']
            return False
        if not self.contains(r['pc']):
            event['attribution'] = 'left memset without observed return'
            return False
        index = (r['pc'] - self.base) // 4
        if r['instruction'] != self.words[index]:
            event['attribution'] = 'code mismatch; no symbol attribution'
            return False
        offset = r['pc'] - self.base
        old_pointer = self.registers.get(5)
        if offset == 0:
            self.registers = {}
            self.end_bound = None
            old_pointer = None
            event['entry_observed'] = True
            event['caller'] = None
        if r['rf_write_en'] and r['rf_rd'] != 0:
            self.registers[r['rf_rd']] = r['rf_data']
        if r['rf_write_en'] and r['rf_rd'] == 13:
            self.end_bound = r['rf_data'] if offset in (0x44, 0xfc) else None
            if self.end_bound is not None:
                event['end_bound_observed'] = self.end_bound
        if offset == 0xec and r['rf_write_en'] and r['rf_rd'] == 5:
            new = r['rf_data']
            wrapped = None if old_pointer is None else old_pointer + 128 > MASK32
            event['pointer_step'] = {'before': old_pointer, 'after': new, 'wrapped': wrapped,
                                     'matches_plus_128': None if old_pointer is None else new == ((old_pointer + 128) & MASK32),
                                     'end_bound': self.end_bound}
        if r['mem_valid'] and r['mem_write']:
            event['store'] = {'address': r['mem_addr'], 'data': r['mem_wdata'],
                              'byte_enable': r['mem_byte_en'], 'known_t0': self.registers.get(5),
                              'known_end_bound': self.end_bound}
        if r['instruction'] == 0x00008067:
            event['return_observed'] = True
            self.return_seen = True
        return True

    def report(self):
        return {'diagnostic_only': True, 'vmlinux_sha256': self.pins['vmlinux_sha256'],
                'kernel_image_sha256': self.pins['kernel_image_sha256'],
                'code_sha256': self.pins['code_sha256'], 'sampling': self.pins,
                'window_count': self.window_count, 'probe_count': self.probe_count,
                'sample_count': self.sample_count,
                'discarded_windows': max(0, self.window_count - len(self.windows)),
                'discarded_probes': max(0, self.probe_count - len(self.probes)),
                'probes': list(self.probes), 'windows': list(self.windows),
                'limits': 'Missed entries/returns, incoming registers, caller and cross-gap call identity remain unknown. Store addresses are public retirement addresses, not inferred pointer values.'}

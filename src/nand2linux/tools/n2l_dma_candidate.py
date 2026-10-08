"""Explicit, reviewed N2DMA candidate admission; no device discovery or transport.

A profile SHA is supplied externally. The native-success binding is checked
against original reports, sources and producers, never a caller's PASS label.
It proves retained byte linkage, not historical execution origin or live state.
"""
from dataclasses import dataclass, field
import argparse
import ast
import csv
import hashlib
import json
import math
import os
from pathlib import Path
import re
import stat
import threading
from types import MappingProxyType

from . import (linux_software, n2l_boot, n2l_console_binding, n2l1,
               n2l_console_dma as dma, n2l_runtime_dtb, n2l_workbench, n2l_quartus)

ROOT = Path(__file__).resolve().parents[3]
SCHEMA = 'n2l.dma-candidate.v2'
CLOCKS = {'cpu_hz': 25_000_000, 'controller_hz': 100_000_000,
          'device_hz': 100_000_000, 'device_phase_ps': -3000,
          'pixel_hz': 25_000_000, 'dac_hz': 25_000_000, 'dac_phase_ps': 20000}
UART = {'control_baud': 2_000_000, 'image_baud': 2_000_000, 'console_baud': 2_000_000}
OUT = 'stage/src/nand2linux/fpga/output_files'
ARTIFACTS = {'firmware': 'software/opensbi/fw_jump.bin', 'kernel': 'software/buildroot/Image',
             'dtb': 'runtime-dtb/nand2linux_2m.dtb', 'rootfs': 'software/buildroot/rootfs.cpio',
             'font': 'software/buildroot/font-reference.bin',
             'font_source': 'software/buildroot/font_8x16.c',
             'vmlinux': 'software/buildroot/vmlinux', 'helper': 'helper/vga_capture.elf',
             'sof': OUT+'/n2l_de2_115.sof'}
HOST_SEEDS = tuple('src/nand2linux/tools/'+name+'.py' for name in (
    'n2l_dma_candidate', 'n2l_console_dma', 'n2l_dma_codec', 'n2l_dma_transfer',
    'n2l_boot', 'n2l_console', 'n2l1', 'n2l_console_binding', 'n2l_workbench',
    'linux_software', 'n2l_runtime_dtb', 'n2l_quartus', 'n2l_console_quartus',
    'n2l_candidate_slot', 'n2l_capture_media', 'n2l_workbench_session',
    'n2l_bootstrap_receiver', 'n2l_headless', 'n2l_guest_guard')) + (
    'tools/build/rom_image.py', 'src/nand2linux/dv/platform/shell_image.py',
    'src/nand2linux/sw/vga_text/vga_capture.c',
    'src/nand2linux/sw/vga_text/text_window.h',
    'src/nand2linux/sw/include/n2l/memory_map.h',
    'src/nand2linux/cfg/platform.json', 'src/nand2linux/cfg/software.json',
    'src/nand2linux/cfg/memory_map.yaml', 'src/nand2linux/cfg/memory_map_pin.json',
    'src/nand2linux/cfg/cached/source_manifest.json', 'src/nand2linux/cfg/de2_115.json')
IGNORED_SOURCES = ('workdir/candidate357v2/capture-slot.py',
                   'workdir/candidate357v2/strict_raw_capture.py')
LIMITATIONS = ['retained native178 warnings/source dispositions; old raw warning inventory retired',
              'maintained producer cache; original GCC13.4 compiler binary unavailable',
              'no device identity, physical acceptance or board authority']
RECEIPT_KEYS = set(('schema source hardware_reference09 staging_manifest_sha256 status rc '
                   'elapsed_seconds bounded_seconds kill_after_seconds setsid_wait threads compiler_version '
                   'sof sof_sha256 warnings critical_warnings log_sha256 fit_summary_sha256 '
                   'sta_summary_sha256 executor supplemental_audit').split())


def _keys(value, keys):
    if type(value) is not dict or set(value) != set(keys):
        raise ValueError('missing/unknown candidate keys')


def _json(raw):
    def pairs(rows):
        result = {}
        for k, v in rows:
            if k in result:
                raise ValueError('duplicate JSON key')
            result[k] = v
        return result
    return json.loads(raw, object_pairs_hook=pairs,
                      parse_constant=lambda _: (_ for _ in ()).throw(ValueError('nonfinite JSON')))


def _read(path, cap=256 << 20):
    path = lexical_path(path)
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, 'rb') as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or not 0 <= info.st_size <= cap:
            raise ValueError('special/oversized candidate input')
        data = stream.read(cap+1)
    if len(data) > cap:
        raise ValueError('candidate input exceeded bound')
    return data


def lexical_path(path):
    """Inspect supplied facts before making an absolute path; never resolve links."""
    path = Path(path)
    if '..' in path.parts:
        raise ValueError('parent traversal candidate input')
    path = path.absolute()
    if any(p.is_symlink() for p in (path, *path.parents)):
        raise ValueError('symlink candidate input')
    return path


def host_sources():
    """Complete repository Python import closure, including imports inside functions.

    External libraries are outside this repository closure. The sole dynamic
    driver/parser paths are fixed separately in IGNORED_SOURCES. No caller list
    or cached PASS decides which local imports are checked.
    """
    found, pending = set(HOST_SEEDS), list(HOST_SEEDS)+list(IGNORED_SOURCES)
    def include(module):
        bits = module.split('.')
        for n in range(1, len(bits)+1):
            package = '/'.join(bits[:n])+'/__init__.py'
            if (ROOT/package).is_file() and package not in found:
                found.add(package); pending.append(package)
        for name in (module.replace('.', '/')+'.py', module.replace('.', '/')+'/__init__.py'):
            if (ROOT/name).is_file() and name not in found:
                found.add(name); pending.append(name)
    while pending:
        name = pending.pop()
        if not name.endswith('.py'):
            continue
        package = name.split('/')[:-1]
        try:
            tree = ast.parse(_read(ROOT/name), filename=name)
        except (SyntaxError, UnicodeError) as exc:
            raise ValueError('invalid operational repository source: '+name) from exc
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    include(alias.name)
            elif isinstance(node, ast.ImportFrom):
                base = package[:len(package)-node.level+1] if node.level else []
                if node.module:
                    base += node.module.split('.')
                include('.'.join(base))
                for alias in node.names:
                    if alias.name != '*':
                        include('.'.join(base+[alias.name]))
    return tuple(sorted(found))


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


def _path(root, name):
    p = Path(name)
    if not isinstance(name, str) or p.is_absolute() or not p.parts or any(x in ('.', '..') for x in p.parts):
        raise ValueError('candidate path must be confined')
    return Path(root)/p


def _entry(path):
    raw = _read(path)
    return {'bytes': len(raw), 'sha256': _sha(raw)}


def _files(root):
    root = lexical_path(root)
    if root.is_symlink() or not root.is_dir():
        raise ValueError('missing candidate binding directory')
    paths = list(root.rglob('*'))
    if len(paths) > 5000 or any(p.is_symlink() for p in paths):
        raise ValueError('candidate binding inventory invalid')
    if any(not (p.is_file() or p.is_dir()) for p in paths):
        raise ValueError('special file in candidate binding')
    return {p.relative_to(root).as_posix(): _entry(p) for p in sorted(paths) if p.is_file()}


def _source_blobs(head, files):
    if not isinstance(head, str) or not re.fullmatch('[0-9a-f]{40}', head):
        raise ValueError('exact source commit required')
    request = ''.join(f'{head}:{p}\n' for p in files).encode()
    raw = n2l_console_binding._git(ROOT, 'cat-file', '--batch', input=request)
    offset = 0
    for path, expected in files.items():
        end = raw.index(b'\n', offset)
        header = raw[offset:end].split()
        if len(header) != 3 or header[1] != b'blob':
            raise ValueError('source commit lacks '+path)
        size = int(header[2]); offset = end+1
        data = raw[offset:offset+size]; offset += size+1
        if _sha(data) != expected:
            raise ValueError('source commit hash differs: '+path)


def _native(root, profile):
    read = lambda name: _read(_path(root, name))
    receipt = _json(read('fit-receipt.json'))
    _keys(receipt, RECEIPT_KEYS)
    if (receipt['schema'] != 'n2l357.native-full-fit-receipt.v1' or
            receipt['status'] != 'full_compile_success_NOT_full_gate1' or
            type(receipt['rc']) is not int or receipt['rc'] != 0 or
            receipt['source'] != profile['hardware_source_head'] or
            receipt['setsid_wait'] is not True or type(receipt['critical_warnings']) is not int or receipt['critical_warnings'] != 0):
        raise ValueError('not the genuine bounded native-success receipt')
    elapsed, bound = receipt['elapsed_seconds'], receipt['bounded_seconds']
    if any(type(x) not in (int, float) or not math.isfinite(x) for x in (elapsed, bound)) or not 0 < elapsed < bound:
        raise ValueError('native fit duration invalid')
    for name, key in [('stage/inputs.json', 'staging_manifest_sha256'),
                      ('compile.log', 'log_sha256'), (ARTIFACTS['sof'], 'sof_sha256'),
                      (OUT+'/n2l_de2_115.fit.summary', 'fit_summary_sha256'),
                      (OUT+'/n2l_de2_115.sta.summary', 'sta_summary_sha256')]:
        if _sha(read(name)) != receipt[key]:
            raise ValueError('native receipt hash mismatch: '+name)
    log = read('compile.log').decode('latin-1')
    success = f'Quartus Prime Full Compilation was successful. 0 errors, {receipt["warnings"]} warnings'
    warnings = re.findall(r'^\s*Warning \(\d+\):', log, re.M)
    if success not in log or not log.endswith('EXIT 0\n') or 'Critical Warning' in log or len(warnings) != receipt['warnings']:
        raise ValueError('native compile log does not prove receipt')
    seconds = re.findall(r'Elapsed time: (\d+):(\d+):(\d+)', log)
    if not seconds or sum(int(x)*s for x, s in zip(seconds[-1], (3600, 60, 1))) != elapsed:
        raise ValueError('native duration does not match log')
    inputs = _json(read('stage/inputs.json'))
    n2l_console_binding.check_source_head(profile['hardware_source_head'], inputs, ROOT)
    _keys(inputs, ('files', 'profile', 'project', 'qsf', 'rom_images', 'vendor_libraries'))
    if (inputs['profile'], inputs['project'], inputs['qsf']) != (
            'cached', 'n2l_de2_115', 'src/nand2linux/fpga/n2l_de2_115.qsf'):
        raise ValueError('unrecognized native stage')
    owner = n2l_quartus.validate_cached(Path(root)/'stage/boot')
    expected = dict(owner['_files'])
    trailer = ['', '# generated by n2l_quartus.py: canonical exact ROM image selection']
    for _, (rom, mif) in owner['_rom'].items():
        expected['src/nand2linux/fpga/'+rom['mif']] = mif.encode('ascii')
        trailer.append(rom['qsf_parameter_line'])
    qsf_name = inputs['qsf']
    expected[qsf_name] = (owner['_qsf_text'].replace('@QUARTUS_MEGAFUNCTIONS@',
                         'vendor/megafunctions').rstrip('\n')+'\n'+'\n'.join(trailer)+'\n').encode()
    expected['src/nand2linux/fpga/n2l_de2_115.qpf'] = b'PROJECT_REVISION = "n2l_de2_115"\n'
    _keys(inputs['vendor_libraries'], ('altera_sld',))
    vendor = inputs['vendor_libraries']['altera_sld']
    _keys(vendor, ('source', 'staged', 'sha256', 'qsf_original_sha256'))
    if vendor['qsf_original_sha256'] != _sha(owner['_files'][qsf_name]):
        raise ValueError('QSF source origin changed')
    if vendor['staged'] != 'src/nand2linux/fpga/vendor/megafunctions/sld_hub.vhd':
        raise ValueError('unexpected vendor stage')
    expected[vendor['staged']] = read('stage/'+vendor['staged'])
    if _sha(expected[vendor['staged']]) != vendor['sha256']:
        raise ValueError('vendor source changed')
    if set(expected) != set(inputs['files']):
        raise ValueError('native source closure differs from maintained producer')
    for name, data in expected.items():
        if inputs['files'][name] != _sha(data):
            raise ValueError('staged source/producer identity differs: '+name)
        actual = read('stage/'+name)
        if name == qsf_name:
            n2l1._staged_qsf(actual.decode(), _sha(data))
        elif actual != data:
            raise ValueError('staged input changed: '+name)
    qsf = read('stage/'+inputs['qsf']).decode()
    if qsf.splitlines().count('set_parameter -name BOOT_DMA_ENABLE 1') != 1:
        raise ValueError('candidate is not fitted BOOT_DMA_ENABLE=1')
    fit_summary = read(OUT+'/n2l_de2_115.fit.summary').decode()
    n2l1.check_fit_summary(fit_summary, 'n2l_de2_115')
    if 'Device : EP4CE115F29C7' not in fit_summary:
        raise ValueError('fitted device is not DE2-115')
    n2l1.check_sta_summary(read(OUT+'/n2l_de2_115.sta.summary').decode())
    fit = read(OUT+'/n2l_de2_115.fit.rpt').decode('latin-1')
    for i, freq, phase in [(0, '25.0 MHz', '0 (0 ps)'), (1, '100.0 MHz', '0 (0 ps)'),
                           (2, '100.0 MHz', '-108 (-3000 ps)'), (3, '25.0 MHz', '0 (0 ps)'),
                           (4, '25.0 MHz', '180 (20000 ps)')]:
        rows = [x for x in fit.splitlines() if len(x.split(';')) >= 16 and
                re.search(r';\s*clock'+str(i)+r'\s*;', x)]
        if len(rows) != 1 or freq not in rows[0] or phase not in rows[0]:
            raise ValueError('actual fitted PLL clock/phase mismatch')
    # The selected ROM remains provenance even though BOOT_DMA gates the CPU.
    boot = _json(read('stage/boot/manifest.json'))
    if any(_sha(read('stage/boot/'+p)) != h for p, h in boot['outputs'].items()):
        raise ValueError('boot producer outputs changed')
    _source_blobs(profile['hardware_source_head'], boot['inputs'])
    n2l_boot.pinned_layout()
    if boot['map_sha256'] != _sha(_read(n2l_boot.MAP)):
        raise ValueError('boot map differs')
    rom = next(iter(inputs['rom_images'].values()))
    binary = read('stage/boot/boot_loader.bin')
    hexrows = read('stage/boot/n2l_boot_rom.hex').decode().splitlines()
    mif = read('stage/src/nand2linux/fpga/'+rom['mif']).decode()
    rows = re.findall(r'^\s*([0-9a-fA-F]+)\s*:\s*([0-9a-fA-F]{32});\s*$', mif, re.M)
    if (len(hexrows) != 256 or len(rows) != 256 or
            any(int(addr, 16) != i or word.lower() != hexrows[i].lower() for i, (addr, word) in enumerate(rows)) or
            b''.join(bytes.fromhex(x)[::-1] for x in hexrows) != binary+bytes(4096-len(binary))):
        raise ValueError('selected ROM packing mismatch')
    for c in '123':
        ucp = read(OUT+f'/audit357/ucp_{c}.txt').decode()
        rows = re.findall(r'; (Illegal Clocks|Unconstrained [^;]+)\s*;\s*(\d+)\s*;\s*(\d+)\s*;', ucp)
        if len(rows) != 6 or any(int(a) or int(b) for _, a, b in rows):
            raise ValueError('unconstrained/illegal candidate paths')
        for edge in ('rise', 'fall'):
            for check in ('setup', 'hold'):
                for bit in range(32):
                    read(OUT+f'/audit357/input_DRAM_DQ_{bit}_{edge}_{check}_{c}.txt')
    # All original timing files are digest-bound. No derived PASS is admitted.
    for name in ('paths.tsv', 'points.tsv', 'inventory.tsv'):
        read(OUT+'/audit357/'+name)
    def timing(name):
        return csv.DictReader(read(OUT+'/'+name).decode().splitlines(), delimiter='\t')
    dq = {}
    for row in timing('audit357/paths.tsv'):
        slack = float(row['slack'])
        if not math.isfinite(slack) or slack < 0:
            raise ValueError('negative/nonfinite original timing path')
        if re.fullmatch(r'(rise|fall)_DRAM_DQ\[\d+\]_(setup|hold)', row['category']):
            key = (row['corner'], row['category'])
            if key in dq or (row['setup_start'], row['setup_end'], row['hold_start'], row['hold_end']) != ('1','2','0','0'):
                raise ValueError('DQ path coverage/hold relaxation')
            if float(row['relationship']) != (13 if key[1].endswith('setup') else 3):
                raise ValueError('DQ actual next-beat relationship differs')
            dq[key] = row
    wanted = {(c, f'{edge}_DRAM_DQ[{b}]_{check}') for c in '123'
              for edge in ('rise','fall') for b in range(32) for check in ('setup','hold')}
    if set(dq) != wanted:
        raise ValueError('384 original DQ transitions required')
    points = {}
    for row in timing('audit357/points.tsv'):
        key = (row['corner'], row['category'])
        if key in dq:
            points.setdefault(key, {}).setdefault(row['side'], []).append(row)
    for key, row in dq.items():
        arrival = points.get(key, {}).get('arrival', [])
        if not arrival or not points[key].get('required'):
            raise ValueError('both original clock networks required')
        external = [p for p in arrival if p['type']=='iext']
        terminal = [p for p in arrival if p['name']==row['to'] and p['type'] in ('cell','utsu','uth')]
        if len(external)!=1 or len(terminal)!=1:
            raise ValueError('DQ external/terminal arc separation missing')
        ff = float(terminal[0]['incremental']); full = float(row['data_delay'])
        setup = key[1].endswith('setup'); ext = float(external[0]['incremental'])
        correction = float(row['slack'])-((13-ext-full) if setup else (ext+full-3))
        if (ext != (7 if setup else 1.7) or not 1.4 <= full-ff <= 4 or
                (setup and (ff>.250 or correction < -1.010)) or
                (not setup and (ff<.110 or correction < .190))):
            raise ValueError('measured DQ envelope/terminal/clock bound differs')
    extra = set()
    for row in timing('audit357-oe/paths.tsv'):
        key = (row['corner'], row['category'])
        if key in extra or not math.isfinite(float(row['slack'])) or float(row['slack']) < 0:
            raise ValueError('duplicate/negative/nonfinite original data/OE/reset path')
        extra.add(key)
    wanted_extra = {(c, f'{kind}_DRAM_DQ[{b}]_{check}') for c in '123'
                    for kind in ('oe','data') for b in range(32) for check in ('setup','hold')}
    wanted_extra |= {(c, f'{signal}_{check}') for c in '123'
                     for signal in ('cke_q','cs_q') for check in ('recovery','removal')}
    if extra != wanted_extra:
        raise ValueError('complete original data/OE/reset path coverage required')
    packing = {'Fast Output Register assignment': set(), 'Fast Input Register assignment': set(),
               'Fast Output Enable Register assignment': set()}
    for line in fit.splitlines():
        cells = [x.strip() for x in line.strip(';').split(';')]
        if len(cells)>7 and cells[1]=='Packed Register' and cells[3] in packing:
            pad = cells[6].split('~')[0]
            if pad in packing[cells[3]]:
                raise ValueError('duplicate fitted IOE destination')
            packing[cells[3]].add(pad)
    dqs = {f'DRAM_DQ[{i}]' for i in range(32)}
    outputs = dqs|{f'DRAM_ADDR[{i}]' for i in range(12)}|{f'DRAM_BA[{i}]' for i in range(2)}
    outputs |= {f'DRAM_DQM[{i}]' for i in range(4)}|{'DRAM_CKE','DRAM_CS_N','DRAM_CAS_N','DRAM_RAS_N','DRAM_WE_N'}
    if (packing['Fast Output Register assignment'] != outputs or
            packing['Fast Input Register assignment'] != dqs or
            packing['Fast Output Enable Register assignment'] != dqs):
        raise ValueError('actual fitted55/32/32 IOE destination coverage differs')

    if 'No constraints were ignored.' not in read(OUT+'/audit357/ignored_sdc.txt').decode():
        raise ValueError('ignored timing constraints')


def verify(profile_path, approved_sha256, root):
    raw = _read(profile_path, 2 << 20)
    if not isinstance(approved_sha256, str) or not re.fullmatch('[0-9a-f]{64}', approved_sha256) or _sha(raw) != approved_sha256:
        raise ValueError('externally reviewed exact candidate profile SHA required')
    p = _json(raw)
    _keys(p, ('schema', 'id', 'protocol', 'hardware_source_head', 'host_source_head',
              'clocks', 'software_timebase_hz', 'uart', 'layout_sha256', 'files', 'host_sources', 'ignored_sources', 'artifacts', 'limitations'))
    if (p['schema'] != SCHEMA or not isinstance(p['id'], str) or not re.fullmatch('[a-z0-9-]{1,64}', p['id']) or
            p['protocol'] != 'N2DMA-v1' or p['clocks'] != CLOCKS or
            p['software_timebase_hz'] != 12_500_000 or p['uart'] != UART):
        raise ValueError('candidate protocol/actual clock contract mismatch')
    if p['limitations'] != LIMITATIONS:
        raise ValueError('candidate evidence limitations must remain explicit')
    if p['layout_sha256'] != _sha(_read(n2l_boot.MAP)):
        raise ValueError('candidate layout changed')
    _keys(p['ignored_sources'], IGNORED_SOURCES)
    for name, entry in p['ignored_sources'].items():
        _keys(entry, ('bytes', 'sha256'))
        if _entry(ROOT/name) != entry:
            raise ValueError('candidate ignored operational source changed: '+name)
    if type(p['host_sources']) is not dict:
        raise ValueError('operational repository source manifest required')
    for name, h in p['host_sources'].items():
        source = _path(ROOT, name)
        if not isinstance(h, str) or not re.fullmatch('[0-9a-f]{64}', h) or _sha(_read(source)) != h:
            raise ValueError('candidate host source changed: '+name)
    _keys(p['host_sources'], host_sources())
    _source_blobs(p['host_source_head'], p['host_sources'])
    _keys(p['artifacts'], ARTIFACTS)
    if p['artifacts'] != ARTIFACTS:
        raise ValueError('candidate artifact paths changed')
    if type(p['files']) is not dict or not p['files']:
        raise ValueError('candidate binding file manifest required')
    for name, entry in p['files'].items():
        _path(root, name); _keys(entry, ('bytes', 'sha256'))
        if type(entry['bytes']) is not int or not 0 <= entry['bytes'] <= 256 << 20 or not re.fullmatch('[0-9a-f]{64}', entry['sha256']):
            raise ValueError('invalid candidate artifact length/hash')
    if _files(root) != p['files']:
        raise ValueError('candidate binding file/length/hash inventory changed')
    _native(root, p)
    cfg = linux_software.config()
    for kind in ('buildroot', 'opensbi'):
        linux_software.validate_cache(kind, Path(root)/'software'/kind, cfg)
    producers = _json(_read(Path(root)/'software/buildroot/manifest.json'))
    for group in ('relay_sources', 'hostd_sources'):
        for name, expected in producers[group]['sources'].items():
            if _sha(_read(ROOT/name)) != expected:
                raise ValueError('candidate runtime source changed: '+name)
    dtb = _read(Path(root)/ARTIFACTS['dtb'])
    manifest = _json(_read(Path(root)/'runtime-dtb/manifest.json'))
    _keys(manifest, ('schema','baud','dtc','outputs','sources'))
    if manifest['schema'] != 'n2l.runtime-dtb.v1':
        raise ValueError('runtime DTB producer schema differs')
    _keys(manifest['sources'], ('nand2linux.dts','nand2linux_2m.dts'))
    for name, h in manifest['sources'].items():
        if _sha(_read(n2l_runtime_dtb.PLATFORM/name)) != h:
            raise ValueError('runtime DTB source changed')
    if manifest['outputs']['nand2linux_2m.dtb'] != _sha(dtb) or manifest['baud'] != 2_000_000:
        raise ValueError('runtime DTB producer differs')
    props = n2l_runtime_dtb.dtb_properties(dtb)
    base = n2l_runtime_dtb.dtb_properties(_read(Path(root)/'runtime-dtb/baseline.dtb'))
    if (set(props) != set(base) or {k for k in props if props[k] != base[k]} != set(n2l_runtime_dtb.BAUD_PROPERTIES) or
            any(props[k] != v for k, v in n2l_runtime_dtb.BAUD_PROPERTIES.items()) or
            props['/cpus/timebase-frequency'] != (12_500_000).to_bytes(4, 'big')):
        raise ValueError('runtime baud/timebase differs')
    n2l_workbench.validate_elf(_read(Path(root)/ARTIFACTS['helper']))
    helper_source = _read(Path(root)/'helper/vga_capture.c')
    if helper_source != _read(ROOT/'src/nand2linux/sw/vga_text/vga_capture.c'):
        raise ValueError('capture helper source changed')
    font = _read(Path(root)/ARTIFACTS['font'])
    if len(font) != 4096 or len(_read(Path(root)/ARTIFACTS['rootfs'])) == 0:
        raise ValueError('font/rootfs dimensions invalid')
    return p


@dataclass(frozen=True)
class Admission:
    profile_path: str
    approved_sha256: str
    root: str
    seconds: float
    slot_path: str | None = None
    slot_sha256: str | None = None
    _used: bool = field(default=False, init=False, repr=False)
    _lock: object = field(default_factory=threading.Lock, init=False, repr=False)

    def claim(self):
        with self._lock:
            if self._used:
                raise ValueError('candidate prepared transaction already attempted; no replay')
            object.__setattr__(self, '_used', True)


def read_plan(profile_path, approved_sha256, root, *, loader_ready, seconds):
    if loader_ready is not True or type(seconds) not in (int, float) or not math.isfinite(seconds) or not 0 < seconds <= dma.WHOLE_SECONDS:
        raise ValueError('explicit loader-ready and bounded candidate seconds required')
    lexical_path(profile_path); lexical_path(root)
    p = verify(profile_path, approved_sha256, root)
    images = {k: _read(Path(root)/ARTIFACTS[k]) for k in dma.wire.ROLE_IDS}
    dma.wire.encode_manifest(images)
    layout = n2l_boot.pinned_layout()
    segments = [{'role': k, 'source': str((Path(root)/ARTIFACTS[k]).absolute()),
                 'address': layout[k]['base'], 'bytes': len(v), 'sha256': _sha(v)}
                for k, v in images.items()]
    binding = {'id': p['id'], 'profile_sha256': approved_sha256,
               'hardware_source_head': p['hardware_source_head'], 'host_source_head': p['host_source_head'],
               'sof_sha256': p['files'][ARTIFACTS['sof']]['sha256'],
               'files_sha256': _sha(json.dumps(p['files'], sort_keys=True).encode())}
    plan = {'op': 'dma-load', 'protocol': 'N2DMA-v1', 'control_baud': 2_000_000,
            'image_baud': 2_000_000, 'whole_seconds': seconds, 'external_loader_ready': True,
            'diagnostic_readback': False, 'segments': segments, 'candidate_binding': binding,
            'action': 'stored-SDRAM digest before once-only CPU release',
            'recovery': dma.RECOVERY}
    plan['confirmation'] = _sha(json.dumps(plan, sort_keys=True, separators=(',', ':')).encode())
    admission = Admission(str(Path(profile_path).absolute()), approved_sha256, str(Path(root).absolute()), seconds)
    return dma.Prepared(MappingProxyType(images),
                        MappingProxyType({k: _sha(v) for k, v in images.items()}), admission), plan


def revalidate(prepared, plan):
    a = prepared.candidate
    if not isinstance(a, Admission):
        raise ValueError('candidate admission object required')
    if a.slot_path is not None:
        from .n2l_candidate_slot import qualified_plan
        _, fresh, canonical = qualified_plan(a.slot_path, a.slot_sha256)
    else:
        fresh, canonical = read_plan(a.profile_path, a.approved_sha256, a.root, loader_ready=True, seconds=a.seconds)
    if plan != canonical or prepared.images != fresh.images or prepared.source_sha256 != fresh.source_sha256:
        raise ValueError('candidate binding/plan/prepared image changed')


def build(root, *, profile_id, hardware_source_head, host_source_head):
    if not isinstance(profile_id, str) or not re.fullmatch('[a-z0-9-]{1,64}', profile_id):
        raise ValueError('explicit candidate id required')
    if any(not isinstance(h, str) or not re.fullmatch('[0-9a-f]{40}', h) for h in (hardware_source_head, host_source_head)):
        raise ValueError('explicit fitted and host source commits required')
    p = {'schema': SCHEMA, 'id': profile_id, 'protocol': 'N2DMA-v1',
         'hardware_source_head': hardware_source_head, 'host_source_head': host_source_head,
         'clocks': dict(CLOCKS), 'software_timebase_hz': 12_500_000, 'uart': dict(UART),
         'layout_sha256': _sha(_read(n2l_boot.MAP)), 'files': _files(root),
         'host_sources': {name: _sha(_read(ROOT/name)) for name in host_sources()},
         'ignored_sources': {name: _entry(ROOT/name) for name in IGNORED_SOURCES},
         'artifacts': dict(ARTIFACTS),
         'limitations': list(LIMITATIONS)}
    # Caller writes this prospective profile, then the ordinary verifier runs.
    return p


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('operation', choices=('build', 'plan'))
    parser.add_argument('--profile', type=Path, required=True)
    parser.add_argument('--binding-root', type=Path, required=True)
    parser.add_argument('--id')
    parser.add_argument('--hardware-source-head')
    parser.add_argument('--host-source-head')
    parser.add_argument('--approved-sha256')
    parser.add_argument('--seconds', type=float)
    parser.add_argument('--loader-ready', action='store_true')
    a = parser.parse_args()
    try:
        if a.operation == 'build':
            if not all((a.id, a.hardware_source_head, a.host_source_head)) or any((a.approved_sha256, a.seconds, a.loader_ready)):
                raise ValueError('build requires id and both source heads; no plan/approval arguments')
            if a.profile.exists():
                raise ValueError('fresh no-clobber profile output required')
            p = build(a.binding_root, profile_id=a.id, hardware_source_head=a.hardware_source_head,
                      host_source_head=a.host_source_head)
            raw = (json.dumps(p, indent=2, sort_keys=True)+'\n').encode()
            # Verify a fresh temporary prospective profile; not external approval.
            a.profile.parent.mkdir(parents=True, exist_ok=True)
            with a.profile.open('xb') as stream:
                stream.write(raw)
            verify(a.profile, _sha(raw), a.binding_root)
            print(json.dumps({'profile_sha256': _sha(raw), 'meaning': 'prospective profile; external review still required'}))
        else:
            if any((a.id, a.hardware_source_head, a.host_source_head)):
                raise ValueError('plan does not accept build metadata')
            _, plan = read_plan(a.profile, a.approved_sha256, a.binding_root,
                                loader_ready=a.loader_ready, seconds=a.seconds)
            print(json.dumps(plan, indent=2))
        return 0
    except (OSError, ValueError, KeyError) as error:
        parser.exit(1, str(error)+'\n')


if __name__ == '__main__':
    main()

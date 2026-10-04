"""Explicit, small per-consumer recipes; no downstream imports or execution."""
import json
import shlex

from catalog import TOOLS


def registry_targets(root, relative='cfg/targets.json', seen=None):
    seen = set() if seen is None else seen
    path = (root / relative).resolve()
    if path in seen or not path.is_relative_to(root):
        raise ValueError('Cyclic or escaping registry')
    seen.add(path)
    data = json.loads(path.read_text())
    result = set(data['targets'])
    for child in data.get('project_registries', []):
        result.update(registry_targets(root, child, seen))
    return sorted(result)


def prepare(name, ui, root):
    from launch import input_path
    def path(title, kind='file', default='', optional=False):
        return input_path(ui, title, kind, default, optional, root)
    def output():
        return path('New output below this checkout workdir/', 'output', f'workdir/launchers/{name}-run')
    def action(*names):
        return ui.choose(f'{name}: choose action (nothing has run)', list(names))
    def confirm(argv, boundary='May create output or launch a local process'):
        ui.review(shlex.join([f'bin/{name}', *argv]))
        choice = ui.choose(boundary,
                           ['Cancel', 'Execute this exact command'])
        if choice == 'Cancel':
            from menu import Cancelled
            raise Cancelled()
        return argv

    if name == 'dashbord':
        return ['--root', str(root)]
    if name == 'n2d_control':
        return ['--port', ui.text('Optional Doom port; UI starts disconnected', optional=True)]
    if name == 'build':
        op = action('plan', 'list', 'test', 'compile')
        if op == 'list':
            return ['list']
        target = ui.choose('Target from composed registry', registry_targets(root))
        argv = [op, target]
        if op == 'plan':
            argv += ['--action', action('test', 'compile')]
        else:
            compiler = path('Installed Verilator executable', 'executable')
            argv += ['--verilator', compiler]
        return argv if op == 'plan' else confirm(argv, 'Explicit HDL build/test; no device action')
    if name == 'rtl_style':
        op = action('check', 'inventory')
        if op == 'inventory':
            return [op]
        projects = ['common', 'nand2tetris', 'nand2mario', 'nand2doom', 'nand2linux', 'nand2fabric']
        projects = [p for p in projects if (root / 'src' / p).is_dir()]
        return ['check', '--project', *ui.choose('Projects to check (Space selects)', projects, multiple=True)]
    if name == 'rtl_diagram':
        op = action('plan', 'list', 'check', 'build', 'publish')
        if op == 'list':
            return [op]
        config = json.loads((root / 'cfg/rtl_diagram.json').read_text())
        project = ui.choose('Project', list(config['projects']))
        argv = [op, project]
        if op in ('plan', 'build'):
            profiles = ui.choose('Profiles (Space selects)', list(config['projects'][project]['profiles']), multiple=True)
            for profile in profiles:
                argv += ['--profile', profile]
        if op == 'build':
            argv += ['--verilator', path('Installed Verilator executable', 'executable')]
        return confirm(argv, 'Writes generated diagrams; publish changes tracked wiki assets') if op in ('build', 'publish') else argv
    if name == 'n2l_console':
        op = action('Offline capabilities plan', 'Decode saved word file')
        return ['--plan'] if op.startswith('Offline') else ['decode', path('Saved console word file')]
    if name == 'n2l_doctor':
        op = action('diagnose', 'recover', 'agent')
        if op == 'diagnose':
            return [op]
        return confirm([op], 'Recover asks before every step through the running TUI' if op == 'recover'
                       else 'Writes a Doctor bundle and starts a Herdr crewmate')
    if name == 'n2l_workbench':
        op = action('browse', 'plan', 'build')
        if op == 'browse':
            return [op, path('HOST directory', 'directory', str(root))]
        argv = [op, path('C source'), '--sdk', path('Exact local SDK manifest'), '--output', output()]
        return confirm(argv, 'HOST compilation; owning tool fully qualifies SDK before build') if op == 'build' else argv
    if name == 'n2l_linux':
        # One canonical recipe: the tool selects it itself and refuses any --profile.
        op = action('plan', 'prepare-inputs', 'import-cache', 'build')
        destination = path('Software workspace below workdir/ (may already contain prepared inputs)',
                           'work-output', 'workdir/launchers/linux-software')
        argv = [op, '--output', destination]
        if op in ('import-cache', 'build'):
            argv += ['--kind', action('opensbi', 'buildroot')]
        if op == 'import-cache':
            argv += ['--source', path('Pinned cache directory', 'directory')]
        if op == 'prepare-inputs':
            argv += ['--offline', '--upstream-source', path('Upstream source directory', 'directory'), '--download-cache', path('Download cache directory', 'directory')]
        if op == 'build':
            argv += ['--jobs', ui.text('Build jobs', '2'), '--timeout-seconds', ui.text('Whole build timeout seconds', '7200')]
            if action('Offline build (prepared inputs required)', 'Allow upstream network for this build') == 'Offline build (prepared inputs required)':
                argv += ['--offline']
        return argv if op == 'plan' else confirm(argv, 'Explicit software preparation/build; may consume substantial time')
    if name == 'n2l_vendor':
        op = action('verify', 'stage')
        return ['verify'] if op == 'verify' else confirm(['stage', '--output', output()])
    if name == 'n2l_boot':
        # Plan-only tool: it reports the N2L1 ROM/DT preparation for a fresh output and compiles nothing.
        return ['--output', output()]
    if name == 'n2l_quartus':
        op = action('plan', 'stage', 'verify')
        if op == 'verify':
            return ['--verify', path('Staged snapshot directory', 'directory'), '--expected-manifest-sha256', ui.text('Manifest sha256 pinned at stage time')]
        argv = ['--' + op, '--boot', path('Boot artifacts directory', 'directory'), '--output', output()]
        return argv if op == 'plan' else confirm(argv, 'Stage Quartus inputs only; no Quartus/device launch')
    if name == 'n2d_play':
        # Plan only: programming, loading and controls are physical and stay explicit CLI.
        return ['--plan', '--port', ui.text('Board UART port (not opened)')]
    if name == 'n2d_uart':
        op = action('ping', 'caps', 'peek', 'load', 'reset-pc', 'poke', 'input', 'halt', 'resume')
        argv = ['--plan', op]
        if op in ('peek', 'reset-pc', 'poke'):
            argv += [ui.text('Address (integer or 0xhex)')]
        if op == 'peek':
            argv += [ui.text('Word count', '1')]
        if op == 'poke':
            argv += [ui.text('One word (integer or 0xhex)')]
        if op == 'input':
            argv += [ui.text('Set2 event 0..1023')]
        if op == 'load':
            argv += [path('Validated image manifest')]
        return argv
    if name == 'n2d_capture':
        return ['--plan', '--manifest', path('Image manifest'), '--hardware-image', path('Matching SOF (provenance only)'), '--output', output()]
    if name == 'n2d_frame_decode':
        op = action('plan', 'decode')
        argv, durations = [], []
        while True:
            argv += ['--frame', path('Frame indices'), path('Matching palette')]
            durations += [ui.text('Sampled duration milliseconds (multiple of 10)', '100')]
            if len(durations) == 16 or action('Finish frames', 'Add another frame') == 'Finish frames':
                break
        from pathlib import Path
        relative_output = str(Path(output()).relative_to(root))
        argv += ['--duration-ms', *durations, '--output', relative_output]
        return argv + ['--dry-run'] if op == 'plan' else confirm(argv, 'Offline PNG/GIF reconstruction; no device')
    if name == 'n2d_image':
        op = action('plan', 'build')
        argv = ['--output', output()]
        return argv + ['--plan'] if op == 'plan' else confirm(argv, 'Explicit RISC-V image compilation; no device')
    if name == 'n2d_doom':
        op = action('prepare', 'build')
        argv = [op, '--output', output()]
        if op == 'build':
            argv += ['--picolibc-prefix', path('Installed picolibc prefix', 'directory')]
        return confirm(argv, 'Explicit Doom preparation/build; may consume substantial time')
    if name == 'n2d_quartus':
        op = action('plan', 'compile')
        return ['--plan'] if op == 'plan' else confirm(['--quartus', path('Installed quartus_sh', 'executable')], 'Explicit native Quartus compile; no board programming')
    if name == 'n2m_cpu_sw':
        op = action('plan', 'assemble')
        argv = []
        while True:
            argv += ['--source', path('LR35902 source')]
            if action('Finish sources', 'Add source') == 'Finish sources':
                break
        argv += ['--layout', path('Version-one layout JSON'), '--entry', ui.text('Entry unit::symbol'), '--output', output()]
        return argv + ['--dry-run'] if op == 'plan' else confirm(argv, 'Local assembler output only; no device')
    raise ValueError('No guided recipe for ' + name)

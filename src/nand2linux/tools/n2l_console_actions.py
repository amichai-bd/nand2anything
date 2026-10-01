"""Finite capability inventory and shared entry guards for the Textual console.

Only this module translates UI interactions/legacy command spelling to actions.
There is deliberately no remotely callable arbitrary method/command dispatcher.
"""
from __future__ import annotations

import json
import shlex
import time
from .n2l_console_control import Action, ControlError, page

BUTTONS = {
    **{'action-' + x: 'console.' + x for x in ('connect', 'disconnect', 'recover', 'restart', 'sync')},
    'action-screen': 'console.screen', 'vga-start': 'console.screen',
    'action-return': 'console.return', 'vga-return': 'console.return',
    'action-help': 'view.help', 'action-settings': 'view.settings',
    'action-doctor': 'app.doctor', 'action-quit': 'app.quit',
    **{'files-' + x: 'files.' + x for x in ('start', 'finish', 'refresh', 'open', 'up', 'download', 'preview',
                                          'cancel', 'upload-data', 'upload', 'delete', 'copy', 'run-copy', 'run',
                                          'copy-to-host', 'copy-to-fpga', 'preview-source', 'delete-selected')},
    **{'host-' + x: 'host.' + x for x in ('send', 'compile', 'preview', 'refresh', 'open', 'up')},
    **{'build-' + x: 'build.' + x for x in ('sources', 'ready', 'select-source', 'plan', 'build', 'cancel', 'copy-to-fpga', 'run',
                                            'build-copy-run', 'browse', 'preview', 'details')},
}
# These retain the established quoting grammar, but each is separately declared,
# validated and admitted. No unknown slash/colon string can reach a domain parser.
CONSOLE_COMMANDS = ('connect', 'connect-passive', 'disconnect', 'sync', 'listen', 'readtext', 'refresh',
                    'input', 'key', 'cancel', 'status', 'help', 'warm-reset', 'console-input', 'load', 'dma-load', 'dma-probe', 'uart-qual', 'go',
                    'monitor', 'bridge-probe', 'mailbox-hello', 'window-probe', 'bridge', 'upload-program', 'run-program', 'live',
                    'workbench', 'upload-workbench', 'exec')
FILE_COMMANDS = ('upload-data', 'upload', 'list', 'inspect', 'rm', 'delete-guest', 'download', 'reserve', 'run', 'cancel-child',
                 'cleanup-child', 'cancel-file', 'rename')
NO_ARGUMENTS = {'connect', 'connect-passive', 'disconnect', 'sync', 'readtext', 'cancel', 'status', 'help',
                'bridge-probe', 'mailbox-hello', 'bridge', 'run', 'cancel-child', 'cleanup-child', 'cancel-file'}


def install(control):
    a, c, w = control.app, control.app.controller, control.app.workbench
    original = {}

    def add(name, handler, fields=None, mutate=True, button=None):
        control.actions[name] = Action(handler, fields or {}, mutate, button, name.replace('.', ' '))

    def ui(name, args):
        if control.depth:
            return None
        try:
            return control.invoke(name, args)
        except ControlError as exc:
            if exc.code != 'rejected' or not a.last_error:
                a.note_error(str(exc))
            return None

    def wrap(method, resolve):
        function = getattr(a, method)
        original[method] = function
        def guarded(*args, **kwargs):
            if control.depth or not a._mounted_ok:
                return function(*args, **kwargs)
            name, parameters = resolve(*args, **kwargs)
            control.emit('interaction', action=name if name in control.actions else 'unknown', source='tui', interaction=method)
            return ui(name, parameters)
        setattr(a, method, guarded)
        return function

    dispatch = wrap('dispatch', lambda bid: ('view.stage', {'key': bid[5:]}) if bid.startswith('chip-') else
                    ('build.run', {'arguments': a.q('#build-arguments').value}) if bid == 'build-run' else
                    ('build.build-copy-run', {'arguments': a.q('#build-arguments').value}) if bid == 'build-build-copy-run' else
                    (BUTTONS.get(bid, 'unknown'), {}))
    for bid, name in BUTTONS.items():
        if name in control.actions:
            continue
        read_actions = {'console.restart', 'host.open', 'host.up', 'host.refresh', 'host.preview',
                        'files.refresh', 'files.open', 'files.up', 'files.preview', 'files.preview-source',
                        'build.browse', 'build.preview', 'build.details', 'build.sources', 'build.ready'}
        add(name, lambda bid=bid: dispatch(bid), mutate=not name.startswith('view.') and name not in read_actions, button=bid)
    add('build.run', lambda arguments: a.offer_build_run(arguments), {'arguments': str}, button='build-run')
    add('build.build-copy-run', lambda arguments: a.offer_build_flow(arguments), {'arguments': str},
        button='build-build-copy-run')

    from .n2l_console_programs import catalog
    add('build.catalog', catalog, mutate=False)
    add('build.saved-list', a.saved_build_list, {'offset': int, 'limit': int}, mutate=False)
    add('build.saved-refresh', a.refresh_saved_builds, mutate=False)
    add('build.saved-page', a.saved_page, {'offset': int}, mutate=False)
    add('build.select-saved', lambda id: a.select_saved_build(id), {'id': str})
    def select_program(id):
        program = next((p for p in catalog() if p['id'] == id), None)
        if program is None:
            raise ControlError('invalid_arguments', 'unknown program id')
        a.select_build_source(program['path'], program)
    add('build.select-program', select_program, {'id': str})
    add('build.select-file', lambda path: a.select_build_source(path), {'path': str})
    add('build.browse-state', lambda: w.source_browser.state(), mutate=False)
    def browse(operation, value=None):
        browser = w.source_browser
        if operation == 'path': browser.navigate(value)
        elif operation == 'enter': browser.enter(value)
        elif operation == 'up': browser.navigate(browser.directory.parent)
        else: browser.page(value)
        # UI and CLI operate the same visible browser model.
        a.refresh_source_browser()
        return browser.state()
    add('build.browse-path', lambda path: browse('path', path), {'path': str}, mutate=False)
    add('build.browse-enter', lambda name: browse('enter', name), {'name': str}, mutate=False)
    add('build.browse-up', lambda: browse('up'), mutate=False)
    add('build.browse-page', lambda offset: browse('page', offset), {'offset': int}, mutate=False)

    select_item = wrap('select_item', lambda side, index: ('files.select-item', {'side': side, 'index': index}))
    add('files.select-item', lambda side, index: select_item(side, index),
        {'side': str, 'index': int}, mutate=False)
    add('files.copy-options', lambda decisions: a.copy_options(decisions), {'decisions': dict})

    def command(text):
        text = text.strip()
        if text.startswith(':'):
            name, _, arguments = text[1:].partition(' ')
            return 'files.command.' + name, {'arguments': arguments} if name not in NO_ARGUMENTS else {}
        name, _, arguments = text.partition(' ')
        if name == '/confirm':
            # Legacy digest only resolves the current TUI's exact pending token.
            pending = next((x for x in control.confirmations('tui') if x['digest'] == arguments), None)
            return 'app.confirm', {'token': pending['token'] if pending else ''}
        if name == '/doctor':
            return ('app.script-doctor', {}) if arguments.split() == ['script'] else ('app.doctor', {})
        if name == '/quit':
            return 'app.quit', {}
        if not name.startswith('/'):
            return 'console.command.exec', {'arguments': text}
        name = name[1:]
        return 'console.command.' + name, {'arguments': arguments} if name not in NO_ARGUMENTS else ({'unexpected': arguments} if arguments else {})

    wrap('submit_command', command)
    wrap('files', lambda text: command(':' + text))

    def console(name, arguments=''):
        if '\n' in arguments or '\r' in arguments or '\x00' in arguments:
            raise ControlError('invalid_arguments', 'single-line arguments required')
        if name == 'exec' and not arguments:
            raise ControlError('invalid_arguments', 'nonempty shell line required')
        if name in ('connect', 'disconnect'):
            from .n2l_console_tui import bridge_actions
            enabled, reason = bridge_actions(c)[name]
            if not enabled:
                raise ControlError('unavailable', reason)
        if name in ('connect', 'connect-passive') and a.needs_connect_dialog():
            a.open_connect_dialog('/' + name)
            return
        if name in ('input', 'key') and c.model.status.mode in ('live', 'bridge'):
            raise ControlError('unavailable', 'use input.send for active live input')
        c.command(arguments if name == 'exec' else '/' + name + (' ' + arguments if arguments else ''))

    for name in CONSOLE_COMMANDS:
        add('console.command.' + name, lambda arguments='', name=name: console(name, arguments),
            {} if name in NO_ARGUMENTS else {'arguments': str}, mutate=name not in ('status', 'help'))

    def files(name, arguments=''):
        if '\n' in arguments or '\r' in arguments or '\x00' in arguments:
            raise ControlError('invalid_arguments', 'single-line arguments required')
        text = name + (' ' + arguments if arguments else '')
        if name in ('run', 'rm', 'delete-guest'):
            # Bind the literal command and exact Session/remote, never a row later.
            control.add_confirmation(control.actor, 'files.command.' + name, {'arguments': arguments},
                                     lambda: a.guest_command(text), 'Run reserved child' if name == 'run' else 'Delete exact guest file')
        else:
            a.guest_command(text)

    for name in FILE_COMMANDS:
        add('files.command.' + name, lambda arguments='', name=name: files(name, arguments),
            {} if name in NO_ARGUMENTS else {'arguments': str})

    for method, name in (
        ('start_screen', 'console.screen'), ('action_start_screen', 'console.screen'),
        ('action_return_shell', 'console.return'), ('start_files_mode', 'files.start'),
        ('finish_files_mode', 'files.finish'), ('action_help', 'view.help'),
        ('action_settings', 'view.settings'), ('action_doctor', 'app.doctor'), ('run_doctor', 'app.doctor'),
        ('run_script_doctor', 'app.script-doctor'),
        ('action_quit_app', 'app.quit'), ('action_sync', 'console.sync')):
        wrap(method, lambda name=name: (name, {}))
    add('app.script-doctor', lambda: original['run_script_doctor']())

    wrap('action_bridge', lambda action: ('console.' + action, {}))
    wrap('files_button', lambda name: ('files.' + name, {}))
    for method, name, key in (('action_tab', 'view.tab', 'pane'), ('action_section', 'view.section', 'name'),
                               ('open_stage', 'view.stage', 'key'), ('action_stage', 'view.stage', 'key')):
        function = wrap(method, lambda value, name=name, key=key: (name, {key: value}))
        if name not in control.actions:
            choices = {'view.tab': ('terminal', 'linux', 'vga', 'host', 'build', 'files'),
                       'view.section': ('fs', 'host', 'drop', 'elf'),
                       'view.stage': tuple(__import__('src.nand2linux.tools.n2l_console_pipeline', fromlist=['ORDER']).ORDER)}[name]
            def navigate(function=function, choices=choices, **args):
                value = next(iter(args.values()))
                if value not in choices:
                    raise ControlError('invalid_arguments', 'unknown view')
                function(value)
            add(name, navigate, {key: str}, mutate=False)

    pipeline = wrap('pipeline_action', lambda action: ('pipeline.' + action, {}))
    wrap('quartus_action', lambda action: ('pipeline.' + action, {}))
    monitor = wrap('start_monitor', lambda: ('pipeline.monitor', {}))
    for name in ('connect', 'disconnect', 'recover', 'sync', 'screen', 'monitor', 'return', 'settings',
                 'files', 'build', 'detect', 'synth', 'program', 'verify-sdk'):
        add('pipeline.' + name, lambda name=name: pipeline(name), mutate=name not in ('settings', 'files', 'build'))

    for method, name in (('enter_keyboard', 'input.enter'), ('exit_keyboard', 'input.leave'),
                         ('action_interrupt', 'input.interrupt'), ('action_live_exit', 'console.stop'),
                         ('close_preview', 'view.preview-close')):
        function = wrap(method, lambda name=name: (name, {}))
        add(name, function, mutate=name not in ('input.leave', 'view.preview-close'))

    put = wrap('live_put', lambda data: ('input.send', {'hex': data.hex()}))
    def send(hex):
        try:
            data = bytes.fromhex(hex)
        except ValueError:
            raise ControlError('invalid_arguments', 'hex must encode bytes')
        if not data or len(data) > 2048:
            raise ControlError('invalid_arguments', 'input must contain 1..2048 bytes')
        if not a.live_routing():
            raise ControlError('unavailable', 'live input is not active')
        if a._keyboard_run is not None:
            raise ControlError('busy', 'a confirmed keyboard command is awaiting its input receipt')
        put(data)
    add('input.send', send, {'hex': str})

    settings_done = wrap('settings_done', lambda data, connect, first=False, command='/connect':
                         (('app.quit', {}) if first else ('view.close', {})) if data is None else
                         ('settings.save', {'data': data, 'connect': connect, 'passive': command == '/connect-passive'}))
    def settings(data, connect, passive):
        from . import n2l_console_setup as setup
        if c.busy or c.session is not None:
            raise ControlError('busy', 'disconnect before changing settings')
        validated = setup.validate(data)
        settings_done(validated, connect, command='/connect-passive' if passive else '/connect')
    add('settings.save', settings, {'data': dict, 'connect': bool, 'passive': bool})
    add('settings.get', a.current_settings, mutate=False)
    add('view.close', lambda: a.pop_screen() if a.screen is not a.base else None, mutate=False)

    def select(area, index):
        if area not in ('host', 'files') or index < 0:
            raise ControlError('invalid_arguments', 'area host/files and nonnegative index required')
        length = len(w.entries) if area == 'host' else len(a._files_rows)
        if index >= length:
            raise ControlError('invalid_arguments', 'selection out of bounds')
        a.q('#' + area + '-table').move_cursor(row=index)
        if area == 'host':
            w.cursor = index
    add('view.select', select, {'area': str, 'index': int}, mutate=False)

    def field(name, value):
        if name not in ('fs-path', 'files-name', 'files-copydir'):
            raise ControlError('invalid_arguments', 'unknown editable field')
        a.q('#' + name).value = value
    add('view.field', field, {'name': str, 'value': str}, mutate=False)

    def preview(mode, delta):
        if mode not in ('text', 'hex') or abs(delta) > 100000:
            raise ControlError('invalid_arguments', 'invalid preview mode or scroll')
        if w.preview is None:
            raise ControlError('unavailable', 'no preview open')
        w.preview.mode = mode
        w.preview.top = min(w.preview.last, max(0, w.preview.top + delta))
    add('view.preview', preview, {'mode': str, 'delta': int}, mutate=False)
    def preview_edge(where):
        if where not in ('top', 'bottom'):
            raise ControlError('invalid_arguments', 'where must be top or bottom')
        if w.preview is None:
            raise ControlError('unavailable', 'no preview open')
        w.preview.top = 0 if where == 'top' else w.preview.last
    add('view.preview-edge', preview_edge, {'where': str}, mutate=False)
    add('view.preview-state', lambda: None if w.preview is None else {'mode': w.preview.mode, 'top': w.preview.top,
        'lines': w.preview.lines(30, 100)}, mutate=False)
    def host_select(operation):
        table = a.q('#host-table')
        w.cursor = table.cursor_row
        w.tab = 'HOST'
        if operation == 'enter':
            a._build_copy_receipt = None
        w.action(operation)
    add('host.select-source', lambda: host_select('enter'))
    add('host.select-data', lambda: host_select('data'))

    def follow(mode):
        if mode not in ('auto', 'on', 'off'):
            raise ControlError('invalid_arguments', 'follow must be auto/on/off')
        control.follow = mode
        if mode == 'on':
            a.action_tab(control.follow_target)
    add('view.follow', follow, {'mode': str}, mutate=False)
    add('view.activity', a.show_activity, mutate=False)
    add('host.entries', lambda offset, limit: page([{'name': e.name, 'kind': e.kind, 'size': e.size} for e in w.entries], offset, limit), {'offset': int, 'limit': int}, mutate=False)
    add('files.entries', lambda offset, limit: page(a._files_rows, offset, limit), {'offset': int, 'limit': int}, mutate=False)
    add('view.transcript', lambda: {'lines': page(c.model.output[-100:], budget=16000), 'messages': page(c.model.log[-100:], budget=12000)}, mutate=False)
    def transcript_page(kind, offset, limit):
        if kind not in ('lines', 'messages'):
            raise ControlError('invalid_arguments', 'transcript kind must be lines or messages')
        values, budget = (c.model.output, 16000) if kind == 'lines' else (c.model.log, 12000)
        return page(values[-100:], offset, limit, budget=budget)
    add('view.transcript-page', transcript_page, {'kind': str, 'offset': int, 'limit': int}, mutate=False)
    add('build.inspect', a.build_info, mutate=False)
    add('pipeline.inspect', lambda: a.chips, mutate=False)
    add('view.vga', lambda: {'rows': list(c.model.rows), 'sample_state': c.model.sample_state, 'provenance': c.model.text_provenance}, mutate=False)
    add('app.release-control', lambda: control.take('tui'))
    add('app.confirm', lambda token: control.confirm(token, control.actor), {'token': str})
    def cancel(job):
        item = control.jobs.get(job)
        guided = a._guided is not None and a._guided.get('_control_job') == job
        if not item or (item['state'] not in ('running', 'cancelling') and
                        not (guided and item['state'] == 'awaiting_confirmation')):
            raise ControlError('not_found', 'no active job')
        delivering = (a._guided is not None and a._guided['kind'] == 'run' and
                      a._guided['stage'] in ('starting program', 'restoring VGA'))
        if ((item['action'] == 'build.run' and (a._guided is None or delivering)) or
                (item['action'] == 'build.build-copy-run' and delivering)):
            raise ControlError('unavailable', 'a keyboard command may be partly delivered; inspect its receipt and FPGA shell')
        if a._guided is not None and a._guided.get('_control_job') == job:
            item['state'] = 'cancelling'
            flag = control.tracker.background.get(item['_handles'].get('background'))
            if flag:
                flag.set()
            # The guided continuation cancels its file under the original job
            # context, then consumes acknowledgement and checked Files closure.
            return
        resources = {domain for domain, identifier in item['_operations']}
        resources |= {'controller'} if 'console' in resources else set()
        if 'background' in resources:
            flag = control.tracker.background.get(item['_handles'].get('background'))
            if flag:
                flag.set()
        if 'step' in resources:
            step = item['_handles'].get('step')
            if step is not None and not step.done:
                step.cancel.set()
        if 'file' in resources and w.remote is item['_handles'].get('file') and w.remote:
            w.remote.cancel_file()
        if 'child' in resources and w.remote is item['_handles'].get('child') and w.remote:
            w.remote.child_action('cleanup' if w.remote.child_state == w.remote.c.State.RUNNING else 'cancel')
        if 'host' in resources and w.operation_id == item['_handles'].get('host'):
            w.cancelled.set()
        if 'controller' in resources and c.operation_id == item['_handles'].get('console'):
            if a.live_session():
                a.action_return_shell()
            else:
                c.cancel()
        item['state'] = 'cancelling'
        control.emit('job', job=job, action=item['action'], state='cancelling', source=control.source())
    add('app.cancel-job', cancel, {'job': str})
    for name in ('build.cancel', 'files.cancel', 'console.command.cancel'):
        legacy = control.actions[name].handler
        def cancel_current(legacy=legacy):
            if a._flow is not None:
                return cancel(a._flow['_control_job'])
            if a._guided is not None:
                return cancel(a._guided['_control_job'])
            return legacy()
        control.actions[name].handler = cancel_current

    add('app.reject-confirmation', lambda token: control.reject(token, control.actor), {'token': str})
    from .n2l_console_jobs import JobTracker
    control.tracker = JobTracker(control)
    return original


def availability_snapshot(control):
    """One immutable admission read for a batch of capability/button projections."""
    a, c, w = control.app, control.app.controller, control.app.workbench
    s, r = c.model.status, w.remote
    idle = not c.busy and not c.closing
    file_busy = r is None or r.file_open or r.file_steps is not None or r.file_pending is not None or r.file_fault or not r.controls.file_ready
    child_busy = r is None or r.child_steps is not None or r.child_pending is not None or r.child_fault
    interactive = r is not None and getattr(r.controls, 'interactive', True)
    selected = a.selected_file() if a._mounted_ok else None
    entry = a.host_entry() if a._mounted_ok else None
    is_file = entry is not None and entry.kind == 'file'
    predicates = {
        'console.sync': idle and s.connection == 'connected' and s.health == 'ok' and s.mode not in ('live', 'bridge', 'monitor') and not c.live_blocked and not getattr(c.session, 'passive_only', False),
        'console.screen': a.can_start_screen(), 'console.return': a.live_session(),
        'console.stop': a.live_session(), 'files.start': a.can_start_files(),
        'files.finish': a._files_mode is not None and a._files_mode['stage'] == 'active' and a._copy is None and a._delete is None,
        'files.copy-to-fpga': a.workspace.active == 'host' and bool(a.workspace.selected()) and
                              a._copy is None and a._delete is None and
                              ((r is not None and not file_busy) or a.can_start_files()),
        'files.copy-to-host': a.workspace.active == 'fpga' and bool(a.workspace.selected()) and
                              a._copy is None and a._delete is None and not file_busy and
                              a._files_mode is not None and a._files_mode.get('stage') == 'active',
        'files.preview-source': len(a.workspace.selected()) == 1 and a._copy is None and
                                ((a.workspace.active == 'host' and not w.busy) or
                                 (a.workspace.active == 'fpga' and not file_busy and
                                  a._files_mode is not None and a._files_mode.get('stage') == 'active')),
        'files.delete-selected': bool(a.workspace.selected()) and a._copy is None and a._delete is None and
                                 (a.workspace.active == 'host' or (not file_busy and a._files_mode is not None and
                                  a._files_mode.get('stage') == 'active')),
        'host.open': entry is not None and entry.kind == 'directory' and not w.busy,
        'host.up': w.browser.directory != w.browser.root and not w.busy,
        'build.select-source': a.workspace.active == 'host' and len(a.workspace.selected()) == 1 and
                               a.workspace.selected()[0].endswith('.c') and not w.busy and a._copy is None,
        'host.send': not w.busy and a._send is None and is_file,
        'host.compile': not w.busy and a._send is None and is_file and entry.name.endswith('.c') and bool(w.manifest),
        'host.preview': not w.busy and is_file, 'host.refresh': not w.busy,
        'host.select-source': not w.busy and is_file, 'host.select-data': not w.busy and is_file,
        'build.plan': not w.saved_pending and not w.busy and bool(w.selected_source) and a._copy is None,
        'build.build': not w.saved_pending and not w.busy and bool(w.selected_source) and bool(w.manifest) and a._copy is None,
        'build.select-program': not w.saved_pending and not w.busy and a._copy is None,
        'build.saved-refresh': not w.busy and not w.saved_pending,
        'build.select-saved': not w.busy and not w.saved_pending and a._copy is None,
        'build.sources': not w.busy and not w.saved_pending and a._copy is None,
        'build.ready': not w.busy and not w.saved_pending and a._copy is None,
        'build.select-file': not w.saved_pending and not w.busy and a._copy is None,
        'build.browse': not w.busy and not w.saved_pending,
        'build.preview': not w.busy and bool(w.selected_source),
        'build.details': True,
        'build.cancel': a._flow is not None or a._guided is not None or w.busy or w.saved_pending,
        'build.copy-to-fpga': not w.saved_pending and w.result is not None and
                              w.result.get('status') == 'validated' and a.guided_available(),
        'build.run': not w.saved_pending and a.build_run_ready(),
        'build.build-copy-run': not w.saved_pending and not w.busy and bool(w.selected_source) and
                                bool(w.manifest) and a._copy is None and a.guided_available(),
        'files.refresh': not file_busy, 'files.open': not file_busy, 'files.up': not file_busy,
        'files.download': not file_busy and bool(selected), 'files.delete': not file_busy and bool(selected),
        'files.upload': not file_busy and w.result is not None,
        'files.upload-data': not file_busy and w.browser.selected_data is not None,
        'files.copy': interactive and not child_busy and bool(selected), 'files.run-copy': interactive and not child_busy and bool(selected),
        'files.run': interactive and not child_busy and r is not None and r.child_state == r.c.State.RESERVED,
        'files.cancel': a._copy is not None or a._delete is not None or
                        (r is not None and (r.file_open or r.file_pending is not None)),
        'files.preview': r is not None and r.download is not None and not w.busy,
        'pipeline.monitor': a.can_run_monitor(),
        'pipeline.detect': a.step is None, 'pipeline.synth': a.step is None,
        'pipeline.program': a.step is None and s.connection in ('disconnected', 'closed') and bool((a._sof or {}).get('path')),
        'pipeline.verify-sdk': a.step is None and bool(w.manifest),
        'input.enter': a.live_routing(),
        'input.interrupt': a.live_routing() or not a.live_session(),
        'input.send': a.live_routing(),
    }
    from .n2l_console_tui import bridge_actions
    return {'predicates': predicates, 'bridges': bridge_actions(c), 'idle': idle,
            'connected': c.session is not None, 'file_busy': file_busy, 'child_busy': child_busy,
            'interactive': interactive, 'file_available': r is not None and not r.file_fault}


def availability(control, name, facts=None):
    """Application predicates; no widget enabled state grants admission."""
    facts = facts if facts is not None else availability_snapshot(control)
    predicates, idle = facts['predicates'], facts['idle']
    short = name.removeprefix('console.command.') if name.startswith('console.command.') else name.removeprefix('console.')
    if name.startswith('pipeline.') and name.split('.')[1] in ('connect', 'disconnect', 'recover', 'sync', 'screen', 'return'):
        return availability(control, 'console.' + name.split('.')[1], facts)
    build_mutations = ('build.copy-to-fpga', 'build.run', 'build.build', 'build.build-copy-run',
                       'build.select-program', 'build.select-file', 'build.select-saved')
    if control.app._flow is not None and name in build_mutations + ('build.plan', 'build.select-source', 'build.sources', 'build.ready'):
        return False, 'Build+Copy+Run in progress'
    if control.app._guided is not None and (name.startswith(('console.', 'files.', 'input.', 'host.send', 'host.compile', 'pipeline.monitor', 'pipeline.program')) or
            name in build_mutations):
        if name not in ('files.cancel', 'files.copy-options', 'input.leave', 'console.command.cancel'):
            return False, 'Copy/Run handoff in progress'
    if short in ('connect', 'disconnect', 'recover', 'restart') and name.startswith('console.'):
        return facts['bridges'][short]
    if name.startswith('build.browse-') and name != 'build.browse-state':
        w = control.app.workbench
        return not w.busy and not w.saved_pending and control.app._copy is None, 'finish the current Build action first'
    if name == 'build.cancel' and control.app._guided is not None:
        state = control.app._guided
        if state['kind'] == 'run' and state['stage'] in ('starting program', 'restoring VGA'):
            return False, 'Run delivery has started; inspect its receipt and FPGA screen'
    if name in ('input.enter', 'input.send', 'input.interrupt') and not predicates.get(name):
        controls = control.app.controller.live_controls
        if control.app.controller.model.status.mode == 'bridge':
            return False, getattr(controls, 'input_reason', '') or 'JTAG input is not active'
        if name == 'input.enter':
            return False, ('keyboard mode needs a running mirror with a Linux program' if control.app.live_session()
                           else 'keyboard mode needs a running mirror: press Start first')
        return False, 'live input is not active'
    if name in predicates:
        reasons = {'console.screen': 'Start screen: connect and sync first (Connect & sync)',
                   'pipeline.monitor': 'Monitor runs before Linux; connect first and keep the console idle',
                   'build.build': 'Select a C source and configure SDK; finish the current job',
                   'build.copy-to-fpga': 'Select a validated executable; needs connected healthy Linux, VGA or idle mailbox Files',
                   'build.run': 'Needs the verified copy on this connection and available Linux, VGA or idle mailbox Files',
                   'build.build-copy-run': 'Select a C source and configure SDK; needs connected healthy Linux, VGA or idle mailbox Files'}
        return bool(predicates[name]), reasons.get(name, 'required resource or selection is unavailable')
    if name.startswith('console.command.'):
        if short == 'bridge':
            c = control.app.controller
            return bool(idle and c.session is not None and not c.live_blocked and c.session.can_bridge()), 'bridge requires checked Linux or current confirmed Run with verified hardware bridge'
        if short == 'sync':
            return availability(control, 'console.sync', facts)
        if short in ('status', 'help', 'cancel'):
            return True, ''
        if short in ('console-input', 'load', 'dma-load', 'dma-probe', 'go', 'monitor', 'warm-reset', 'upload-program', 'run-program', 'live', 'workbench', 'upload-workbench'):
            return idle, 'console worker is busy'
        if short == 'connect-passive':
            return idle and not facts['connected'], 'disconnect before passive connect'
        return idle and facts['connected'], 'connected idle console required'
    if name.startswith('files.command.'):
        command = name.rsplit('.', 1)[1]
        if command in ('run', 'reserve') and not facts['interactive']:
            return False, 'interactive child commands require explicit relay backend'
        if command in ('run', 'reserve', 'cancel-child', 'cleanup-child'):
            return not facts['child_busy'], 'child channel unavailable'
        if command in ('cancel-file', 'rename'):
            return facts['file_available'], 'file channel unavailable'
        return not facts['file_busy'], 'file channel busy or unavailable'
    return True, ''

# Public schemas explain the retained, per-operation quoting grammar. They are
# introspection data, never executable templates or an eval/exec escape hatch.
CONSOLE_USAGE = {
    'connect': 'No arguments; explicit configured transport open',
    'connect-passive': 'No arguments; explicit read-only transport open',
    'disconnect': 'No arguments; existing safe disconnect rules',
    'sync': 'No arguments; verify the Linux prompt', 'listen': 'SECONDS (0,60], passive bounded observation',
    'readtext': 'No arguments; sample with the configured helper', 'refresh': 'COUNT integer 1..30',
    'input': 'ASCII LINE; appends newline, invalidates verified shell mode', 'key': 'HEX encoded input bytes',
    'cancel': 'No arguments; cooperatively cancel the console worker',
    'status': 'No arguments; inspect status', 'help': 'No arguments; inspect supported commands',
    'warm-reset': 'DEPLOYMENT_JSON APPROVED_SHA256 HELPER_ELF; creates a confirmation preview',
    'console-input': 'legacy|persistent-v1; must match the deployed console contract',
    'load': '[PROFILE SHA] BINDING FIRMWARE KERNEL DTB ROOTFS BAUD LOADER_READY; creates a plan',
    'dma-load': 'FW SHA KERNEL SHA DTB SHA LOADER_READY [READBACK]; creates a hardware DMA plan',
    'dma-probe': 'BAD_CRC_RETRY|WRONG_DIGEST FW SHA KERNEL SHA DTB SHA LOADER_READY [READBACK]; creates a bounded DMA diagnostic plan',
    'uart-qual': '/tmp/NAME/uart_qual SHA256 rx|tx|duplex COUNT SEED; one checked direct Linux ttyS0 byte job',
    'go': '[PROFILE SHA] BINDING FIRMWARE KERNEL DTB ROOTFS BAUD LOADER_READY; creates a plan',
    'monitor': 'PROFILE SHA BINDING MONITOR_BIN BAUD LOADER_READY; creates a plan',
    'bridge-probe': 'No arguments; explicit bounded bridge presence probe',
    'mailbox-hello': 'No arguments; one checked mailbox HELLO/SEQ and bridge release; no Files OPEN or retry',
    'window-probe': 'OFFSET BYTES SEED; idle shared-window save, seeded WRITE_BURST/READ_BURST, verified restore and release; no replay',
    'bridge': 'No arguments; start hardware bridge on the existing connection',
    'upload-program': 'ELF SHA GUEST; creates an upload-only plan',
    'run-program': 'ELF SHA GUEST [ARG ...]; creates an execution plan',
    'live': 'ELF SHA GUEST; creates a foreground relay plan',
    'workbench': 'ELF SHA GUEST; creates a new capability-matched Files session plan',
    'upload-workbench': 'ELF SHA GUEST; creates a bounded workbench upload-only plan',
    'exec': 'One printable ASCII Linux shell line, maximum 2048 characters; existing checked guest-shell operation',
}
FILE_USAGE = {
    'upload-data': 'PATH [0600]; reread and verify the selected data snapshot, no execution',
    'upload': 'PATH [0700]; reread and verify the validated build artifact, no execution',
    'list': '[DIR]; bounded guest directory listing',
    'inspect': 'GUEST; inspect one canonical guest path without following links',
    'rm': '/host/NAME; exact delete confirmation',
    'delete-guest': 'GUEST; exact reviewed regular-file delete through the guest worker',
    'download': 'GUEST LOCAL [OFFSET LENGTH]; bounded verified no-replace local download',
    'reserve': 'JSON object with argv:string[] and cwd:string; reserve without execution',
    'run': 'No arguments; exact reserved-child execution confirmation',
    'cancel-child': 'No arguments; cancel an unlaunched reservation',
    'cleanup-child': 'No arguments; explicit running child-family cleanup',
    'cancel-file': 'No arguments; cooperative file cancellation',
    'rename': 'New basename after a no-replace publication conflict',
}
ARGUMENT_ENUMS = {
    ('view.tab', 'pane'): ['terminal', 'linux', 'vga', 'host', 'build', 'files'],
    ('view.section', 'name'): ['fs', 'host', 'drop', 'elf'],
    ('view.select', 'area'): ['host', 'files'],
    ('view.field', 'name'): ['fs-path', 'files-name', 'files-copydir'],
    ('view.follow', 'mode'): ['auto', 'on', 'off'],
    ('view.preview', 'mode'): ['text', 'hex'],
    ('view.preview-edge', 'where'): ['top', 'bottom'],
    ('view.transcript-page', 'kind'): ['lines', 'messages'],
}


def describe(name):
    if name.startswith('console.command.'):
        return CONSOLE_USAGE[name.rsplit('.', 1)[1]]
    if name.startswith('files.command.'):
        return FILE_USAGE[name.rsplit('.', 1)[1]]
    return {
        'console.restart': 'Reset presentation only; no connection, process, device or FPGA restart',
        'view.field': 'Edit a presentation field; executing an action captures the value before any asynchronous work',
        'view.select': 'Select a row for later explicit actions; never replaces already admitted inputs',
        'view.vga': 'Actual current 30 display rows, sample state and provenance, not a generated preview',
        'view.transcript': 'Last 100 checked output lines and application messages; separate from redacted action audit',
        'view.transcript-page': 'Bounded page of the last 100 checked output lines or application messages; offsets refer to the current retained window',
        'view.preview-state': 'Bounded local preview lines and scroll/mode state',
        'build.build': 'Fresh plan and compile selected source in one cancellable job; never Copy or Run',
        'build.plan': 'Legacy inert planning only; prepares a one-use plan without compiling',
        'build.select-file': 'Select an explicit regular .c file with no symlinks; invalidate old plan/artifact/copy',
        'build.select-program': 'Select a repository catalog id and recommended arguments',
        'build.saved-list': 'Read cached saved entries with offset/limit; refresh starts bounded background validation',
        'build.saved-refresh': 'Discover and validate saved builds off-thread; inspect job and then saved-list',
        'build.select-saved': 'Validate a saved id off-thread and select atomically; never restore guest Run receipts',
        'build.inspect': 'Selected source, validated artifact receipt, bounded diagnostics and build message',
        'build.copy-to-fpga': 'Confirm pause/check/copy/close/restore for the exact validated ELF; collision decisions remain separate; no Run',
        'build.run': 'Confirm pause/check/Run/restore with exact quoted arguments; directly after its Copy reuses the receipt (no Sync or rehash); report command sent, check and restoration, never program exit',
        'build.build-copy-run': 'One confirmation chains the ordinary Build, Copy and Run steps, restoring VGA once after Run; stops at the first failed phase and reports per-phase status',
        'pipeline.inspect': 'Current chip states, actions, evidence provenance and reasons',
        'settings.save': 'Validate and save exact settings; requires disconnected idle controller; optional explicit connect',
        'input.send': '1..2048 hex-encoded bytes to the active JTAG keyboard queue (explicit legacy relay uses its own terminal protocol)',
        'app.cancel-job': 'Request safe cancellation of the identified active job; completion waits for domain acknowledgement',
        'app.reject-confirmation': 'Discard the exact owned preview without executing its effect',
        'app.script-doctor': 'Start the in-TUI Script Doctor (or show the running one); its board questions are TUI dialogs only',
    }.get(name, name.replace('.', ' ').replace('-', ' ') + '; same handler and admission as the TUI')


def inventory(control):
    result = control.capabilities('tui')
    for name, value in result.items():
        value.pop('available'); value.pop('reason')
        value['ui'] = [bid for bid, action in BUTTONS.items() if action == name]
        if name.startswith('console.command.'):
            value['ui'].append('command: /' + name.rsplit('.', 1)[1] if not name.endswith('.exec') else 'command: checked guest shell line')
        elif name.startswith('files.command.'):
            value['ui'].append('command: :' + name.rsplit('.', 1)[1])
        elif name.startswith('pipeline.'):
            value['ui'].append('stage dialog: ' + name.split('.')[1])
    return result

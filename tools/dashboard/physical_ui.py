"""Explicit physical launch approval, using the existing campaign runner view."""
import asyncio
import json
import shlex

from rich.text import Text
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Button, DataTable, Input, Static

from durations import duration
from run_client import clean_output
from run_ui import CampaignRuns, RunPreview


def display(value):
    return clean_output(str(value))


class _PhysicalSubmit:
    """Route the existing explicit-confirmation handler to physical admission."""
    def __init__(self, backend):
        self.backend = backend

    def submit(self, preview, *, request_id):
        if preview.get('kind') != 'physical':
            raise ValueError('physical approval requires a physical plan')
        return self.backend.physical_submit(preview, request_id=request_id)


class PhysicalPreview(RunPreview):
    def __init__(self, backend, preview):
        if preview.get('kind') != 'physical':
            raise ValueError('backend did not return a physical plan')
        super().__init__(_PhysicalSubmit(backend), preview)

    def compose(self):
        p = self.preview
        physical = p.get('physical_plan', p)
        with Vertical():
            with VerticalScroll(id='run-preview-body'):
                yield Static('REVIEW PHYSICAL ACTIONS — explicit launch approval required', markup=False)
                yield Static(display(p.get('approval_note') or
                    'Approval covers only this ordered plan and these device/input identities. Changes require a new confirmation.'), markup=False)
                yield Static(display(f"Checkout: {p['root']}\nRevision: {p.get('revision', 'unknown')} · dirty: {p.get('dirty', 'unknown')}"), markup=False)
                yield Static('Disruptive / irreversible effects: ' + display(
                    json.dumps(p.get('effects', [a.get('effects', []) for a in physical.get('actions', [])]))), markup=False)
                for field in ('device', 'resources', 'ownership', 'images', 'tools', 'inputs'):
                    yield Static(field.title() + ': ' + display(json.dumps(physical.get(field, 'unavailable'), sort_keys=True)), markup=False)
                for job in p['jobs']:
                    yield Static(display('\n' + job['id'] + '\n' + shlex.join(job['argv']) +
                        '\nDeadline: ' + duration(job['timeout']) +
                        '\nMissing prerequisites: ' + (', '.join(job.get('missing_prerequisites', [])) or 'none reported')), markup=False)
                for action in physical.get('actions', []):
                    yield Static(display(action['id'] + '\n' + shlex.join(action.get('argv', [])) +
                        '\nDeadline: ' + duration(action.get('timeout')) +
                        '\nCancellation: ' + action['safe_cancel'] +
                        ' · effects: ' + ', '.join(action.get('effects', []))), markup=False)
                yield Static('Cancellation waits for an adapter safe boundary or finishes the active operation. A deadline does not prove safe device state. No later action is silently retried.', markup=False)
            yield Static('', id='run-preview-error', markup=False)
            with Horizontal(id='run-preview-controls'):
                yield Button('Approve physical actions', id='campaign-start', variant='warning')
                yield Button('Back', id='campaign-back')


class PhysicalActions(ModalScreen):
    BINDINGS = [('escape', 'dismiss', 'Back')]
    DEFAULT_CSS = '''
    PhysicalActions { align: center middle; background: #080f20 90%; }
    PhysicalActions > Vertical { width: 96%; height: 94%; border: round #67e8f9; background: #101b32; }
    #physical-heading { height: 2; }
    #physical-actions { height: 1fr; min-height: 4; }
    #physical-description { height: 4; }
    #physical-description Static { height: auto; }
    #physical-binding-label { height: 1; }
    #physical-message { height: auto; max-height: 2; color: #fda4af; }
    #physical-controls { height: 3; }
    #physical-controls Button { width: 1fr; }
    '''

    def __init__(self, backend, *, demo=False):
        super().__init__()
        self.backend, self.demo = backend, demo
        self.actions = {}
        self.selected = None
        self.generation = 0
        self.busy = False

    def compose(self):
        with Vertical():
            yield Static('PHYSICAL ACTIONS · separate launch approval\nOpening this list does not access a device.', id='physical-heading', markup=False)
            yield DataTable(id='physical-actions', cursor_type='row', zebra_stripes=True)
            with VerticalScroll(id='physical-description'):
                yield Static('Select an action to see its availability and effects.', id='physical-details', markup=False)
            yield Static('Local binding file (device, image and ownership configuration)', id='physical-binding-label', markup=False)
            yield Input(placeholder='Path to local binding JSON…', id='physical-binding')
            yield Static('', id='physical-message', markup=False)
            with Horizontal(id='physical-controls'):
                yield Button('Preview action', id='physical-preview', disabled=True)
                yield Button('Back', id='physical-back')

    def on_mount(self):
        table = self.query_one('#physical-actions', DataTable)
        for name, width in (('Action', 16), ('Owner', 10), ('Availability / reason', 20),
                            ('Effects', 20), ('Cancellation', 15)):
            table.add_column(name, width=width)
        if self.demo:
            self.query_one('#physical-message', Static).update('Physical actions are disabled in the synthetic demo.')
            return
        self.run_worker(self.load_actions())

    async def load_actions(self):
        try:
            actions = await asyncio.to_thread(self.backend.physical_actions)
            if not self.is_mounted:
                return
            self.actions = {action['id']: action for action in actions}
            table = self.query_one('#physical-actions', DataTable)
            for action in actions:
                values = (action.get('name', action['id']), action['owner'],
                          'Available' if action['available'] else action.get('reason') or 'Unavailable',
                          ', '.join(action.get('effects', [])), action['safe_cancel'])
                table.add_row(*(Text(display(value), no_wrap=True, overflow='ellipsis') for value in values), key=action['id'])
            if not actions:
                self.query_one('#physical-message', Static).update('No registered physical actions are available.')
        except Exception as error:
            if self.is_mounted:
                self.query_one('#physical-message', Static).update(display(error))

    def select_action(self, key):
        self.selected = key
        self.generation += 1
        action = self.actions.get(key, {})
        self.query_one('#physical-details', Static).update(display(
            action.get('name', key) + '\nOwner: ' + action.get('owner', 'unknown') +
            '\nAvailability: ' + ('Available for preview' if action.get('available') else action.get('reason') or 'Unavailable') +
            '\nEffects: ' + ', '.join(action.get('effects', [])) +
            '\nCancellation: ' + action.get('safe_cancel', 'unknown')))
        self.update_preview_button()

    def on_data_table_row_highlighted(self, event):
        event.stop()
        self.select_action(str(event.row_key.value))

    def on_data_table_row_selected(self, event):
        event.stop()
        self.select_action(str(event.row_key.value))

    def on_input_changed(self, event):
        event.stop()
        self.generation += 1
        self.update_preview_button()

    def update_preview_button(self):
        allowed = (not self.demo and not self.busy and self.actions.get(self.selected, {}).get('available')
                   and self.query_one('#physical-binding', Input).value.strip())
        self.query_one('#physical-preview', Button).disabled = not bool(allowed)

    async def on_button_pressed(self, event):
        event.stop()
        if event.button.id == 'physical-back':
            self.dismiss(None)
            return
        if event.button.id != 'physical-preview' or self.busy or self.demo:
            return
        action = self.actions.get(self.selected, {})
        path = self.query_one('#physical-binding', Input).value.strip()
        if not action.get('available') or not path:
            return
        generation, identity = self.generation, self.selected
        self.busy = True
        self.update_preview_button()
        try:
            preview = await asyncio.to_thread(self.backend.physical_preview, identity, path)
            if self.is_mounted and generation == self.generation:
                self.app.push_screen(PhysicalPreview(self.backend, preview), self.launched)
        except Exception as error:
            if self.is_mounted:
                self.query_one('#physical-message', Static).update(display(error))
        finally:
            self.busy = False
            if self.is_mounted:
                self.update_preview_button()

    def launched(self, identity):
        if identity and self.is_mounted:
            self.app.push_screen(CampaignRuns(self.backend, identity))

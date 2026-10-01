"""Explicit-preview campaign controls and selected-job-only live output."""
import asyncio
import json
import shlex
import uuid

from rich.text import Text
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Button, DataTable, Input, RichLog, Static

from durations import duration
from run_client import clean_output


class JobDetails(ModalScreen):
    BINDINGS = [('escape', 'dismiss', 'Close')]
    DEFAULT_CSS = '''
    JobDetails { align: center middle; background: #080f20 90%; }
    JobDetails > VerticalScroll { width: 95%; height: 90%; border: round #67e8f9; padding: 1; background: #101b32; }
    JobDetails Static { height: auto; }
    '''

    def __init__(self, job):
        super().__init__()
        self.job = job

    def compose(self):
        with VerticalScroll():
            yield Static('JOB DETAILS — Esc returns to live overview', markup=False)
            yield Static(clean_output(json.dumps(self.job, indent=2, default=str)), markup=False)
            yield Button('Close', id='job-details-close')

    def on_button_pressed(self, event):
        event.stop()
        self.dismiss(None)


class RunPreview(ModalScreen):
    BINDINGS = [('escape', 'dismiss', 'Back')]
    DEFAULT_CSS = '''
    RunPreview { align: center middle; background: #080f20 90%; }
    RunPreview > Vertical { width: 96%; height: 94%; border: round #67e8f9; background: #101b32; }
    #run-preview-body { height: 1fr; padding: 0 1; }
    #run-preview-body Static { height: auto; }
    #run-preview-controls { height: 3; }
    #run-preview-error { height: auto; max-height: 3; color: #fda4af; }
    '''

    def __init__(self, backend, preview, *, campaign_id=None):
        super().__init__()
        self.backend, self.preview, self.campaign_id = backend, preview, campaign_id
        self.request_id = uuid.uuid4().hex
        self.busy = False

    def compose(self):
        p = self.preview
        with Vertical():
            with VerticalScroll(id='run-preview-body'):
                yield Static('REVIEW CAMPAIGN — no job starts before Start', markup=False)
                yield Static(f"LIVE WORKING TREE: {p['root']}\nRevision: {p.get('revision', 'unknown')} · dirty: {p.get('dirty', 'unknown')}\nConcurrent edits may affect results; this is not a frozen snapshot.", markup=False)
                yield Static('Selection: ' + json.dumps(p.get('selection', {})), markup=False)
                yield Static('Resources: up to 4 jobs / 8 CPU workers / 1 heavy synthesis job', markup=False)
                yield Static('Cost (estimates, not guarantees): ' + json.dumps(p.get('cost', {})), markup=False)
                yield Static('Interpreter: ' + str(p.get('python', p.get('interpreter', 'see argv'))), markup=False)
                for job in p['jobs']:
                    yield Static('\n' + job['id'] + '\n' + shlex.join(job['argv']) +
                                 f"\nTimeout: {duration(job['timeout'])} · typical: {duration(job.get('typical_seconds'))} · workers: {job['workers']} · heavy: {job['heavy']}" +
                                 '\nDependencies: ' + ', '.join(job.get('dependencies', [])) +
                                 '\nStages: ' + str(job.get('stages', 'unavailable')) +
                                 '\nMissing prerequisites: ' + (', '.join(job.get('missing_prerequisites', [])) or 'none reported'), markup=False)
            yield Static('', id='run-preview-error', markup=False)
            with Horizontal(id='run-preview-controls'):
                yield Button('Confirm changed plan' if self.campaign_id else 'Start', id='campaign-start', variant='success')
                yield Button('Back', id='campaign-back')

    async def on_button_pressed(self, event):
        event.stop()
        if event.button.id == 'campaign-back':
            self.dismiss(None)
        elif event.button.id == 'campaign-start' and not self.busy:
            self.busy = True
            event.button.disabled = True
            try:
                if self.campaign_id:
                    await asyncio.to_thread(self.backend.reapprove, self.campaign_id, self.preview)
                    identity = self.campaign_id
                else:
                    identity = await asyncio.to_thread(self.backend.submit, self.preview, request_id=self.request_id)
                self.dismiss(identity)
            except Exception as error:
                self.query_one('#run-preview-error', Static).update(f'Not started: {error}')
                self.busy = False
                event.button.disabled = False


class CampaignRuns(ModalScreen):
    """Overview stays primary; Escape only closes this view, never cancels work."""
    BINDINGS = [('escape', 'dismiss', 'Close view'), ('space', 'expand_job', 'Expand stages')]
    DEFAULT_CSS = '''
    CampaignRuns { background: #080f20; }
    #campaign-heading { height: 2; color: #67e8f9; }
    #campaign-list { height: 5; margin-top: 0; }
    #campaign-jobs { height: 1fr; min-height: 3; margin-top: 0; }
    #campaign-controls { height: 3; }
    #campaign-controls Button { min-width: 9; width: 1fr; padding: 0; }
    #campaign-message { height: auto; max-height: 2; color: #fda4af; }
    #campaign-output { height: 35%; min-height: 5; border-top: solid #34456b; }
    #campaign-output.maximized { height: 1fr; }
    #campaign-log-controls { height: 3; }
    #campaign-log-controls Button { min-width: 7; padding: 0; }
    #campaign-log-search { width: 1fr; }
    #campaign-log { height: 1fr; }
    #campaign-log-label { height: 1; }
    '''

    def __init__(self, backend, campaign_id=None):
        super().__init__()
        self.backend, self.selected_campaign = backend, campaign_id
        self.selected_job = None
        self.expanded = set()
        self.detail = None
        self.polling = False
        self.controlling = False
        self.log_offset = 0
        self.log_state = None
        self.log_text = ''
        self.follow = True
        self.log_maximized = False
        self.selection_generation = 0

    def compose(self):
        yield Static('RUNS · closing this view/dashboard does not stop jobs', id='campaign-heading', markup=False)
        yield DataTable(id='campaign-list', cursor_type='row')
        yield DataTable(id='campaign-jobs', cursor_type='row', zebra_stripes=True)
        with Horizontal(id='campaign-controls'):
            yield Button('Drain', id='campaign-drain', tooltip='Stop after active jobs finish; no new starts')
            yield Button('Cancel now', id='campaign-cancel', variant='error')
            yield Button('Retry', id='campaign-retry', tooltip='Preview a new campaign for failed jobs')
            yield Button('Review', id='campaign-reapprove', tooltip='Review changed queued plan before confirming')
            yield Button('Stages', id='campaign-expand')
            yield Button('Close', id='campaign-close')
        yield Static('', id='campaign-message', markup=False)
        with Vertical(id='campaign-output'):
            yield Static('Select a job to inspect its separate live log', id='campaign-log-label', markup=False)
            with Horizontal(id='campaign-log-controls'):
                yield Button('Follow: on', id='campaign-follow')
                yield Button('Maximize', id='campaign-maximize')
                yield Button('Copy', id='campaign-copy')
                yield Button('Details', id='campaign-job-details')
                yield Input(placeholder='Search retained log tail…', id='campaign-log-search')
            yield RichLog(id='campaign-log', wrap=True, markup=False, highlight=False, max_lines=2000, auto_scroll=True)

    def on_mount(self):
        self.query_one('#campaign-list', DataTable).add_columns('Campaign', 'State', 'Result', 'Completed')
        jobs = self.query_one('#campaign-jobs', DataTable)
        for name, width in [('Job / stage', 26), ('Status', 12), ('Stage', 10), ('Elapsed', 8), ('Typical', 8)]:
            jobs.add_column(name, width=width)
        self.set_interval(.5, self.refresh_runs)
        self.run_worker(self.refresh_runs())

    async def refresh_runs(self):
        if self.polling or not self.is_mounted:
            return
        self.polling = True
        generation = self.selection_generation
        try:
            campaigns = await asyncio.to_thread(self.backend.list_campaigns)
            if not self.is_mounted or generation != self.selection_generation:
                return
            if not self.selected_campaign and campaigns:
                self.selected_campaign = campaigns[0]['id']
            table = self.query_one('#campaign-list', DataTable)
            cursor = str(table.coordinate_to_cell_key(table.cursor_coordinate).row_key.value) if table.row_count else self.selected_campaign
            table.clear()
            for c in campaigns:
                table.add_row(c['id'][:12], c['status'], c.get('result') or '—',
                              f"{c.get('completed', 0)}/{c.get('total', '?')}", key=c['id'])
            if cursor in [c['id'] for c in campaigns]:
                table.move_cursor(row=[c['id'] for c in campaigns].index(cursor))
            if not self.selected_campaign:
                return
            detail = await asyncio.to_thread(self.backend.detail, self.selected_campaign)
            if not self.is_mounted or generation != self.selection_generation:
                return
            self.detail = detail
            self.render_detail()
            if self.selected_job and (self.follow or self.log_offset == 0):
                chunk = await asyncio.to_thread(self.backend.log, self.selected_campaign, self.selected_job, self.log_offset, 65536, state=self.log_state)
                if not self.is_mounted or generation != self.selection_generation:
                    return
                if chunk.get('available'):
                    self.log_offset = chunk['next_offset']
                    self.log_state = chunk.get('state')
                    text = clean_output(chunk.get('text', ''))
                    self.log_text = (self.log_text + text)[-262144:]
                    if text:
                        self.render_log()
                else:
                    self.query_one('#campaign-log-label', Static).update(self.selected_job + ' · log not available yet or removed')
        except Exception as error:
            if self.is_mounted:
                self.query_one('#campaign-message', Static).update(f'Run view unavailable: {error}')
        finally:
            self.polling = False

    def render_detail(self):
        d = self.detail
        self.query_one('#campaign-heading', Static).update(
            f"{d['status']} · {d.get('completed', 0)}/{d.get('total', '?')} complete · {d.get('active', 0)} running · {d.get('failures', 0)} failed · {duration(d.get('elapsed'))}\nLIVE WORKING TREE · Close disconnects view only")
        table = self.query_one('#campaign-jobs', DataTable)
        cursor = str(table.coordinate_to_cell_key(table.cursor_coordinate).row_key.value) if table.row_count else self.selected_job
        table.clear()
        keys = []
        for job in d.get('jobs', []):
            key = job['id']
            keys.append(key)
            table.add_row(Text(('▾ ' if key in self.expanded else '▸ ') + key.rsplit('/', 1)[-1], no_wrap=True, overflow='ellipsis'),
                          Text(job['status'], no_wrap=True, overflow='ellipsis'),
                          Text(job.get('stage') or 'unavailable', no_wrap=True, overflow='ellipsis'), duration(job.get('elapsed')),
                          duration(job.get('typical_seconds')), key=key)
            if key in self.expanded:
                for i, stage in enumerate(job.get('stages', [])):
                    if not isinstance(stage, dict):
                        stage = {'name': str(stage), 'status': 'unavailable'}
                    child = key + '\x1f' + str(i)
                    keys.append(child)
                    table.add_row('  ' + stage.get('name', 'stage'), stage.get('status', stage.get('result', 'unavailable')),
                                  '', duration(stage.get('elapsed', stage.get('duration'))), '—', key=child)
        if cursor in keys:
            table.move_cursor(row=keys.index(cursor))
        terminal = d['status'] in ('COMPLETED', 'CANCELLED', 'INTERRUPTED', 'FAILED')
        for name in ('campaign-drain', 'campaign-cancel'):
            self.query_one('#' + name, Button).disabled = terminal or self.controlling
        self.query_one('#campaign-reapprove', Button).disabled = d['status'] != 'PAUSED' or self.controlling
        self.query_one('#campaign-retry', Button).disabled = not terminal or self.controlling
        if d.get('recording_error'):
            self.query_one('#campaign-message', Static).update(str(d['recording_error']))
        elif (d.get('report') or {}).get('reason'):
            self.query_one('#campaign-message', Static).update(str(d['report']['reason']))

    def render_log(self):
        log = self.query_one('#campaign-log', RichLog)
        log.clear()
        needle = self.query_one('#campaign-log-search', Input).value
        text = self.log_text
        if needle:
            text = '\n'.join(line for line in text.splitlines() if needle.casefold() in line.casefold())
        log.write(Text(text))
        self.query_one('#campaign-log-label', Static).update(
            f'{self.selected_job} · bounded 256 KiB / 2000-line display; full log retained by runner' + (' · SEARCH FILTER' if needle else ''))

    def on_input_changed(self, event):
        event.stop()
        self.render_log()

    def on_data_table_row_selected(self, event):
        event.stop()
        key = str(event.row_key.value)
        self.selection_generation += 1
        if event.data_table.id == 'campaign-list':
            self.selected_campaign = key
            self.selected_job = None
            self.clear_campaign_detail()
        else:
            self.selected_job = key.split('\x1f')[0]
        self.log_offset, self.log_text = 0, ''
        self.log_state = None
        self.query_one('#campaign-log', RichLog).clear()
        self.query_one('#campaign-log-label', Static).update(
            self.selected_job or 'Select a job to inspect its separate live log')
        self.run_worker(self.refresh_runs())

    def clear_campaign_detail(self):
        self.detail = None
        self.expanded.clear()
        self.query_one('#campaign-jobs', DataTable).clear()
        self.query_one('#campaign-heading', Static).update('Loading selected campaign…')

    def action_expand_job(self):
        if not self.detail:
            return
        table = self.query_one('#campaign-jobs', DataTable)
        if table.row_count:
            key = str(table.coordinate_to_cell_key(table.cursor_coordinate).row_key.value).split('\x1f')[0]
            self.expanded.symmetric_difference_update({key})
            self.render_detail()

    async def on_button_pressed(self, event):
        event.stop()
        action = event.button.id
        if action == 'campaign-close':
            self.dismiss(None)
            return
        if action == 'campaign-expand':
            self.action_expand_job()
        elif action == 'campaign-follow':
            self.follow = not self.follow
            event.button.label = 'Follow: on' if self.follow else 'Follow: paused'
        elif action == 'campaign-maximize':
            self.log_maximized = not self.log_maximized
            for name in ('campaign-list', 'campaign-jobs'):
                self.query_one('#' + name).display = not self.log_maximized
            self.query_one('#campaign-output').set_class(self.log_maximized, 'maximized')
            event.button.label = 'Restore' if self.log_maximized else 'Maximize'
        elif action == 'campaign-copy':
            self.app.copy_to_clipboard(self.log_text)
            self.query_one('#campaign-message', Static).update('Copy requested (terminal clipboard support required); full log path is retained with the job.')
        elif action == 'campaign-job-details':
            job = next((j for j in (self.detail or {}).get('jobs', []) if j['id'] == self.selected_job), None)
            if job:
                self.app.push_screen(JobDetails(job))
            else:
                self.query_one('#campaign-message', Static).update('Select a job first.')
        elif self.selected_campaign and not self.controlling:
            self.controlling = True
            try:
                if action in ('campaign-drain', 'campaign-cancel'):
                    await asyncio.to_thread(self.backend.control, self.selected_campaign,
                                            'stop_after' if action == 'campaign-drain' else 'cancel')
                elif action in ('campaign-retry', 'campaign-reapprove'):
                    campaign, generation = self.selected_campaign, self.selection_generation
                    preview = await asyncio.to_thread(self.backend.retry_preview if action == 'campaign-retry' else self.backend.refresh,
                                                      campaign)
                    if not self.is_mounted or generation != self.selection_generation:
                        return
                    self.app.push_screen(RunPreview(self.backend, preview,
                        campaign_id=campaign if action == 'campaign-reapprove' else None), self.launched)
            except Exception as error:
                self.query_one('#campaign-message', Static).update(str(error))
            finally:
                self.controlling = False

    def launched(self, identity):
        if identity:
            self.selection_generation += 1
            self.selected_campaign = identity
            self.selected_job = None
            self.log_offset, self.log_text = 0, ''
            self.log_state = None
            self.clear_campaign_detail()
            self.query_one('#campaign-log', RichLog).clear()
            self.query_one('#campaign-log-label', Static).update(
                'Select a job to inspect its separate live log')

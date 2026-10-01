"""HW report browser and explicit extraction controls."""
import asyncio
import json
from pathlib import Path
import threading
import time
import re
from rich.text import Text
from textual import work
from textual.containers import Horizontal, HorizontalScroll, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Button, Checkbox, DataTable, Input, LoadingIndicator, Select, Static, Tree
from hw_data import HWStore, VIEWS, discover, parse_reports, select_rows, stage_files
from hw_extract import Extraction, preview


class HWDetail(ModalScreen):
    BINDINGS = [('escape', 'dismiss', 'Close')]

    def __init__(self, text):
        super().__init__()
        self.text = text

    def compose(self):
        with VerticalScroll(id='detail'):
            yield Static(self.text, markup=False)
            yield Button('Close', id='hw-close')

    def on_button_pressed(self, event):
        self.dismiss()


class HWLogs(HWDetail):
    def __init__(self,output):
        super().__init__('Waiting for report log bytes…')
        self.output = Path(output)

    def on_mount(self):
        self.update_log()
        self.set_interval(.5,self.update_log)

    def update_log(self):
        text = 'Extraction logs (last 128 KiB per stream)\n' + str(self.output) + '\n'
        for name in ('tool.log','extract.log'):
            path = self.output / name
            if path.exists():
                with path.open('rb') as f:
                    f.seek(max(0,path.stat().st_size-128*1024))
                    text += f.read().decode(errors='replace')
        text = re.sub(r'\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07]*(?:\x07|\x1b\\))', '', text)
        text = ''.join(c for c in text if c in '\n\t' or ord(c) >= 32)
        self.query_one(Static).update(text)


class HWFolder(ModalScreen):
    BINDINGS = [('escape', 'dismiss', 'Back')]

    def compose(self):
        with Vertical(id='detail'):
            yield Input(placeholder='Absolute report or staged-project folder', id='hw-folder-input')
            yield Button('Add folder', id='hw-folder-add')

    def on_button_pressed(self, event):
        path = Path(self.query_one(Input).value).expanduser()
        if path.is_dir():
            self.dismiss(str(path.resolve()))
        else:
            self.notify('Folder unavailable', severity='error')


class HWPreview(ModalScreen):
    BINDINGS = [('escape', 'dismiss', 'Back')]

    def __init__(self, plan):
        super().__init__()
        self.plan = plan

    def compose(self):
        with VerticalScroll(id='detail'):
            yield Static('EXTRACT REPORTS — existing compiled database only\n' + json.dumps(self.plan, indent=2), markup=False)
            with Horizontal():
                yield Button('Start', id='hw-start', variant='primary')
                yield Button('Back', id='hw-back')

    def on_button_pressed(self, event):
        self.dismiss(event.button.id == 'hw-start')


class HWView(Vertical):
    DEFAULT_CSS = '''
    HWView { height: 1fr; }
    HWView .hw-controls { height: 3; }
    HWView Select { width: 1fr; }
    HWView Button { min-width: 9; }
    #hw-tools { height: 3; }
    #hw-filters { height: 15; display: none; }
    HWView.compact #hw-filters { height: 6; }
    HWView.compact #hw-summary { height: 1; max-height: 1; }
    HWView.compact #hw-progress { height: 1; }
    HWView.filters-open #hw-summary { display: none; }
    HWView.filters-open #hw-details { display: none; }
    #hw-filters.visible { display: block; }
    #hw-summary { height: auto; max-height: 5; overflow-y: auto; }
    #hw-progress { height: 2; }
    #hw-loading { width: 10; height: 1; display: none; }
    #hw-status { width: 1fr; height: 1fr; }
    #hw-body { height: 1fr; min-height: 3; }
    #hw-tree { width: 30%; display: none; }
    #hw-table { width: 1fr; height: 1fr; }
    #hw-details { height: 10; border-top: solid $accent; }
    #hw-detail-text { height: auto; }

    '''

    def __init__(self, root, demo=False, store=None):
        super().__init__(id='hw-view')
        self.root, self.demo = Path(root), demo
        self.store = store or HWStore(root, Path(root) / "workdir/dashboard/hw-demo" if demo else None)
        self.prefs = {} if demo else self.store.preferences()
        self.runs, self.run, self.data, self.rows = [], None, {}, []
        self.sort, self.reverse = '', False
        self.subtree = self.prefs.get('subtree','')
        self.selected = {}
        self.collecting = False
        self.loading_run = None
        self.updating = False
        self.extraction = None
        self.thread = None
        self.status = 'HW · Enter or Refresh to discover local reports. No automatic Quartus.'

    def compose(self):
        with Horizontal(classes='hw-controls'):
            yield Select([], prompt='Project', id='hw-project')
            yield Select([], prompt='Build (newest first)', id='hw-build')
            yield Select([], prompt='Stage', id='hw-stage')
            yield Select([(v, v) for v in VIEWS], value='Summary', allow_blank=False, id='hw-view-select')
        with HorizontalScroll(id='hw-tools'):
            for name, label in [('refresh','Refresh'), ('add','Add folder'), ('filters','Filters'), ('extract','Extract Reports'), ('cancel','Cancel'), ('csv','CSV'), ('json','JSON'), ('expand','Expand'), ('rams','Show RAMs'), ('paths','Show Paths'), ('clear','Clear subtree'), ('logs','Logs')]:
                yield Button(label, id='hw-' + name)
        yield Static('', id='hw-summary', markup=False)
        with VerticalScroll(id='hw-filters'):
            with Horizontal(classes='hw-controls'):
                yield Input(placeholder='Search any recorded field', id='filter-hw')
                yield Select([('No preset',''), ('Most M9Ks','M9Ks'), ('Most logic','logic'), ('Worst slack','slack')], value='', allow_blank=False, id='hw-preset')
            with Horizontal(classes='hw-controls'):
                for name in ('check','corner','launch','latch'):
                    yield Select([('All ' + name, '')], value='', allow_blank=False, id='hw-' + name)
            with Horizontal(classes='hw-controls'):
                yield Select([('Numeric column','')], value='', allow_blank=False, id='hw-column')
                yield Input(placeholder='Minimum', id='hw-min')
                yield Input(placeholder='Maximum', id='hw-max')
                yield Select([(v.title(),v) for v in ('either','incoming','outgoing','internal')], value='either', allow_blank=False, id='hw-direction')
            with Horizontal(classes='hw-controls'):
                yield Select([('Sort column','')], value='', allow_blank=False, id='hw-sort')
                yield Select([('Ascending',False), ('Descending',True)], value=False, allow_blank=False, id='hw-order')
                yield Select([('All row types','')], value='', allow_blank=False, id='hw-kind')
                yield Checkbox('Violations only', id='hw-violations')
            with Horizontal(classes='hw-controls'):
                yield Select([('All run statuses','')] + [(x,x) for x in ('successful','failed','incomplete')], value='', allow_blank=False, id='hw-run-status')
                yield Input(placeholder='Run from YYYY-MM-DD', id='hw-date-from')
                yield Input(placeholder='Run to YYYY-MM-DD', id='hw-date-to')
        with Horizontal(id='hw-progress'):
            yield LoadingIndicator(id='hw-loading')
            yield Static(self.status, id='hw-status', markup=False)
        with Horizontal(id='hw-body'):
            yield Tree('Hierarchy (inclusive; never sum parents)', id='hw-tree')
            yield DataTable(id='hw-table', cursor_type='row', zebra_stripes=True)
        with VerticalScroll(id='hw-details'):
            yield Static('Select a row for full fields and delay steps. Expand opens a scrollable detail.', id='hw-detail-text', markup=False)

    def on_resize(self,event):
        self.set_class(event.size.height < 25,'compact')
        # Share spare rows with details while keeping a usable table on short terminals.
        self.query_one('#hw-details').styles.height = max(4, min(16, (event.size.height - 9) // 3))

    def on_mount(self):
        self.set_interval(.5, self.progress)
        self.query_one('#hw-cancel', Button).disabled = True
        self.query_one('#hw-extract', Button).disabled = self.demo
        with self.prevent(Select.Changed, Input.Changed):
            for name in ('from','to'):
                self.query_one('#hw-date-' + name,Input).value = self.prefs.get('date-' + name,'')
            self.query_one('#hw-run-status',Select).value = self.prefs.get('run-status','')

    def load_demo(self):
        self.data = {v:[] for v in VIEWS}
        self.data.update(stage='sta', evidence='DEMO — synthetic fitted/timing reports', resources={
            'Total logic elements':dict(used=12000,available=49760), 'M9Ks':dict(used=64,available=182)},
            global_verdict='Synthetic examples; no hardware acceptance', timing_summary=dict(tns=-.25))
        self.data['Hierarchy'] = [dict(hierarchy='demo|cache',logic=4000,**{'logic own':200,'M9Ks':32}),dict(hierarchy='demo|video',logic=2000,M9Ks=16)]
        self.data['RAMs'] = [dict(hierarchy='cache|data',M9Ks=32,bits=131072,width=32,depth=4096,mode='dual port',clock='clk25')]
        self.data['Timing'] = [dict(kind='sample path',slack=-.25,check='setup',corner='slow_85',**{'from':'cache|q','to':'video|d','launch clock':'clk25','latch clock':'clk25','detail':'Synthetic full path: RAM Q 0.1 ns; route 1.2 ns; register D 0.2 ns'}),dict(kind='clock summary',slack=.118,clock='clk25',check='hold',corner='fast_0',TNS=0)]
        self.data['Settings'] = [dict(setting='Device',value='MAX 10 (demo)'),dict(setting='Clock',value='25 MHz (demo)')]
        self.data['Diagnostics'] = [dict(severity='warning',message='Synthetic unconstrained endpoint example')]
        self.data['Summary'] = [dict(metric='Status',value='Synthetic example')]
        self.runs = [dict(id='demo',project='demo',build='Synthetic run',stages=['sta'],modified=1,date='2026-09-25 12:00 UTC',status='successful',revision='demo — no revision')]
        with self.prevent(Select.Changed):
            self.options('project',[('Demo','demo')])
        self.choose_project()
        self.status = 'DEMO · deterministic offline examples; extraction disabled'
        self.progress()

    def persist(self):
        if not self.demo:
            self.store.save_preferences(self.prefs)

    def value(self, id):
        return self.query_one('#hw-' + id, Select).value

    def options(self, id, values, value=None):
        widget = self.query_one('#hw-' + id, Select)
        widget.set_options(values)
        candidates = [v for _, v in values]
        widget.value = value if value in candidates else candidates[0] if candidates else Select.BLANK

    @work(group='hw-discovery')
    async def refresh_reports(self):
        if self.collecting:
            return
        if self.demo:
            self.load_demo()
            return
        self.collecting = True
        self.status = 'Loading hardware runs and saved reports…'
        self.progress()
        try:
            runs = await asyncio.to_thread(discover, self.root, self.prefs.get('folders', []))
            snapshots = await asyncio.to_thread(self.store.snapshots)
            known = {r['id'] for r in runs}
            for snap in snapshots:
                existing = next((r for r in runs if r['id'] == snap['run']['id']), None)
                if existing and snap['run']['identity'] == existing['identity']:
                    existing['stages'] = [s for s in ('map','fit','sta') if s in set(existing['stages']) | {snap['data']['stage']}]
                if snap['run']['id'] not in known:
                    runs.append(dict(snap['run'], missing=True))
                    known.add(snap['run']['id'])
            self.runs = sorted(runs, key=lambda r: r['modified'], reverse=True)
            with self.prevent(Select.Changed, Input.Changed, Checkbox.Changed):
                projects = list(dict.fromkeys(r['project'] for r in self.runs))
                self.options('project', [(p,p) for p in projects], self.prefs.get('project'))
            worker = self.choose_project()
            await worker.wait()
            self.status = f'{len(self.runs)} runs · newest first · ' + self.status
        except Exception as exc:
            self.status = 'Refresh failed; previous data retained: ' + str(exc)
        finally:
            self.collecting = False
            self.progress()

    def choose_project(self):
        with self.prevent(Select.Changed, Input.Changed, Checkbox.Changed):
            runs = [r for r in self.runs if r['project'] == self.value('project')]
            status = self.value('run-status')
            self.prefs['run-status'] = status
            start, end = (self.query_one('#hw-date-' + n, Input).value for n in ('from','to'))
            self.prefs.update({'date-from':start, 'date-to':end})
            runs = [r for r in runs if (not status or r.get('status') == status) and (not start or r.get('date','')[:10] >= start) and (not end or r.get('date','')[:10] <= end)]
            self.options('build', [(r.get('date','date unavailable') + ' · ' + r.get('status','incomplete') + ' · ' + r['build'] + (' [original missing]' if r.get('missing') else ''), r['id']) for r in runs])
        return self.choose_build()

    def choose_build(self):
        self.run = next((r for r in self.runs if r['id'] == self.value('build')), None)
        with self.prevent(Select.Changed, Input.Changed, Checkbox.Changed):
            stages = self.run['stages'] if self.run else []
            self.options('stage', [(s,s) for s in reversed(stages)])
            self.query_one('#hw-view-select', Select).value = 'Summary'
        return self.load_run()

    @work(exclusive=True, group='hw-parse')
    async def load_run(self):
        if not self.run:
            self.data = {}
            self.render_rows()
            return
        if self.demo:
            self.configure_filters()
            self.render_rows()
            return
        run, stage = self.run, self.value('stage')
        token = self.loading_run = object()
        self.status = 'Loading selected run reports…'
        self.progress()
        try:
            snapshots = await asyncio.to_thread(self.store.snapshots)
            prior = [s for s in snapshots if s['run']['id'] == run['id'] and s['data']['stage'] == stage]
            matching = next((s for s in prior if s['run']['identity'] == run['identity']), None)
            changed = any(s['run']['identity'] != run['identity'] and s['data'].get('extraction') for s in prior) and not (matching and matching['data'].get('extraction'))
            if matching or run.get('missing'):
                data = (matching or prior[0])['data'] if matching or prior else {}
            else:
                data = await asyncio.to_thread(parse_reports, stage_files(run['files'], stage), stage)
                await asyncio.to_thread(self.store.save, run, data)
            if not self.query('#hw-stage') or self.run != run or self.value('stage') != stage:
                return
            self.data = data
            self.status = ('CHANGED INPUTS — saved extraction retained; explicit regeneration required. ' if changed else
                           'Original unavailable; using saved snapshot. ' if run.get('missing') else
                           'Stored snapshot reused; zero Quartus calls. ' if matching else 'Recorded reports parsed. ') + run['revision']
            self.configure_filters()
            self.render_rows()
        except Exception as exc:
            self.status = 'Reports unavailable: ' + str(exc)
        finally:
            # A cancelled selection must not hide a newer selection's indicator.
            if self.loading_run is token:
                self.loading_run = None
            self.progress()

    def configure_filters(self):
        with self.prevent(Select.Changed, Input.Changed, Checkbox.Changed):
            view = self.value('view-select')
            rows = self.data.get(view, [])
            columns = list(dict.fromkeys(k for r in rows for k in r if k != 'detail'))
            prefs = self.prefs.get('views', {}).get(view, {})
            for name, field in [('check','check'), ('corner','corner'), ('launch','launch clock'), ('latch','latch clock'), ('kind','kind')]:
                vals = sorted({str(r[field]) for r in rows if r.get(field) is not None})
                self.options(name, [('All ' + name,'')] + [(v,v) for v in vals], prefs.get(name,''))
            self.options('column', [('Numeric column','')] + [(c,c) for c in columns], prefs.get('column',''))
            self.options('sort', [('Sort column','')] + [(c,c) for c in columns], prefs.get('sort', 'slack' if view == 'Timing' else ''))
            for name in ('min','max'):
                self.query_one('#hw-' + name, Input).value = prefs.get(name,'')
            self.query_one('#filter-hw', Input).value = prefs.get('text','')
            self.query_one('#hw-order', Select).value = prefs.get('reverse',False)
            self.query_one('#hw-violations',Checkbox).value = prefs.get('violations',False)
            self.query_one('#hw-direction',Select).value = prefs.get('direction','either')
            self.sort, self.reverse = self.value('sort'), self.value('order')
        tree = self.query_one('#hw-tree', Tree)
        tree.clear()
        nodes = {'': tree.root}
        for row in self.data.get('Hierarchy', []):
            path = row['hierarchy']
            prefix = ''
            for part in path.split('|'):
                key = prefix + ('|' if prefix else '') + part
                if key not in nodes:
                    nodes[key] = nodes[prefix].add(Text(part), data={'hierarchy':key})
                prefix = key
            nodes[prefix].data = row
        tree.root.expand()

    def render_rows(self):
        if not self.is_mounted or not self.query('#hw-table'):
            return
        view = self.value('view-select')
        rows = self.data.get(view, [])
        prefs = {k:self.value(k) for k in ('column','check','corner','launch','latch','kind','direction')}
        prefs.update(text=self.query_one('#filter-hw', Input).value,
                     min=self.query_one('#hw-min',Input).value, max=self.query_one('#hw-max',Input).value,
                     sort=self.sort, reverse=self.reverse)
        try:
            rows = select_rows(rows, text=prefs['text'], column=prefs['column'], minimum=prefs['min'], maximum=prefs['max'],
                               subtree=self.subtree if view in ('Hierarchy','RAMs','Timing') else '', direction=prefs['direction'], sort=self.sort, reverse=self.reverse)
        except ValueError:
            self.status = 'Numeric filter must be a number'
            self.progress()
            return
        for name, field in [('check','check'),('corner','corner'),('launch','launch clock'),('latch','latch clock'),('kind','kind')]:
            if prefs[name]:
                rows = [r for r in rows if r.get(field) == prefs[name]]
        if self.query_one('#hw-violations',Checkbox).value:
            rows = [r for r in rows if isinstance(r.get('slack'),(int,float)) and r['slack'] < 0]
        prefs['violations'] = self.query_one('#hw-violations',Checkbox).value
        self.rows = rows
        self.prefs['subtree'] = self.subtree
        self.prefs.update(project=self.value('project') if isinstance(self.value('project'),str) else '', last_view=view)
        self.prefs.setdefault('views', {})[view] = prefs
        self.persist()
        table = self.query_one('#hw-table',DataTable)
        selected = self.selected
        with self.prevent(DataTable.RowHighlighted):
            table.clear(columns=True)
            preferred = ['hierarchy','logic','logic own','registers','M9Ks','bits','width','depth'] if view in ('Hierarchy','RAMs') else ['kind','slack','check','corner','clock','launch clock','latch clock','from','to'] if view == 'Timing' else []
            keys = list(dict.fromkeys(k for r in rows for k in r if k not in ('detail','source')))
            columns = [c for c in preferred if c in keys] + [c for c in keys if c not in preferred]
            for col in columns:
                table.add_column(col, key=col, width=min(45,max(12,len(col))))
            for i,row in enumerate(rows):
                table.add_row(*(Text(str(row.get(c)) if row.get(c) is not None else 'N/A — not reported', no_wrap=True, overflow='ellipsis') for c in columns), key=str(i))
        if rows:
            selected = selected if selected in rows else rows[0]
            table.move_cursor(row=rows.index(selected))
            self.show_detail(selected)
        self.query_one('#hw-tree').display = view == 'Hierarchy'
        resources = self.data.get('resources', {})
        cards = []
        for label, aliases in [('Logic', ['Total logic elements','Logic utilization (in ALMs)']), ('M9Ks',['M9Ks']), ('PLLs',['Total PLLs']), ('Pins',['Total pins']), ('Memory bits',['Total memory bits'])]:
            r = next((resources[a] for a in aliases if a in resources), None)
            if r and r['available'] is not None:
                fraction = r['used'] / max(1,r['available'])
                cards.append(f"{label} {r['used']:,}/{r['available']:,} {'━' * min(10,round(fraction*10))} {fraction:.0%}")
            elif r:
                cards.append(f"{label} {r['used']:,} / N/A — capacity not reported")
            else:
                cards.append(label + ' N/A — not reported')
        timings = [r['slack'] for r in self.data.get('Timing',[]) if r.get('kind') == 'clock summary' and r.get('slack') is not None]
        summary = ' | '.join(cards) + '\n' + f"{self.data.get('evidence','No reports')} · worst summary slack {min(timings) if timings else 'N/A'} ns · {len(rows)} rows"
        timing = self.data.get('timing_summary',{})
        summary += f" · TNS {timing.get('tns', 'N/A')} ns (sum of clock/check/corner rows)"
        if self.run:
            summary += '\n' + self.run.get('status','incomplete') + ' · ' + self.run.get('date','date unavailable') + ' · revision ' + self.run.get('revision','unavailable')
        summary += '\nSample paths ≠ global verdict. ' + self.data.get('global_verdict','unavailable')
        if self.subtree:
            summary += '\nSubtree: ' + self.subtree + ' — Clear subtree to remove'
        if view == 'Settings':
            summary += '\n' + ' | '.join(f"{r.get('metric',r.get('setting'))}: {r.get('value','')}" for r in self.data.get('Settings',[]) if any(k in str(r.get('metric',r.get('setting',''))).lower() for k in ('device','family','version','seed','entity')))[:1500]
        if view == 'Summary':
            summary += '\n' + ' | '.join(f"{r.get('clock','N/A')} {r.get('corner')} {r.get('check')}: {r.get('slack')} ns" for r in self.data.get('Timing',[]) if r.get('kind') == 'clock summary')
        self.query_one('#hw-summary',Static).update(summary)
        if not rows:
            self.query_one('#hw-detail-text',Static).update('Unavailable: no reported rows, or no rows match the current filters.')

    def progress(self):
        if not self.is_mounted or not self.query('#hw-cancel'):
            return
        running = self.extraction is not None and self.thread is not None and self.thread.is_alive()
        self.query_one('#hw-cancel',Button).disabled = not running
        self.query_one('#hw-extract',Button).disabled = running or self.demo or not self.run or bool(self.run.get('missing'))
        self.query_one('#hw-loading',LoadingIndicator).display = self.collecting or self.loading_run is not None or running
        message = self.status
        if self.extraction:
            elapsed = time.monotonic() - getattr(self,'extraction_started',time.monotonic())
            message += f'\nExtraction {self.extraction.state} ({elapsed:.0f}s): ' + self.extraction.message
        self.query_one('#hw-status',Static).update(message)
        self.query_one('#hw-status',Static).tooltip = message

    def on_select_changed(self,event):
        if self.updating or not self.is_mounted:
            return
        event.stop()
        id = event.select.id
        if id in ('hw-project','hw-run-status'):
            self.choose_project()
        elif id == 'hw-build':
            if self.run is None or self.run['id'] != self.value('build'):
                self.choose_build()
        elif id == 'hw-stage':
            self.load_run()
        elif id == 'hw-view-select':
            self.configure_filters()
            self.render_rows()
        elif id == 'hw-preset' and event.value:
            view = 'Timing' if event.value == 'slack' else 'Hierarchy'
            self.query_one('#hw-view-select',Select).value = view
            self.sort, self.reverse = event.value, event.value != 'slack'
            self.call_after_refresh(self.apply_preset, event.value)
        else:
            self.sort, self.reverse = self.value('sort'), self.value('order')
            self.render_rows()

    def apply_preset(self,key):
        self.query_one('#hw-sort',Select).value = key
        self.query_one('#hw-order',Select).value = key != 'slack'

    def on_input_changed(self,event):
        event.stop()
        if not self.updating:
            if event.input.id in ('hw-date-from','hw-date-to'):
                self.choose_project()
            else:
                self.render_rows()

    def on_checkbox_changed(self,event):
        event.stop()
        if not self.updating:
            self.render_rows()

    def on_data_table_header_selected(self,event):
        event.stop()
        key = str(event.column_key.value)
        self.reverse = not self.reverse if self.sort == key else False
        self.sort = key
        self.query_one('#hw-sort',Select).value = key
        self.query_one('#hw-order',Select).value = self.reverse
        self.render_rows()

    def show_detail(self,row):
        self.selected = row
        self.query_one('#hw-detail-text',Static).update('\n'.join(f'{k}: {v if v is not None else "N/A — not reported"}' for k,v in row.items()))

    def on_data_table_row_highlighted(self,event):
        event.stop()
        if event.row_key.value is not None and int(event.row_key.value) < len(self.rows):
            self.show_detail(self.rows[int(event.row_key.value)])

    def on_tree_node_selected(self,event):
        event.stop()
        if event.node.data:
            self.show_detail(event.node.data)

    def on_button_pressed(self,event):
        event.stop()
        action = event.button.id.removeprefix('hw-')
        if action == 'refresh':
            self.refresh_reports()
        elif action == 'filters':
            self.query_one('#hw-filters').toggle_class('visible')
            self.toggle_class('filters-open')
        elif action == 'add':
            self.app.push_screen(HWFolder(), self.add_folder)
        elif action == 'expand':
            self.app.push_screen(HWDetail(self.query_one('#hw-detail-text',Static).renderable))
        elif action == 'clear':
            self.subtree = ''
            self.render_rows()
        elif action in ('rams','paths'):
            if self.selected.get('hierarchy'):
                self.subtree = self.selected['hierarchy']
                self.query_one('#hw-view-select',Select).value = 'RAMs' if action == 'rams' else 'Timing'
                self.render_rows()
        elif action in ('csv','json'):
            try:
                output = self.store.export(self.rows, dict(run=self.run,data=self.data), action)
                self.status = 'Exported ' + str(output)
            except OSError as exc:
                self.status = 'Export failed: ' + str(exc)
            self.progress()
        elif action == 'extract':
            self.extract_preview()
        elif action == 'cancel' and self.extraction:
            self.extraction.cancel()
        elif action == 'logs' and self.extraction:
            self.app.push_screen(HWLogs(self.extraction.plan['output']))

    def add_folder(self,folder):
        if folder:
            folders = self.prefs.setdefault('folders',[])
            if folder not in folders:
                folders.append(folder)
            self.persist()
            self.refresh_reports()

    @work(exclusive=True, group='hw-preview')
    async def extract_preview(self):
        if not self.run:
            return
        self.query_one('#hw-extract',Button).disabled = True
        try:
            plan = await asyncio.to_thread(preview,self.run,self.store,self.root / 'workdir/dashboard/hw-extraction')
            self.app.push_screen(HWPreview(plan), lambda start: self.start_extraction(plan) if start else None)
        except Exception as exc:
            self.status = str(exc)
        self.progress()

    def start_extraction(self,plan):
        if self.thread and self.thread.is_alive():
            return
        self.extraction = Extraction(plan,self.store)
        self.extraction_started = time.monotonic()
        def execute():
            try:
                self.extraction.run()
            except Exception as exc:
                if self.extraction.state not in ('failed','cancelled'):
                    self.extraction.state, self.extraction.message = 'failed',str(exc)
            if self.is_mounted:
                self.app.call_from_thread(self.refresh_reports)
        self.thread = threading.Thread(target=execute, daemon=False)
        self.thread.start()
        self.progress()

    async def on_unmount(self):
        if self.thread and self.thread.is_alive():
            self.extraction.cancel()
            await asyncio.to_thread(self.thread.join)

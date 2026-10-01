"""Read-only catalog presentation; commands are text, never actions."""
from rich.text import Text
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Button, DataTable, Input, Select, Static
from catalog import elapsed, select_rows, latest_summary
from observations import summaries, RESULTS
from durations import duration, duration_detail


def clipped(value):
    """One-line cell that the column width clips with an ellipsis; details keep the full text."""
    return Text(str(value), no_wrap=True, overflow='ellipsis')


def tail_clipped(value, width):
    """Keep the END of a long command: the action and target distinguish gates, the
    interpreter/registry prefix does not. Details keep the full text."""
    text = str(value)
    if len(text) <= width:
        return Text(text, no_wrap=True)
    return Text('…' + text[-(width - 1):], no_wrap=True)


class GateDetails(ModalScreen):
    BINDINGS = [('escape', 'dismiss', 'Close')]

    def __init__(self, row):
        super().__init__()
        self.row = row

    def compose(self):
        r = self.row
        with VerticalScroll(id='detail'):
            yield Static(r['name'], id='detail-title', markup=False)
            for title, value in [('Project / kind', r['project'] + ' / ' + r['kind']),
                                 ('Stage / execution medium', r['stage'] + ' / ' + r['medium']),
                                 ('Subject tags', ', '.join(r['subjects'])),
                                 ('Purpose', r['purpose']), ('Run occasion', r['occasion']),
                                 ('Regression area / level', r.get('area', 'unassigned') + ' / ' + r.get('level', 'not catalogued')),
                                 ('Debt issue / owner', r.get('debt_issue', '') + ' / ' + r.get('debt_owner', '')),
                                 ('Budget status', r.get('budget_status', 'not measured')),
                                 ('Budget observation', str(r.get('budget_observation', 'none'))),
                                 ('Regression alias', r.get('regression_alias', '') or 'none'),
                                 ('Run availability', 'Supported recipe; preview required' if r.get('runnable') else r.get('unavailable_reason', 'No supported standalone recipe')),
                                 ('Owning source/spec', r['source']),
                                 ('Affected closure/artifact', r['closure']),
                                 ('Command (display only)', r['command'] or 'Not standalone; see owning workflow'),
                                 ('Prerequisites', r['prerequisites']),
                                 ('Cheaper alternative / lost coverage', r['alternative']),
                                 ('Configured timeout (not runtime)', duration_detail(r['timeout']))]:
                yield Static(f'{title}: {value}\n', markup=False)
            if not r['observations']:
                yield Static('Measured runtime: N/A — no observation supplied.', markup=False)
            if r.get('history_filtered'):
                yield Static('Search-scoped history: only matching records shown; clear search for full history.', markup=False)
            yield Static(f"History: {len(r['observations'])} records; newest first in the stated source order. Groups share exact revision/profile/cache/result; unknown profiles are never pooled.", markup=False)
            yield Static('History source: ' + r.get('history_source', 'curated historical imports'), markup=False)
            for group in summaries(r['observations']):
                yield Static('Comparable group: '+', '.join(f'{k}={duration_detail(v) if k in ("minimum", "maximum", "median") else v if v is not None else "N/A"}' for k,v in group.items()),markup=False)
            for obs in reversed(r['observations']):
                yield Static(('LOCAL SQLITE RUN RECORD — machine-local database\n' if obs.get('source') == 'sqlite' else 'LOCAL UNPUBLISHED RUN RECORD — legacy workdir history\n' if obs.get('source') == 'local' else 'HISTORICAL OBSERVATION — not current performance or an estimate\n') + '\n'.join(
                    f'{key}: {duration_detail(value) if key in ("total_s", "build_s", "execution_s") else value if value is not None else "N/A"}' for key, value in obs.items() if key != 'steps'), markup=False)
                for step in obs.get('steps', []):
                    yield Static(f"  {step['name']}: {step['result']} · {duration_detail(step['duration'])} · rc={step['returncode']}", markup=False)
            yield Static('Durations: HH:MM:SS, nearest second (half up); hours never wrap. Exact seconds retained in details/data. Subsecond values may display 00:00:00. Missing build/execution cost is N/A, not total minus another cost.\nEsc Close', markup=False)


class GatesView(Vertical):
    def __init__(self):
        super().__init__(id='gates-view')
        self.snapshot = None
        self.error = None
        self.catalog_rows = {}
        self.sort = 'name'
        self.reverse = False
        self.checked = set()
        self.preview_busy = False

    def compose(self):
        yield Static('Loading read-only catalog…', id='gates-status', markup=False)
        yield Input(placeholder='Search name / area / level / owner / issue / purpose…', id='filter-gates')
        with Horizontal(id='gate-regression-controls'):
            yield Select([('All projects / areas', 'all')] + [(x.title(), x) for x in
                         ('tetris', 'mario', 'doom', 'linux', 'fabric', 'common', 'infra')],
                         value='all', allow_blank=False, id='gate-area')
            yield Select([('All regression levels', 'all')] + [(x, x) for x in
                         ('level0', 'level1', 'level2', 'levellong', 'levelfail',
                          'pending measurement', 'physical authorization', 'not catalogued', 'alias (not scheduled)')],
                         value='all', allow_blank=False, id='gate-level')
        with Horizontal(id='gate-controls'):
            yield Select([('No compile', 'noncompile'), ('All stages', 'all')] + [(x, x) for x in ('check', 'build', 'test', 'lint', 'compile', 'image', 'synthesis/map', 'fit', 'timing', 'physical')], value='noncompile', allow_blank=False, id='gate-stage')
            yield Select([('All media', 'all')] + [(x, x) for x in ('host', 'simulator', 'FPGA')], value='all', allow_blank=False, id='gate-medium')
            yield Select([(x.title() + direction, x + suffix) for x in ('name', 'project', 'kind', 'duration', 'area', 'level', 'purpose', 'result', 'median', 'range', 'debt_issue', 'debt_owner', 'budget_status') for direction, suffix in [(' ↑', ''), (' ↓', ':desc')]], value='name', allow_blank=False, id='gate-sort')
            yield Select([('All results','all')]+[(x,x) for x in dict.fromkeys((*RESULTS, 'SKIPPED', 'CANCELLED', 'INTERRUPTED', 'INCOMPLETE'))],value='all',allow_blank=False,id='gate-result')
        yield Static('', id='gate-command', markup=False)
        with Horizontal(id='gate-run-controls'):
            yield Button('Run checked', id='gate-run-checked')
            yield Button('Run level', id='gate-run-regression', tooltip='Preview the full selected area and regression level')
            yield Button('Runs / queue', id='gate-runs')
            yield Button('Physical', id='gate-physical', tooltip='Separate physical action preview and launch approval')
            yield Button('Clear selection', id='gate-clear')
            yield Button('Filters', id='gate-filters')
        yield Static('', id='gate-notice', markup=False)
        yield DataTable(id='table-gates', cursor_type='row', zebra_stripes=True)

    # Name, Latest, Result and Command fit 120 columns; capped widths clip with an
    # ellipsis and details hold the full text. Header clicks sort these columns:
    SORT_COLUMNS = {0: 'name', 1: 'duration', 6: 'kind', 7: 'project'}
    NAME_WIDTH, COMMAND_WIDTH, PROFILE_WIDTH = 36, 48, 28

    def on_mount(self):
        options = getattr(self.app, 'options', None)
        self.query_one('#gate-physical', Button).disabled = options is None or options.demo
        table = self.query_one(DataTable)
        table.add_column('Name', width=self.NAME_WIDTH, key='name')
        table.add_column('Latest', key='latest')
        table.add_column('Result', key='result')
        table.add_column('Command', width=self.COMMAND_WIDTH, key='command')
        table.add_columns('Stage', 'Medium', 'Kind', 'Project', 'History', 'Local')
        table.add_column('Profile', width=self.PROFILE_WIDTH, key='profile')
        table.add_columns('Area', 'Level', 'Budget', 'Debt / owner', '90d median', '90d range / samples')

    def update_snapshot(self, snapshot, error=None):
        self.snapshot, self.error = snapshot, error
        self.render_rows()

    def render_rows(self):
        if not self.is_mounted:
            return
        table = self.query_one(DataTable)
        selected = table.coordinate_to_cell_key(table.cursor_coordinate).row_key.value if table.row_count else None
        data = self.snapshot or {}
        membership_error = data.get('regression', {}).get('error') if data.get('regression', {}).get('available') is False else None
        self.checked.intersection_update(r['id'] for r in data.get('rows', []) if r.get('runnable'))
        for name in ('gate-run-checked', 'gate-run-regression'):
            self.query_one('#' + name, Button).disabled = bool(membership_error)
        state = 'STALE' if self.error and self.snapshot else 'UNAVAILABLE' if not self.snapshot else 'SNAPSHOT'
        local = data.get('local', 0)
        self.query_one('#gates-status', Static).update(f"{state} · {data.get('collected_at', 'N/A')} · {data.get('coverage', '')}" + (f" · {local} local run record{'s' if local != 1 else ''} (unpublished)" if local else '') + "\n" + '; '.join(data.get('notes', []) + ([self.error] if self.error else [])))
        stage = self.query_one('#gate-stage', Select).value
        filters = (self.query_one(Input).value, stage, self.query_one('#gate-medium', Select).value,
                   self.sort, self.reverse, self.query_one('#gate-result', Select).value)
        area = self.query_one('#gate-area', Select).value
        level = self.query_one('#gate-level', Select).value
        selection = '' if area == 'all' else f' --area {area}'
        if level in ('all', 'level0', 'level1', 'level2', 'levellong', 'levelfail'):
            selection += f" --level {'all-tests' if level == 'all' else level}"
            command = (f'Preview: python3 tools/build/regress.py plan{selection}\n'
                       f'Run: python3 tools/build/regress.py run{selection} (display only; search/stage filters do not change this selection)')
        else:
            command = f'Inventory: python3 tools/build/regress.py list{selection} (this view is not a runnable regression level)'
        if membership_error:
            command = 'Run preview unavailable until regression metadata is repaired.'
        self.query_one('#gate-command', Static).update(command)
        self.query_one('#gate-command', Static).tooltip = command
        candidates = [r for r in data.get('rows', [])
                      if (area == 'all' or r.get('area') == area)
                      and (level == 'all' or r.get('level') == level)]
        rows = select_rows(candidates, *filters)
        hidden = 0
        if stage == 'noncompile':
            # Compile rows that only the default stage view removes, under the same other filters.
            hidden = len(select_rows(candidates, filters[0], 'all', *filters[2:])) - len(rows)
        summary = f'{len(rows)} gates' + (f' · {hidden} compile stages hidden' if hidden else '')
        if not rows:
            summary = 'No gates match. Change filters or clear search.' if self.snapshot else 'Catalog unavailable; refresh to retry.'
        notice = self.query_one('#gate-notice', Static)
        if membership_error:
            notice.update(Text('Regression metadata unavailable · ' + summary + '\n' + membership_error,
                               no_wrap=True, overflow='ellipsis'))
        else:
            notice.update(summary)
        notice.set_class(bool(membership_error), 'warning')
        notice.tooltip = membership_error or None
        self.catalog_rows = {r['id']: r for r in rows}
        table.clear()
        for r in rows:
            measured = elapsed(r)
            latest = r['observations'][-1] if r['observations'] else {}
            # Only the latest exact comparable group is summarized. Curated
            # import histories do not imply a local 90-day measurement window.
            latest_group = latest_summary(r)
            table.add_row(clipped(('☑ ' if r['id'] in self.checked else '') + r['name']), duration(measured),
                          latest.get('result', 'unknown') + (' (local)' if latest.get('source') in ('local', 'sqlite') else '') if latest else 'unknown',
                          tail_clipped(r['command'] or 'not standalone; see details', self.COMMAND_WIDTH),
                          r['stage'], r['medium'], Text(r['kind']), Text(r['project']),
                          str(len(r['observations'])),
                          str(sum(o.get('source') in ('local', 'sqlite') for o in r['observations'])),
                          clipped(latest.get('tool_profile', 'unknown') if latest else 'N/A'),
                          r.get('area', 'unassigned'), r.get('level', 'not catalogued'),
                          r.get('budget_status', 'not measured'),
                          Text(r.get('debt_issue', '') + ' / ' + r.get('debt_owner', '')),
                          duration(latest_group['median']) if latest_group else 'N/A',
                          (f"{duration(latest_group['minimum'])}–{duration(latest_group['maximum'])} / {latest_group['samples']}"
                           if latest_group else 'N/A'), key=r['id'])
        if selected in self.catalog_rows:
            table.move_cursor(row=list(self.catalog_rows).index(selected))
        table.border_title = f'{len(rows)} gates' + (f' · {hidden} compile stage{"s" if hidden != 1 else ""} hidden (Stage selector)' if hidden else '') + f' · Space select ({len(self.checked)}) · Enter details · N/A last'

    def on_key(self, event):
        table = self.query_one('#table-gates', DataTable)
        if event.key == 'space' and table.has_focus and table.row_count:
            event.stop()
            event.prevent_default()
            key = str(table.coordinate_to_cell_key(table.cursor_coordinate).row_key.value)
            if not self.catalog_rows[key].get('runnable'):
                self.app.notify(self.catalog_rows[key].get('unavailable_reason', 'No supported standalone recipe; see details.'), severity='warning')
                return
            self.checked.symmetric_difference_update({key})
            self.render_rows()

    async def on_button_pressed(self, event):
        import asyncio
        from run_client import client
        from run_ui import CampaignRuns, RunPreview
        event.stop()
        if event.button.id == 'gate-filters':
            controls = self.query_one('#gate-controls')
            controls.styles.display = 'none' if controls.display else 'block'
            return
        if event.button.id == 'gate-clear':
            self.checked.clear()
            self.render_rows()
            return
        if (event.button.id in ('gate-run-checked', 'gate-run-regression')
                and (self.snapshot or {}).get('regression', {}).get('available') is False):
            return
        if self.preview_busy:
            return
        options = getattr(self.app, 'options', None)
        if options is None or options.demo:
            self.app.notify('Run controls are disabled in the synthetic demo.', severity='warning')
            return
        self.preview_busy = True
        try:
            backend = client(options.root)
            if event.button.id == 'gate-physical':
                from physical_ui import PhysicalActions
                self.app.push_screen(PhysicalActions(backend))
                return
            if event.button.id == 'gate-runs':
                self.app.push_screen(CampaignRuns(backend))
                return
            if event.button.id == 'gate-run-checked':
                if not self.checked:
                    raise ValueError('Select runnable entries with Space first.')
                preview = await asyncio.to_thread(backend.preview, entry_ids=sorted(self.checked))
            else:
                area = self.query_one('#gate-area', Select).value
                level = self.query_one('#gate-level', Select).value
                if level not in ('all', 'level0', 'level1', 'level2', 'levellong', 'levelfail'):
                    raise ValueError('Choose a regression level, or check individual pending entries instead.')
                preview = await asyncio.to_thread(backend.preview, areas=['tetris', 'mario', 'doom', 'linux', 'fabric', 'common', 'infra'] if area == 'all' else [area],
                                                 levels=['all-tests' if level == 'all' else level])
            def launched(identity):
                if identity:
                    self.app.push_screen(CampaignRuns(backend, identity))
            self.app.push_screen(RunPreview(backend, preview), launched)
        except Exception as error:
            self.app.notify(str(error), severity='error', timeout=10)
        finally:
            self.preview_busy = False

    def on_input_changed(self, event):
        event.stop()
        self.render_rows()

    def on_select_changed(self, event):
        event.stop()
        if event.select.id == 'gate-sort':
            self.sort = str(event.value).split(':')[0]
            self.reverse = str(event.value).endswith(':desc')
        self.render_rows()

    def on_data_table_header_selected(self, event):
        event.stop()
        key = self.SORT_COLUMNS.get(event.column_index)
        if key:
            self.query_one('#gate-sort', Select).value = key + (':desc' if self.sort == key and not self.reverse else '')

    def on_data_table_row_selected(self, event):
        event.stop()
        self.app.push_screen(GateDetails(self.catalog_rows[str(event.row_key.value)]))

"""Keyboard-first repository observatory."""

import asyncio
from collections import Counter
from copy import deepcopy
from datetime import datetime, timezone
import statistics
import time
from rich.text import Text
from rich.syntax import Syntax
from textual import work
from textual.app import App, ComposeResult
from textual.containers import Grid, Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import (
    DataTable,
    Button,
    Footer,
    Input,
    Markdown,
    Sparkline,
    Static,
    TabbedContent,
    TabPane,
    Select,
    Tree,
)


from worktrees import collect_worktrees, demo_worktrees
from catalog import collect_catalog, demo_catalog
from gates_ui import GatesView
from hw_ui import HWView
from refresh_state import TAB_SOURCES, TabRefresh

from data import (
    CollectionError,
    Runner,
    bucket_span,
    buckets,
    collect_git,
    collect_github,
    demo,
    stamp,
    histogram,
    read_blob,
)


def collect_local_telemetry(root):
    from telemetry import collect_telemetry

    return collect_telemetry(root)


def issue_labels(row):
    """GitHub label names as observed; non-list payloads are no labels."""
    labels = row.get("labels")
    return [x for x in labels if isinstance(x, str)] if isinstance(labels, list) else []


class Details(ModalScreen):
    BINDINGS = [("escape", "dismiss", "Close")]

    def __init__(self, row):
        super().__init__()
        self.row = row

    def compose(self):
        with VerticalScroll(id="detail"):
            yield Static(
                f"#{self.row['number']}  {self.row['title']}",
                id="detail-title",
                markup=False,
            )
            yield Static(
                f"{self.row['state']}" + (" · draft" if self.row.get("draft") else "")
                + f" · {self.row.get('url') or 'Offline demonstration'}",
                markup=False,
            )
            if issue_labels(self.row):
                yield Static("LABELS · " + ", ".join(issue_labels(self.row)), markup=False)
            yield Static(
                "TIMELINE · available timestamps (not state-event history)\n"
                + "\n".join(
                    f"{key.replace('_at', '').upper():12} {self.row[key]}"
                    for key in ("created_at", "updated_at", "closed_at", "merged_at")
                    if self.row.get(key)
                ),
                markup=False,
            )
            yield Markdown(self.row.get("body") or "*No description available.*")
            yield Static("Esc  Close", classes="muted")


class Dashboard(App):
    TITLE = "nand2anything • Observatory"
    CSS_PATH = "dashboard.tcss"
    BINDINGS = [
        ("q", "quit", "Quit"),
        ("r", "refresh", "Refresh tab"),
        ("R", "refresh_all", "Refresh all"),
        ("1", "tab('overview')", "Overview"),
        ("2", "tab('issues')", "Issues"),
        ("3", "tab('prs')", "PRs"),
        ("4", "tab('files')", "Files"),
        ("5", "tab('agents')", "Agents"),
        ("6", "tab('worktrees')", "Worktrees"),
        ("7", "tab('gates')", "Tests & Gates"),
        ("8", "tab('hw')", "HW"),
        ("w", "window", "7/30/90d"),
        ("slash", "filter", "Filter"),
    ]

    def __init__(self, options):
        super().__init__()
        self.options = options
        self.days = options.days
        self.generation = 0
        self.rows = {}
        self.now = (
            datetime(2026, 9, 18, 12, tzinfo=timezone.utc)
            if options.demo
            else datetime.now(timezone.utc)
        )
        self.tabs = {name: TabRefresh(self.days, self.now) for name in TAB_SOURCES}
        self._collecting = {}
        self._tab_workers = {}
        self._entered_tabs = set()
        self.monotonic = time.monotonic
        self.wall_clock = lambda: datetime.now(timezone.utc)

    @property
    def sources(self):
        # Legacy capture summary only. Rendering and detail selection use tab snapshots.
        return {key: value for name in ('overview', 'agents', 'worktrees', 'gates')
                for key, value in self.tabs[name].sources.items()}

    @property
    def errors(self):
        return {key: value for state in self.tabs.values() for key, value in state.errors.items()}

    @property
    def updated(self):
        return self.tabs['overview'].updated

    @property
    def busy(self):
        return any(state.started is not None for state in self.tabs.values())

    def compose(self) -> ComposeResult:
        yield Static(
            "[bold #67e8f9]◈  NAND2ANYTHING[/]  [#a78bfa]REPOSITORY OBSERVATORY[/]",
            id="masthead",
        )
        with Horizontal(id="refresh-bar"):
            yield Button("Refresh", id="tab-refresh")
            yield Static("Never refreshed", id="status", markup=False)
        with TabbedContent(initial="overview", id="tabs"):
            with TabPane("Overview", id="overview"):
                with VerticalScroll():
                    yield Static("", id="window", classes="muted", markup=False)
                    with Grid(id="cards"):
                        for name in (
                            "issues",
                            "prs",
                            "delivery",
                            "commits",
                            "files",
                            "loc",
                        ):
                            yield Static(
                                "—\nLoading…", id="card-" + name, classes="card"
                            )
                    with Grid(id="charts"):
                        for name in (
                            "activity",
                            "merged",
                            "commits",
                            "files",
                            "loc",
                            "delivery",
                        ):
                            with Vertical(classes="chart", id="chart-" + name):
                                yield Static("", id="label-" + name, markup=False)
                                yield Sparkline([], id="spark-" + name)
                                yield Static(
                                    "",
                                    id="range-" + name,
                                    classes="muted",
                                    markup=False,
                                )
                    yield Static("", id="histogram", markup=False)
                    yield Static("", id="provenance", markup=False)
            with TabPane("Issues", id="issues"):
                yield Input(
                    placeholder="Filter issues by title, #number or state…",
                    id="filter-issues",
                )
                # One row of selectors keeps the table tall at 80x24.
                with Horizontal(id="controls-issues", classes="controls"):
                    yield Select(
                        [("All states", "all"), ("Open", "open"), ("Closed", "closed")],
                        value="open",
                        allow_blank=False,
                        id="state-issues",
                    )
                    yield Select(
                        [("All dates", "all"), ("Created in window", "window")],
                        value="all",
                        allow_blank=False,
                        id="date-issues",
                    )
                    # Options are the labels observed on fetched issues; refilled per refresh.
                    yield Select(
                        [("All labels", "all")],
                        value="all",
                        allow_blank=False,
                        id="label-issues",
                    )
                yield DataTable(
                    id="table-issues", cursor_type="row", zebra_stripes=True
                )
            with TabPane("PRs", id="prs"):
                yield Input(
                    placeholder="Filter PRs by title, #number or state…",
                    id="filter-prs",
                )
                with Horizontal(id="controls-prs", classes="controls"):
                    yield Select(
                        [
                            ("All states", "all"),
                            ("Open", "open"),
                            ("Merged", "merged"),
                            ("Closed", "closed"),
                        ],
                        value="all",
                        allow_blank=False,
                        id="state-prs",
                    )
                    yield Select(
                        [("All dates", "all"), ("Created in window", "window")],
                        value="all",
                        allow_blank=False,
                        id="date-prs",
                    )
                yield DataTable(id="table-prs", cursor_type="row", zebra_stripes=True)
            with TabPane("Repository", id="files"):
                yield Static(
                    "Committed regular blobs · UTF-8 physical lines · binaries included in file counts",
                    classes="muted",
                )
                yield DataTable(id="table-files", cursor_type="row", zebra_stripes=True)
                yield Tree("Committed tree · Enter to preview", id="file-tree")
            with TabPane("Agents", id="agents"):
                with VerticalScroll():
                    yield Static(
                        "Loading local repository session analytics…",
                        id="telemetry",
                        markup=False,
                    )
                    yield Static("TOKENS · observed daily totals", classes="muted")
                    yield Sparkline([], id="token-spark")
                    yield Static("", id="token-range", markup=False)
                    yield Static("SESSIONS · UTC start day", classes="muted")
                    yield Sparkline([], id="session-spark")
                    yield Static("", id="session-range", markup=False)
                    yield DataTable(
                        id="table-sessions", cursor_type="row", zebra_stripes=True
                    )
                    yield Static(
                        "SKILLS · inventory is availability; invocation/read is evidence; mentions are not usage",
                        classes="muted",
                    )
                    yield DataTable(
                        id="table-skills", cursor_type="row", zebra_stripes=True
                    )
            with TabPane("Worktrees", id="worktrees"):
                yield Static(
                    "Loading local worktree snapshots…",
                    id="worktree-status",
                    markup=False,
                )
                yield Input(
                    placeholder="Filter worktrees by branch, location, status or flags…",
                    id="filter-worktrees",
                )
                yield DataTable(
                    id="table-worktrees", cursor_type="row", zebra_stripes=True
                )
            with TabPane("Gates", id="gates"):
                yield GatesView()
            with TabPane("HW", id="hw"):
                yield HWView(self.options.root, self.options.demo)
        yield Footer()

    def on_mount(self):
        # App queries follow the active modal; refresh must target its backing screen.
        self.dashboard_screen = self.screen
        self.dashboard_screen.query_one("#table-issues", DataTable).add_columns(
            "ID", "State", "Title", "Labels", "Created UTC"
        )
        self.dashboard_screen.query_one("#table-prs", DataTable).add_columns(
            "ID", "State", "Title", "Created UTC"
        )
        self.dashboard_screen.query_one("#table-files", DataTable).add_columns(
            "Type", "Files", "Share", "Text LOC", "Binary"
        )
        self.dashboard_screen.query_one("#table-sessions", DataTable).add_columns(
            "Agent", "Started UTC", "Scope", "Model", "Tokens", "Coverage"
        )
        self.dashboard_screen.query_one("#table-skills", DataTable).add_columns(
            "Skill", "Inventory", "Invoked", "Read", "Mention only", "Evidence sessions"
        )
        self.dashboard_screen.query_one("#table-worktrees", DataTable).add_column(
            "Branch", width=28
        )
        self.dashboard_screen.query_one("#table-worktrees", DataTable).add_columns(
            "Status",
            "S / U / ? / !",
            "Location",
            "Base ↑ / ↓",
            "Upstream ↑ / ↓",
            "Flags",
        )
        self.refresh_all()
        self.set_interval(0.25, self.render_refresh_status)
        if self.options.refresh:
            self.set_interval(self.options.refresh, self.refresh_all)

    def on_resize(self, event):
        self.set_class(event.size.width < 95, "narrow")
        self.set_class(event.size.height < 32, "short")

    def action_tab(self, tab):
        self.dashboard_screen.query_one("#tabs", TabbedContent).active = tab
        self.set_focus(None)
        if tab == "worktrees":
            self.dashboard_screen.query_one("#table-worktrees", DataTable).focus()
        if tab == "gates":
            self.dashboard_screen.query_one("#table-gates", DataTable).focus()

    def on_tabbed_content_tab_activated(self, event):
        if hasattr(self, 'dashboard_screen') and event.tabbed_content.id == 'tabs':
            if event.pane.id == 'gates' and not self.options.demo:
                self.refresh_tab('gates')
            if event.pane.id == 'hw':
                self.dashboard_screen.query_one(HWView).refresh_reports()
            self.render_refresh_status()

    def refresh_gates(self):
        self.refresh_tab('gates')

    def on_button_pressed(self, event):
        if event.button.id == 'tab-refresh':
            self.action_refresh()

    def action_filter(self):
        tab = self.dashboard_screen.query_one("#tabs", TabbedContent).active
        if tab == "hw":
            self.dashboard_screen.query_one("#hw-filters").add_class("visible")
            self.dashboard_screen.query_one(HWView).add_class("filters-open")
        if tab in ("issues", "prs", "worktrees", "gates", "hw"):
            self.dashboard_screen.query_one("#filter-" + tab, Input).focus()

    def action_window(self):
        self.days = {7: 30, 30: 90, 90: 7}[self.days]
        self.action_refresh()
        self.render_refresh_status()

    def action_refresh(self):
        self.refresh_tab(self.dashboard_screen.query_one("#tabs", TabbedContent).active)

    def refresh_all(self):
        now = self.now if self.options.demo else self.wall_clock()
        for tab in self.tabs:
            self.refresh_tab(tab, now=now)

    def action_refresh_all(self):
        self.refresh_all()
        self.dashboard_screen.query_one(HWView).refresh_reports()

    def render_refresh_status(self):
        if not self.is_running or not hasattr(self, 'dashboard_screen'):
            return
        # Textual does not emit a CANCELLED event for a task cancelled before
        # _run starts. Such a pending task has no coroutine finally to clean up.
        for name, worker in self._tab_workers.items():
            pending = self.tabs[name]
            if worker.is_cancelled and name not in self._entered_tabs and pending.started is not None:
                pending.last_duration = max(0, self.monotonic() - pending.started)
                pending.started = None
                pending.errors = {'refresh': 'Refresh cancelled; previous snapshot retained'}
        tab = self.dashboard_screen.query_one("#tabs", TabbedContent).active
        if tab == "hw":
            self.dashboard_screen.query_one("#status", Static).update("HW · manual refresh only · browse never launches Quartus")
            self.dashboard_screen.query_one("#tab-refresh", Button).disabled = False
            return
        state = self.tabs[tab]
        status = self.dashboard_screen.query_one("#status", Static)
        status.update(tab.upper() + (' DEMO' if self.options.demo else '') + ' · '
                      + state.describe(self.monotonic(), self.wall_clock(), self.days))
        status.tooltip = '; '.join(state.errors.values()) or None
        self.dashboard_screen.query_one("#tab-refresh", Button).disabled = state.started is not None

    def refresh_tab(self, tab, *, now=None):
        if tab == "hw":
            self.dashboard_screen.query_one(HWView).refresh_reports()
            return
        if not self.is_running or self.tabs[tab].started is not None:
            return
        self.tabs[tab].started = self.monotonic()
        self._tab_workers[tab] = self.collect_tab(
            tab, self.days, now or (self.now if self.options.demo else self.wall_clock()), self.options.ref)
        self.render_refresh_status()

    async def source(self, name, now, days, ref):
        # Only simultaneous requests with identical inputs share transport work.
        # Each requesting tab separately owns its publication and success time.
        key = (name, days, ref, now if name == 'git' else None)
        if key not in self._collecting:
            if self.options.demo:
                async def collect():
                    return {**demo(now, days), 'worktrees': demo_worktrees(),
                            'gates': demo_catalog()}[name]
            else:
                calls = {
                    'github': (collect_github, self.options.project, Runner(), self.options.pages, self.options.links),
                    'git': (collect_git, self.options.root, ref, now, days, Runner()),
                    'telemetry': (collect_local_telemetry, self.options.root),
                    'gates': (collect_catalog, self.options.root),
                    'worktrees': (collect_worktrees, self.options.root, ref),
                }
                async def collect():
                    fn, *args = calls[name]
                    return await asyncio.to_thread(fn, *args)
            task = asyncio.create_task(collect())
            self._collecting[key] = task
            def finished(done):
                if self._collecting.get(key) is done:
                    self._collecting.pop(key, None)
                # Retrieve errors even if the only subscriber was cancelled.
                if not done.cancelled():
                    done.exception()
            task.add_done_callback(finished)
        return await asyncio.shield(self._collecting[key])

    @work(group="tab-refresh")
    async def collect_tab(self, tab, days, now, ref):
        self._entered_tabs.add(tab)
        state = self.tabs[tab]
        names = TAB_SOURCES[tab]
        try:
            results = await asyncio.gather(*(self.source(name, now, days, ref) for name in names),
                                           return_exceptions=True)
            errors = {name: str(value) for name, value in zip(names, results)
                      if isinstance(value, BaseException)}
            if errors:
                # Never publish half an Overview attempt as a complete snapshot.
                state.errors = errors
            else:
                state.sources = deepcopy(dict(zip(names, results)))
                state.now, state.days = now, days
                state.success = self.wall_clock()
                state.updated = {name: state.success for name in names}
                state.errors = {}
        except asyncio.CancelledError:
            state.errors = {'refresh': 'Refresh cancelled; previous snapshot retained'}
            raise
        except Exception as exc:
            state.errors = {'refresh': str(exc)}
        finally:
            self._entered_tabs.discard(tab)
            state.last_duration = max(0, self.monotonic() - state.started)
            state.started = None
            state.generation += 1
            self.generation += 1
            if self.is_running:
                self.render_data(tab)
                self.render_refresh_status()

    def render_data(self, tab="overview"):
        if not self.is_running:
            return
        state = self.tabs[tab]
        if tab in ('issues', 'prs'):
            self.fill_table(tab)
        elif tab == 'files':
            self.render_repository()
        elif tab == 'agents':
            from datetime import timedelta
            self.render_telemetry(state.now - timedelta(days=state.days))
        elif tab == 'worktrees':
            self.fill_worktrees()
        elif tab == 'gates':
            self.dashboard_screen.query_one(GatesView).update_snapshot(
                state.sources.get('gates'), state.errors.get('gates'))
        else:
            self.render_overview()

    def render_repository(self):
        git = self.tabs['files'].sources.get('git')
        if git:
            tree = self.dashboard_screen.query_one("#file-tree", Tree)
            tree.clear()
            nodes = {"": tree.root}
            for entry in git["entries"]:
                parts = entry["path"].split("/")
                parent = ""
                for part in parts[:-1]:
                    key = parent + "/" + part
                    if key not in nodes:
                        nodes[key] = nodes[parent].add(Text(part))
                    parent = key
                nodes[parent].add_leaf(Text(parts[-1]), data=entry)
            tree.root.expand()
            table = self.dashboard_screen.query_one("#table-files", DataTable)
            table.clear()
            for kind, stats in sorted(
                git["types"].items(), key=lambda kv: -kv[1]["files"]
            ):
                share = stats["files"] / max(1, git["files"])
                table.add_row(
                    kind,
                    str(stats["files"]),
                    "━" * round(share * 24) + f" {share:.0%}",
                    f"{stats['loc']:,}",
                    str(stats["binary"]),
                )

    def render_overview(self):
        state = self.tabs['overview']
        hub, git = state.sources.get('github'), state.sources.get('git')
        from datetime import timedelta

        start = state.now - timedelta(days=state.days)
        first = stamp((git or {}).get("first_commit"))
        pre_history = 0
        if git and first is not None:
            pre_history = sum(
                1
                for x in git["history"]
                if (at := stamp(x["at"])) is not None and at < first
            )
        self.dashboard_screen.query_one("#window", Static).update(
            f"{state.days}-DAY WINDOW   {start:%Y-%m-%d %H:%M} → {state.now:%Y-%m-%d %H:%M} UTC"
            f"   •   {bucket_span(state.days)} per chart bucket   •   W to change"
            + (
                f"\nCommitted history begins {first:%Y-%m-%d %H:%M} UTC; earlier snapshots are empty repositories, not missing data"
                if first is not None and start <= first <= state.now
                else ""
            )
        )

        def card(name, title, value, note):
            self.dashboard_screen.query_one("#card-" + name, Static).update(
                f"[bold #67e8f9]{title}[/]\n[bold #f1f5ff]{value}[/]\n[#a7b4ce]{note}[/]"
            )

        # A source that has neither returned nor failed is loading, not unavailable.
        if not hub:
            for name in ("issues", "prs", "delivery"):
                if state.errors:
                    card(name, name.upper(), "N/A", "GitHub unavailable")
                else:
                    card(name, name.upper(), "—", "Loading…")
        if not git:
            for name in ("commits", "files", "loc"):
                if state.errors:
                    card(name, name.upper(), "N/A", "git unavailable")
                else:
                    card(name, name.upper(), "—", "Loading…")
        if hub:
            ic, pc = (
                Counter(x["state"] for x in hub["issues"]),
                Counter(x["state"] for x in hub["prs"]),
            )
            samples = [
                x for x in hub["samples"] if start <= stamp(x["merged"]) <= state.now
            ]
            card(
                "issues",
                "ISSUES · observed",
                f"{ic['open']:,} open",
                f"{ic['closed']} closed / {len(hub['issues'])} total",
            )
            card(
                "prs",
                "PULL REQUESTS · observed",
                f"{pc['merged']:,} merged",
                f"{pc['open']} open / {pc['closed']} closed",
            )
            card(
                "delivery",
                "ISSUE → MERGE · median",
                (
                    f"{statistics.median(x['hours'] for x in samples):.1f} h"
                    if samples
                    else "N/A"
                ),
                f"{len(samples)} linked issues in window",
            )
            self.chart(
                "activity",
                "ISSUES CREATED",
                buckets(
                    [x.get("created_at") for x in hub["issues"]], state.now, state.days
                ),
                f"issues / {bucket_span(state.days)} bucket",
            )
            self.chart(
                "merged",
                "PRs MERGED",
                buckets([x.get("merged_at") for x in hub["prs"]], state.now, state.days),
                f"PRs / {bucket_span(state.days)} bucket",
            )
            # Duration points are actual samples, never zero-filled missing time buckets.
            counts = histogram([x["hours"] for x in samples])
            peak = max((n for _, n in counts), default=0)
            self.dashboard_screen.query_one("#histogram", Static).update(
                "DELIVERY DISTRIBUTION · linked issues\n"
                + "\n".join(
                    f"{label:>8}  "
                    + "━" * round(n / max(1, peak) * 32)
                    + f"  {n} issues"
                    for label, n in counts
                )
            )
            self.chart(
                "delivery",
                "DELIVERY · chronological samples",
                [x["hours"] for x in samples],
                "hours / linked issue",
                decimals=1,
            )
        if git:
            for name, label, note in [
                ("commits", "COMMITS", "reachable from selected ref"),
                ("files", "TRACKED FILES", f"{git['binary']} binary · regular blobs"),
                ("loc", "TEXT LINES", "UTF-8 · includes blank lines"),
            ]:
                card(name, label, f"{git[name]:,}", note)
                self.chart(
                    name,
                    label + " · history",
                    [x[name] for x in git["history"]],
                    name + " / snapshot",
                    note=(
                        f"{pre_history} before first commit" if pre_history else ""
                    ),
                )
        notes = []
        for name, value in state.sources.items():
            if name in ("telemetry", "worktrees", "gates"):
                continue
            notes.append(
                f"{name.upper()} • {value['source']}\nAs of {state.updated[name]:%Y-%m-%d %H:%M:%S} UTC · collected for {state.days}d window · {value.get('coverage', '8 first-parent snapshots; all reachable commit counts')}\n"
                + "\n".join(value["notes"])
            )
        notes.append(
            "Delivery: earliest valid closing PR per issue among fetched links; cross-repository issues included.\nCounts describe fetched records; partial coverage is never a project-wide total. History uses commit timestamps, not file times."
        )
        self.dashboard_screen.query_one("#provenance", Static).update("\n".join(notes))

    def chart(self, name, label, values, unit, decimals=0, note=""):
        """Counts are integers; only measured hours carry a decimal."""
        values = [value for value in values if value is not None]
        self.dashboard_screen.query_one("#label-" + name, Static).update(label)
        self.dashboard_screen.query_one("#spark-" + name, Sparkline).data = values
        self.dashboard_screen.query_one("#range-" + name, Static).update(
            f"{min(values):,.{decimals}f} — {max(values):,.{decimals}f} {unit}\nn={len(values)}"
            + (" · " + note if note else "")
            if values
            else "N/A · no observed samples"
        )

    def fill_table(self, name):
        state = self.tabs[name]
        table = self.dashboard_screen.query_one("#table-" + name, DataTable)
        table.clear()
        needle = (
            self.dashboard_screen.query_one("#filter-" + name, Input)
            .value.casefold()
            .lstrip("#")
        )
        rows = state.sources.get("github", {}).get(name, [])
        self.rows[name] = {str(x["number"]): x for x in rows}
        label = "all"
        if name == "issues":
            label = self.refresh_label_options(rows)
        for row in rows:
            selected_state = self.dashboard_screen.query_one("#state-" + name, Select).value
            date = self.dashboard_screen.query_one("#date-" + name, Select).value
            from datetime import timedelta

            created = stamp(row.get("created_at"))
            in_window = (
                created is not None
                and state.now - timedelta(days=state.days) <= created <= state.now
            )
            labels = issue_labels(row)
            if (
                (selected_state == "all" or row["state"] == selected_state)
                and (date == "all" or in_window)
                and (label == "all" or label in labels)
                and needle
                in f"{row['number']} {row['state']} {row['title']} {' '.join(labels)}".casefold()
            ):
                cells = [str(row["number"]), row["state"], Text(row["title"])]
                if name == "issues":
                    cells.append(Text(", ".join(labels) or "—"))
                cells.append(str(row.get("created_at", "unknown"))[:10])
                table.add_row(*cells, key=str(row["number"]))
        table.border_title = f"{table.row_count} matching {name}" + (
            " · unavailable" if "github" not in state.sources else ""
        )

    def refresh_label_options(self, rows):
        """Offer only observed labels; keep the selection while it is still observed."""
        select = self.dashboard_screen.query_one("#label-issues", Select)
        observed = sorted({label for row in rows for label in issue_labels(row)})
        options = [("All labels", "all")] + [(label, label) for label in observed]
        current = select.value if select.value in observed else "all"
        if [value for _, value in select._options] != [value for _, value in options]:
            select.set_options(options)
        if select.value != current:
            select.value = current
        return current

    def fill_worktrees(self):
        state = self.tabs['worktrees']
        data = state.sources.get("worktrees")
        label = (
            "STALE" if "worktrees" in state.errors and data is not None else "SNAPSHOT"
        )
        message = "UNAVAILABLE · " + state.errors.get(
            "worktrees", "collecting local Git status"
        )
        if data is not None:
            message = (
                f"{label} · as of {data['collected_at']} · "
                + ("PARTIAL" if data["partial"] else "complete within bounds")
                + " · non-atomic, local refs only\nS staged / U unstaged / ? untracked / ! conflicts · path counts"
            )
            if not data["rows"]:
                message += " · no registered worktrees"
            if data["notes"]:
                message += "\n" + "; ".join(data["notes"])
            if "worktrees" in state.errors:
                message += "\n" + state.errors["worktrees"]
        self.dashboard_screen.query_one("#worktree-status", Static).update(message)
        table = self.dashboard_screen.query_one("#table-worktrees", DataTable)
        selected = None
        if table.row_count:
            selected = table.coordinate_to_cell_key(
                table.cursor_coordinate
            ).row_key.value
        position = table.cursor_row
        table.clear()
        needle = self.dashboard_screen.query_one(
            "#filter-worktrees", Input
        ).value.casefold()
        self.rows["worktrees"] = {}
        for row in (data or {}).get("rows", []):
            flags = worktree_flags(row)
            location = row.get("location", row["path"])
            if (
                needle
                not in f"{row['branch']} {row['status']} {location} {row['path']} {flags}".casefold()
            ):
                continue
            self.rows["worktrees"][row["path"]] = row
            counts = row["counts"]
            table.add_row(
                Text(("● " if row["current"] else "") + row["branch"]),
                row["status"],
                (
                    " / ".join(
                        str(counts[k])
                        for k in ("staged", "unstaged", "untracked", "conflicts")
                    )
                    if counts is not None
                    else "N/A"
                ),
                Text(location),
                divergence_text(row["base_divergence"]),
                divergence_text(row["upstream_divergence"]),
                Text(flags),
                key=row["path"],
            )
        keys = list(self.rows["worktrees"])
        if keys:
            table.move_cursor(
                row=(
                    keys.index(selected)
                    if selected in keys
                    else min(position, len(keys) - 1)
                )
            )
        table.border_title = f"{table.row_count} matching worktrees · ● current root"

    def on_input_changed(self, event):
        if event.input.id == "filter-worktrees":
            self.fill_worktrees()

        if event.input.id in ("filter-issues", "filter-prs"):
            self.fill_table(event.input.id.removeprefix("filter-"))

    def on_data_table_row_selected(self, event):
        name = event.data_table.id.removeprefix("table-")
        if name == "worktrees":
            self.push_screen(
                WorktreeDetails(
                    self.rows[name][str(event.row_key.value)],
                    self.tabs[name].sources[name]["collected_at"],
                )
            )
        elif name == "sessions":
            self.push_screen(
                SessionDetails(
                    self.tabs['agents'].sources["telemetry"]["sessions"][int(event.row_key.value)]
                )
            )
        elif name in self.rows:
            self.push_screen(Details(self.rows[name][str(event.row_key.value)]))

    def on_select_changed(self, event):
        if event.select.id and event.select.id.startswith(("state-", "date-", "label-")):
            self.fill_table(event.select.id.split("-", 1)[1])

    async def on_tree_node_selected(self, event):
        if event.node.data:
            entry = event.node.data
            if self.options.demo:
                content, note = (
                    "// Offline demonstration\nmodule uart(input logic clk);\nendmodule",
                    "DEMO · synthetic content",
                )
            else:
                try:
                    content, note = await asyncio.to_thread(
                        read_blob, self.options.root, entry["oid"], Runner()
                    )
                except CollectionError as exc:
                    content, note = None, str(exc)
            self.push_screen(FileDetails(entry["path"], content, note))

    def render_telemetry(self, start):
        state = self.tabs['agents']
        data = state.sources.get("telemetry")
        if not data:
            self.dashboard_screen.query_one("#telemetry", Static).update(
                "Local session metadata unavailable"
                + (
                    " · " + state.errors["telemetry"]
                    if "telemetry" in state.errors
                    else ""
                )
            )
            return
        totals = data["totals"]
        usage = totals["usage"]
        measured = sum(
            row.get("usage_method", "none") != "none" for row in data["sessions"]
        )
        source_counts = totals["by_source"]
        status = (
            "complete within collector bounds"
            if data["coverage"]["complete"]
            else "PARTIAL · " + "; ".join(data["coverage"]["reasons"])
        )
        token_text = " · ".join(
            (
                f"{key}: {value:,}"
                if isinstance(value, int) and measured
                else f"{key}: N/A"
            )
            for key, value in usage.items()
        )
        self.dashboard_screen.query_one("#telemetry", Static).update(
            f"LOCAL AGENTS · {totals['sessions']} sessions · Codex {source_counts.get('codex', 0)} / Claude {source_counts.get('claude', 0)}\nUsage observed in {measured}/{totals['sessions']} sessions · all collected history · as of {state.updated['telemetry']:%Y-%m-%d %H:%M:%S} UTC · {status}\n{token_text}\nTotal = uncached input + cache read + cache write + output; reasoning is included in output.\nUsage trend below uses selected UTC window; session table uses session start date. Metadata only; no transcripts displayed."
        )
        daily = [
            d
            for d in data["daily"]
            if d["source"] == "all"
            and start.date().isoformat() <= d["date"] <= state.now.date().isoformat()
        ]
        values = [
            d["usage"]["total"]
            for d in daily
            if isinstance(d["usage"].get("total"), int) and measured
        ]
        self.dashboard_screen.query_one("#token-spark", Sparkline).data = values
        self.dashboard_screen.query_one("#token-range", Static).update(
            f"{min(values):,} — {max(values):,} tokens / observed UTC day · {len(values)} days"
            if values
            else "N/A · no token observations in window"
        )
        sessions_per_day = [d.get("sessions", 0) for d in daily]
        self.dashboard_screen.query_one("#session-spark", Sparkline).data = (
            sessions_per_day
        )
        self.dashboard_screen.query_one("#session-range", Static).update(
            f"{min(sessions_per_day)} — {max(sessions_per_day)} sessions / observed UTC day · {len(sessions_per_day)} days"
            if sessions_per_day
            else "N/A · no session observations in window"
        )
        table = self.dashboard_screen.query_one("#table-sessions", DataTable)
        table.clear()
        for index, row in enumerate(data["sessions"]):
            at = stamp(row.get("started_at"))
            if at and not start <= at <= state.now:
                continue
            value = row["usage"].get("total")
            table.add_row(
                row["source"],
                row.get("started_at") or "unknown",
                row["attribution"],
                row.get("model") or "unknown",
                (
                    f"{value:,}"
                    if isinstance(value, int) and row["usage_method"] != "none"
                    else "N/A"
                ),
                "partial" if row["partial"] else "observed",
                key=str(index),
            )
        skills = self.dashboard_screen.query_one("#table-skills", DataTable)
        skills.clear()
        rows = {row["name"]: row for row in data["skills"]["rows"]}
        names = sorted(set(rows) | {row["name"] for row in data["skills"]["inventory"]})
        inventory = {row["name"] for row in data["skills"]["inventory"]}
        for name in names:
            row = rows.get(name, {})
            skills.add_row(
                Text(name),
                "yes" if name in inventory else "no",
                str(row.get("invoked", 0)),
                str(row.get("read", 0)),
                str(row.get("sessions_mention_only", 0)),
                str(row.get("sessions_with_evidence", 0)),
            )


class FileDetails(ModalScreen):
    BINDINGS = [("escape", "dismiss", "Close")]

    def __init__(self, path, content, note):
        super().__init__()
        self.path, self.content, self.note = path, content, note

    def compose(self):
        with VerticalScroll(id="detail"):
            yield Static(self.path, id="detail-title", markup=False)
            yield Static(self.note, markup=False)
            if self.content is not None:
                yield Static(
                    Syntax(
                        self.content,
                        Syntax.guess_lexer(self.path, self.content),
                        theme="monokai",
                        line_numbers=True,
                        word_wrap=True,
                    )
                )
            yield Static("Esc  Close", classes="muted")


class SessionDetails(ModalScreen):
    BINDINGS = [("escape", "dismiss", "Close")]

    def __init__(self, row):
        super().__init__()
        self.row = row

    def compose(self):
        with VerticalScroll(id="detail"):
            yield Static(
                f"{self.row['source'].upper()} · session metadata",
                id="detail-title",
                markup=False,
            )
            yield Static(
                "\n".join(
                    f"{key}: {self.row.get(key, 'unavailable')}"
                    for key in (
                        "model",
                        "started_at",
                        "ended_at",
                        "attribution",
                        "worktree",
                        "branch",
                        "turns",
                        "tool_calls",
                        "usage_method",
                        "partial",
                    )
                ),
                markup=False,
            )
            yield Static(
                "TOKEN CATEGORIES\n"
                + "\n".join(
                    (
                        f"{key}: {value:,}"
                        if isinstance(value, int)
                        and self.row.get("usage_method") != "none"
                        else f"{key}: unavailable"
                    )
                    for key, value in self.row["usage"].items()
                ),
                markup=False,
            )
            yield Static(
                "SKILL EVIDENCE\n"
                + "\n".join(
                    f"{key}: {', '.join(value) or 'none observed'}"
                    for key, value in self.row["skills"].items()
                ),
                markup=False,
            )
            yield Static("Esc  Close", classes="muted")


def divergence_text(value):
    return f"{value['ahead']} / {value['behind']}" if value is not None else "N/A"


def worktree_flags(row):
    flags = [key for key in ("locked", "prunable") if row[key] is not None]
    if row["bare"]:
        flags.append("bare")
    if row.get("nested"):
        flags.append("nested")
    if row["errors"]:
        flags.append("partial")
    return ", ".join(flags) or "—"


class WorktreeDetails(ModalScreen):
    BINDINGS = [("escape", "dismiss", "Close")]

    def __init__(self, row, collected_at):
        super().__init__()
        self.row, self.collected_at = row, collected_at

    def compose(self):
        row = self.row
        with VerticalScroll(id="detail"):
            yield Static(row["path"], id="detail-title", markup=False)
            yield Static(
                f"Location: {row.get('location', row['path'])} relative to the main checkout"
                + (" · nested inside another registered worktree" if row.get("nested") else "")
                + "\n"
                f"Snapshot {self.collected_at} · non-atomic local observations\n"
                f"Branch: {row['branch']} · {row['status']} · {worktree_flags(row)}\n"
                f"HEAD: {row['head'] or 'N/A'}\n"
                f"Base: {row['base']} · ahead / behind: {divergence_text(row['base_divergence'])}\n"
                f"Upstream: {row['upstream'] or 'N/A'} · ahead / behind: {divergence_text(row['upstream_divergence'])}\n"
                + "\n".join(
                    f"{key}: {row[key] if row[key] is not None else 'not set'}"
                    for key in ("locked", "prunable")
                )
                + "\n"
                + (
                    str(row["counts"])
                    if row["counts"] is not None
                    else "Path counts: N/A"
                )
                + "\n"
                + "\n".join(row["errors"]),
                markup=False,
            )
            yield Static(
                "CHANGED PATHS · status metadata only · "
                + (
                    f"showing {len(row['files'])}/{row['file_total']}"
                    if row["file_total"] is not None
                    else "unavailable"
                )
                + (
                    " · TRUNCATED"
                    if row["file_total"] is not None
                    and row["file_total"] > len(row["files"])
                    else ""
                )
                + "\n"
                + "\n".join(
                    f"{entry['status']} {entry['path']!r}"
                    + (f" ← {entry['from']!r}" if entry["from"] is not None else "")
                    for entry in row["files"]
                ),
                markup=False,
            )
            yield Static("Esc  Close", classes="muted")

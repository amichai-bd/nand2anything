"""Independent presentation snapshots; collectors never own tab freshness."""
from dataclasses import dataclass, field
from datetime import datetime


TAB_SOURCES = {
    'overview': ('github', 'git'), 'issues': ('github',), 'prs': ('github',),
    'files': ('git',), 'agents': ('telemetry',), 'worktrees': ('worktrees',),
    'gates': ('gates',),
}


def duration(seconds):
    seconds = max(0, int(seconds))
    return f'{seconds // 3600:02}:{seconds // 60 % 60:02}:{seconds % 60:02}'


@dataclass
class TabRefresh:
    days: int
    now: datetime
    sources: dict = field(default_factory=dict)
    updated: dict = field(default_factory=dict)
    errors: dict = field(default_factory=dict)
    started: float | None = None
    last_duration: float | None = None
    success: datetime | None = None
    generation: int = 0

    def describe(self, monotonic_now, wall_now, selected_days):
        degraded = any(value.get('regression', {}).get('available') is False
                       for value in self.sources.values())
        state = ('REFRESHING ' + duration(monotonic_now - self.started)
                 if self.started is not None else 'STALE / FAILED' if self.errors else
                 'DEGRADED' if degraded else
                 'READY' if self.success else 'NEVER REFRESHED')
        notes = []
        if self.days != selected_days:
            notes.append(f'STALE {self.days}d window (selected {selected_days}d)')
        if any(value.get('partial') or
               (isinstance(value.get('coverage'), dict) and not value['coverage'].get('complete', True)) or
               'PARTIAL' in str(value.get('coverage', '')).upper() or
               any('PARTIAL' in note.upper() or 'SHALLOW' in note.upper() for note in value.get('notes', []))
               for value in self.sources.values()):
            notes.append('PARTIAL coverage')
        last = duration(self.last_duration) if self.last_duration is not None else '—'
        success = (f'{self.success:%Y-%m-%d %H:%M:%S} UTC · age '
                   + duration((wall_now - self.success).total_seconds())
                   if self.success else 'never')
        notes.extend(self.errors.values())
        return f'{state} · last {last}\nLast success: {success}' + (
            '\n' + '; '.join(notes) if notes else '')

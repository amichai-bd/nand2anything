"""Small curses setup UI; no imports of downstream tools or device code.

One wizard frame for every screen: `Step k of n — question` on top, the choices made so far,
the current option highlighted (reverse video where the terminal has it), each option's
explanation wrapped under it, and the exact keys in the footer. Attributes are best effort;
the layout never depends on them.
"""
import curses
import textwrap


class Cancelled(Exception):
    pass


def selection_key(key, index, size, selected, multiple=False):
    """Pure navigation reducer, also used by the actual curses loop."""
    if key in (27, '\x1b'):
        raise Cancelled()
    if key in (curses.KEY_UP, 'k'):
        index = (index - 1) % size
    elif key in (curses.KEY_DOWN, 'j'):
        index = (index + 1) % size
    elif key == ' ' and multiple:
        selected = selected ^ {index}
    elif key in ('\n', '\r', curses.KEY_ENTER):
        return index, selected, True
    return index, selected, False


# Line roles for the frame; the screen maps them to attributes it can show.
TITLE, HINT, CHOICE, CURSOR, EXPLAIN, FIELD, ERROR, PLAIN = 'title', 'hint', 'choice', 'cursor', 'explain', 'field', 'error', 'plain'


class Menu:
    def __init__(self, screen):
        self.screen = screen
        screen.keypad(True)
        curses.curs_set(0)
        self.step = None          # (k, n) shown as "Step k of n" when a wizard sets it
        self.notes = []           # (label, value) choices made so far
        self._attrs = self._attributes()

    @staticmethod
    def _attributes():
        try:
            return {TITLE: curses.A_BOLD, HINT: curses.A_DIM, CURSOR: curses.A_REVERSE | curses.A_BOLD,
                    EXPLAIN: curses.A_DIM, FIELD: curses.A_REVERSE, ERROR: curses.A_BOLD, CHOICE: 0, PLAIN: 0}
        except AttributeError:  # attributes are best effort: plain text keeps the same layout
            return {}

    # ----- wizard context -----
    def begin(self, total=None):
        """Start a wizard; `total` may stay unknown until a branch decides it ("Step 1 — ...").
        The caller advances explicitly with `next_step()` once per counted question, so a
        retried path or a sub-question never inflates the number."""
        self.step, self.notes = (0, total), []

    def next_step(self):
        if self.step:
            k, n = self.step
            self.step = (k + 1 if n is None else min(k + 1, n), n)

    def retarget(self, total):
        """A branch decided how many steps there are; keep the count honest ("Step 3 of 5")."""
        if self.step:
            self.step = (min(self.step[0], total), total)

    def note(self, label, value):
        """Record a choice for the 'so far' panel (a later note with the same label replaces it)."""
        self.notes = [(k, v) for k, v in self.notes if k != label] + [(label, value)]

    def header(self, title, width):
        head = []
        if self.step and self.step[0]:
            k, n = self.step
            title = f'Step {k} of {n} — {title}' if n else f'Step {k} — {title}'
        # Titles wrap like explanations: a clipped question ("...no port is opened or prob") misleads.
        head.extend((TITLE, row) for row in (textwrap.wrap(str(title), max(20, width - 2)) or ['']))
        if self.notes:
            head.append((HINT, 'Your choices so far:'))
            for label, value in self.notes:
                shown = value if value else '(none)'
                head.append((PLAIN, f'   {label}: {shown}'))
        head.append((PLAIN, ''))
        return head

    # ----- rendering -----
    def draw(self, title, lines, footer='↑/↓ or j/k move · Enter selects · Space toggles (multiple) · Esc cancels'):
        """`lines` are (role, text) pairs or plain strings."""
        self.screen.erase()
        height, width = self.screen.getmaxyx()
        rows = self.header(title, width) + [line if isinstance(line, tuple) else (PLAIN, line) for line in lines]
        body_rows = max(0, height - 2)
        for row, (role, text) in enumerate(rows[:body_rows]):
            self._put(row, text, role, width)
        self._put(height - 1, footer, HINT, width)
        self.screen.refresh()

    def _put(self, row, text, role, width):
        # User paths must not inject terminal control sequences.
        clean = ''.join(c if c.isprintable() else '?' for c in str(text))
        attr = self._attrs.get(role, 0)
        try:
            if attr:
                self.screen.addnstr(row, 0, clean, max(0, width - 1), attr)
            else:
                self.screen.addnstr(row, 0, clean, max(0, width - 1))
        except curses.error:
            pass  # bottom-right cell or a resize between getmaxyx and draw; redrawn next key

    @staticmethod
    def wrap(text, width):
        """Explanations are wrapped to the terminal, never clipped: an explanation that loses its
        tail ("...nothing is opened or probed") would mislead."""
        return textwrap.wrap(str(text), max(20, width - 8)) if text else []

    def choose(self, title, options, multiple=False, help=None, default=0):
        """One choice per line with its explanation under it; the cursor starts on `default`
        (the recommended or last-saved option) and is highlighted."""
        if not options:
            raise ValueError('No choices available: ' + title)
        index, selected = max(0, min(default, len(options) - 1)), set()
        while True:
            height, width = self.screen.getmaxyx()
            explained = [self.wrap(help[i] if help and i < len(help) else '', width) for i in range(len(options))]
            rows_per_option = 1 + max((len(e) for e in explained), default=0)
            reserved = len(self.header(title, width)) + 2
            capacity = max(1, (height - reserved) // rows_per_option)
            start = max(0, index - capacity + 1)
            lines = []
            for i in range(start, min(len(options), start + capacity)):
                mark = ('[x] ' if i in selected else '[ ] ') if multiple else ''
                lines.append((CURSOR if i == index else CHOICE, (' ▶ ' if i == index else '   ') + mark + str(options[i])))
                lines.extend((EXPLAIN, '      ' + row) for row in explained[i])
            self.draw(title, lines)
            index, selected, done = selection_key(self.screen.get_wch(), index, len(options), selected, multiple)
            if done and (not multiple or selected):
                return [options[i] for i in sorted(selected)] if multiple else options[index]

    def text(self, title, default='', optional=False, help=None):
        """Free text with the explanation above the field; Enter keeps the shown default. A required
        field says so and answers an empty Enter with a visible reason instead of silence."""
        value, error = default, ''
        while True:
            width = self.screen.getmaxyx()[1]
            explanation = [(EXPLAIN, row) for line in (help or []) for row in self.wrap(line, width)]
            marker = '(optional — Enter with an empty field skips it)' if optional else '(required)'
            lines = [*explanation, (HINT, marker), (FIELD, ' ' + value + '▏'),
                     (ERROR, '✗ ' + error) if error else (PLAIN, '')]
            self.draw(title, lines, footer='type to edit · Backspace deletes · Ctrl-U clears · Enter accepts · Esc cancels')
            key = self.screen.get_wch()
            if key in (27, '\x1b'):
                raise Cancelled()
            if key in ('\n', '\r', curses.KEY_ENTER):
                if value or optional:
                    return value
                error = 'a value is required here; type it and press Enter, or Esc to cancel setup'
            elif key in (curses.KEY_BACKSPACE, '\b', '\x7f'):
                value, error = value[:-1], ''
            elif key == '\x15':
                value, error = '', ''
            elif isinstance(key, str) and key.isprintable() and len(value) < 4096:
                value, error = value + key, ''

    def review(self, command):
        """Scrollable exact command readback before an independent confirmation."""
        top = 0
        while True:
            height, width = self.screen.getmaxyx()
            lines = textwrap.wrap(command, max(1, width - 2), replace_whitespace=False) or ['']
            capacity = max(1, height - 5)
            top = max(0, min(top, max(0, len(lines) - capacity)))
            self.draw('Review exact command', lines[top:top + capacity], footer='↑/↓ or j/k scroll · Enter continues · Esc cancels')
            key = self.screen.get_wch()
            if key in (27, '\x1b'):
                raise Cancelled()
            if key in ('\n', '\r', curses.KEY_ENTER):
                return
            if key in (curses.KEY_DOWN, 'j'):
                top += 1
            if key in (curses.KEY_UP, 'k'):
                top -= 1

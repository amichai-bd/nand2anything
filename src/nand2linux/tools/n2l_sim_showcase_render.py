"""Render recorded UART events into time-compressed animated terminal SVGs (#435).

A minimal VT emulator (CR/LF/BS, ESC[H, ESC[2J, ESC[?25l/h, other CSI ignored)
replays the recorded bytes into an 80-column grid; keyframes are taken at a
fixed number of output bytes and each SVG cycles through them with CSS
opacity steps. Frame timing is editorial, not simulated or real time.
"""
import html
import json
import re
from pathlib import Path

COLS, ROWS = 80, 30
CW, LH = 8.4, 17
FOOT = ('Verilator RTL simulation · NOT board evidence · time-compressed playback',
        'UART transcript · SDRAM preloaded (boot-ROM loader skipped) · fast SDRAM model')


class Term:
    def __init__(self, rows):
        self.rows, self.grid, self.r, self.c, self.esc = rows, [[' '] * COLS for _ in range(rows)], 0, 0, ''

    def put(self, ch):
        if self.esc:
            self.esc += ch
            if self.esc == '\x1b[' or (len(self.esc) > 2 and not re.match(r'[A-Za-z]', ch)):
                return
            seq, self.esc = self.esc, ''
            if seq in ('\x1b[H', '\x1b[1;1H'):
                self.r = self.c = 0
            elif seq == '\x1b[2J':
                self.grid = [[' '] * COLS for _ in range(self.rows)]
            return
        if ch == '\x1b':
            self.esc = ch
        elif ch == '\n':
            self.r += 1; self.c = 0
            if self.r >= self.rows:
                self.grid.pop(0); self.grid.append([' '] * COLS); self.r = self.rows - 1
        elif ch == '\r':
            self.c = 0
        elif ch == '\b':
            self.c = max(0, self.c - 1)
        elif ' ' <= ch <= '~':
            if self.c >= COLS:
                self.put('\n')
            self.grid[self.r][self.c] = ch; self.c += 1

    def snap(self):
        return [''.join(row).rstrip() for row in self.grid]


def svg(frames, title, durations, rows):
    w, h = COLS * CW + 24, rows * LH + 86
    total = sum(durations)
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" xml:space="preserve" width="{w:.0f}" height="{h}" viewBox="0 0 {w:.0f} {h}">',
             '<style>text{font-family:"DejaVu Sans Mono",Menlo,Consolas,monospace;font-size:14px;white-space:pre}'
             '.t{fill:#d8f5d0}.h{fill:#9aa5b1;font-size:12px}.f{opacity:0;animation:k %.2fs step-end infinite}.f0{opacity:1}</style>' % total,
             f'<rect width="100%" height="100%" rx="8" fill="#0d1117"/>',
             f'<text class="h" x="12" y="18">{html.escape(title)}</text>']
    keys = []
    t = 0.0
    for i, (lines, d) in enumerate(zip(frames, durations)):
        a, b = t / total * 100, (t + d) / total * 100
        t += d
        keys.append(f'@keyframes k{i}{{0%{{opacity:0}}{a:.3f}%{{opacity:1}}{b:.3f}%{{opacity:0}}}}'
                    if len(frames) > 1 else '')
        style = f' style="animation-name:k{i}"' if len(frames) > 1 else ' style="animation:none"'
        parts.append(f'<g class="f{" f0" if i == 0 else ""}"{style}>')
        for y, line in enumerate(lines):
            if line:
                parts.append(f'<text class="t" x="12" y="{40 + y * LH}">{html.escape(line)}</text>')
        parts.append('</g>')
    parts.insert(2, '<style>' + ''.join(keys) + '</style>')
    parts.append(f'<text class="h" x="12" y="{h - 26}">{html.escape(FOOT[0])}</text>')
    parts.append(f'<text class="h" x="12" y="{h - 10}">{html.escape(FOOT[1])}</text></svg>')
    return '\n'.join(parts)


def stage_frames(events, start, end, rows, nframes, prefill=''):
    term = Term(rows)
    for ch in prefill:
        term.put(ch)
    chunk = events[start:end]
    if not chunk:
        return [term.snap()], [0, 0]
    step = max(1, len(chunk) // nframes)
    frames, cyc = [], []
    for i, (c, ch) in enumerate(chunk, 1):
        term.put(ch)
        if i % step == 0 or i == len(chunk):
            frames.append(term.snap()); cyc.append(c)
    return frames, [chunk[0][0], chunk[-1][0]]


def render(work, out, runs=('test',), gif=False):
    """Stages from the first run; a later run's steps replace same-named stages."""
    data = json.loads((work / runs[0] / 'events.json').read_text())
    ev, marks = data['events'], data['marks']
    later = [json.loads((work / r / 'events.json').read_text()) for r in runs[1:]]
    text = ''.join(ch for _, ch in ev)
    out.mkdir(parents=True, exist_ok=True)
    linux = text.find('Linux version')
    shell = next(m for m in marks if m.get('step') == 'pwd')['offset']
    stages = [('boot-banner', 0, linux, 'OpenSBI v1.3 banner (boot-ROM loader skipped: SDRAM preloaded)', 24, 18),
              ('linux-boot', linux, shell, 'Linux 6.12 boot to BusyBox root shell', 24, 30)]
    sources = {}
    for run, d in [(runs[0], data)] + list(zip(runs[1:], later)):
        for m in d['marks']:
            if 'step' in m:
                sources[m['step']] = (run, d['events'], d['marks'], m)
    for step, (run, events, ms, m) in sources.items():
        e = next(x for x in ms if x.get('step_end') == step)
        n = {'donut': 40, 'top': 16}.get(step, 6)
        stages.append((step, m['offset'], e['offset'], f'# {step}', ROWS if step in ('top', 'donut') else 10, n, events, run))
    stages[0] += (ev, runs[0]); stages[1] += (ev, runs[0])
    report = []
    for name, a, b, title, rows, n, events, run in stages:
        frames, (c0, c1) = stage_frames(events, a, b, rows, n)
        secs = (c1 - c0) / 25e6
        hold = [0.35] * (len(frames) - 1) + [2.5]
        label = f'{title} — {c1 - c0:,} cycles = {secs:.2f} s simulated time at 25 MHz'
        (out / f'{name}.svg').write_text(svg(frames, label, hold, rows))
        if gif:
            gif_out(frames, label, hold, rows, out / f'{name}.gif')
        report.append({'stage': name, 'run': run, 'bytes': b - a, 'cycles': [c0, c1], 'simulated_seconds': round(secs, 3),
                       'frames': len(frames), 'svg_bytes': (out / f'{name}.svg').stat().st_size,
                       'gif_bytes': (out / f'{name}.gif').stat().st_size if gif else None})
    (work / 'render.json').write_text(json.dumps(report, indent=1))
    print(json.dumps(report, indent=1))


GIF_FRAMES = {'boot-banner': 3, 'linux-boot': 4, 'top': 4, 'donut': 8, 'pwd': 4, 'echo': 4}


def gif_out(frames, label, hold, rows, path):
    """Rasterise each keyframe's static SVG (cairosvg) and assemble a looping GIF."""
    import io
    import cairosvg
    from PIL import Image
    cap = GIF_FRAMES.get(path.stem, 6)   # 256 KiB budget across all six GIFs
    if len(frames) > cap:
        keep = sorted({round(i * (len(frames) - 1) / (cap - 1)) for i in range(cap)})
        frames, hold = [frames[i] for i in keep], [0.6] * (len(keep) - 1) + [2.5]
    imgs = [Image.open(io.BytesIO(cairosvg.svg2png(bytestring=svg([f], label, [1], rows).encode())))
            .convert('P', palette=Image.ADAPTIVE, colors=4) for f in frames]
    imgs[0].save(path, save_all=True, append_images=imgs[1:], loop=0,
                 duration=[int(d * 1000) for d in hold], optimize=True)

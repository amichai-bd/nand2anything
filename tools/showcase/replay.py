"""Animated SVG replay of one real `tools/build/regress.py run` summary.json.

Every line is an outcome recorded in the summary; entries appear in ascending
recorded duration on a compressed timeline (not real time). Any result other
than PASS is drawn as recorded, never hidden: FAIL red, anything else amber.
"""
from __future__ import annotations

from html import escape
import re

WIDTH, LINE, TOP, SPAN = 1100, 17, 78, 8.0


def entry_label(key: str) -> str:
    name = key.split(":", 1)[1] if ":" in key else key
    name = re.sub(r"^src/nand2[a-z]+/", "", name)
    return name.replace("tools/tests/", "").replace(":test", "")


def clip(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[:limit - 1] + "…"


def command(area: str, jobs: int) -> str:
    return f"python3 tools/build/regress.py run --area {area} --level level0 --jobs {jobs}"


def render(summary: dict, cfg: dict, area: str, summary_path: str) -> str:
    outs = sorted(summary["outcomes"].items(), key=lambda kv: (kv[1]["elapsed"], kv[0]))
    n = len(outs)
    if not n:
        raise ValueError(f"{summary_path}: summary records no outcomes")
    counts: dict[str, int] = {}
    for _, v in outs:
        counts[v["result"]] = counts.get(v["result"], 0) + 1
    passed = counts.get("PASS", 0)
    rows = (n + 1) // 2
    height = TOP + rows * LINE + 46
    el = []
    for i, (key, v) in enumerate(outs):
        col, row = divmod(i, rows)
        x, y = 24 + col * 540, TOP + row * LINE
        delay = 0.6 + SPAN * i / max(n - 1, 1)
        cls = {"PASS": "p", "FAIL": "f"}.get(v["result"], "w")
        el.append(f'<g class="r" style="animation-delay:{delay:.2f}s">'
                  f'<text x="{x}" y="{y}" class="{cls}">{escape(v["result"][:7])}</text>'
                  f'<text x="{x + 66}" y="{y}">{escape(clip(entry_label(key), 56))}</text>'
                  f'<text x="{x + 520}" y="{y}" class="d">{v["elapsed"]:.1f}s</text></g>')
    tally = " · ".join(f"{c} {r}" for r, c in sorted(counts.items()) if r != "PASS")
    final = f"{passed}/{n} PASS" + (f" · {tally}" if tally else "")
    final += f" · wall {summary['elapsed']:.1f}s · exit {summary['returncode']}"
    css = ("text{font-family:ui-monospace,Menlo,Consolas,monospace;font-size:12px;fill:#c9d1d9}"
           ".p{fill:#3fb950;font-weight:700}.f{fill:#f85149;font-weight:700}.w{fill:#d29922;font-weight:700}"
           ".d{fill:#8b949e;text-anchor:end}.c{fill:#58a6ff}.h{fill:#8b949e}"
           ".r{opacity:0;animation:show .2s forwards}@keyframes show{to{opacity:1}}"
           "@media (prefers-reduced-motion:reduce){.r{opacity:1;animation:none}}")
    status = "p" if passed == n and summary["returncode"] == 0 else ("f" if counts.get("FAIL") else "w")
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {WIDTH} {height}" width="{WIDTH}" height="{height}" role="img" '
            f'aria-label="Replay of a real {escape(area)} level0 regression run: {passed} of {n} entries passed">'
            f'<style>{css}</style><rect width="{WIDTH}" height="{height}" rx="10" fill="#0d1117"/>'
            f'<text x="24" y="30" class="c">$ {escape(command(area, cfg["jobs"]))}</text>'
            f'<text x="24" y="52" class="h">revision {escape(cfg["revision"])} · {escape(cfg["host"])} · {n} entries · '
            'replay compressed, ordered by recorded duration</text>'
            + "".join(el) +
            f'<g class="r" style="animation-delay:{0.8 + SPAN:.2f}s"><text x="24" y="{height - 20}" class="{status}">'
            f'{escape(final)}</text><text x="1076" y="{height - 20}" class="d">record: {escape(summary_path)}</text></g></svg>\n')

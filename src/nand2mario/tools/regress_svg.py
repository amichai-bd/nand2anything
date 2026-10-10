#!/usr/bin/env python3
"""Animated SVG replay of one real `regress.py run` summary.json.

Every line is an outcome recorded by tools/build/regress.py; entries appear in
ascending recorded duration, replayed on a compressed timeline (not real time).
"""
import argparse, json
from html import escape


def render(summary, command, revision):
    outs = sorted(summary["outcomes"].items(), key=lambda kv: kv[1]["elapsed"])
    n = len(outs)
    passed = sum(v["result"] == "PASS" for _, v in outs)
    rows = (n + 1) // 2
    W, lh, top = 1100, 17, 78
    H = top + rows * lh + 56
    span = 8.0
    el = []
    for i, (k, v) in enumerate(outs):
        col, row = divmod(i, rows)
        x, y = 24 + col * 540, top + row * lh
        delay = 0.6 + span * i / max(n - 1, 1)
        ok = v["result"] == "PASS"
        name = k.split(":", 1)[1] if ":" in k else k
        name = name.replace("src/nand2mario/tools/tests/", "").replace(":test", "")
        el.append(f'<g class="r" style="animation-delay:{delay:.2f}s">'
                  f'<text x="{x}" y="{y}" class="{"p" if ok else "f"}">{escape(v["result"])}</text>'
                  f'<text x="{x+46}" y="{y}">{escape(name[:56])}</text>'
                  f'<text x="{x+520}" y="{y}" class="d">{v["elapsed"]:.1f}s</text></g>')
    fin = 0.8 + span
    css = ("text{font-family:ui-monospace,Menlo,Consolas,monospace;font-size:12px;fill:#c9d1d9}"
           ".p{fill:#3fb950;font-weight:700}.f{fill:#f85149;font-weight:700}.d{fill:#8b949e;text-anchor:end}"
           ".c{fill:#58a6ff}.h{fill:#8b949e}"
           ".r{opacity:0;animation:show .2s forwards}"
           "@keyframes show{to{opacity:1}}")
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" role="img" '
            f'aria-label="Replay of a real nand2mario regression run: {passed} of {n} entries passed">'
            f'<style>{css}</style><rect width="{W}" height="{H}" rx="10" fill="#0d1117"/>'
            f'<text x="24" y="30" class="c">$ {escape(command)}</text>'
            f'<text x="24" y="52" class="h">revision {escape(revision)} · {n} entries · replay compressed, ordered by recorded duration</text>'
            + "".join(el) +
            f'<g class="r" style="animation-delay:{fin:.2f}s"><text x="24" y="{H-20}" class="{"p" if passed == n else "f"}">'
            f'{passed}/{n} PASS · wall {summary["elapsed"]:.1f}s · exit {summary["returncode"]}</text></g></svg>\n')


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--summary", required=True)
    ap.add_argument("--command", required=True)
    ap.add_argument("--revision", required=True)
    ap.add_argument("--output", required=True)
    a = ap.parse_args(argv)
    open(a.output, "w").write(render(json.load(open(a.summary)), a.command, a.revision))


if __name__ == "__main__":
    main()

"""Static SVG of one elaborated RTL instance hierarchy from a published rtl_diagram JSON.

Every box is an elaborated instance of the configured profile; nothing is drawn
that the JSON does not contain and no connections are drawn. The boxes are the
children of the profile top, except that an instance named in `expand` is
replaced by its own children (so a board top can show its SoC's blocks). Each
box lists its direct children; identical (name, module) siblings collapse into
one `xN` line. Lanes are assigned by the first matching rule: a rule matches by
glob on the module's source path, or (`top_level`) any box whose parent is the
profile top. LOC is the subtree sum of the diagram's definition-span metric.
"""
from __future__ import annotations

from fnmatch import fnmatch
from html import escape

WIDTH, MARGIN, GAP, PAD = 1100, 24, 12, 16
CHAR = 0.61  # monospace advance per px of font size, for truncation only


def clip(text: str, px: float, size: float) -> str:
    limit = max(int(px / (size * CHAR)), 4)
    return text if len(text) <= limit else text[:limit - 1] + "…"


def short(module: str) -> str:
    return module.split("__")[0]


def profile_of(doc: dict, name: str) -> dict:
    for prof in doc["profiles"]:
        if prof["name"] == name:
            return prof
    raise ValueError(f"profile {name!r} not in diagram")


def boxes(prof: dict, expand: list[str]):
    inst = {i["id"]: i for i in prof["instances"]}
    top = next(i for i in prof["instances"] if i["parent"] is None)
    out, expanded, queue = [], [], list(top["children"])
    while queue:
        node = inst[queue.pop(0)]
        if node["name"] in expand and node["children"]:
            expanded.append(node)
            queue = list(node["children"]) + queue
        else:
            out.append(node)
    missing = sorted(set(expand) - {n["name"] for n in expanded})
    if missing:
        raise ValueError(f"expand names no instance with children: {missing}")
    return inst, top, out, expanded


def render(doc: dict, cfg: dict, source_path: str) -> str:
    prof = profile_of(doc, cfg["profile"])
    mods = dict(prof["modules"])
    for key, mod in prof["modules"].items():
        mods.setdefault(mod.get("orig_name", key), mod)
    inst, top, items, expanded = boxes(prof, cfg.get("expand", []))
    lanes_cfg = cfg["lanes"]

    def source(node):
        return mods.get(node["module"], {}).get("source", "")

    def loc(node):
        own = mods.get(node["module"], {}).get("loc", 0)
        return own + sum(loc(inst[c]) for c in node["children"])

    def lane_of(node):
        for k, lane in enumerate(lanes_cfg):
            if lane.get("top_level") and node["parent"] == top["id"]:
                return k
            if any(fnmatch(source(node), g) for g in lane.get("sources", [])):
                return k
        raise ValueError(f"no lane matches {node['name']} ({source(node)})")

    lanes = [[] for _ in lanes_cfg]
    for node in items:
        lanes[lane_of(node)].append(node)
    n = len(lanes_cfg)
    colw = (WIDTH - 2 * MARGIN - GAP * (n - 1)) / n
    y0, body, bottoms = 92, [], []
    for k, lane in enumerate(lanes_cfg):
        x = MARGIN + k * (colw + GAP)
        y = y0 + 34
        color = lane["color"]
        body.append(f'<text x="{x + colw / 2:.1f}" y="{y0 + 20}" class="lane">{escape(clip(lane["title"], colw, 14))}</text>')
        for node in lanes[k]:
            groups: dict[tuple[str, str], int] = {}
            for c in node["children"]:
                key = (inst[c]["name"], short(inst[c]["module"]))
                groups[key] = groups.get(key, 0) + 1
            h = 46 + 15 * len(groups)
            body.append(f'<rect x="{x:.1f}" y="{y}" width="{colw:.1f}" height="{h}" rx="8" fill="#fff" stroke="{color}" stroke-width="2"/>')
            body.append(f'<rect x="{x:.1f}" y="{y}" width="6" height="{h}" rx="3" fill="{color}"/>')
            tag = f"{loc(node)} LOC"
            body.append(f'<text x="{x + colw - 10:.1f}" y="{y + 20}" class="loc">{tag}</text>')
            name_px = colw - PAD - 16 - len(tag) * 11 * CHAR
            body.append(f'<text x="{x + PAD:.1f}" y="{y + 20}" class="inst">{escape(clip(node["name"], name_px, 14))}</text>')
            body.append(f'<text x="{x + PAD:.1f}" y="{y + 36}" class="mod">{escape(clip(short(node["module"]), colw - PAD - 8, 11))}</text>')
            for row, ((name, module), count) in enumerate(groups.items()):
                label = f"└ {name} : {module}" + (f" ×{count}" if count > 1 else "")
                body.append(f'<text x="{x + PAD + 10:.1f}" y="{y + 52 + 15 * row}" class="kid">{escape(clip(label, colw - PAD - 18, 10.5))}</text>')
            y += h + 10
        bottoms.append(y)
    height = max(bottoms) + 40
    stats = prof["stats"]
    title = cfg.get("title") or f"{top['module']} — elaborated RTL hierarchy"
    via = ""
    if expanded:
        via = " Expanded: " + ", ".join(f"{e['name']} ({short(e['module'])})" for e in expanded) + "."
    head = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {WIDTH} {height}" width="{WIDTH}" height="{height}" '
            f'role="img" aria-label="{escape(top["module"])} elaborated instance hierarchy">'
            '<style>text{font-family:ui-monospace,Menlo,Consolas,monospace;fill:#222}'
            '.t{font-size:22px;font-weight:700}.s{font-size:12px;fill:#555}'
            '.lane{font-size:14px;font-weight:700;text-anchor:middle}.inst{font-size:14px;font-weight:700}'
            '.mod{font-size:11px;fill:#666}.kid{font-size:10.5px;fill:#444}.loc{font-size:11px;fill:#888;text-anchor:end}</style>'
            f'<rect width="{WIDTH}" height="{height}" rx="10" fill="#f6f8fa" stroke="#d0d7de"/>'
            f'<text x="{MARGIN}" y="38" class="t">{escape(title)}</text>'
            f'<text x="{MARGIN}" y="60" class="s">{stats["instances"]} instances, {stats["modules"]} modules, depth {stats["max_depth"]}; '
            f'Verilator-elaborated by tools/rtl_diagram (profile "{escape(prof["name"])}").</text>'
            f'<text x="{MARGIN}" y="76" class="s">Containment only, no connections drawn; LOC = subtree definition-span lines.{escape(via)}</text>')
    foot = (f'<text x="{MARGIN}" y="{height - 14}" class="s">Source: {escape(source_path)} · '
            f'identity {prof["identity_sha256"][:12]}</text></svg>\n')
    return head + "".join(body) + foot

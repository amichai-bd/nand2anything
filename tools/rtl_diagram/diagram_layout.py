"""Deterministic layered placement for elaborated instance trees.

Rules, in priority order:

1. Depth is the vertical layer, counted along parent-instance edges (never
   by path dots, so generate scopes add no level): the top sits at the top
   row and each child sits exactly one row below its parent.
2. Every instance box has area ``min + (max - min) * (1 - exp(-loc/scale))``
   using the module definition LOC, so area grows monotonically with LOC and
   stays inside a bounded, clickable range. Repeated instances of one module
   share the same box size.
3. Siblings are ordered by shared parent-scope nets: a greedy pass keeps
   instances that share nets adjacent, which shortens sibling links and
   reduces edge crossings. Nets touching more than ``max_fanout`` siblings
   (clocks, resets, broadcast buses) are ignored for ordering and links.
4. Each subtree occupies a contiguous horizontal band whose width is the
   larger of its own box and its children's bands; parents are centered on
   their children. Boxes never overlap.

The input order of instances is the elaboration order, and every tie is broken
by that order, so identical inputs produce identical layouts.
"""

from __future__ import annotations

import math
from typing import Any

H_GAP = 28.0
V_GAP = 72.0
MARGIN = 40.0


def box_size(loc: int, scaling: dict[str, Any]) -> tuple[float, float]:
    minimum = float(scaling["min_area_px2"])
    maximum = float(scaling["max_area_px2"])
    scale = float(scaling["loc_scale"])
    ratio = float(scaling["aspect_ratio"])
    area = minimum + (maximum - minimum) * (1.0 - math.exp(-max(loc, 0) / scale))
    width = math.sqrt(area * ratio)
    height = area / width
    return round(width, 2), round(height, 2)


def sibling_links(instances: list[dict[str, Any]], max_fanout: int) -> list[tuple[int, int, int]]:
    """Pairs of sibling instance ids that share a parent-scope net."""
    links: dict[tuple[int, int], int] = {}
    for parent in instances:
        children = parent["children"]
        if len(children) < 2:
            continue
        users: dict[str, list[int]] = {}
        for child in children:
            for net in instances[child]["nets"]:
                users.setdefault(net, []).append(child)
        for members in users.values():
            if len(members) < 2 or len(members) > max_fanout:
                continue
            for i, a in enumerate(members):
                for b in members[i + 1 :]:
                    key = (min(a, b), max(a, b))
                    links[key] = links.get(key, 0) + 1
    return sorted((a, b, count) for (a, b), count in links.items())


def order_siblings(children: list[int], weights: dict[tuple[int, int], int]) -> list[int]:
    """Greedy chain ordering: repeatedly append the unplaced sibling most
    connected to the current chain ends; deterministic tie-break by input order."""
    if len(children) <= 2:
        return list(children)
    remaining = list(children)
    chain = [remaining.pop(0)]
    while remaining:
        best: int | None = None
        best_score = -1
        best_end = "tail"
        for candidate in remaining:
            for end_name, end in (("tail", chain[-1]), ("head", chain[0])):
                score = weights.get((min(candidate, end), max(candidate, end)), 0)
                if score > best_score:
                    best, best_score, best_end = candidate, score, end_name
        assert best is not None
        remaining.remove(best)
        if best_end == "tail":
            chain.append(best)
        else:
            chain.insert(0, best)
    return chain


def layout(model: dict[str, Any], scaling: dict[str, Any], max_fanout: int) -> dict[str, Any]:
    instances = model["instances"]
    modules = model["modules"]
    sizes = {inst["id"]: box_size(modules[inst["module"]]["loc"], scaling) for inst in instances}
    links = sibling_links(instances, max_fanout)
    weights = {(a, b): count for a, b, count in links}
    ordered_children: dict[int, list[int]] = {
        inst["id"]: order_siblings(inst["children"], weights) for inst in instances
    }

    band: dict[int, float] = {}

    def measure(node: int) -> float:
        own = sizes[node][0]
        kids = ordered_children[node]
        if not kids:
            band[node] = own
            return own
        total = sum(measure(kid) for kid in kids) + H_GAP * (len(kids) - 1)
        band[node] = max(own, total)
        return band[node]

    positions: dict[int, dict[str, float]] = {}
    row_height: dict[int, float] = {}

    depths: dict[int, int] = {}
    for inst in instances:  # elaboration order lists parents before children
        parent = inst["parent"]
        depths[inst["id"]] = 0 if parent is None else depths[parent] + 1

    def depth_of(node: int) -> int:
        return depths[node]

    for inst in instances:
        depth = depth_of(inst["id"])
        row_height[depth] = max(row_height.get(depth, 0.0), sizes[inst["id"]][1])
    row_top: dict[int, float] = {}
    y = MARGIN
    for depth in sorted(row_height):
        row_top[depth] = y
        y += row_height[depth] + V_GAP
    total_height = y - V_GAP + MARGIN

    def place(node: int, left: float) -> None:
        width, height = sizes[node]
        depth = depth_of(node)
        span = band[node]
        x = left + (span - width) / 2.0
        positions[node] = {"x": round(x, 2), "y": round(row_top[depth], 2), "w": width, "h": height}
        kids = ordered_children[node]
        if not kids:
            return
        kids_width = sum(band[kid] for kid in kids) + H_GAP * (len(kids) - 1)
        cursor = left + (span - kids_width) / 2.0
        for kid in kids:
            place(kid, cursor)
            cursor += band[kid] + H_GAP

    measure(0)
    place(0, MARGIN)
    total_width = band[0] + 2 * MARGIN
    return {
        "width": round(total_width, 2),
        "height": round(total_height, 2),
        "nodes": {str(node): positions[node] for node in sorted(positions)},
        "order": {str(node): kids for node, kids in ordered_children.items() if kids},
        "sibling_links": [[a, b, count] for a, b, count in links],
        "rows": {str(depth): {"top": round(top, 2), "height": round(row_height[depth], 2)} for depth, top in row_top.items()},
    }


def overlaps(layout_data: dict[str, Any]) -> list[tuple[str, str]]:
    """Return overlapping node pairs; used by tests and the self-check."""
    nodes = list(layout_data["nodes"].items())
    found: list[tuple[str, str]] = []
    for i, (a, pa) in enumerate(nodes):
        for b, pb in nodes[i + 1 :]:
            if pa["x"] < pb["x"] + pb["w"] and pb["x"] < pa["x"] + pa["w"] and pa["y"] < pb["y"] + pb["h"] and pb["y"] < pa["y"] + pa["h"]:
                found.append((a, b))
    return found

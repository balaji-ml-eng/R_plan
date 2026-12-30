"""Sewer network under the roads: one pipe along each road, manholes, and levels that fall by gravity.

Planning level. Pipe diameter and loads still need a public health engineer.
"""
from __future__ import annotations

import heapq
import math

from shapely.geometry import LineString, Point, Polygon
from shapely.ops import unary_union

COVER = 1.05        # ground to the bottom of the pipe at its start, m
FALL = 150          # 200 mm pipe at 1 in 150
SPACING = 30.0      # longest run between two manholes, m


def _segments(lines: list) -> list:
    """The road centre lines cut at junctions and into runs no longer than SPACING."""
    joined = unary_union(lines)
    out = []
    for line in getattr(joined, "geoms", [joined]):
        if line.length < 0.5:
            continue
        n = math.ceil(line.length / SPACING)
        pts = [line.interpolate(line.length * i / n) for i in range(n + 1)]
        out += [((p.x, p.y), (q.x, q.y)) for p, q in zip(pts, pts[1:])]
    return out


def _link(segments: list, plots) -> list:
    """Join roads that do not meet inside the land, crossing as little plot land as possible."""
    out = list(segments)
    while True:
        groups: list[set] = []
        for a, b in out:
            ends = {(round(a[0], 1), round(a[1], 1)), (round(b[0], 1), round(b[1], 1))}
            touching = [g for g in groups if g & ends]
            groups = [g for g in groups if not g & ends] + [ends.union(*touching)]
        if len(groups) < 2:
            return out
        first = max(groups, key=len)
        cost = lambda pair: math.dist(*pair) + 10 * LineString(pair).intersection(plots).length
        a, b = min(((p, q) for p in first for g in groups if g is not first for q in g), key=cost)
        n = math.ceil(math.dist(a, b) / SPACING)
        pts = [(a[0] + (b[0] - a[0]) * i / n, a[1] + (b[1] - a[1]) * i / n) for i in range(n + 1)]
        out += list(zip(pts, pts[1:]))


def sewer(centres: list, target: Point, ground, plots=Polygon()) -> dict | None:
    """Pipes falling towards `target`. `ground(x, y)` is the finished ground level."""
    segments = _segments(centres) if centres else []
    if not segments:
        return None
    segments = _link(segments, plots)
    where: list[tuple[float, float]] = []
    index: dict = {}

    def node(p):
        key = (round(p[0], 1), round(p[1], 1))
        if key not in index:
            index[key] = len(where)
            where.append(p)
        return index[key]

    links: dict[int, list] = {}

    def join(a, b):
        length = math.dist(where[a], where[b])
        links.setdefault(a, []).append((b, length))
        links.setdefault(b, []).append((a, length))

    for a, b in segments:
        i, j = node(a), node(b)
        if i != j:
            join(i, j)
    # The last run goes from the nearest point of the network to the outfall itself.
    nearest = min(range(len(where)), key=lambda i: math.dist(where[i], (target.x, target.y)))
    end = node((target.x, target.y))
    if end != nearest:
        join(end, nearest)

    far, parent = {end: 0.0}, {}
    queue = [(0.0, end)]
    while queue:
        d, a = heapq.heappop(queue)
        if d > far[a]:
            continue
        for b, length in links.get(a, []):
            if d + length < far.get(b, math.inf):
                far[b], parent[b] = d + length, a
                heapq.heappush(queue, (d + length, b))
    # A run that would close a loop starts with its own manhole and drains one way only.
    runs = [(child, up, math.dist(where[child], where[up])) for child, up in parent.items()]
    used = {frozenset((c, u)) for c, u, _ in runs}
    for a in list(links):
        for b, length in links[a]:
            if a in far and frozenset((a, b)) not in used:
                used.add(frozenset((a, b)))
                high, low = (a, b) if far[a] >= far[b] else (b, a)
                head = len(where)
                where.append(where[high])
                far[head] = far[low] + length
                runs.append((head, low, length))

    level = [ground(*p) for p in where]
    invert = {i: level[i] - COVER for i in far}
    # Upstream first, so every pipe arrives above the one it feeds.
    for child, up, length in sorted(runs, key=lambda r: -far[r[0]]):
        invert[up] = min(invert[up], invert[child] - length / FALL)
    depth = {i: level[i] - invert[i] for i in far}
    pipes = []
    for child, up, length in runs:
        arrive = level[up] - (invert[child] - length / FALL)
        pipes.append([round(v, 2) for v in (*where[child], depth[child], *where[up], arrive)])
    return {
        "pipes": pipes,
        "manholes": [{"x": round(where[i][0], 2), "y": round(where[i][1], 2), "depth": round(depth[i], 2),
                      "invert": round(invert[i], 2)} for i in sorted(far, key=lambda i: -far[i]) if i != end],
        "length": round(sum(r[2] for r in runs)),
        "across_plots": round(sum(LineString([where[c], where[u]]).intersection(plots).length for c, u, _ in runs), 1),
        "max_depth": round(max(depth.values()), 2),
        "outfall": {"x": round(target.x, 2), "y": round(target.y, 2), "depth": round(depth[end], 2),
                    "invert": round(invert[end], 2)},
    }

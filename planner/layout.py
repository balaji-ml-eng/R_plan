"""Automatic roads, plots, park and amenity inside a land boundary (metres)."""
from __future__ import annotations

import math
import re

import numpy as np
import shapely
from shapely import affinity
from shapely.geometry import LineString, Point, Polygon, box
from shapely.ops import unary_union
from shapely.prepared import prep

from . import vastu

SQM_PER_ACRE = 4046.8564224
FOOT = 0.3048
# Plot sizes commonly sold in Indian layouts, frontage x depth in feet. Any other size can be typed in.
COMMON_SIZES = ("20x30", "20x40", "30x40", "30x50", "30x60", "40x60", "50x80")
MOST_SIZES = 4


def plot_sizes(text) -> list[tuple[str, float, float]]:
    """"30x40,30x50" -> [(name, frontage, depth)] in metres. Empty when any part is not a sensible plot."""
    out = []
    for part in str(text).split(","):
        found = re.fullmatch(r"\s*(\d{2,3})x(\d{2,3})\s*", part)
        if not found:
            return []
        wide, deep = int(found.group(1)), int(found.group(2))
        if not (15 <= wide <= 100 and 20 <= deep <= 120):
            return []
        if all(name != f"{wide}x{deep}" for name, _, _ in out):
            out.append((f"{wide}x{deep}", wide * FOOT, deep * FOOT))
    return out if len(out) <= MOST_SIZES else []


def road_widths(area_sqm: float, internal: float) -> tuple[float, float]:
    """(internal road, link road) by land size. Starting values for a planner to confirm."""
    acres = area_sqm / SQM_PER_ACRE
    link = internal if acres < 3 else 12 if acres < 30 else 18
    return internal, max(link, internal)


def _parts(geom) -> list:
    if geom.is_empty:
        return []
    return [g for g in getattr(geom, "geoms", [geom]) if g.geom_type == "Polygon" and g.area > 0.5]


def _angles(polygon: Polygon, road_edge: LineString) -> list[float]:
    """Road directions to try: along and across the public road and each long side."""
    pts = list(polygon.simplify(2).exterior.coords)
    sides = sorted(zip(pts, pts[1:]), key=lambda s: -math.dist(*s))[:4]
    (a, b) = road_edge.coords[0], road_edge.coords[-1]
    found: list[float] = []
    for p, q in [(a, b), *sides]:
        base = math.degrees(math.atan2(q[1] - p[1], q[0] - p[0]))
        for ang in ((base + 90) % 180, base % 180):
            if all(min(abs(ang - f), 180 - abs(ang - f)) > 4 for f in found):
                found.append(ang)
    return found[:6]


def _spans(region, line, axis):
    """Intervals (along the given axis) of a straight line that lie inside the region."""
    hit = line.intersection(region)
    out = []
    for g in getattr(hit, "geoms", [hit]):
        if not g.is_empty and g.length > 0:
            b = g.bounds
            out.append((b[axis], b[axis + 2]))
    return out


def _full_width(region, ends, x0, y0, x1, y1, vertical):
    """Road pieces that keep their whole width. Only their ends may be cut at a slant,
    and only where they meet the public road."""
    axis = 1 if vertical else 0
    if vertical:
        sides = [LineString([(x0 + 0.02, y0), (x0 + 0.02, y1)]), LineString([(x1 - 0.02, y0), (x1 - 0.02, y1)])]
    else:
        sides = [LineString([(x0, y0 + 0.02), (x1, y0 + 0.02)]), LineString([(x0, y1 - 0.02), (x1, y1 - 0.02)])]
    pieces = []
    for a0, a1 in _spans(region, sides[0], axis):
        for b0, b1 in _spans(region, sides[1], axis):
            lo, hi = max(a0, b0), min(a1, b1)
            if hi - lo < 8:
                continue
            rect = box(x0, lo, x1, hi) if vertical else box(lo, y0, hi, y1)
            if rect.difference(region).area > 0.5:
                continue
            strip = box(x0, y0, x1, y1).intersection(ends)
            mouths = [g for g in _parts(strip) if g.intersects(rect)]
            pieces += _parts(unary_union([rect, *mouths]))
    return pieces


def _candidate(site, outer, edge_line, sizes, rows, width, link_width, phase, link_at):
    """One grid: vertical roads with plots on both sides, optionally joined by a cross road.

    `rows` is the depth of each row of plots from one side of the land to the other, repeating. Each
    road takes two of them, and sizes that share a row's depth take turns along the road.
    """
    minx, miny, maxx, maxy = site.bounds
    count = len(rows)
    cycle = count if count % 2 else count // 2
    period = sum(width + rows[2 * j % count] + rows[(2 * j + 1) % count] for j in range(cycle))
    roads_x, bands = [], {}
    x, j = minx + phase * period - period, 0
    while x < maxx + period:
        roads_x.append(x)
        bands[x] = (rows[2 * j % count], rows[(2 * j + 1) % count])
        x += width + bands[x][1] + rows[(2 * j + 2) % count]
        j += 1
    access = edge_line.buffer(1.8 + max(0.0, edge_line.distance(site)))
    ends = outer.intersection(edge_line.buffer(width + 2))
    pieces = []
    for x in roads_x:
        pieces += _full_width(site, ends, x, miny - 3, x + width, maxy + 3, True)
    link = None
    if link_at is not None:
        y = miny + link_at * max(0.0, maxy - miny - link_width)
        link = unary_union(_full_width(site, ends, minx - 3, y, maxx + 3, y + link_width, False))
        pieces += _parts(link)
    if not pieces:
        return None
    network = unary_union([p.buffer(0.01, join_style=2) for p in pieces])
    network = unary_union([g for g in _parts(network) if g.intersects(access)])
    if network.is_empty:
        return None

    holder = prep(site.buffer(0.05))
    touching = prep(network.buffer(0.1))
    crossing = prep(network.buffer(-0.05))
    plots, owners = [], []
    used = {name: 0 for name, _, _ in sizes}
    for x in roads_x:
        left, right = bands[x]
        for x0, pd in ((x - left, left), (x + width, right)):
            fronts = [(name, pw) for name, pw, deep in sizes if deep == pd]
            narrowest = min(pw for _, pw in fronts)
            band = box(x0, miny, x0 + pd, maxy)
            for part in _parts(band.intersection(site).difference(network)):
                _, y, _, top = part.bounds
                while y + narrowest <= top + 0.05:
                    # The size sold least so far goes next, if it fits here.
                    for name, pw in sorted(fronts, key=lambda f: used[f[0]]):
                        plot = box(x0, y, x0 + pd, y + pw)
                        if (y + pw <= top + 0.05 and holder.contains(plot) and touching.intersects(plot)
                                and not crossing.intersects(plot)):
                            plots.append(plot)
                            owners.append(x)
                            used[name] += 1
                            y += pw
                            break
                    else:
                        y += 0.5
    if not plots:
        return None
    return {"plots": plots, "owners": owners, "network": network, "roads_x": roads_x, "bands": bands,
            "link": link, "access": access}


def _along(piece, vertical, site, taken, sizes):
    """Plots on both sides of one straight road, frontage along it. Returns them as polygons."""
    if not vertical:
        flip = lambda g: affinity.affine_transform(g, [0, 1, 1, 0, 0, 0])
        return [flip(p) for p in _along(flip(piece), True, flip(site), flip(taken), sizes)]
    x0, y0, x1, y1 = piece.bounds
    holder, road = prep(site.buffer(0.05)), prep(piece.buffer(0.1))
    best = []
    for side in (0, 1):
        rows = []
        # One depth to a row; keep the depth that sells the most ground on this side.
        for depth in dict.fromkeys(d for _, _, d in sizes):
            fronts = [w for _, w, d in sizes if d == depth]
            left = x0 - depth if side == 0 else x1
            free = box(left, y0, left + depth, y1).intersection(site).difference(taken)
            row = []
            for part in _parts(free):
                _, y, _, top = part.bounds
                while y + min(fronts) <= top + 0.05:
                    for wide in sorted(fronts, key=lambda w: sum(abs(p.bounds[3] - p.bounds[1] - w) < 0.05 for p in row)):
                        plot = box(left, y, left + depth, y + wide)
                        if (y + wide <= top + 0.05 and holder.contains(plot) and road.intersects(plot)
                                and plot.intersection(taken).area < 0.05):
                            row.append(plot)
                            y += wide
                            break
                    else:
                        y += 0.5
            rows.append(row)
        best += max(rows, key=lambda r: sum(p.area for p in r))
    return best


def _reaches(road, vertical, network, rooms, width):
    """The parts of a straight road that lead from an existing road out to a piece of open ground."""
    minx, miny, maxx, maxy = road.bounds
    hit = road.intersection(network)
    joins = [(g.bounds[1], g.bounds[3]) if vertical else (g.bounds[0], g.bounds[2])
             for g in _parts(hit) if g.area >= 0.5 * width * width]
    out = {}
    for room in rooms:
        low, high = (room.bounds[1], room.bounds[3]) if vertical else (room.bounds[0], room.bounds[2])
        for a, b in joins:
            span = (a, high) if high > b else (low, b) if low < a else None
            if span:
                cut = box(minx - 1, span[0], maxx + 1, span[1]) if vertical else box(span[0], miny - 1, span[1], maxy + 1)
                for piece in _parts(road.intersection(cut)):
                    out[tuple(round(v) for v in piece.bounds)] = piece
    return list(out.values())


def _branch(cand, site, outer, sizes, width, most=3):
    """Add side roads into land no road reaches. A side road may pass through a row of plots, when the
    plots it opens beyond are worth more than the ones it takes and the ground it covers."""
    network, plots, spurs = cand["network"], list(cand["plots"]), []
    minx, miny, maxx, maxy = site.bounds
    ends = outer.intersection(cand["access"].buffer(width))
    deepest = max(d for _, _, d in sizes)
    step = max(3.0, max(maxx - minx, maxy - miny) / 30)
    for _ in range(most):
        free = site.difference(unary_union([network, *plots]))
        # Worth looking only if a piece of ground could hold a couple of plots.
        rooms = [g for g in _parts(free.buffer(-4, join_style=2).buffer(4, join_style=2)) if g.area >= 250]
        if not rooms:
            break
        found, gain = None, 0.0
        for vertical in (False, True):
            low, high = (minx, maxx) if vertical else (miny, maxy)
            for at in np.arange(low, high - width + 0.01, step):
                if not any((g.bounds[0] - width < at < g.bounds[2]) if vertical else (g.bounds[1] - width < at < g.bounds[3])
                           for g in rooms):
                    continue
                strip = (at, miny - 3, at + width, maxy + 3) if vertical else (minx - 3, at, maxx + 3, at + width)
                for whole in _full_width(site, ends, *strip, vertical):
                    for piece in _reaches(whole, vertical, network, rooms, width):
                        added = piece.difference(network)
                        if added.area < 20:
                            continue
                        reach = piece.buffer(deepest + 1, join_style=2)
                        near = prep(reach)
                        close = [p for p in plots if near.intersects(p)]
                        cut = {id(p) for p in close if p.intersection(piece).area >= 0.05}
                        lost = sum(p.area for p in close if id(p) in cut)
                        taken = unary_union([network.intersection(reach), piece, *[p for p in close if id(p) not in cut]])
                        new = _along(piece, vertical, site, taken, sizes)
                        worth = sum(p.area for p in new) - lost - 0.3 * added.area
                        if len(new) >= 2 and worth > gain + 1:
                            found, gain = (piece, vertical, [p for p in plots if id(p) not in cut] + new), worth
        if not found:
            break
        piece, vertical, plots = found
        network = unary_union([network, piece.buffer(0.01, join_style=2)])
        spurs.append((piece, vertical))
    if not spurs:
        return None
    return {**cand, "network": network, "plots": plots, "spurs": spurs, "owners": [None] * len(plots)}


def _reserve(boundary, cand, need_park, need_amenity, favour=None):
    """Use leftover corners first, then whole plots, until park and amenity areas are met.

    `favour` is (quarter, point): the park is then gathered there instead of far from the public road.
    """
    plots = list(cand["plots"])
    centres = np.array([(p.centroid.x, p.centroid.y) for p in plots])
    free = boundary.difference(unary_union([cand["network"], *plots]))
    corners = [g for g in _parts(free.buffer(-3, join_style=2).buffer(3, join_style=2).intersection(free)) if g.area >= 60]
    near_road = np.array([cand["access"].distance(p.centroid) for p in plots])
    taken = np.zeros(len(plots), dtype=bool)

    def take(need, have, seed_points, far_first):
        chosen = []
        while have < need and not taken.all():
            free_idx = np.nonzero(~taken)[0]
            if seed_points:
                seeds = np.array(seed_points)
                gap = np.min(np.hypot(*(centres[free_idx, None, :] - seeds[None, :, :]).T), axis=0)
                k = free_idx[int(np.argmin(gap))]
            else:
                k = free_idx[int(np.argmax(near_road[free_idx]) if far_first else np.argmin(near_road[free_idx]))]
            taken[k] = True
            chosen.append(plots[k])
            seed_points.append(tuple(centres[k]))
            have += plots[k].area
        return chosen

    corners.sort(key=lambda g: -g.area)
    if favour:
        corners = [g for g in corners if favour[0].contains(g.centroid)]
    park_parts, have = [], 0.0
    for g in corners:
        if have >= need_park:
            break
        park_parts.append(g)
        have += g.area
    seeds = [(g.centroid.x, g.centroid.y) for g in park_parts[:1]]
    if favour:
        seeds = [favour[1], *seeds]
    park_parts += take(need_park, have, seeds, True)
    amenity_parts = take(need_amenity, 0.0, [], False) if need_amenity > 0 else []

    keep = [i for i in range(len(plots)) if not taken[i]]
    used = unary_union(park_parts) if park_parts else Polygon()
    return ([plots[i] for i in keep], [cand["owners"][i] for i in keep],
            used, unary_union(amenity_parts) if amenity_parts else Polygon())


def _trim_roads(cand, plots, reserved, width):
    """Cut each road back to the last plot or park it serves."""
    network, link, access = cand["network"], cand["link"], cand["access"]
    served = unary_union([*plots, *reserved]).buffer(0.2)
    kept = []
    link_part = network.intersection(link.buffer(0.02)) if link is not None else Polygon()
    side_roads = unary_union([piece for piece, _ in cand["spurs"]]) if cand.get("spurs") else Polygon()
    for x in cand["roads_x"]:
        strip = network.intersection(box(x, -1e6, x + width, 1e6))
        if strip.is_empty:
            continue
        reach = strip.buffer(0.2).intersection(served)
        if reach.is_empty:
            continue
        spans = [(reach.bounds[1], reach.bounds[3])]
        for other in (link_part, access, side_roads):
            meet = strip.intersection(other)
            if not meet.is_empty:
                spans.append((meet.bounds[1], meet.bounds[3]))
        low, high = min(s[0] for s in spans), max(s[1] for s in spans)
        kept.append(strip.intersection(box(x - 1, low, x + width + 1, high)))
    if not link_part.is_empty:
        lo_y, hi_y = link_part.bounds[1], link_part.bounds[3]
        wanted = [g.bounds for g in kept if not g.is_empty]
        near = link_part.buffer(0.2).intersection(served)
        if not near.is_empty:
            wanted.append(near.bounds)
        meet = link_part.intersection(access)
        if not meet.is_empty:
            wanted.append(meet.bounds)
        if wanted:
            kept.append(link_part.intersection(box(min(b[0] for b in wanted), lo_y - 1,
                                                   max(b[2] for b in wanted), hi_y + 1)))
    # A side road runs from the road it leaves to the last plot it serves.
    for piece, vertical in cand.get("spurs", []):
        a, b = (1, 3) if vertical else (0, 2)
        meet = [g.bounds for g in (piece.intersection(unary_union(kept)), piece.buffer(0.2).intersection(served),
                                   piece.intersection(access)) if not g.is_empty]
        if meet:
            low, high = min(m[a] for m in meet), max(m[b] for m in meet)
            x0, y0, x1, y1 = piece.bounds
            kept.append(piece.intersection(box(x0 - 1, low, x1 + 1, high) if vertical else box(low, y0 - 1, high, y1 + 1)))
    return unary_union(kept)


def _fill_leftover(inner, bands, roads, plots, reserved, width, sizes, cross=()):
    """Sell the land the regular grid leaves behind.

    First smaller rectangular plots wherever one still fronts a road, then each remaining scrap joins
    the plot beside it. Returns the plots and, for each odd-shaped one, the rectangle a house fits on.
    """
    plots = list(plots)
    pw = min(w for _, w, _ in sizes)
    smallest = min(w * d for _, w, d in sizes)
    taken = unary_union([roads, *reserved, *plots])
    holder, road_side = prep(inner.buffer(0.05)), roads.buffer(0.2)
    _, miny, _, maxy = inner.bounds
    for share in (1.0, 0.8):
        for wide in (pw, max(6.0, 0.85 * pw)):
            for x, (left, right) in bands.items():
                for side, pd in enumerate((left, right)):
                    depth = pd if share == 1.0 else max(8.0 if share < 0.7 else 0.0, share * pd)
                    x0, front = (x - depth, x) if side == 0 else (x + width, x + width)
                    free = box(x0, miny, x0 + depth, maxy).intersection(inner).difference(taken)
                    for part in _parts(free):
                        if part.area < 0.98 * wide * depth:
                            continue
                        _, y, _, top = part.bounds
                        while y + wide <= top + 0.05:
                            plot = box(x0, y, x0 + depth, y + wide)
                            if (holder.contains(plot) and plot.intersection(taken).area < 0.05
                                    and road_side.intersection(LineString([(front, y), (front, y + wide)])).length >= 0.9 * wide):
                                plots.append(plot)
                                taken = taken.union(plot)
                                y += wide
                            else:
                                y += 0.5

    # Whole plots along the cross road and side roads, where the grid never looked.
    for piece, vertical in cross:
        real = piece.intersection(roads.buffer(0.02))
        for run in _parts(real):
            for plot in _along(run, vertical, inner, taken, sizes):
                if plot.intersection(taken).area < 0.05:
                    plots.append(plot)
                    taken = taken.union(plot)

    cores = list(plots)
    scraps = inner.difference(taken.buffer(0.01, join_style=2))
    scraps = scraps.buffer(-0.4, join_style=2).buffer(0.4, join_style=2).intersection(scraps)
    for part in sorted(_parts(scraps), key=lambda g: -g.area):
        reach = part.buffer(0.05, join_style=2)
        shared = [(plot.exterior.intersection(reach).length, i) for i, plot in enumerate(plots) if plot.intersects(reach)]
        for length, i in sorted(shared, reverse=True):
            if length < 3:
                break
            merged = plots[i].union(reach.difference(taken)).buffer(0.05, join_style=2).buffer(-0.05, join_style=2)
            if (_tidy(merged) and merged.area <= 1.5 * max(cores[i].area, smallest)
                    and merged.intersection(roads).area < 0.3):
                plots[i] = merged.simplify(0.05)
                taken = taken.union(plots[i])
                break
    return plots, cores


def _tidy(shape) -> bool:
    """A plot a buyer accepts: close to a plain four-sided shape, with no arm or deep notch."""
    return shape.geom_type == "Polygon" and not shape.interiors and shape.area >= 0.88 * shape.convex_hull.area


def _house_room(plot, cell=0.5):
    """The largest upright rectangle inside an odd-shaped plot: where its house can stand."""
    x0, y0, x1, y1 = plot.bounds
    xs = np.arange(x0 + cell / 2, x1, cell)
    ys = np.arange(y0 + cell / 2, y1, cell)
    if not len(xs) or not len(ys):
        return None
    inside = shapely.contains_xy(plot, *np.meshgrid(xs, ys))
    height = np.zeros(len(xs), int)
    best, found = 0, None
    for j in range(len(ys)):
        height = np.where(inside[j], height + 1, 0)
        stack: list[tuple[int, int]] = []
        for i, h in enumerate([*height, 0]):
            start = i
            while stack and stack[-1][1] >= h:
                start, tall = stack.pop()
                if tall * (i - start) > best:
                    best, found = tall * (i - start), (start, i, j - tall + 1, j + 1)
            stack.append((start, int(h)))
    if not found:
        return None
    a, b, c, d = found
    return box(x0 + a * cell, y0 + c * cell, x0 + b * cell, min(y1, y0 + d * cell)).intersection(plot)


def _cut(part, area):
    """Split a piece of ground with a straight line into (about `area` of it, the rest)."""
    x0, y0, x1, y1 = part.bounds
    along_x = x1 - x0 >= y1 - y0
    low, high = (x0, x1) if along_x else (y0, y1)
    for _ in range(30):
        mid = (low + high) / 2
        half = box(x0, y0, mid, y1) if along_x else box(x0, y0, x1, mid)
        low, high = (mid, high) if part.intersection(half).area < area else (low, mid)
    half = box(x0, y0, high, y1) if along_x else box(x0, y0, x1, high)
    return part.intersection(half), part.difference(half)


def _frontage(shape, road_side) -> float:
    return shape.exterior.intersection(road_side).length


def _reclaim(inner, roads, plots, cores, amenity, need_park, need_amenity, sizes):
    """Keep park and amenity at what the rules ask, and sell the rest of the spare ground.

    Ground that no road reaches becomes park first. Spare ground beside a road is cut into plots of
    any shape, or joins the plot next to it. Returns plots, cores, park and amenity, or None when the
    park would fall short.
    """
    plots, cores = list(plots), list(cores)
    widest = min(w for _, w, _ in sizes)
    smallest = min(w * d for _, w, d in sizes)
    largest = max(w * d for _, w, d in sizes)
    least = max(50.0, 0.65 * smallest)
    road_side = roads.buffer(0.3, join_style=2)
    if amenity.area > need_amenity * 1.1 + 20:
        keep, _ = _cut(amenity, need_amenity + 1)
        amenity = keep if need_amenity > 0 else Polygon()

    spare = inner.difference(unary_union([roads, amenity, *plots]).buffer(0.01, join_style=2))
    spare = spare.buffer(-0.6, join_style=2).buffer(0.6, join_style=2).intersection(spare)
    landlocked, fronting = [], []
    for part in _parts(spare):
        (fronting if _frontage(part, road_side) >= 4 else landlocked).append(part)

    # One park of a useful size, as layouts are drawn: cut from the biggest spare ground, or whole if no
    # road reaches it. Further pieces are used only when that one is not enough.
    ground = sorted([*landlocked, *fronting], key=lambda g: -g.area)
    park, left, have = [], [], 0.0
    closed = {id(g) for g in landlocked}
    for part in ground:
        short = need_park - have
        if short <= 0 or part.area < 60:
            left.append(part)
        elif id(part) not in closed and part.area > short + least:
            piece, rest = _cut(part, short + 2)
            park += _parts(piece)
            have += piece.area
            left += _parts(rest)
        else:
            park.append(part)
            have += part.area
    if have < need_park:
        return None

    taken = unary_union([roads, amenity, *park, *plots])
    for part in left:
        if part.area < 8:
            continue
        x0, y0, x1, y1 = part.bounds
        # Slice across the road the piece lies along.
        beside = [part.exterior.intersection(road_side).intersection(box(*side)).length
                  for side in ((x0 - 1, y0, x0 + 0.5, y1), (x1 - 0.5, y0, x1 + 1, y1))]
        along_y = max(beside) >= 4
        low, high = (y0, y1) if along_y else (x0, x1)
        count = max(1, int(round((high - low) / widest)), int(math.ceil(part.area / (1.7 * largest))))
        count = min(count, max(1, int((high - low) // 4.5)))
        step = (high - low) / count
        for k in range(count):
            a, b = low + k * step, low + (k + 1) * step
            cell = box(x0 - 1, a, x1 + 1, b) if along_y else box(a, y0 - 1, b, y1 + 1)
            for piece in _parts(part.intersection(cell)):
                piece = piece.simplify(0.05)
                if piece.area >= least and _tidy(piece) and _frontage(piece, road_side) >= 5.5:
                    core = _house_room(piece)
                    if core is not None and core.geom_type == "Polygon":
                        cx0, cy0, cx1, cy1 = core.bounds
                        if min(cx1 - cx0, cy1 - cy0) >= 5:
                            plots.append(piece)
                            cores.append(core)
                            taken = taken.union(piece)
                            continue
                # Too small or thin to sell by itself: it widens the plot beside it.
                reach = piece.buffer(0.05, join_style=2)
                shared = sorted(((plots[i].exterior.intersection(reach).length, i)
                                 for i in range(len(plots)) if plots[i].intersects(reach)), reverse=True)
                for length, i in shared:
                    if length < 3:
                        break
                    merged = plots[i].union(piece.buffer(0.03, join_style=2)).buffer(0.05, join_style=2)
                    merged = merged.buffer(-0.05, join_style=2).difference(taken.difference(plots[i]))
                    if (_tidy(merged) and merged.intersection(roads).area < 0.3
                            and merged.area <= 1.5 * max(cores[i].area, smallest)):
                        plots[i] = merged.simplify(0.05)
                        taken = taken.union(plots[i])
                        break
    # Tidying the outlines may leave one plot a few centimetres over its neighbour.
    seen = Polygon()
    for i, plot in enumerate(plots):
        if plot.intersection(seen).area > 0.01:
            plots[i] = max(_parts(plot.difference(seen)), key=lambda g: g.area)
        seen = seen.union(plots[i])
    return plots, cores, unary_union(park) if park else Polygon(), amenity


def _on_public_road(boundary, inner, road_edge, sizes, settings):
    """Plots opening straight onto the public road, with no road inside the land.

    On small or shallow land an inside road takes ground that could be sold instead. Returns
    a list of (turn, boundary, plots, cores, park, amenity, strip) in a frame where the public road
    runs along the bottom: one row of the chosen sizes, and on shallow land also full-depth plots.
    """
    (ax, ay), (bx, by) = road_edge.coords[0], road_edge.coords[-1]
    turn = -math.degrees(math.atan2(by - ay, bx - ax))
    origin = boundary.centroid
    if affinity.rotate(road_edge, turn, origin=origin).centroid.y > origin.y:
        turn += 180
    site, land = affinity.rotate(inner, turn, origin=origin), affinity.rotate(boundary, turn, origin=origin)
    public = affinity.rotate(road_edge, turn, origin=origin)
    minx, miny, maxx, _ = site.bounds
    # The row must really lie along the public road, not along a far corner of the land.
    if miny - public.centroid.y > settings["edge_gap"] + 1.5:
        return []
    strip = box(minx - 3, miny - 3, maxx + 3, miny)
    plots = _along(strip, False, site, strip, sizes)
    found = []
    need_park = boundary.area * settings["park_pct"] / 100
    need_amenity = boundary.area * settings["amenity_pct"] / 100
    while plots:
        amenity = Polygon()
        if need_amenity > 0:
            behind = max(_parts(site.difference(unary_union(plots))), key=lambda g: g.area, default=Polygon())
            if behind.area > need_amenity:
                amenity = max(_parts(_cut(behind, need_amenity + 1)[0]), key=lambda g: g.area)
        if amenity.area >= need_amenity - 0.5:
            tight = _reclaim(site, strip, plots, plots, amenity, need_park, need_amenity, sizes)
            if tight:
                found.append((turn, land, *tight, strip))
                break
        plots = plots[:-1]
    deep = _full_depth(site, strip, need_park, need_amenity, sizes)
    if deep:
        found.append((turn, land, *deep, strip))
    return found


def _full_depth(site, strip, need_park, need_amenity, sizes):
    """Plots running from the public road to the back, with amenity and park together at one end.

    Used on shallow land, where ground behind a standard plot has no way in and would sit unsold.
    Returns (plots, cores, park, amenity) or None if the land is too deep for this.
    """
    minx, miny, maxx, maxy = site.bounds
    reserve_area = need_park + need_amenity + 2
    if reserve_area >= 0.6 * site.area:
        return None
    best = None
    for left in (True, False):
        end = lambda x: box(minx, miny, x, maxy) if left else box(x, miny, maxx, maxy)
        low, high = minx, maxx
        for _ in range(30):
            x = (low + high) / 2
            if (site.intersection(end(x)).area < reserve_area) == left:
                low = x
            else:
                high = x
        x = (low + high) / 2
        reserve = site.intersection(end(x))
        x0, x1 = (x, maxx) if left else (minx, x)
        n = max(1, min(round((x1 - x0) / sizes[0][1]), int((x1 - x0) / 6)))
        depth, width = maxy - miny, (x1 - x0) / n
        while n > 1 and depth > 3 * width:
            n -= 1
            width = (x1 - x0) / n
        if width < 6 or depth > 3 * width:
            continue
        plots = [site.intersection(box(x0 + i * width, miny, x0 + (i + 1) * width, maxy)) for i in range(n)]
        if not all(_tidy(p) and p.distance(strip) < 0.1 and p.area <= 2.5 * max(w * d for _, w, d in sizes)
                   for p in plots):
            continue
        low, high = miny, maxy
        for _ in range(30):
            y = (low + high) / 2
            if reserve.intersection(box(minx, miny, maxx, y)).area < need_amenity:
                low = y
            else:
                high = y
        amenity = reserve.intersection(box(minx, miny, maxx, high)) if need_amenity > 0 else Polygon()
        park = reserve.difference(amenity)
        if park.geom_type != "Polygon" or park.area < need_park or amenity.geom_type != "Polygon":
            continue
        cores = [_house_room(p) for p in plots]
        sold = sum(p.area for p in plots)
        if all(not c.is_empty for c in cores) and (best is None or sold > best[0] + 0.5):
            best = (sold, plots, cores, park, amenity)
    return best and best[1:]


def _centres(cand, roads, width):
    """The middle line of each road, for the pipes that run under it."""
    if roads.is_empty:
        return []
    minx, miny, maxx, maxy = roads.bounds
    lines = [LineString([(x + width / 2, miny - 1), (x + width / 2, maxy + 1)]) for x in cand["roads_x"]]
    if cand["link"] is not None and not cand["link"].is_empty:
        low, high = cand["link"].bounds[1], cand["link"].bounds[3]
        lines.append(LineString([(minx - 1, (low + high) / 2), (maxx + 1, (low + high) / 2)]))
    for piece, vertical in cand.get("spurs", []):
        x0, y0, x1, y1 = piece.bounds
        lines.append(LineString([((x0 + x1) / 2, y0 - 1), ((x0 + x1) / 2, y1 + 1)]) if vertical
                     else LineString([(x0 - 1, (y0 + y1) / 2), (x1 + 1, (y0 + y1) / 2)]))
    out = []
    for line in lines:
        hit = line.intersection(roads)
        out += [g for g in getattr(hit, "geoms", [hit]) if g.geom_type == "LineString" and g.length > 3]
    return out


def _measure(boundary, cand, plots, roads, park, amenity, size, settings, front=None):
    gross = boundary.area
    sell = sum(p.area for p in plots)
    road_area = roads.area
    free = boundary.difference(unary_union([roads, *plots, park, amenity]))
    edge_area = free.area
    pct = lambda a: round(100 * a / gross, 1)
    reach = (roads if front is None else front).buffer(0.3)
    narrow = min(settings["road_width"], 30) / 2 - 0.15
    full = roads.buffer(-narrow, join_style=2).buffer(narrow, join_style=2)
    squeezed = roads.difference(full).area
    connected = [g for g in _parts(roads.buffer(0.02, join_style=2)) if g.intersects(cand["access"])]
    checks = [
        {"name": "Every plot touches a road", "ok": all(reach.intersects(p) for p in plots)},
        {"name": "Roads keep their full width", "ok": squeezed <= 0.03 * road_area},
        {"name": "Roads connect to the public road", "ok": len(connected) == len(_parts(roads.buffer(0.02, join_style=2)))},
        {"name": "Everything is inside the boundary", "ok": boundary.buffer(0.1).contains(unary_union([roads, *plots, park, amenity]))},
        {"name": "No plot overlaps a road", "ok": all(p.intersection(roads).area < 0.5 for p in plots)},
        {"name": f"Park at least {settings['park_pct']:g}%", "ok": park.area >= gross * settings["park_pct"] / 100 - 0.5},
        {"name": f"Amenity at least {settings['amenity_pct']:g}%", "ok": amenity.area >= gross * settings["amenity_pct"] / 100 - 0.5},
    ]
    return {
        "plots": plots, "roads": roads, "park": park, "amenity": amenity,
        "plot_size": size, "checks": checks, "passed": all(c["ok"] for c in checks),
        "count": len(plots), "saleable_sqm": sell, "road_sqm": road_area,
        "areas": [
            {"use": "Plots", "sqm": round(sell), "pct": pct(sell)},
            {"use": "Roads", "sqm": round(road_area), "pct": pct(road_area)},
            {"use": "Park", "sqm": round(park.area), "pct": pct(park.area)},
            {"use": "Amenity", "sqm": round(amenity.area), "pct": pct(amenity.area)},
            {"use": "Edges and leftover", "sqm": round(edge_area), "pct": pct(edge_area)},
        ],
        "largest_park": max((g.area for g in _parts(park)), default=0),
    }


def design_layouts(boundary: Polygon, road_edge: LineString, settings: dict) -> list[dict]:
    """Best three layouts that pass every check."""
    size = settings["plot_size"]
    sizes = plot_sizes(size)
    depths = list(dict.fromkeys(d for _, _, d in sizes))
    # Row by row the depths either change across every road, or stay alike in two back-to-back rows.
    turns = [depths[i:] + depths[:i] for i in range(len(depths))]
    orders = [(d,) for d in depths]
    if len(depths) > 1:
        orders += list(dict.fromkeys(tuple(order) for t in turns for order in
                                     (t, [d for i in range(len(t)) for d in (t[i], t[(i + 1) % len(t)])])))
    width, link_width = road_widths(boundary.area, settings["road_width"])
    gap = settings["edge_gap"]
    inner = boundary.buffer(-gap, join_style=2) if gap else boundary
    if inner.geom_type != "Polygon":
        # A very narrow neck can cut the land in two once the margin is taken off: plan the larger part.
        inner = max(_parts(inner), key=lambda g: g.area, default=Polygon())
    if inner.is_empty:
        return []
    origin = boundary.centroid
    raw = []
    want_vastu = bool(settings.get("vastu"))
    angles = _angles(boundary, road_edge)
    if want_vastu:
        # Roads running true north to south give east and west facing plots.
        angles += [a for a in (90.0, 0.0) if all(min(abs(a - f), 180 - abs(a - f)) > 4 for f in angles)]
        quarter = vastu.north_east(boundary)
        corner = max(boundary.exterior.coords, key=lambda c: c[0] + c[1])
    for angle in angles:
        turn = 90 - angle
        site = affinity.rotate(inner, turn, origin=origin)
        edge = affinity.rotate(road_edge, turn, origin=origin)
        outer = affinity.rotate(boundary, turn, origin=origin)
        for rows in orders:
            for step in range(8):
                for link_at in (None, 0.0, 0.5, 1.0):
                    cand = _candidate(site, outer, edge, sizes, rows, width, link_width, step / 8, link_at)
                    if not cand:
                        continue
                    cand["turn"] = turn
                    cand["access"] = edge.buffer(gap + 1.8)
                    raw.append(cand)
    # Full checks are slow, so run them on the most promising grids of each direction.
    raw.sort(key=lambda c: (-sum(p.area for p in c["plots"]), c["network"].area))
    shortlist, per_turn = [], {}
    for c in raw:
        if per_turn.get(c["turn"], 0) < 8:
            per_turn[c["turn"]] = per_turn.get(c["turn"], 0) + 1
            shortlist.append(c)

    def finish(cand, plots, park, amenity, roads, cores, exact=False):
        """Give spare ground to the park, run the checks and turn everything back to map directions."""
        turn = cand["turn"]
        site = affinity.rotate(boundary, turn, origin=origin)
        # Ground left over after the roads are trimmed is usable only as green space.
        free = site.difference(unary_union([roads, *plots, park, amenity]))
        spare = [g for g in _parts(free.buffer(-3, join_style=2).buffer(3, join_style=2).intersection(free)) if g.area >= 60]
        if spare and not exact:
            park = unary_union([park, *spare])
        result = _measure(site, cand, plots, roads, park, amenity, size, settings)
        if not result["passed"]:
            return None
        # Cores are still upright here: their depth runs east-west and their frontage north-south.
        def named(core):
            x0, y0, x1, y1 = core.bounds
            sides = sorted((x1 - x0, y1 - y0))
            return next((n for n, w, d in sizes if all(abs(a - b) < 0.05 for a, b in zip(sides, sorted((w, d))))
                         and core.area > 0.99 * w * d), None)

        names = [named(c) for c in cores]
        result["mix"] = [{"size": n, "count": names.count(n)} for n, _, _ in sizes]
        back = lambda g: affinity.rotate(g, -turn, origin=origin)
        result["centres"] = [back(line) for line in _centres(cand, roads, width)]
        result["plots"] = [back(p) for p in result["plots"]]
        for key in ("roads", "park", "amenity"):
            result[key] = back(result[key])
        if exact:
            # Cut and joined outlines can touch in ways later steps cannot work with: round them to a millimetre.
            tidy = lambda g: shapely.set_precision(shapely.make_valid(g), 0.001)
            result["plots"] = [max(_parts(tidy(p)), key=lambda g: g.area) for p in result["plots"]]
            for key in ("roads", "park", "amenity"):
                result[key] = unary_union(_parts(tidy(result[key])))
        result["cores"] = {p.wkb: back(c) for p, c in zip(result["plots"], cores)}
        if want_vastu:
            near = result["roads"].buffer(0.3)
            result["park_ne"] = vastu.park_share(boundary, result["park"]) >= 0.3
            faces = [vastu.SCORE.get(vastu.facing(p, near), 0) for p in result["plots"]]
            result["facing_score"] = sum(faces) / max(1, len(faces))
        result["road_width"], result["link_width"] = width, link_width
        result["front"] = Polygon()
        return result

    def offered(r):
        """How many of the chosen sizes a layout really has."""
        return sum(m["count"] > 0 for m in r["mix"])

    def most_sold():
        return max((x["saleable_sqm"] for x in results), default=0)

    rankings = [
        # Among layouts that sell nearly the same ground, the one with more plots is easier to sell.
        ("Most land to sell", lambda r: (r["saleable_sqm"] >= 0.975 * most_sold(), r["count"], r["saleable_sqm"], -r["road_sqm"])),
        # More plots count only while little land is given up for them.
        ("Most plots", lambda r: (r["saleable_sqm"] >= 0.93 * most_sold(), r["count"], r["saleable_sqm"], -r["road_sqm"])),
        ("All your sizes", lambda r: (offered(r), r["saleable_sqm"], r["count"])) if len(sizes) > 1
        else ("Largest park", lambda r: (r["largest_park"], r["count"])),
    ]
    results = []
    if want_vastu:
        # Most well-facing plots, with the park in the north-east and at least nine tenths of the plots.
        def best_vastu(r):
            most = max((x["count"] for x in results), default=0)
            return (r["count"] >= 0.9 * most, r["park_ne"], round(r["facing_score"] * r["count"], 1), r["count"])
        rankings = [("Best Vastu", best_vastu), *rankings[:2]]
    # The grids that hold the most are tried again with side roads into the ground they miss.
    alike = {}
    for c in shortlist:
        alike.setdefault((round(c["turn"]), len(c["plots"]), round(c["network"].area / 10)), c)
    # Large land has room for the grid to work with, and trying side roads there is slow.
    tries = 5 if boundary.area < 3 * SQM_PER_ACRE else 1
    for cand in sorted(alike.values(), key=lambda c: -sum(p.area for p in c["plots"]))[:tries]:
        turn = cand["turn"]
        more = _branch(cand, affinity.rotate(inner, turn, origin=origin), affinity.rotate(boundary, turn, origin=origin),
                       sizes, width)
        if more:
            shortlist.append(more)

    for cand in shortlist:
        site = affinity.rotate(boundary, cand["turn"], origin=origin)
        favour = None
        if want_vastu:
            turned = lambda g: affinity.rotate(g, cand["turn"], origin=origin)
            favour = (turned(quarter), turned(Point(corner)).coords[0])
        plots, _, park, amenity = _reserve(site, cand, site.area * settings["park_pct"] / 100,
                                           site.area * settings["amenity_pct"] / 100, favour)
        if not plots:
            continue
        roads = _trim_roads(cand, plots, [park, amenity], width)
        result = finish(cand, plots, park, amenity, roads, plots)
        if result:
            result["_parts"] = (cand, plots, park, amenity, roads)
            results.append(result)

    def inside_need(cand, key):
        return boundary.area * settings[key] / 100

    if settings.get("fill_leftover", True):
        # Filling is slower, so only the layouts that lead one of the rankings are filled.
        leading = {id(r): r for _, key in rankings for r in sorted(results, key=key, reverse=True)[:9]}
        # Also those with the most spare ground beyond the park rule: it can be sold once they are filled.
        room = lambda r: r["saleable_sqm"] + max(0.0, r["_parts"][2].area - boundary.area * settings["park_pct"] / 100)
        leading.update({id(r): r for r in sorted(results, key=lambda r: boundary.area - r["road_sqm"], reverse=True)[:6]})
        leading.update({id(r): r for r in sorted(results, key=room, reverse=True)[:6]})
        filled = []
        for r in leading.values():
            cand, plots, park, amenity, roads = r["_parts"]
            inside = affinity.rotate(inner, cand["turn"], origin=origin)
            cross = list(cand.get("spurs", []))
            if cand["link"] is not None:
                cross += [(g, False) for g in _parts(cand["link"])]
            more, cores = _fill_leftover(inside, cand["bands"], roads, plots, [park, amenity], width, sizes, cross)
            whole = finish(cand, more, park, amenity, roads, cores) or r
            filled.append(whole)
            tight = _reclaim(inside, roads, more, cores, amenity,
                             inside_need(cand, "park_pct"), inside_need(cand, "amenity_pct"), sizes)
            if tight:
                sold, rooms, green, shared = tight
                exact = finish(cand, sold, green, shared, roads, rooms, exact=True)
                if exact:
                    filled.append(exact)
        results = filled or results

    rows = _on_public_road(boundary, inner, road_edge, sizes, settings) if settings.get("fill_leftover", True) else []
    with_road = max((x["saleable_sqm"] for x in results), default=0)
    for turn, land, sold, cores, green, shared, strip in rows:
        r = _measure(land, None, sold, Polygon(), green, shared, size, settings, front=strip)
        names = [next((n for n, w, d in sizes if abs(c.area - w * d) < 0.5), None) for c in cores]
        back = lambda g: affinity.rotate(g, -turn, origin=boundary.centroid)
        r["mix"] = [{"size": n, "count": names.count(n)} for n, _, _ in sizes]
        r["plots"] = [max(_parts(shapely.set_precision(shapely.make_valid(back(p)), 0.001)), key=lambda g: g.area) for p in sold]
        r["cores"] = {p.wkb: back(c) for p, c in zip(r["plots"], cores)}
        r.update(roads=Polygon(), park=back(green), amenity=back(shared), front=back(strip), centres=[],
                 road_width=width, link_width=link_width)
        if want_vastu:
            r["park_ne"] = vastu.park_share(boundary, r["park"]) >= 0.3
            faces = [vastu.SCORE.get(vastu.facing(p, r["front"].buffer(0.5)), 0) for p in r["plots"]]
            r["facing_score"] = sum(faces) / max(1, len(faces))
        # On bigger land a single row would waste the back, so offer it only when nothing sells more.
        if r["passed"] and r["saleable_sqm"] >= with_road:
            results.append(r)

    picks, seen = [], set()
    for label, key in rankings:
        for r in sorted(results, key=key, reverse=True):
            mark = (r["count"], round(r["road_sqm"] / 20), round(r["largest_park"] / 20))
            if mark not in seen:
                seen.add(mark)
                picks.append({**r, "label": label})
                break
    return picks

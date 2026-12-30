"""Automatic roads, plots, park and amenity inside a land boundary (metres)."""
from __future__ import annotations

import math

import numpy as np
from shapely import affinity
from shapely.geometry import LineString, Point, Polygon, box
from shapely.ops import unary_union
from shapely.prepared import prep

from . import vastu

SQM_PER_ACRE = 4046.8564224
PLOT_SIZES = {"30x40": (9.144, 12.192), "30x50": (9.144, 15.24), "40x60": (12.192, 18.288)}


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


def _candidate(site, outer, edge_line, pw, pd, width, link_width, phase, link_at):
    """One grid: vertical roads with plots on both sides, optionally joined by a cross road."""
    minx, miny, maxx, maxy = site.bounds
    module = width + 2 * pd
    roads_x = np.arange(minx + phase - module, maxx + module, module)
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
    for x in roads_x:
        for x0 in (x - pd, x + width):
            band = box(x0, miny, x0 + pd, maxy)
            for part in _parts(band.intersection(site).difference(network)):
                _, y, _, top = part.bounds
                while y + pw <= top + 0.05:
                    plot = box(x0, y, x0 + pd, y + pw)
                    if holder.contains(plot) and touching.intersects(plot) and not crossing.intersects(plot):
                        plots.append(plot)
                        owners.append(x)
                        y += pw
                    else:
                        y += 0.5
    if not plots:
        return None
    return {"plots": plots, "owners": owners, "network": network, "roads_x": roads_x,
            "link": link, "access": access}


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
    for x in cand["roads_x"]:
        strip = network.intersection(box(x, -1e6, x + width, 1e6))
        if strip.is_empty:
            continue
        reach = strip.buffer(0.2).intersection(served)
        if reach.is_empty:
            continue
        spans = [(reach.bounds[1], reach.bounds[3])]
        for other in (link_part, access):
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
    return unary_union(kept)


def _fill_leftover(inner, roads_x, roads, plots, reserved, width, pw, pd):
    """Sell the land the regular grid leaves behind.

    First smaller rectangular plots wherever one still fronts a road, then each remaining scrap joins
    the plot beside it. Returns the plots and, for each odd-shaped one, the rectangle a house fits on.
    """
    plots = list(plots)
    taken = unary_union([roads, *reserved, *plots])
    holder, road_side = prep(inner.buffer(0.05)), roads.buffer(0.2)
    _, miny, _, maxy = inner.bounds
    for depth in (pd, 0.8 * pd, max(8.0, 0.66 * pd)):
        for wide in (pw, 0.85 * pw, max(6.0, 0.7 * pw)):
            for x in roads_x:
                for x0, front in ((x - depth, x), (x + width, x + width)):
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
            if (merged.geom_type == "Polygon" and not merged.interiors and merged.area <= 1.5 * pw * pd
                    and merged.area >= 0.85 * merged.convex_hull.area and merged.intersection(roads).area < 0.3):
                plots[i] = merged.simplify(0.05)
                taken = taken.union(plots[i])
                break
    return plots, cores


def _centres(cand, roads, width):
    """The middle line of each road, for the pipes that run under it."""
    if roads.is_empty:
        return []
    minx, miny, maxx, maxy = roads.bounds
    lines = [LineString([(x + width / 2, miny - 1), (x + width / 2, maxy + 1)]) for x in cand["roads_x"]]
    if cand["link"] is not None and not cand["link"].is_empty:
        low, high = cand["link"].bounds[1], cand["link"].bounds[3]
        lines.append(LineString([(minx - 1, (low + high) / 2), (maxx + 1, (low + high) / 2)]))
    out = []
    for line in lines:
        hit = line.intersection(roads)
        out += [g for g in getattr(hit, "geoms", [hit]) if g.geom_type == "LineString" and g.length > 3]
    return out


def _measure(boundary, cand, plots, roads, park, amenity, size, settings):
    gross = boundary.area
    sell = sum(p.area for p in plots)
    road_area = roads.area
    free = boundary.difference(unary_union([roads, *plots, park, amenity]))
    edge_area = free.area
    pct = lambda a: round(100 * a / gross, 1)
    reach = roads.buffer(0.3)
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
    pw, pd = PLOT_SIZES[size]
    width, link_width = road_widths(boundary.area, settings["road_width"])
    gap = settings["edge_gap"]
    inner = boundary.buffer(-gap, join_style=2) if gap else boundary
    if inner.is_empty or inner.geom_type != "Polygon":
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
        module = width + 2 * pd
        for step in range(8):
            for link_at in (None, 0.0, 0.5, 1.0):
                outer = affinity.rotate(boundary, turn, origin=origin)
                cand = _candidate(site, outer, edge, pw, pd, width, link_width, module * step / 8, link_at)
                if cand:
                    cand["turn"] = turn
                    cand["access"] = edge.buffer(gap + 1.8)
                    raw.append(cand)
    # Full checks are slow, so run them on the most promising grids of each direction.
    raw.sort(key=lambda c: (-len(c["plots"]), c["network"].area))
    shortlist, per_turn = [], {}
    for c in raw:
        if per_turn.get(c["turn"], 0) < 8:
            per_turn[c["turn"]] = per_turn.get(c["turn"], 0) + 1
            shortlist.append(c)

    def finish(cand, plots, park, amenity, roads, cores):
        """Give spare ground to the park, run the checks and turn everything back to map directions."""
        turn = cand["turn"]
        site = affinity.rotate(boundary, turn, origin=origin)
        # Ground left over after the roads are trimmed is usable only as green space.
        free = site.difference(unary_union([roads, *plots, park, amenity]))
        spare = [g for g in _parts(free.buffer(-3, join_style=2).buffer(3, join_style=2).intersection(free)) if g.area >= 60]
        if spare:
            park = unary_union([park, *spare])
        result = _measure(site, cand, plots, roads, park, amenity, size, settings)
        if not result["passed"]:
            return None
        back = lambda g: affinity.rotate(g, -turn, origin=origin)
        result["centres"] = [back(line) for line in _centres(cand, roads, width)]
        result["plots"] = [back(p) for p in result["plots"]]
        result["cores"] = {p.wkb: back(c) for p, c in zip(result["plots"], cores)}
        for key in ("roads", "park", "amenity"):
            result[key] = back(result[key])
        if want_vastu:
            near = result["roads"].buffer(0.3)
            result["park_ne"] = vastu.park_share(boundary, result["park"]) >= 0.3
            faces = [vastu.SCORE.get(vastu.facing(p, near), 0) for p in result["plots"]]
            result["facing_score"] = sum(faces) / max(1, len(faces))
        result["road_width"], result["link_width"] = width, link_width
        return result

    rankings = [
        ("Most plots", lambda r: (r["count"], r["saleable_sqm"], -r["road_sqm"])),
        ("Least road", lambda r: (r["saleable_sqm"] / max(r["road_sqm"], 1), r["count"])),
        ("Largest park", lambda r: (r["largest_park"], r["count"])),
    ]
    results = []
    if want_vastu:
        # Most well-facing plots, with the park in the north-east and at least nine tenths of the plots.
        def best_vastu(r):
            most = max((x["count"] for x in results), default=0)
            return (r["count"] >= 0.9 * most, r["park_ne"], round(r["facing_score"] * r["count"], 1), r["count"])
        rankings = [("Best Vastu", best_vastu), *rankings[:2]]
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

    if settings.get("fill_leftover", True):
        # Filling is slower, so only the layouts that lead one of the rankings are filled.
        leading = {id(r): r for _, key in rankings for r in sorted(results, key=key, reverse=True)[:5]}
        filled = []
        for r in leading.values():
            cand, plots, park, amenity, roads = r["_parts"]
            inside = affinity.rotate(inner, cand["turn"], origin=origin)
            more, cores = _fill_leftover(inside, cand["roads_x"], roads, plots, [park, amenity], width, pw, pd)
            filled.append(finish(cand, more, park, amenity, roads, cores) or r)
        results = filled or results

    picks, seen = [], set()
    for label, key in rankings:
        for r in sorted(results, key=key, reverse=True):
            mark = (r["count"], round(r["road_sqm"] / 20), round(r["largest_park"] / 20))
            if mark not in seen:
                seen.add(mark)
                picks.append({**r, "label": label})
                break
    return picks

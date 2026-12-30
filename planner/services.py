"""Site services for a layout: what a plotted development needs besides roads, plots and park.

Positions are planning-level placements for budgeting and discussion. Pipe sizes, gradients,
electrical loads and plant capacity still need the respective engineers.
"""
from __future__ import annotations

import math

from shapely import affinity
from shapely.geometry import LineString, Point, Polygon, box
from shapely.ops import unary_union
from shapely.prepared import prep

from . import underground

FOOTPATH = 1.5
# Vastu places for water and power. The sewage plant stays at the low point so sewage flows by gravity.
VASTU_PLACES = {"tank": "sw", "transformer": "se"}
SUMP = ("sump", "Borewell and water sump", [(3, 3), (2.4, 2.4), (2, 2)], ("park", "free", "amenity"), "ne")

# kind, name, width, depth, where it may stand, what it should be close to
UTILITIES = [
    ("club", "Club house", [(10, 7), (8, 6), (6, 4)], ("amenity",), "middle"),
    ("cabin", "Security cabin", [(2.4, 2.4), (2, 2)], ("free", "park", "amenity"), "gate"),
    ("transformer", "Transformer yard", [(3.5, 3), (3, 2.5)], ("free", "amenity", "park"), "gate"),
    ("tank", "Overhead water tank", [(5, 5), (4, 4), (3, 3)], ("amenity", "free", "park"), "far"),
    ("stp", "Sewage treatment plant", [(6, 4), (5, 3), (4, 3)], ("free", "amenity", "park"), "low"),
    ("play", "Children's play area", [(8, 6), (6, 5), (4, 4)], ("park",), "middle"),
]


def _lines(geom) -> list:
    if geom.is_empty:
        return []
    if geom.geom_type == "Polygon":
        return [LineString(r.coords) for r in [geom.exterior, *geom.interiors]]
    if geom.geom_type in ("LineString", "LinearRing"):
        return [LineString(geom.coords)]
    return [line for g in geom.geoms for line in _lines(g)]


def _spaced(lines: list, spacing: float, apart: float) -> list[Point]:
    """Points along the lines, never closer together than `apart`."""
    points: list[Point] = []
    for line in lines:
        for i in range(int(line.length // spacing) + 1):
            p = line.interpolate(i * spacing + min(spacing, line.length) / 4)
            if all(p.distance(q) >= apart for q in points):
                points.append(p)
    return points


def _fit(region, width: float, depth: float, angle: float, score) -> Polygon | None:
    """The best-scoring place for a width x depth rectangle inside the region."""
    if region.is_empty:
        return None
    ready = prep(region)
    x0, y0, x1, y1 = region.bounds
    step = max(1.0, max(x1 - x0, y1 - y0) / 90)
    best, best_score = None, math.inf
    for i in range(int((x1 - x0) / step) + 1):
        for j in range(int((y1 - y0) / step) + 1):
            x, y = x0 + i * step, y0 + j * step
            value = score(Point(x, y))
            if value >= best_score or not ready.contains(Point(x, y)):
                continue
            shape = affinity.rotate(box(x - width / 2, y - depth / 2, x + width / 2, y + depth / 2), angle, origin=(x, y))
            if ready.contains(shape):
                best, best_score = shape, value
    return best


def design(land: Polygon, road_edge: LineString, option: dict, height=None, vastu: bool = False, level=None) -> dict:
    """Place every service. `height(x, y)` gives finished ground level when terrain is known."""
    roads, park, amenity = option["roads"], option["park"], option["amenity"]
    plots = unary_union([p for _, p in option["numbered"]])
    width = option["road_width"]
    path_width = FOOTPATH if width >= 7 else 1.0

    carriage = roads.buffer(-path_width, join_style=2)
    footpaths = roads.difference(carriage)
    drains = _lines(roads.buffer(-0.25, join_style=2))
    water = _lines(roads.buffer(-(path_width + 0.5), join_style=2))
    sewer = _lines(roads.buffer(-(width / 2 - 0.5), join_style=2))
    poles = []
    for p in _spaced(_lines(roads.buffer(-0.6, join_style=2)), 24, 14):
        target = carriage.representative_point() if carriage.is_empty else carriage.exterior.interpolate(
            carriage.exterior.project(p)) if carriage.geom_type == "Polygon" else carriage.representative_point()
        poles.append((p, math.atan2(target.y - p.y, target.x - p.x)))
    pits = _spaced(_lines(roads.buffer(-0.7, join_style=2)), 45, 30)

    (ax, ay), (bx, by) = road_edge.coords[0], road_edge.coords[-1]
    angle = math.degrees(math.atan2(by - ay, bx - ax))
    mouths = roads.intersection(road_edge.buffer(option["gap"] + 1.6))
    gates = []
    for g in getattr(mouths, "geoms", [mouths]):
        if g.is_empty or g.area < 2:
            continue
        along = road_edge.project(g.centroid)
        at = road_edge.interpolate(along)
        gates.append({"x": at.x, "y": at.y, "angle": math.radians(angle), "width": width})
    opening = unary_union([Point(g["x"], g["y"]).buffer(g["width"] / 2 + 0.3) for g in gates])
    if roads.is_empty:
        # Every plot opens onto the public road, so that side has no compound wall.
        opening = road_edge.buffer(option["gap"] + 1.6)
    wall = _lines(land.buffer(-0.25, join_style=2).exterior.difference(opening))

    entry = Point(gates[0]["x"], gates[0]["y"]) if gates else road_edge.centroid
    free = land.buffer(-0.5, join_style=2).difference(unary_union([roads, plots, park, amenity]))
    regions = {"free": free, "park": park.buffer(-0.5), "amenity": amenity.buffer(-0.4)}
    utilities, taken = [], Polygon()
    wanted = UTILITIES
    if vastu:
        wanted = [UTILITIES[0], SUMP, *[(*u[:4], VASTU_PLACES.get(u[0], u[4])) for u in UTILITIES[1:]]]
    for kind, name, sizes, places, near in wanted:
        found = None
        # A compass position matters more than the kind of ground, so all allowed ground is searched at once.
        compass = near in ("ne", "sw", "se")
        for place in (places[:1] if compass else places):
            ground = unary_union([regions[p] for p in places]) if compass else regions[place]
            region = ground.difference(taken.buffer(0.8))
            if region.is_empty:
                continue
            middle = max(getattr(region, "geoms", [region]), key=lambda g: g.area).centroid
            score = {"middle": lambda p: p.distance(middle), "gate": lambda p: p.distance(entry),
                     "far": lambda p: -p.distance(entry),
                     "low": (lambda p: height(p.x, p.y)) if height else (lambda p: -p.distance(entry)),
                     "ne": lambda p: -p.x - p.y, "sw": lambda p: p.x + p.y, "se": lambda p: p.y - p.x}[near]
            for w, d in sizes:
                found = _fit(region, w, d, angle, score)
                if found is not None:
                    utilities.append({"kind": kind, "name": name, "shape": found, "w": w, "d": d,
                                      "x": found.centroid.x, "y": found.centroid.y, "angle": math.radians(angle)})
                    taken = unary_union([taken, found])
                    break
            if found is not None:
                break

    # Sewage flows to the treatment plant, or to the public road when there is no room for one.
    plant = next((u["shape"].centroid for u in utilities if u["kind"] == "stp"), None)
    network = underground.sewer(option.get("centres", []), plant or entry, level or (lambda x, y: 0.0), plots)
    manholes = []
    if network:
        network["to"] = "treatment plant" if plant else "public sewer at the road"
        sewer = [LineString([p[0:2], p[3:5]]) for p in network["pipes"]]
        manholes = [Point(m["x"], m["y"]) for m in network["manholes"]]

    length = lambda lines: round(sum(line.length for line in lines))
    have = {u["kind"] for u in utilities}
    schedule = [
        ("Street light poles", len(poles), "nos"), ("Footpath", round(footpaths.area), "m²"),
        ("Storm water drain", length(drains), "m"), ("Water supply line", length(water), "m"),
        ("Sewer line", length(sewer), "m"), ("Manholes", len(manholes), "nos"),
        ("Rainwater recharge pits", len(pits), "nos"), ("Compound wall", length(wall), "m"),
        ("Entrance gate", len(gates), "nos"),
    ] + [(name, int(kind in have), "nos") for kind, name, *_ in wanted]
    return {
        "footpaths": footpaths, "drains": drains, "water": water, "sewer": sewer, "poles": poles,
        "manholes": manholes, "underground": network, "pits": pits, "gates": gates, "wall": wall, "utilities": utilities,
        "schedule": [{"item": i, "qty": q, "unit": u} for i, q, u in schedule],
        "missing": [name for kind, name, *_ in wanted if kind not in have],
    }

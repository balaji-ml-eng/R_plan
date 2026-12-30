"""Vastu guidance for a layout: which way plots face and where park, water and power stand.

These are traditional preferences, not engineering rules, and consultants differ. They never change
the levelling or the drainage, which follow gravity.
"""
from __future__ import annotations

import math

import numpy as np
from shapely.geometry import LineString, Polygon, box

NAMES = {"E": "East", "N": "North", "W": "West", "S": "South"}
# East and north are preferred, west is accepted, south is chosen last.
SCORE = {"E": 1.0, "N": 1.0, "W": 0.6, "S": 0.2}
COMPASS = ["east", "north-east", "north", "north-west", "west", "south-west", "south", "south-east"]


def _letter(dx: float, dy: float) -> str:
    if abs(dx) > abs(dy):
        return "E" if dx > 0 else "W"
    return "N" if dy > 0 else "S"


def fronts(plot: Polygon, near_road) -> list[tuple[float, str]]:
    """Sides of a plot that lie on a road: (direction of the side, the way it faces)."""
    ring = list(plot.simplify(0.1).exterior.coords)
    turn = 1 if plot.exterior.is_ccw else -1
    out = []
    for a, b in zip(ring, ring[1:]):
        length = math.dist(a, b)
        if length > 3 and near_road.intersection(LineString([a, b])).length > 0.7 * length:
            out.append((math.atan2(b[1] - a[1], b[0] - a[0]) % math.pi,
                        _letter((b[1] - a[1]) * turn, (a[0] - b[0]) * turn)))
    return out


def facing(plot: Polygon, near_road) -> str | None:
    """The best side of the plot to put the door on."""
    return max((f for _, f in fronts(plot, near_road)), key=SCORE.get, default=None)


def north_east(land: Polygon) -> Polygon:
    minx, miny, maxx, maxy = land.bounds
    c = land.centroid
    return box(c.x, c.y, maxx + 1, maxy + 1)


def park_share(land: Polygon, park) -> float:
    """How much of the open space lies in the north-east quarter."""
    return park.intersection(north_east(land)).area / park.area if park.area else 0.0


def assess(land: Polygon, road_edge: LineString, option: dict, design=None, grid=None, inside=None) -> dict:
    near = option["roads"].union(option.get("front", Polygon())).buffer(0.3)
    faces = [facing(p, near) for _, p in option["numbered"]]
    count = {k: faces.count(k) for k in NAMES}
    total = max(1, len(faces))
    good = count["E"] + count["N"]
    c = land.centroid
    items = []

    def item(title, ok, text):
        items.append({"title": title, "ok": bool(ok), "text": text})

    item("Plots face east or north", good >= total / 2,
         f"{good} of {len(faces)} plots face east or north, {count['W']} face west and {count['S']} face south.")
    share = park_share(land, option["park"])
    item("Open space in the north-east", share >= 0.3, f"{share:.0%} of the park is in the north-east quarter.")
    used = {u["kind"]: u for u in option["services"]["utilities"]}
    for kind, title, east, north, where in (
            ("sump", "Borewell and water sump in the north-east", True, True, "north-east"),
            ("tank", "Overhead water tank in the south-west", False, False, "south-west"),
            ("transformer", "Transformer in the south-east", True, False, "south-east")):
        u = used.get(kind)
        ok = u is not None and (u["x"] > c.x) == east and (u["y"] > c.y) == north
        item(title, ok, f"Placed in the {where}." if ok else
             "No free space for it." if u is None else f"No free space in the {where}, so it stands elsewhere.")
    (ax, ay), (bx, by) = road_edge.coords[0], road_edge.coords[-1]
    turn = 1 if land.exterior.is_ccw else -1
    side = _letter((by - ay) * turn, (ax - bx) * turn)
    item("Entrance from the north or east", side in "NE",
         f"The public road is on the {NAMES[side].lower()} side. The road position decides this.")
    regular = land.area / land.minimum_rotated_rectangle.area
    item("Land is close to a rectangle", regular >= 0.85,
         f"The land fills {regular:.0%} of the rectangle around it.")
    if design is not None:
        ok = inside & np.isfinite(design)
        a, b, _ = np.linalg.lstsq(np.column_stack([grid.X[ok], grid.Y[ok], np.ones(ok.sum())]), design[ok], rcond=None)[0]
        fall = math.hypot(a, b)
        towards = COMPASS[round(math.degrees(math.atan2(-b, -a)) / 45) % 8]
        item("Ground falls towards the north-east", fall > 0.0005 and towards in ("north", "north-east", "east"),
             "The finished ground is almost flat." if fall <= 0.0005 else
             f"The finished ground falls towards the {towards}, set by where rain water can leave.")
    plot_score = sum(SCORE.get(f, 0) for f in faces) / total
    rest = items[1:]
    score = round(60 * plot_score + 40 * sum(i["ok"] for i in rest) / len(rest))
    return {"score": score, "facing": {NAMES[k]: v for k, v in count.items()}, "items": items}

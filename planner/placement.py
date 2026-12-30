"""Where a building can stand on a plot: which way it faces and the largest usable rectangle.

Positions are in the plot frame the viewer uses: local -y is the front of the building,
`angle` turns local x into world x. Setbacks are design defaults, not planning rules.
"""
from __future__ import annotations

import math

from shapely import affinity
from shapely.geometry import Point, box
from shapely.prepared import prep

BEARINGS = {"east": 0, "north-east": 45, "north": 90, "north-west": 135,
            "west": 180, "south-west": 225, "south": 270, "south-east": 315}
ROAD_REACH = 1.0  # a plot this close to a road has frontage on it
CELLS = 32


def _apart(a: float, b: float) -> float:
    return abs((a - b + 180) % 360 - 180)


def _sides(polygon) -> list:
    """(outward bearing, point just outside, side length) for the four sides of the plot's rectangle."""
    rectangle = polygon.minimum_rotated_rectangle
    corners = list(rectangle.exterior.coords)[:4]
    centre = rectangle.centroid
    out = []
    for a, b in zip(corners, corners[1:] + corners[:1]):
        mx, my = (a[0] + b[0]) / 2, (a[1] + b[1]) / 2
        dx, dy = mx - centre.x, my - centre.y
        reach = math.hypot(dx, dy)
        probe = Point(mx + dx / reach, my + dy / reach)
        out.append((math.degrees(math.atan2(dy, dx)) % 360, probe, math.dist(a, b)))
    return out


def front_bearing(polygon, roads, public_road, facing: str | None) -> tuple[float | None, str | None]:
    """(bearing the building should face, why not). Bearing is degrees anticlockwise from east."""
    sides = _sides(polygon)
    if facing == "main_road":
        if public_road is None:
            return None, "the main road's position is unknown"
        return min(sides, key=lambda s: s[1].distance(public_road))[0], None
    if facing in BEARINGS:
        best = min(sides, key=lambda s: _apart(s[0], BEARINGS[facing]))
        if _apart(best[0], BEARINGS[facing]) > 45:
            return None, f"no side faces {facing}"
        return best[0], None
    if roads is not None and not roads.is_empty and polygon.distance(roads) <= ROAD_REACH:
        return min(sides, key=lambda s: s[1].distance(roads))[0], None
    if facing == "road":
        return None, "no road frontage can be determined"
    if public_road is not None:
        return min(sides, key=lambda s: s[1].distance(public_road))[0], None
    return min(sides, key=lambda s: (round(s[2], 2), _apart(s[0], 270)))[0], None


def _largest_rectangle(region, min_w: float, min_d: float):
    """Largest axis-aligned rectangle inside the region that is at least min_w by min_d."""
    if region.is_empty:
        return None
    x0, y0, x1, y1 = region.bounds
    if x1 - x0 < min_w - 1e-6 or y1 - y0 < min_d - 1e-6:
        return None
    if region.area >= 0.999 * (x1 - x0) * (y1 - y0):
        return x0, y0, x1, y1
    ready = prep(region.buffer(1e-6))
    xs = [x0 + (x1 - x0) * i / CELLS for i in range(CELLS + 1)]
    ys = [y0 + (y1 - y0) * j / CELLS for j in range(CELLS + 1)]
    inside = [[ready.covers(box(xs[i], ys[j], xs[i + 1], ys[j + 1])) for i in range(CELLS)] for j in range(CELLS)]
    best, best_area = None, 0.0
    for low in range(CELLS):
        open_columns = [True] * CELLS
        for high in range(low, CELLS):
            open_columns = [o and c for o, c in zip(open_columns, inside[high])]
            depth = ys[high + 1] - ys[low]
            start = None
            for i in range(CELLS + 1):
                if i < CELLS and open_columns[i]:
                    start = i if start is None else start
                elif start is not None:
                    width = xs[i] - xs[start]
                    if width >= min_w - 1e-6 and depth >= min_d - 1e-6 and width * depth > best_area:
                        best, best_area = (xs[start], ys[low], xs[i], ys[high + 1]), width * depth
                    start = None
    return best


def place(polygon, bearing: float, min_w: float, min_d: float, setback: float | None = None,
          obstacles=None) -> dict | None:
    """The usable rectangle of a plot for a building facing `bearing`, or None if it cannot fit."""
    angle = math.radians(bearing + 90)
    pivot = polygon.representative_point()  # inside the plot even when the centroid is not
    local = affinity.rotate(affinity.translate(polygon, -pivot.x, -pivot.y), -angle,
                            origin=(0, 0), use_radians=True)
    x0, y0, x1, y1 = local.bounds
    side = min(1.0, 0.08 * (x1 - x0)) if setback is None else setback
    front = min(1.5, 0.08 * (y1 - y0)) if setback is None else setback
    buildable = local.buffer(-side, join_style=2).intersection(box(x0, y0 + front, x1, y1 - side))
    if obstacles is not None and not obstacles.is_empty:
        taken = affinity.rotate(affinity.translate(obstacles, -pivot.x, -pivot.y), -angle, origin=(0, 0), use_radians=True)
        buildable = buildable.difference(taken.buffer(0.2, join_style=2))
    found = _largest_rectangle(buildable, min_w, min_d)
    if found is None:
        return None
    left, bottom, right, top = found
    cx, cy = (left + right) / 2, (bottom + top) / 2
    origin = affinity.rotate(Point(cx, cy), angle, origin=(0, 0), use_radians=True)
    # Trim a millimetre so rounded dimensions stay inside the plot.
    return {"x": origin.x + pivot.x, "y": origin.y + pivot.y, "angle": angle,
            "width": math.floor((right - left) * 1000 - 1) / 1000,
            "depth": math.floor((top - bottom) * 1000 - 1) / 1000}


def world_box(x: float, y: float, angle: float, width: float, depth: float):
    shape = affinity.rotate(box(-width / 2, -depth / 2, width / 2, depth / 2), angle, origin=(0, 0), use_radians=True)
    return affinity.translate(shape, x, y)


def free_spot(polygon, width: float, depth: float, angle: float, obstacles, near=None, margin: float = 0.2):
    """(x, y) for a width x depth object inside the plot, clear of obstacles, as close to `near` as possible."""
    room = prep(polygon.buffer(-margin, join_style=2).difference(obstacles.buffer(margin)) if not obstacles.is_empty
                else polygon.buffer(-margin, join_style=2))
    near = near or polygon.representative_point()
    x0, y0, x1, y1 = polygon.bounds
    step = max(0.2, max(x1 - x0, y1 - y0) / 70)
    spots = [(near.x, near.y)] + sorted(
        ((x0 + i * step, y0 + j * step) for i in range(int((x1 - x0) / step) + 1)
         for j in range(int((y1 - y0) / step) + 1)),
        key=lambda p: (p[0] - near.x) ** 2 + (p[1] - near.y) ** 2)
    return next((p for p in spots if room.covers(world_box(*p, angle, width, depth))), None)


def side_point(polygon, bearing: float, where: str):
    """A point towards the front, back, left or right of a plot whose front faces `bearing`."""
    pivot = polygon.representative_point()
    local = affinity.rotate(affinity.translate(polygon, -pivot.x, -pivot.y), -math.radians(bearing + 90),
                            origin=(0, 0), use_radians=True)
    x0, y0, x1, y1 = local.bounds
    mx, my = (x0 + x1) / 2, (y0 + y1) / 2
    target = {"front": (mx, y0), "back": (mx, y1), "left": (x0, my), "right": (x1, my)}.get(where, (mx, my))
    turned = affinity.rotate(Point(target), math.radians(bearing + 90), origin=(0, 0), use_radians=True)
    return Point(turned.x + pivot.x, turned.y + pivot.y)

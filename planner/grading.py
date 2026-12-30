"""Design the finished ground the way a site engineer sets it out.

Topsoil is stripped first and is not used as fill. The finished ground is a plane (split into steps
only if one level is too deep) that falls towards the side the rain water leaves by. Its height is
fixed by three things: the soil balance, the ground level where the water goes out, and the highest
flood level. All results are for planning and budgeting; an engineer must check them on site.
"""
from __future__ import annotations

import math

import numpy as np
import shapely
from scipy import ndimage
from shapely.geometry import LineString, Polygon

from . import surroundings

FREEBOARD = 0.5          # finished ground above the highest flood level, m
WALL_FROM = 0.6          # level difference at the boundary that needs a retaining wall, m
RUNOFF = 0.6             # share of rain that runs off a built plotted layout
MANNING_N = 0.015        # concrete drain
DRAIN_WIDTHS = (0.3, 0.45, 0.6, 0.75, 0.9, 1.2, 1.5)

CHOICES = {
    "road": ("Drain to the road", "Land is kept above the public road, so rain and sewer leave by the road side."),
    "balanced": ("Balance, slope to road", "Cut and fill are matched, with no soil bought or carried away."),
    "low_side": ("Drain to the lowest side", "Water leaves by the lowest side of the land. Needs a drain or stream there, and permission to use it."),
}


def _volumes(diff: np.ndarray, cell: float) -> tuple[float, float]:
    """diff = ground - design. Positive is cut."""
    area = cell * cell
    return float(diff[diff > 0].sum() * area), float(-diff[diff < 0].sum() * area)


def _balanced_level(z: np.ndarray, rise: np.ndarray, bulking: float) -> float:
    """Base level where cut volume equals the soil needed to make the fill."""
    lo, hi = float((z - rise).min()), float((z - rise).max())
    for _ in range(60):
        mid = (lo + hi) / 2
        diff = z - (mid + rise)
        cut, fill = diff[diff > 0].sum(), -diff[diff < 0].sum()
        if cut > bulking * fill:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def _inward(edge: LineString, polygon: Polygon) -> tuple[float, float]:
    """Unit vector from a side of the land towards its inside."""
    (x1, y1), (x2, y2) = edge.coords[0], edge.coords[-1]
    nx, ny = -(y2 - y1), x2 - x1
    norm = math.hypot(nx, ny)
    nx, ny = nx / norm, ny / norm
    c = polygon.representative_point()
    if (c.x - x1) * nx + (c.y - y1) * ny < 0:
        nx, ny = -nx, -ny
    return nx, ny


def _edge_ground(edge: LineString, points: np.ndarray, z: np.ndarray) -> float:
    """Typical ground level just inside one side of the land."""
    away = shapely.distance(points, edge)
    near = away <= max(2.0, float(away.min()) + 0.5)
    return float(np.median(z[near]))


def _surface(polygon, edge, px, py, z, slope_pct, max_depth, bulking, floor):
    """Levels for land falling towards `edge`, never lower than `floor` at that side."""
    nx, ny = _inward(edge, polygon)
    x1, y1 = edge.coords[0]
    d = (px - x1) * nx + (py - y1) * ny
    lo, hi = float(d.min()), float(d.max())
    rise = (d - lo) * slope_pct / 100

    def build(steps):
        cuts = np.linspace(lo, hi, steps + 1)
        design = np.empty_like(z)
        levels, outlet = [], None
        for i in range(steps):
            band = (d >= cuts[i]) & ((d < cuts[i + 1]) if i < steps - 1 else (d <= cuts[i + 1]))
            if not band.any():
                continue
            base = _balanced_level(z[band], rise[band], bulking)
            if floor is not None:
                base = max(base, floor)
            design[band] = base + rise[band]
            levels.append(round(base + float(rise[band].mean()), 2))
            outlet = base if outlet is None else outlet
        return design, levels, outlet

    one = build(1)
    for steps in (1, 2, 3, 4):
        design, levels, outlet = one if steps == 1 else build(steps)
        depth = float(np.abs(z - design).max())
        if depth <= max_depth:
            return design, levels, outlet, depth
    # Steps do not help when the land has to be raised as a whole.
    design, levels, outlet = one
    return design, levels, outlet, float(np.abs(z - design).max())


def _drain(area_sqm: float, rain_mm: float, slope_pct: float) -> dict:
    """Peak flow by the rational method and the smallest square concrete drain that carries it."""
    flow = RUNOFF * rain_mm * (area_sqm / 10_000) / 360          # m3/s
    fall = max(slope_pct, 0.3) / 100
    for width in DRAIN_WIDTHS:
        capacity = width * width * (width / 3) ** (2 / 3) * math.sqrt(fall) / MANNING_N
        if capacity >= flow * 1.2:
            break
    return {"flow_lps": round(flow * 1000), "width_m": width, "fall_pct": round(fall * 100, 2),
            "enough": capacity >= flow * 1.2}


def level_land(grid, ground, inside, polygon: Polygon, edges: list[LineString], road: int, *,
               slope_pct: float, max_depth: float, bulking: float, topsoil_m: float = 0.15,
               above_road: float = 0.15, road_level: float | None = None, flood_level: float | None = None,
               rain_mm: float = 50, choice: str = "road", around: surroundings.Around | None = None) -> dict:
    """Compare three ways of levelling and return the chosen one with all of them side by side."""
    rows, cols = np.nonzero(inside)
    px, py = grid.X[rows, cols], grid.Y[rows, cols]
    points = shapely.points(px, py)
    natural = ground[inside]
    z = natural - topsoil_m                                       # ground left after stripping
    area = grid.cell * grid.cell

    # The road and the drains leave from the ground outside the boundary, where the survey reaches it.
    beyond = {} if around is None else {i: surroundings.side_levels(around, e) for i, e in enumerate(edges)}
    road_ground = (float(np.median(beyond[road])) if len(beyond.get(road, ())) else _edge_ground(edges[road], points, natural))
    road_used = road_level if road_level is not None else road_ground
    flood_floor = flood_level + FREEBOARD if flood_level is not None else None

    longest = max(e.length for e in edges)
    sides = [i for i, e in enumerate(edges) if e.length >= min(10.0, longest)]
    levels_at = {i: _edge_ground(edges[i], points, natural) for i in sides}
    for i in sides:
        if len(beyond.get(i, ())):
            levels_at[i] = float(np.percentile(beyond[i], 25))
    low = min(levels_at, key=levels_at.get)

    ring = polygon.exterior
    samples = [ring.interpolate(s) for s in np.arange(0, ring.length, 1.0)]
    nearest = [int(np.argmin((px - p.x) ** 2 + (py - p.y) ** 2)) for p in samples]

    def floor_of(value):
        return max(v for v in (value, flood_floor) if v is not None) if (value, flood_floor) != (None, None) else None

    plans = {
        "road": (road, floor_of(road_used + above_road), road_used),
        "balanced": (road, None, road_used),
        "low_side": (low, floor_of(levels_at[low] + above_road), levels_at[low]),
    }
    made = {}
    for key, (edge_id, floor, outlet_ground) in plans.items():
        design, levels, outlet, depth = _surface(polygon, edges[edge_id], px, py, z, slope_pct, max_depth, bulking, floor)
        cut, fill = _volumes(z - design, grid.cell)
        need = fill * bulking
        step = design[nearest] - natural[nearest]
        walled = np.abs(step) > WALL_FROM
        drains = outlet >= outlet_ground - 0.005
        dry = flood_floor is None or float(design.min()) >= flood_floor - 0.005
        problems = []
        if not drains:
            problems.append(f"Lowest ground is {outlet_ground - outlet:.2f} m below the "
                            f"{'road' if edge_id == road else 'outlet'}, so rain water cannot flow out.")
        leaves = True
        if around is not None and len(beyond.get(edge_id, ())):
            # Water can only leave if the land just outside that side is not higher than our lowest ground.
            outside = float(np.percentile(beyond[edge_id], 25))
            leaves = outside <= outlet + 0.1
            if not leaves and drains:
                problems.append(f"Land outside the {'road' if edge_id == road else 'outlet'} side is "
                                f"{outside - outlet:.2f} m higher than our lowest ground, so water cannot get away.")
        water = None
        if around is not None:
            after = np.where(around.inside, _on(around, grid, design, inside), around.ground)
            water = _outside_water(around, after, polygon, edges, rain_mm, slope_pct)
        if not dry:
            problems.append(f"Lowest ground is {flood_floor - float(design.min()):.2f} m below the safe flood level.")
        if depth > max_depth:
            problems.append(f"Cut or fill reaches {depth:.2f} m, deeper than your {max_depth:g} m limit.")
        made[key] = {
            "design": design, "edge": edge_id,
            "summary": {
                "id": key, "label": CHOICES[key][0], "about": CHOICES[key][1],
                "cut_m3": round(cut), "fill_m3": round(fill),
                "buy_m3": round(max(0.0, need - cut)), "spare_m3": round(max(0.0, cut - need)),
                "topsoil_m3": round(topsoil_m * len(z) * area),
                "wall_length_m": int(walled.sum()), "wall_area_sqm": round(float(np.abs(step[walled]).sum())),
                "edge_max_m": round(float(np.abs(step).max()), 2),
                "steps": len(levels), "levels_m": levels, "max_depth_m": round(depth, 2),
                "within_depth_limit": depth <= max_depth, "outlet_m": round(outlet, 2),
                "safe": drains and dry and leaves, "problems": problems, "water": water,
                "drain_length_m": water["drain_length_m"] if water else 0,
            },
        }

    picked = made[choice]
    design = ground.copy()
    design[inside] = picked["design"]
    out_edge = edges[picked["edge"]]
    nx, ny = _inward(out_edge, polygon)

    # Arrows showing which way rain runs over the finished ground.
    spacing = max(8.0, math.sqrt(polygon.area) / 6)
    minx, miny, maxx, maxy = polygon.bounds
    inner = polygon.buffer(-spacing / 3)
    arrows = [[round(float(x), 2), round(float(y), 2), round(-nx, 4), round(-ny, 4)]
              for x in np.arange(minx + spacing / 2, maxx, spacing)
              for y in np.arange(miny + spacing / 2, maxy, spacing)
              if shapely.contains_xy(inner, x, y)]
    middle = out_edge.interpolate(0.5, normalized=True)

    around_info = None
    if around is not None:
        finished = picked["design"]
        rows_out = []
        for i in sides:
            if not len(beyond[i]):
                continue
            ours = _edge_ground(edges[i], points, finished)
            mid = edges[i].interpolate(0.5, normalized=True)
            rows_out.append({"side": surroundings.compass(mid.x, mid.y, polygon), "length_m": round(edges[i].length),
                             "outside_m": round(float(np.median(beyond[i])), 2), "ours_m": round(ours, 2),
                             "road": i == road})
        now = surroundings.inflow(around, around.ground)
        around_info = {"sides": rows_out, "today_sqm": round(now["area_sqm"]),
                       "largest_entry_sqm": round(float(now["sqm"].max())) if len(now["sqm"]) else 0}

    return {
        **picked["summary"],
        "around": around_info,
        "design": design,
        "choice": choice,
        "choices": [made[k]["summary"] for k in CHOICES],
        "boundary_m": round(ring.length),
        "road_level_m": round(road_used, 2),
        "road_level_entered": road_level is not None,
        "flood_given": flood_level is not None,
        "road_edge": road,
        "outlet": {"x": round(middle.x, 2), "y": round(middle.y, 2), "edge": picked["edge"]},
        "arrows": arrows,
        "drain": _drain(polygon.area, rain_mm, slope_pct),
    }


def _on(around, grid, design, inside) -> np.ndarray:
    """Our finished ground sampled onto the coarse surrounding grid."""
    full = np.full(inside.shape, np.nan)
    full[inside] = design
    near = ndimage.distance_transform_edt(~inside, return_distances=False, return_indices=True)
    full = full[tuple(near)]
    i = np.clip(np.rint((around.X - grid.xs[0]) / grid.cell).astype(int), 0, len(grid.xs) - 1)
    j = np.clip(np.rint((around.Y - grid.ys[0]) / grid.cell).astype(int), 0, len(grid.ys) - 1)
    return full[j, i]


def _outside_water(around, surface, polygon, edges, rain_mm, slope_pct) -> dict:
    """Rain from outside that reaches the finished land, the sides it crosses and the drain that stops it."""
    flow = surroundings.inflow(around, surface)
    per_side = np.zeros(len(edges))
    for x, y, sqm in zip(flow["x"], flow["y"], flow["sqm"]):
        per_side[int(np.argmin([e.distance(shapely.Point(x, y)) for e in edges]))] += sqm
    total = flow["area_sqm"]
    lps = surroundings.RUNOFF_OPEN * rain_mm * (total / 10_000) / 360 * 1000
    # Small trickles soak away; a cut-off drain is planned on sides that carry a real share.
    crossing = [i for i in range(len(edges)) if lps >= 5 and per_side[i] >= 0.08 * total]
    entries = []
    for i in crossing:
        near = [(sqm, x, y) for x, y, sqm in zip(flow["x"], flow["y"], flow["sqm"])
                if edges[i].distance(shapely.Point(x, y)) < 3 * around.cell]
        if near:
            _, x, y = max(near)
            entries.append([round(float(x), 2), round(float(y), 2)])
    sides = [surroundings.compass(*edges[i].interpolate(0.5, normalized=True).coords[0], polygon) for i in crossing]
    return {
        "area_sqm": round(total), "flow_lps": round(lps), "sides": list(dict.fromkeys(sides)), "entries": entries,
        "drain_length_m": round(sum(edges[i].length for i in crossing)),
        "drain_width_m": _drain(total * surroundings.RUNOFF_OPEN / RUNOFF, rain_mm, slope_pct)["width_m"] if crossing else 0,
        "reaches_edge": flow["reaches_edge"],
    }


def level_sheet(grid, ground, design, inside, spacing: float = 5.0, topsoil_m: float = 0.0) -> list[dict]:
    """Spot levels on a square grid, for setting out. Cut and fill are measured after topsoil is removed."""
    every = max(1, int(round(spacing / grid.cell)))
    rows = []
    for j in range(0, len(grid.ys), every):
        for i in range(0, len(grid.xs), every):
            if not inside[j, i]:
                continue
            g, f = float(ground[j, i]), float(design[j, i])
            s = g - topsoil_m
            rows.append({"x": float(grid.xs[i]), "y": float(grid.ys[j]), "ground": g, "stripped": s, "finished": f,
                         "cut": max(0.0, s - f), "fill": max(0.0, f - s)})
    return rows

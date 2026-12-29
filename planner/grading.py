"""Design the finished (levelled) ground and measure the earthwork."""
from __future__ import annotations

import math

import numpy as np
from shapely.geometry import LineString, Polygon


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


def level_land(grid, ground, inside, polygon: Polygon, road_edge: LineString,
               slope_pct: float, max_depth: float, bulking: float) -> dict:
    """Flat (or gently draining) surface, split into steps only if one level is too deep."""
    (x1, y1), (x2, y2) = road_edge.coords[0], road_edge.coords[-1]
    nx, ny = -(y2 - y1), x2 - x1
    norm = math.hypot(nx, ny)
    nx, ny = nx / norm, ny / norm
    c = polygon.representative_point()
    if (c.x - x1) * nx + (c.y - y1) * ny < 0:
        nx, ny = -nx, -ny
    dist = (grid.X - x1) * nx + (grid.Y - y1) * ny
    lo, hi = float(dist[inside].min()), float(dist[inside].max())
    z = ground[inside]
    d = dist[inside]
    rise = (d - lo) * slope_pct / 100

    for steps in (1, 2, 3, 4):
        edges = np.linspace(lo, hi, steps + 1)
        design_in = np.empty_like(z)
        levels = []
        for i in range(steps):
            band = (d >= edges[i]) & ((d < edges[i + 1]) if i < steps - 1 else (d <= edges[i + 1]))
            if not band.any():
                continue
            base = _balanced_level(z[band], rise[band], bulking)
            design_in[band] = base + rise[band]
            levels.append(round(base + float(rise[band].mean()), 2))
        depth = float(np.abs(z - design_in).max())
        if depth <= max_depth:
            break

    design = ground.copy()
    design[inside] = design_in
    cut, fill = _volumes(z - design_in, grid.cell)

    # Level difference along the boundary decides where a retaining wall is needed.
    ring = polygon.exterior
    samples = [ring.interpolate(s) for s in np.arange(0, ring.length, 1.0)]
    ys_i, xs_i = np.nonzero(inside)
    px, py = grid.X[ys_i, xs_i], grid.Y[ys_i, xs_i]
    wall, worst = 0, 0.0
    for p in samples:
        k = int(np.argmin((px - p.x) ** 2 + (py - p.y) ** 2))
        step = float(design_in[k] - z[k])
        worst = max(worst, abs(step))
        wall += abs(step) > 0.6

    return {
        "design": design,
        "cut_m3": round(cut),
        "fill_m3": round(fill),
        "spare_m3": round(cut - fill * bulking),
        "steps": len(levels),
        "levels_m": levels,
        "max_depth_m": round(depth, 2),
        "within_depth_limit": depth <= max_depth,
        "wall_length_m": int(wall),
        "edge_max_m": round(worst, 2),
        "boundary_m": round(ring.length),
    }

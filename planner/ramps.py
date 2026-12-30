"""Ramps: where the finished ground steps, or meets the public road at another level, the roads slope gently."""
from __future__ import annotations

import heapq
import math

import numpy as np
import shapely
from scipy import ndimage

GRADE = 1 / 12      # steepest slope a car takes comfortably
NOTICE = 0.05       # smaller changes are ordinary road shaping, m
NEIGHBOURS = [(dj, di, math.hypot(dj, di)) for dj in (-1, 0, 1) for di in (-1, 0, 1) if dj or di]


def _spread(start: np.ndarray, road: np.ndarray, step: float) -> np.ndarray:
    """The smallest value reachable at each road cell, rising by `step` per cell along the road."""
    value = np.where(road, start, np.inf)
    queue = [(float(v), int(j), int(i)) for (j, i), v in np.ndenumerate(value) if math.isfinite(v)]
    heapq.heapify(queue)
    rows, cols = road.shape
    while queue:
        v, j, i = heapq.heappop(queue)
        if v > value[j, i]:
            continue
        for dj, di, length in NEIGHBOURS:
            a, b = j + dj, i + di
            if 0 <= a < rows and 0 <= b < cols and road[a, b] and v + step * length < value[a, b]:
                value[a, b] = v + step * length
                heapq.heappush(queue, (value[a, b], a, b))
    return value


def build(grid, design: np.ndarray, inside: np.ndarray, roads, road_edge, gap: float, road_level: float):
    """The finished ground with ramped roads, and the ramps. Returns (surface, summary)."""
    road = inside & shapely.contains_xy(roads, grid.X, grid.Y) & np.isfinite(design)
    nothing = {"list": [], "fill_m3": 0, "cut_m3": 0, "grade": round(1 / GRADE)}
    if not road.any():
        return design, nothing
    step = GRADE * grid.cell
    z = np.where(road, design, 0.0)
    # Halfway between the best all-cut and all-fill profiles: no steeper than the limit, and least earth moved.
    upper = _spread(np.where(road, z, np.inf), road, step)
    lower = -_spread(np.where(road, -z, np.inf), road, step)
    new = np.where(road, (upper + lower) / 2, design)
    # At the entrance the road must start at the level of the public road.
    away = shapely.distance(shapely.points(grid.X, grid.Y), road_edge)
    mouth = road & (away <= gap + 1.5 * grid.cell)
    if mouth.any():
        reach = _spread(np.where(mouth, 0.0, np.inf), road, step)
        held = np.isfinite(reach)
        new = np.where(road & held, np.clip(new, road_level - reach, road_level + reach), new)

    change = np.where(road, new - design, 0.0)
    area = grid.cell ** 2
    found = []
    labels, count = ndimage.label(np.abs(change) > NOTICE, structure=np.ones((3, 3)))
    for n in range(1, count + 1):
        part = labels == n
        if part.sum() * area < 6:
            continue
        rise = float(np.ptp(new[part]))
        # A ramp off the public road starts below the lowest cell that had to change.
        if (part & mouth).any():
            rise = max(rise, float(np.abs(new[part] - road_level).max()))
        if rise < 2 * NOTICE:
            continue
        found.append({"x": round(float(grid.X[part].mean()), 2), "y": round(float(grid.Y[part].mean()), 2),
                      "rise_m": round(rise, 2), "length_m": round(rise / GRADE, 1), "entrance": bool((part & mouth).any())})
    surface = design.copy()
    surface[road] = new[road]
    return surface, {"list": sorted(found, key=lambda r: -r["rise_m"]),
                     "fill_m3": round(float(change[change > 0].sum() * area)),
                     "cut_m3": round(float(-change[change < 0].sum() * area)), "grade": round(1 / GRADE)}

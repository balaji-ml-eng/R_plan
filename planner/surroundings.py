"""What the land outside the boundary does to ours: ground levels on each side, and rain running in.

Rain is routed over the survey ground: hollows are filled to their spill level, then every cell
drains to its steepest lower neighbour. An outside cell whose path reaches the boundary adds to the
water that enters our land.
"""
from __future__ import annotations

import heapq
import math
from dataclasses import dataclass

import numpy as np
import shapely

RUNOFF_OPEN = 0.5        # share of rain that runs off open ground
STEPS = ((-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1))


@dataclass
class Around:
    """Survey ground on a coarse grid reaching beyond the boundary. NaN where there is no data."""
    cell: float
    X: np.ndarray
    Y: np.ndarray
    ground: np.ndarray
    inside: np.ndarray


def _fill(z: np.ndarray) -> np.ndarray:
    """Raise every hollow to just above its spill level, so all water has a way to the map edge."""
    ny, nx = z.shape
    out = np.where(np.isfinite(z), z, np.inf).ravel().tolist()
    done = bytearray(ny * nx)
    queue = []
    for j in range(ny):
        for i in range(nx):
            k = j * nx + i
            if not math.isfinite(out[k]):
                done[k] = 1
                continue
            edge = i in (0, nx - 1) or j in (0, ny - 1) or any(not math.isfinite(z[j + b, i + a]) for b, a in STEPS)
            if edge:
                done[k] = 1
                queue.append((out[k], k))
    heapq.heapify(queue)
    while queue:
        level, k = heapq.heappop(queue)
        j, i = divmod(k, nx)
        for b, a in STEPS:
            v, u = j + b, i + a
            if 0 <= v < ny and 0 <= u < nx and not done[v * nx + u]:
                n = v * nx + u
                done[n] = 1
                out[n] = max(out[n], level + 1e-4)
                heapq.heappush(queue, (out[n], n))
    return np.array(out).reshape(ny, nx)


def inflow(around: Around, surface: np.ndarray) -> dict:
    """Outside area that drains into the boundary over `surface`, and where it crosses."""
    z = _fill(surface)
    ny, nx = z.shape
    padded = np.pad(z, 1, constant_values=np.inf)
    with np.errstate(invalid="ignore"):          # cells with no data are infinite on both sides
        drops = np.stack([(z - padded[1 + b:ny + 1 + b, 1 + a:nx + 1 + a]) / math.hypot(a, b) for b, a in STEPS])
    drops = np.where(np.isfinite(drops), drops, -np.inf)
    best = drops.argmax(axis=0)
    falls = (drops.max(axis=0) > 0).ravel()
    offsets = np.array([b * nx + a for b, a in STEPS])
    receiver = (np.arange(ny * nx) + offsets[best.ravel()]).tolist()
    inside = around.inside.ravel().tolist()
    entry = [-1] * (ny * nx)
    heights = z.ravel()
    for k in np.argsort(heights, kind="stable").tolist():
        if inside[k] or not falls[k] or not math.isfinite(heights[k]):
            continue
        to = receiver[k]
        entry[k] = to if inside[to] else entry[to]
    entry = np.array(entry)
    fed = entry >= 0
    cells, counts = np.unique(entry[fed], return_counts=True)
    # Water that starts at the map edge may come from further away than the survey shows.
    known = np.isfinite(surface)
    rim = np.zeros_like(known)
    rim[1:-1, 1:-1] = known[1:-1, 1:-1] & known[:-2, 1:-1] & known[2:, 1:-1] & known[1:-1, :-2] & known[1:-1, 2:]
    rim = known & ~rim
    area = around.cell * around.cell
    return {
        "area_sqm": float(fed.sum() * area),
        "reaches_edge": bool((fed.reshape(ny, nx) & rim).any()),
        "x": around.X.ravel()[cells], "y": around.Y.ravel()[cells], "sqm": counts * area,
    }


def side_levels(around: Around, edge, near: float = 2.0, far: float = 8.0) -> np.ndarray:
    """Ground heights in a strip just outside one side of the land."""
    pick = ~around.inside & np.isfinite(around.ground)
    points = shapely.points(around.X[pick], around.Y[pick])
    away = shapely.distance(points, edge)
    return around.ground[pick][(away >= near) & (away <= far)]


def compass(x: float, y: float, polygon) -> str:
    c = polygon.representative_point()
    angle = math.degrees(math.atan2(x - c.x, y - c.y)) % 360
    return ["north", "north-east", "east", "south-east", "south", "south-west", "west", "north-west"][int((angle + 22.5) // 45) % 8]

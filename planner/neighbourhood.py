"""The land around the boundary, prepared for the 3D view: ground, photo, buildings and trees.

Things standing above the ground (surface model minus terrain model) are sorted by the photo:
flat, not-green patches become building blocks; everything else becomes trees.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import rasterio
import shapely
from pyproj import CRS, Transformer
from rasterio.warp import Resampling, reproject
from scipy import ndimage
from shapely.geometry import MultiPoint, Polygon

from . import files

MARGIN = 60.0
CELL = 1.0


def _colours(path: Path, west: float, north: float, width: int, height: int, utm: CRS) -> np.ndarray:
    """Average photo colour of each cell, north row first, as (rows, cols, 3)."""
    image = np.zeros((3, height, width), dtype="uint8")
    with rasterio.open(path) as ds:
        for band in range(3):
            reproject(**files.photo_source(ds, band, utm), destination=image[band], dst_crs=utm, resampling=Resampling.average,
                      dst_transform=rasterio.transform.from_origin(west, north, CELL, CELL))
    return image.transpose(1, 2, 0).astype(float)


def read(ground_at, surface_at, ortho: Path | None, polygon: Polygon, origin, utm: CRS) -> dict | None:
    minx, miny, maxx, maxy = polygon.bounds
    xs = np.arange(minx - MARGIN, maxx + MARGIN, CELL)
    ys = np.arange(miny - MARGIN, maxy + MARGIN, CELL)
    X, Y = np.meshgrid(xs, ys)
    ground = ground_at(X, Y)
    have = np.isfinite(ground)
    cols, rows = np.flatnonzero(have.mean(axis=0) > 0.5), np.flatnonzero(have.mean(axis=1) > 0.5)
    if not len(cols) or not len(rows):
        return None
    cut = (slice(rows[0], rows[-1] + 1), slice(cols[0], cols[-1] + 1))
    xs, ys, X, Y, ground = xs[cut[1]], ys[cut[0]], X[cut], Y[cut], ground[cut]
    if min(minx - xs[0], xs[-1] - maxx, miny - ys[0], ys[-1] - maxy) < 10:
        return None

    photo = None
    rgb = None
    if ortho:
        pad = min(minx - xs[0], xs[-1] - maxx, miny - ys[0], ys[-1] - maxy)
        photo = files.read_photo(ortho, polygon, origin, utm, pad)
        rgb = _colours(ortho, xs[0] - CELL / 2 + origin[0], ys[-1] + CELL / 2 + origin[1], len(xs), len(ys), utm)[::-1]

    trees, buildings = [], []
    if surface_at:
        height = np.nan_to_num(surface_at(X, Y) - ground)
        outside = ~shapely.contains_xy(polygon.buffer(1.5), X, Y)
        standing = (height > 1.2) & outside & np.isfinite(ground)
        # Roofs are flat; tree crowns are rough. Without a photo that is the only clue.
        mean = ndimage.uniform_filter(height, 3)
        rough = np.sqrt(np.maximum(ndimage.uniform_filter(height * height, 3) - mean * mean, 0))
        green = rough >= 0.55 if rgb is None else (2 * rgb[..., 1] - rgb[..., 0] - rgb[..., 2]) > 14
        roof = ndimage.binary_opening(standing & ~green & (rough < 0.55))
        labels, count = ndimage.label(roof)
        taken = np.zeros_like(standing)
        for n in range(1, count + 1):
            patch = labels == n
            area = patch.sum() * CELL * CELL
            if not 16 <= area <= 900:
                continue
            box = MultiPoint(np.column_stack([X[patch], Y[patch]])).buffer(CELL / 2, cap_style="square").minimum_rotated_rectangle
            if area / box.area < 0.55:
                continue
            a, b, c = np.array(box.exterior.coords[:3])
            colour = [200, 195, 185] if rgb is None else np.median(rgb[patch], axis=0)
            buildings.append({
                "x": round(float(box.centroid.x), 2), "y": round(float(box.centroid.y), 2),
                "w": round(float(np.linalg.norm(b - a)), 2), "d": round(float(np.linalg.norm(c - b)), 2),
                "angle": round(float(np.arctan2(*(b - a)[::-1])), 3),
                "h": round(float(np.clip(np.median(height[patch]), 2.4, 12)), 2),
                "colour": "#%02x%02x%02x" % tuple(int(v) for v in colour),
            })
            taken |= ndimage.binary_dilation(patch)
        crowns = standing & ~taken
        peaks = crowns & (height >= ndimage.maximum_filter(height, size=3))
        chosen: list[tuple[float, float]] = []
        for j, i in sorted(zip(*np.nonzero(peaks)), key=lambda p: -height[p]):
            x, y, h = float(X[j, i]), float(Y[j, i]), float(height[j, i])
            if all((x - u) ** 2 + (y - v) ** 2 > 7 for u, v in chosen):
                chosen.append((x, y))
                trees.append([round(x, 2), round(y, 2), round(min(h, 14.0), 2), 1 if rgb is None else int(green[j, i])])
            if len(trees) >= 1500:
                break

    step = 2
    sampled = np.round(ground[::step, ::step], 2)
    return {
        "xs": [round(float(v), 2) for v in xs[::step]], "ys": [round(float(v), 2) for v in ys[::step]],
        "ground": [[None if not np.isfinite(v) else float(v) for v in row] for row in sampled],
        "photo": photo, "trees": trees, "buildings": buildings,
    }

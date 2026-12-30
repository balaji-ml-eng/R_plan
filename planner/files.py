"""Read survey files into one metric (UTM) frame."""
from __future__ import annotations

import base64
import json
import xml.etree.ElementTree as ET
from pathlib import Path

import laspy
import numpy as np
import rasterio
import shapely
from rasterio.io import MemoryFile
from rasterio.warp import Resampling, reproject
from pyproj import CRS, Transformer
from scipy import ndimage
from shapely.geometry import Polygon

MAX_CELLS = 400_000


class InputError(ValueError):
    """A problem with the user's files, worded for the user."""


def read_boundary(path: Path) -> list[tuple[float, float]]:
    """Largest polygon (or closed line) in a KML or GeoJSON file, as lon/lat."""
    rings: list[list[tuple[float, float]]] = []
    if path.suffix.lower() == ".kml":
        try:
            root = ET.fromstring(path.read_bytes())
        except ET.ParseError as exc:
            raise InputError(f"The KML file could not be read: {exc}") from exc
        for el in root.iter():
            if el.tag.rsplit("}", 1)[-1] == "coordinates" and el.text:
                pts = [tuple(map(float, t.split(",")[:2])) for t in el.text.split()]
                if len(pts) >= 3:
                    rings.append(pts)
    else:
        try:
            data = json.loads(path.read_text(encoding="utf-8-sig"))
        except ValueError as exc:
            raise InputError(f"The GeoJSON file could not be read: {exc}") from exc

        def walk(node):
            if isinstance(node, dict):
                kind, c = node.get("type"), node.get("coordinates")
                if kind == "Polygon":
                    rings.append([tuple(p[:2]) for p in c[0]])
                elif kind == "MultiPolygon":
                    rings.extend([tuple(p[:2]) for p in poly[0]] for poly in c)
                elif kind == "LineString" and len(c) >= 3:
                    rings.append([tuple(p[:2]) for p in c])
                for v in node.values():
                    walk(v)
            elif isinstance(node, list):
                for v in node:
                    walk(v)

        walk(data)
    if not rings:
        raise InputError("No boundary polygon was found in the boundary file.")
    ring = max(rings, key=lambda r: Polygon(r).area)
    if any(abs(x) > 180 or abs(y) > 90 for x, y in ring):
        raise InputError("The boundary must be in latitude/longitude (WGS84).")
    return ring


def utm_for(lon: float, lat: float) -> CRS:
    zone = int((lon + 180) // 6) + 1
    return CRS.from_epsg((32600 if lat >= 0 else 32700) + zone)


class Grid:
    """Regular grid of cell centres over the site, in local metres."""

    def __init__(self, polygon: Polygon):
        minx, miny, maxx, maxy = polygon.bounds
        self.cell = max(0.5, ((maxx - minx) * (maxy - miny) / MAX_CELLS) ** 0.5)
        self.xs = np.arange(minx + self.cell / 2, maxx, self.cell)
        self.ys = np.arange(miny + self.cell / 2, maxy, self.cell)
        self.X, self.Y = np.meshgrid(self.xs, self.ys)


def _fill_gaps(z: np.ndarray) -> np.ndarray:
    missing = ~np.isfinite(z)
    if missing.all():
        raise InputError("The terrain file has no data inside the boundary.")
    idx = ndimage.distance_transform_edt(missing, return_distances=False, return_indices=True)
    return z[tuple(idx)]


def read_raster(path: Path, grid: Grid, origin, utm: CRS, inside: np.ndarray) -> np.ndarray:
    """Sample a DTM or DSM GeoTIFF at the grid cells."""
    with rasterio.open(path) as ds:
        if ds.crs is None:
            raise InputError(f"{path.name} has no coordinate system. Export it with one.")
        to_raster = Transformer.from_crs(utm, ds.crs, always_xy=True)
        x, y = to_raster.transform(grid.X + origin[0], grid.Y + origin[1])
        band = ds.read(1, masked=True).astype("float64").filled(np.nan)
        rows, cols = rasterio.transform.rowcol(ds.transform, x.ravel(), y.ravel())
        rows, cols = np.asarray(rows), np.asarray(cols)
        ok = (rows >= 0) & (rows < ds.height) & (cols >= 0) & (cols < ds.width)
        z = np.full(rows.shape, np.nan)
        z[ok] = band[rows[ok], cols[ok]]
    z = z.reshape(grid.X.shape)
    covered = np.isfinite(z[inside]).mean()
    if covered < 0.9:
        raise InputError(f"{path.name} covers only {covered:.0%} of the boundary. Check that both files are for the same land.")
    return _fill_gaps(z)


def read_photo(path: Path, polygon: Polygon, origin, utm: CRS) -> dict:
    """Cut the aerial photo to the land, north up, as a JPEG the browser can lay over the ground."""
    minx, miny, maxx, maxy = polygon.bounds
    pad = 0.04 * max(maxx - minx, maxy - miny)
    x0, y0, x1, y1 = minx - pad, miny - pad, maxx + pad, maxy + pad
    size = max(0.05, max(x1 - x0, y1 - y0) / 2048)
    width, height = int(np.ceil((x1 - x0) / size)), int(np.ceil((y1 - y0) / size))
    x1, y0 = x0 + width * size, y1 - height * size
    to_grid = rasterio.transform.from_origin(x0 + origin[0], y1 + origin[1], size, size)
    with rasterio.open(path) as ds:
        if ds.crs is None:
            raise InputError(f"{path.name} has no coordinate system. Export it with one.")
        if ds.count < 3 or ds.dtypes[0] != "uint8":
            raise InputError(f"{path.name} is not a colour photo. Export the ortho as an 8-bit RGB GeoTIFF.")
        image = np.zeros((3, height, width), dtype="uint8")
        for band in range(3):
            reproject(rasterio.band(ds, band + 1), image[band], dst_transform=to_grid, dst_crs=utm, resampling=Resampling.average)
    # Black means the photo has nothing there.
    cols, rows = np.meshgrid(np.arange(width), np.arange(height))
    land = shapely.contains_xy(polygon, x0 + (cols + 0.5) * size, y1 - (rows + 0.5) * size)
    covered = image.any(axis=0)[land].mean()
    if covered < 0.9:
        raise InputError(f"{path.name} covers only {covered:.0%} of the boundary. Check that both files are for the same land.")
    with MemoryFile() as memory:
        with memory.open(driver="JPEG", width=width, height=height, count=3, dtype="uint8", quality=88) as out:
            out.write(image)
        data = base64.b64encode(memory.read()).decode()
    return {"url": f"data:image/jpeg;base64,{data}", "x0": x0, "y0": y0, "x1": x1, "y1": y1}


def read_point_cloud(path: Path, grid: Grid, origin, utm: CRS, inside: np.ndarray, epsg: int | None = None):
    """Return (ground, surface, notes) grids from a LAS/LAZ file."""
    ny, nx = grid.X.shape
    n = ny * nx
    low = np.full(n, np.inf)
    ground = np.full(n, np.inf)
    top = np.full(n, -np.inf)
    ground_points = used = 0
    notes: list[str] = []
    with laspy.open(path) as reader:
        crs = reader.header.parse_crs()
        if crs is None and epsg:
            try:
                crs = CRS.from_epsg(epsg)
            except Exception as exc:
                raise InputError(f"EPSG:{epsg} is not a known coordinate system.") from exc
        unknown = crs is None
        mins, maxs = reader.header.mins, reader.header.maxs
        convert = None
        if crs is None:
            notes.append("The LAZ file has no coordinate system. It was read as UTM metres for this location.")
        else:
            flat = crs.sub_crs_list[0] if crs.is_compound else crs
            if flat != utm:
                convert = Transformer.from_crs(flat, utm, always_xy=True)
        for chunk in reader.chunk_iterator(1_000_000):
            x, y, z = np.asarray(chunk.x), np.asarray(chunk.y), np.asarray(chunk.z)
            if convert:
                x, y = convert.transform(x, y)
            i = np.floor((x - origin[0] - (grid.xs[0] - grid.cell / 2)) / grid.cell).astype(int)
            j = np.floor((y - origin[1] - (grid.ys[0] - grid.cell / 2)) / grid.cell).astype(int)
            cls = np.asarray(chunk.classification)
            ok = (i >= 0) & (i < nx) & (j >= 0) & (j < ny) & (cls != 7) & (cls != 18)
            k = j[ok] * nx + i[ok]
            z, cls = z[ok], cls[ok]
            used += len(k)
            np.minimum.at(low, k, z)
            np.maximum.at(top, k, z)
            is_ground = cls == 2
            ground_points += int(is_ground.sum())
            np.minimum.at(ground, k[is_ground], z[is_ground])
    if not used:
        where = f"Its points run from x {mins[0]:,.0f} to {maxs[0]:,.0f} and y {mins[1]:,.0f} to {maxs[1]:,.0f}."
        if unknown:
            raise InputError(f"{path.name} has no coordinate system, so it could not be placed on your boundary. {where} "
                             "Enter its EPSG code in the coordinate system box (ask your surveyor) and try again.")
        raise InputError(f"No points of {path.name} fall inside the boundary. {where} Check that both files are for the same land.")
    shape = grid.X.shape
    surface = np.where(np.isfinite(top), top, np.nan).reshape(shape)
    if ground_points > 0.05 * used:
        dtm = _fill_gaps(np.where(np.isfinite(ground), ground, np.nan).reshape(shape))
    else:
        notes.append("The LAZ file has no ground classification. Ground was estimated from the lowest points, so check it against your survey.")
        lowest = _fill_gaps(np.where(np.isfinite(low), low, np.nan).reshape(shape))
        size = max(3, int(round(15 / grid.cell)))
        opened = ndimage.grey_opening(lowest, size=size)
        dtm = np.where(lowest - opened > 0.5, opened, lowest)
    covered = np.isfinite(surface[inside]).mean()
    if covered < 0.6:
        notes.append(f"Points cover only {covered:.0%} of the boundary. Gaps were filled from nearby ground.")
    return dtm, _fill_gaps(surface), notes

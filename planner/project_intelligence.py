"""What is actually in the loaded project: plots, roads, park, amenity and their relationships.

Built fresh from each request, so one project can never leak into another. Every quantity
comes from the geometry or from metadata that is really present; anything unknown is None.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from shapely.errors import GEOSException
from shapely.geometry import LineString, Polygon
from shapely.ops import unary_union

from . import entities
from .layout import PLOT_SIZES

FT = 0.3048
SQFT_PER_SQM = 10.7639
# A plot counts as rectangular when it fills this share of its smallest enclosing rectangle.
RECTANGLE_FILL = 0.99
# Side tolerance in metres. Coordinates reach the server rounded to the centimetre.
SIDE_TOLERANCE = 0.05

OCCUPIED = {"occupied", "sold", "booked", "reserved", "allotted"}
AVAILABLE = {"available", "vacant", "unsold", "open"}
COMPASS = ("east", "north-east", "north", "north-west", "west", "south-west", "south", "south-east")


@dataclass
class Plot:
    no: int
    polygon: Polygon
    area_sqm: float
    width_ft: float  # shorter side of the enclosing rectangle
    depth_ft: float  # longer side
    rectangular: bool
    size: str | None  # "30x40" for rectangles, None for irregular plots
    standard: bool
    orientation_deg: float  # direction of the longer side, anticlockwise from east
    centroid: tuple[float, float]
    category: str | None
    status: str | None  # "available", "occupied" or None when unknown
    built: bool = False  # explicitly recorded as physically occupied (not merely sold or booked)

    @property
    def area_sqft(self) -> float:
        return self.area_sqm * SQFT_PER_SQM


@dataclass
class Project:
    identifier: str | None
    name: str | None
    plots: list
    invalid: list  # plot numbers (or positions) whose geometry could not be used
    numbers: set  # every plot number sent, usable or not
    boundary: Polygon | None
    area_sqm: float | None
    roads: object | None
    park: object | None
    amenity: object | None
    public_road: LineString | None
    areas: list  # land-use rows: {"use", "sqm", "pct"}
    buildings: dict  # plot number -> generated object name

    def plot(self, no: int) -> Plot | None:
        return next((p for p in self.plots if p.no == no), None)


def _number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _points(ring) -> list:
    if not isinstance(ring, (list, tuple)):
        raise ValueError("Ring is not a list")
    out = []
    for point in ring:
        if not isinstance(point, (list, tuple)) or len(point) < 2 or not all(map(_number, point[:2])):
            raise ValueError("Bad coordinate")
        out.append((float(point[0]), float(point[1])))
    return out


def _polygon(rings) -> Polygon:
    if not isinstance(rings, (list, tuple)) or not rings:
        raise ValueError("No rings")
    polygon = Polygon(_points(rings[0]), [_points(r) for r in rings[1:]])
    if polygon.is_empty or not polygon.is_valid or polygon.area <= 0:
        raise ValueError("Invalid polygon")
    return polygon


def _area_geometry(shapes):
    """A list of [outer, hole, ...] polygons as one geometry, or None when not given."""
    if not isinstance(shapes, list):
        return None
    try:
        return unary_union([_polygon(s) for s in shapes])
    except (ValueError, TypeError, GEOSException):
        return None


def sides(polygon: Polygon) -> tuple[float, float, float]:
    """(short side, long side, direction of the long side in degrees) of the enclosing rectangle."""
    corners = list(polygon.minimum_rotated_rectangle.exterior.coords)
    edges = sorted(((math.dist(a, b), a, b) for a, b in zip(corners[:2], corners[1:3])), key=lambda e: e[0])
    (short, _, _), (long, a, b) = edges
    angle = math.degrees(math.atan2(b[1] - a[1], b[0] - a[0])) % 180
    return short, long, 0.0 if angle > 179.95 else angle


def matches_size(plot: Plot, width_ft: float, depth_ft: float) -> bool:
    """Rectangular plots only; the order of width and depth does not matter."""
    wanted = sorted((width_ft * FT, depth_ft * FT))
    actual = (plot.width_ft * FT, plot.depth_ft * FT)
    return plot.rectangular and all(abs(a - b) <= SIDE_TOLERANCE for a, b in zip(actual, wanted))


def _size_label(short_m: float, long_m: float) -> tuple[str, bool]:
    for name, dims in PLOT_SIZES.items():
        if all(abs(a - b) <= SIDE_TOLERANCE for a, b in zip((short_m, long_m), sorted(dims))):
            return name, True
    feet = [round(v / FT, 1) for v in (short_m, long_m)]
    return "x".join(f"{v:g}" for v in feet), False


def _status(raw: dict) -> str | None:
    if isinstance(raw.get("occupied"), bool):
        return "occupied" if raw["occupied"] else "available"
    text = str(raw.get("status") or "").strip().lower()
    return "occupied" if text in OCCUPIED else "available" if text in AVAILABLE else None


def _plot(raw: dict) -> Plot:
    polygon = _polygon(raw.get("rings"))
    short, long, angle = sides(polygon)
    rectangular = polygon.area >= RECTANGLE_FILL * polygon.minimum_rotated_rectangle.area
    size, standard = _size_label(short, long) if rectangular else (None, False)
    category = raw.get("category")
    centre = polygon.centroid
    return Plot(raw["no"], polygon, polygon.area, short / FT, long / FT, rectangular, size, standard,
                angle, (centre.x, centre.y), str(category) if category else None, _status(raw), raw.get("occupied") is True)


def plot_numbers(context: dict) -> set:
    raw = context.get("plot_geometry")
    return {p["no"] for p in raw if isinstance(p, dict) and type(p.get("no")) is int} if isinstance(raw, list) else set()


def build_project(context: dict, server: dict | None = None) -> Project:
    """Read a chat context. `server` (from resolve) wins over anything the client sent."""
    data = {**context, **(server or {})}
    plots, invalid, seen = [], [], set()
    raw_plots = data.get("plot_geometry")
    for index, raw in enumerate(raw_plots if isinstance(raw_plots, list) else []):
        no = raw.get("no") if isinstance(raw, dict) else None
        if type(no) is not int or no in seen:
            invalid.append(no if type(no) is int else f"entry {index + 1}")
            continue
        seen.add(no)
        try:
            plots.append(_plot(raw))
        except (ValueError, TypeError, KeyError, GEOSException):
            invalid.append(no)

    boundary = None
    if data.get("boundary"):
        try:
            boundary = _polygon([data["boundary"]])
        except (ValueError, TypeError, GEOSException):
            boundary = None
    acres = data.get("acres")
    area = boundary.area if boundary is not None else data.get("area_sqm")
    if not _number(area) or area <= 0:
        area = acres * 4046.8564224 if _number(acres) and acres > 0 else None

    road = None
    try:
        if data.get("public_road"):
            road = LineString(_points(data["public_road"]))
    except (ValueError, TypeError, GEOSException):
        road = None

    areas = data.get("areas")
    areas = [a for a in areas if isinstance(a, dict) and isinstance(a.get("use"), str)
             and _number(a.get("sqm")) and _number(a.get("pct"))] if isinstance(areas, list) else []

    objects = data.get("generated_objects")
    buildings = {o["plot_no"]: str(o.get("name", "building"))
                 for o in (objects if isinstance(objects, list) else [])
                 if isinstance(o, dict) and type(o.get("plot_no")) is int and entities.is_building(o)}

    identifier = data.get("project_id")
    name = data.get("project_name")
    return Project(str(identifier) if identifier else None, str(name) if name else None,
                   sorted(plots, key=lambda p: p.no), invalid, plot_numbers(data), boundary,
                   float(area) if area else None, _area_geometry(data.get("roads")),
                   _area_geometry(data.get("park")), _area_geometry(data.get("amenity")),
                   road, areas, buildings)


def facing(plot: Plot, roads) -> str | None:
    """Compass direction from the plot towards its nearest road."""
    if roads is None or roads.is_empty or plot.polygon.distance(roads) > 1:
        return None
    contact = plot.polygon.exterior.intersection(roads.buffer(0.3))
    if contact.is_empty:
        return None
    longest = max(getattr(contact, "geoms", [contact]), key=lambda g: g.length)
    middle = longest.interpolate(0.5, normalized=True)
    angle = math.degrees(math.atan2(middle.y - plot.centroid[1], middle.x - plot.centroid[0]))
    return COMPASS[round(angle / 45) % 8]


# --- the server's own copy of the loaded project ---------------------------------------------

def _ring_key(rings) -> tuple:
    return tuple((round(x, 2), round(y, 2)) for x, y in rings[0])


def resolve(context: dict, sites: dict, plans: dict) -> dict | None:
    """Find the planned layout the chat context was taken from, by exact plot geometry.

    The current frontend sends plot outlines but no project id, roads or boundary. The server
    already has those, so match them up. Returns None rather than guessing.
    """
    try:
        sent = {p["no"]: _ring_key(p["rings"]) for p in context.get("plot_geometry", [])}
    except (KeyError, TypeError, ValueError, IndexError):
        return None
    wanted = context.get("project_id")
    if not sent and not wanted:
        return None
    for key, options in reversed(list(plans.items())):
        if (wanted and key != wanted) or key not in sites:
            continue
        for option in options:
            if len(option["numbered"]) != len(sent):
                continue
            if not all(no in sent and _ring_key([list(p.exterior.coords)]) == sent[no] for no, p in option["numbered"]):
                continue
            if context.get("areas") not in (None, option["areas"]):
                continue
            return _server_view(key, sites[key], option)
    site = sites.get(wanted) if wanted else None
    return None if site is None else _server_view(wanted, site, None)


def _rings(geom) -> list:
    return [[list(r.coords) for r in [g.exterior, *g.interiors]]
            for g in getattr(geom, "geoms", [geom]) if g.geom_type == "Polygon" and not g.is_empty]


def _server_view(key: str, site, option: dict | None) -> dict:
    edge_id = (option or {}).get("settings", {}).get("road_edge")
    edge = site.edges[int(edge_id if edge_id is not None else site.default_edge) % len(site.edges)]
    view = {
        "project_id": key, "project_name": site.name,
        "boundary": [list(p) for p in site.polygon.exterior.coords],
        "public_road": [list(p) for p in edge.coords],
        "site": site,
    }
    if option is not None:
        view.update({use: _rings(option[use]) for use in ("roads", "park", "amenity")})
        view["areas"] = option["areas"]
    return view

"""Turn uploaded files and settings into a site, levelled ground and layouts."""
from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import shapely
import shapely.wkb
from scipy.ndimage import distance_transform_edt
from pyproj import CRS, Transformer
from shapely.geometry import LineString, Point, Polygon, mapping
from shapely.ops import unary_union
from shapely.geometry.polygon import orient

from . import files, grading, layout, services, checks, neighbourhood, vastu, ramps
from .surroundings import Around

DEFAULTS = {"plot_size": "30x40", "road_width": 9.0, "park_pct": 10.0, "amenity_pct": 5.0,
            "edge_gap": 1.0, "slope_pct": 0.5, "max_depth": 2.0, "bulking": 1.15, "road_edge": None,
            "topsoil_m": 0.15, "above_road": 0.15, "road_level": None, "flood_level": None,
            "rain_mm": 50.0, "level_choice": "road", "fill_leftover": True, "vastu": False}


@dataclass
class Site:
    name: str
    polygon: Polygon
    origin: tuple[float, float]
    utm: CRS
    edges: list[LineString]
    default_edge: int
    grid: files.Grid
    inside: np.ndarray
    ground: np.ndarray | None
    surface: np.ndarray | None
    sources: list[str]
    notes: list[str]
    cache: dict = field(default_factory=dict)
    photo: dict | None = None
    around: Around | None = None
    view: dict | None = None


def load_site(name: str, boundary: Path, dtm: Path | None = None, dsm: Path | None = None,
              laz: Path | None = None, epsg: int | None = None, ortho: Path | None = None) -> Site:
    ring = files.read_boundary(boundary)
    utm = files.utm_for(*ring[0])
    to_utm = Transformer.from_crs(4326, utm, always_xy=True)
    xs, ys = to_utm.transform([p[0] for p in ring], [p[1] for p in ring])
    origin = (min(xs), min(ys))
    polygon = Polygon([(x - origin[0], y - origin[1]) for x, y in zip(xs, ys)]).buffer(0)
    if polygon.geom_type != "Polygon":
        polygon = max(polygon.geoms, key=lambda g: g.area)
    polygon = orient(polygon.simplify(0.05), 1.0)
    if polygon.area < 500:
        raise files.InputError("The land is smaller than 500 sq m, too small to divide into plots.")
    if polygon.area > 100 * layout.SQM_PER_ACRE:
        raise files.InputError("This version handles up to 100 acres.")

    pts = list(polygon.simplify(1.5).exterior.coords)
    edges = [LineString(s) for s in zip(pts, pts[1:])]
    long_edges = [i for i, e in enumerate(edges) if e.length >= 0.5 * max(x.length for x in edges)]
    default_edge = min(long_edges, key=lambda i: edges[i].centroid.y)

    grid = files.Grid(polygon)
    inside = shapely.contains_xy(polygon, grid.X, grid.Y)
    notes: list[str] = []
    sources = [boundary.name]
    ground = surface = None
    for path in (dtm, dsm, ortho):
        if path and not files.has_crs(path):
            notes.append(f"{path.name} has no coordinate system. It was read as UTM metres for this location.")
    if laz:
        ground, surface, laz_notes = files.read_point_cloud(laz, grid, origin, utm, inside, epsg)
        notes += laz_notes
        sources.append(laz.name)
    if dtm:
        ground = files.read_raster(dtm, grid, origin, utm, inside)
        sources.append(dtm.name)
    if dsm:
        surface = files.read_raster(dsm, grid, origin, utm, inside)
        sources.append(dsm.name)
    photo = None
    if ortho:
        photo = files.read_photo(ortho, polygon, origin, utm)
        sources.append(ortho.name)
    if ground is None:
        notes.append("No DTM or LAZ was given, so levelling was skipped. Only the layout is shown.")
    # The land outside the boundary comes from the same files: the DTM and DSM, or else the point cloud.
    ground_at = surface_at = None
    if laz and not (dtm and dsm):
        ground_at, surface_at = files.cloud_samplers(laz, polygon, origin, utm, epsg)
    if dtm:
        ground_at = files.raster_sampler(dtm, origin, utm)
    if dsm:
        surface_at = files.raster_sampler(dsm, origin, utm)
    around = files.read_around(ground_at, polygon) if ground_at else None
    if ground is not None and around is None:
        notes.append("The terrain data stops at the boundary, so rain and levels from the neighbouring land were not "
                     "checked. Ask the surveyor for terrain data reaching 100 m or more beyond it.")
    return Site(name, polygon, origin, utm, edges, default_edge, grid, inside, ground, surface, sources, notes,
                photo=photo, around=around,
                view=neighbourhood.read(ground_at, surface_at, ortho, polygon, origin, utm) if ground_at else None)


def _sample_grid(site: Site, values: np.ndarray, columns: int = 120) -> list:
    step = max(1, len(site.grid.xs) // columns)
    part = np.round(values[::step, ::step], 2)
    return [[None if not np.isfinite(v) else float(v) for v in row] for row in part]


def _geo(site: Site) -> dict:
    """Latitude and longitude of the local origin and of one metre east and north."""
    to_ll = Transformer.from_crs(site.utm, 4326, always_xy=True)
    x, y = site.origin
    lon, lat = to_ll.transform(x, y)
    return {"lon": lon, "lat": lat, "dlon": (to_ll.transform(x + 100, y)[0] - lon) / 100,
            "dlat": (to_ll.transform(x, y + 100)[1] - lat) / 100}


def describe(site: Site) -> dict:
    info = {
        "name": site.name,
        "geo": _geo(site),
        "boundary": [list(p) for p in site.polygon.exterior.coords],
        "edges": [[list(p) for p in e.coords] for e in site.edges],
        "default_edge": site.default_edge,
        "area_sqm": round(site.polygon.area),
        "acres": round(site.polygon.area / layout.SQM_PER_ACRE, 2),
        "sources": site.sources,
        "notes": site.notes,
        "terrain": None,
        "photo": site.photo,
        "around": site.view,
    }
    if site.ground is not None:
        z = site.ground[site.inside]
        clear = 0.0
        if site.surface is not None:
            clear = float(((site.surface - site.ground > 0.5) & site.inside).sum() * site.grid.cell ** 2)
        step = max(1, len(site.grid.xs) // 120)
        info["terrain"] = {
            "low_m": round(float(z.min()), 2), "high_m": round(float(z.max()), 2),
            "clear_sqm": round(clear),
            "xs": [round(float(v), 2) for v in site.grid.xs[::step]],
            "ys": [round(float(v), 2) for v in site.grid.ys[::step]],
            "ground": _sample_grid(site, np.where(site.inside, site.ground, np.nan)),
            "objects": None if site.surface is None else _sample_grid(
                site, np.where(site.inside, np.maximum(site.surface - site.ground, 0), np.nan)),
        }
    return info


def _clean(settings: dict) -> dict:
    s = {**DEFAULTS, **{k: v for k, v in settings.items() if k in DEFAULTS and v is not None}}
    chosen = layout.plot_sizes(s["plot_size"])
    if not chosen:
        raise files.InputError(f"Choose up to {layout.MOST_SIZES} plot sizes, each like 30x40: "
                               "15 to 100 ft wide and 20 to 120 ft deep.")
    s["plot_size"] = ",".join(name for name, _, _ in chosen)
    limits = {"road_width": (6, 24), "park_pct": (0, 30), "amenity_pct": (0, 20), "edge_gap": (0, 6),
              "slope_pct": (0, 3), "max_depth": (0.5, 6), "bulking": (1, 1.5),
              "topsoil_m": (0, 0.5), "above_road": (0, 1.5), "rain_mm": (10, 200)}
    for key, (lo, hi) in limits.items():
        s[key] = min(hi, max(lo, float(s[key])))
    for key in ("road_level", "flood_level"):
        if s[key] is not None:
            s[key] = float(s[key])
    if s["level_choice"] not in grading.CHOICES:
        raise files.InputError("Unknown levelling choice.")
    return s


# The settings that decide where roads and plots go. Levelling rules never move them.
LAYOUT_RULES = ("plot_size", "road_width", "park_pct", "amenity_pct", "edge_gap", "fill_leftover", "vastu")
_SHAPES = ("roads", "park", "amenity")


def _layout_key(site: Site, s: dict) -> str:
    edge_id = s["road_edge"] if s["road_edge"] is not None else site.default_edge
    return json.dumps([int(edge_id) % len(site.edges), *[s[k] for k in LAYOUT_RULES]])


def _pack(o: dict) -> dict:
    """One layout as plain text, so that it can be written into a saved project."""
    out = {k: v for k, v in o.items() if not k.startswith("_") and k not in (*_SHAPES, "front", "plots", "cores", "centres")}
    out.update({k: o[k].wkb_hex for k in (*_SHAPES, "front")})
    out["plots"] = [p.wkb_hex for p in o["plots"]]
    out["cores"] = [o["cores"][p.wkb].wkb_hex for p in o["plots"]]
    out["centres"] = [line.wkb_hex for line in o["centres"]]
    return out


def _unpack(o: dict) -> dict:
    plots = [shapely.wkb.loads(h, hex=True) for h in o["plots"]]
    return {**o, **{k: shapely.wkb.loads(o[k], hex=True) for k in _SHAPES}, "plots": plots,
            "cores": {p.wkb: shapely.wkb.loads(h, hex=True) for p, h in zip(plots, o["cores"])},
            "centres": [shapely.wkb.loads(h, hex=True) for h in o["centres"]],
            "front": shapely.wkb.loads(o["front"], hex=True) if o.get("front") else Polygon()}


def frozen_layout(site: Site, settings: dict) -> dict | None:
    """The layouts now shown for these settings, to be kept with a saved project. A later version of
    the planner may draw the same land differently, and bookings are tied to plot numbers."""
    try:
        key = _layout_key(site, _clean(settings))
    except (files.InputError, TypeError, ValueError):
        return None
    options = site.cache.get(("layout", key))
    return None if options is None else {"key": key, "options": [_pack(o) for o in options]}


def restore_layout(site: Site, frozen: dict | None) -> None:
    if frozen:
        site.cache["layout", frozen["key"]] = [_unpack(o) for o in frozen["options"]]


def _number(plots: list) -> list:
    """Plot numbers run row by row from the north, and stay fixed while plots are edited."""
    ordered = sorted(plots, key=lambda p: (-round(p.centroid.y / 8), p.centroid.x))
    return [(i + 1, p) for i, p in enumerate(ordered)]


def _apply_edits(site: Site, option: dict, edits: list) -> dict:
    """Turn chosen plots into park, amenity or empty ground."""
    wanted = {int(e["no"]): e["to"] for e in edits
              if e.get("option") == option["label"] and e.get("to") in ("park", "amenity", "empty")}
    numbered = _number(option["plots"])
    keep = [(n, p) for n, p in numbered if n not in wanted]
    edited = [(n, p, wanted[n]) for n, p in numbered if n in wanted]
    gross = site.polygon.area
    out = {**option, "numbered": keep, "edited": edited, "count": len(keep),
           "saleable_sqm": sum(p.area for _, p in keep)}
    for use in ("park", "amenity"):
        out[use] = unary_union([option[use], *[p for _, p, to in edited if to == use]])
    sizes = [("Plots", out["saleable_sqm"]), ("Roads", option["road_sqm"]), ("Park", out["park"].area),
             ("Amenity", out["amenity"].area)]
    sizes.append(("Edges and leftover", max(0.0, gross - sum(a for _, a in sizes))))
    out["areas"] = [{"use": u, "sqm": round(a), "pct": round(100 * a / gross, 1)} for u, a in sizes]
    checks = [c for c in option["checks"] if not c["name"].startswith(("Park at", "Amenity at"))]
    for use, key, label in (("park", "park_pct", "Park"), ("amenity", "amenity_pct", "Amenity")):
        need = option["settings"][key]
        checks.append({"name": f"{label} at least {need:g}%", "ok": out[use].area >= gross * need / 100 - 0.5})
    out["checks"] = checks
    return out


def plan(site: Site, settings: dict) -> dict:
    s = _clean(settings)
    edits = settings.get("edits") or []
    edge_id = s["road_edge"] if s["road_edge"] is not None else site.default_edge
    edge = site.edges[int(edge_id) % len(site.edges)]
    earth = None
    if site.ground is not None:
        ground_settings = {k: s[k] for k in ("slope_pct", "max_depth", "bulking", "topsoil_m", "above_road",
                                             "road_level", "flood_level", "rain_mm")}
        # Routing rain over the neighbouring land takes a few seconds, so each set of ground rules is worked out once.
        key = ("earth", int(edge_id) % len(site.edges), s["level_choice"], tuple(ground_settings.values()))
        if key not in site.cache:
            site.cache[key] = grading.level_land(
                site.grid, site.ground, site.inside, site.polygon, site.edges, key[1],
                choice=s["level_choice"], around=site.around, **ground_settings)
        earth = dict(site.cache[key])
        design = earth.pop("design")
        earth["checks"] = checks.run(site, earth, design, key[1])
        earth["finished"] = _sample_grid(site, np.where(site.inside, design, np.nan))
    key = ("layout", _layout_key(site, s))
    if key not in site.cache:
        site.cache[key] = layout.design_layouts(site.polygon, edge, s)
    options = [_apply_edits(site, {**o, "settings": s}, edits) for o in site.cache[key]]
    height = None
    if site.ground is not None:
        def height(x, y, design=design, grid=site.grid):
            i, j = int(np.abs(grid.xs - x).argmin()), int(np.abs(grid.ys - y).argmin())
            return float(design[j, i]) if np.isfinite(design[j, i]) else 1e9
    near_j = near_i = None
    if site.ground is not None:
        _, (near_j, near_i) = distance_transform_edt(~(np.isfinite(design) & site.inside), return_indices=True)
    for o in options:
        o["gap"] = s["edge_gap"]
        level, o["surface"], o["ramps"] = None, None, None
        if site.ground is not None:
            o["surface"], o["ramps"] = ramps.build(site.grid, design, site.inside, o["roads"], edge, s["edge_gap"],
                                                   earth["road_level_m"])

            # Levels for the pipes: cells just outside the land take the nearest level inside it.
            def level(x, y, grid=site.grid, filled=o["surface"][near_j, near_i]):
                return float(filled[int(np.abs(grid.ys - y).argmin()), int(np.abs(grid.xs - x).argmin())])
        o["services"] = services.design(site.polygon, edge, o, height, s["vastu"], level)
        o["vastu"] = None
        if s["vastu"]:
            o["vastu"] = vastu.assess(site.polygon, edge, o, None if earth is None else design, site.grid, site.inside)
    message = None
    levels = None if earth is None else (design, s["topsoil_m"])
    if not options:
        message = ("No layout passes every check. Try a smaller plot size, a narrower road, "
                   "a lower park or amenity share, or another side for the public road.")
    return {"settings": {**s, "road_edge": edge_id}, "earthwork": earth, "message": message,
            "options": [{**_option_json(o), "finished": None if o["surface"] is None else
                         _sample_grid(site, np.where(site.inside, o["surface"], np.nan))} for o in options], "_raw": options, "_levels": levels}


def _rings(geom) -> list:
    """Polygons as [outer, hole, ...] lists for drawing."""
    out = []
    for g in getattr(geom, "geoms", [geom]):
        if g.geom_type == "Polygon" and not g.is_empty:
            out.append([[[round(x, 2), round(y, 2)] for x, y in r.coords] for r in [g.exterior, *g.interiors]])
    return out


def _option_json(o: dict) -> dict:
    def plot(n, p):
        core = o.get("cores", {}).get(p.wkb, p)
        # A plot with road on two of its sides sells as a corner plot.
        sides = vastu.fronts(p, unary_union([o["roads"], o["front"]]).buffer(0.3))
        best = max((f for _, f in sides), key=vastu.SCORE.get, default=None)
        return {"no": n, "rings": _rings(p)[0], "core": _rings(core)[0][0], "sqft": round(p.area * 10.7639),
                "corner": any(0.5 < abs(a - b) < math.pi - 0.5 for a, _ in sides for b, _ in sides),
                "faces": vastu.NAMES.get(best),
                "odd": p.area > core.area + 2}
    return {
        "label": o["label"], "plot_size": o["plot_size"], "mix": o["mix"], "count": o["count"],
        "saleable_sqm": round(o["saleable_sqm"]), "road_sqm": round(o["road_sqm"]),
        "road_width": o["road_width"], "link_width": o["link_width"],
        "areas": o["areas"], "checks": o["checks"],
        "plots": [plot(n, p) for n, p in o["numbered"]],
        "edited": [{**plot(n, p), "to": to} for n, p, to in o["edited"]],
        "roads": _rings(o["roads"]), "front": _rings(o["front"]), "park": _rings(o["park"]), "amenity": _rings(o["amenity"]),
        "services": _services_json(o["services"]), "vastu": o["vastu"], "ramps": o["ramps"],
    }


def _services_json(s: dict) -> dict:
    point = lambda p: [round(p.x, 2), round(p.y, 2)]
    lines = lambda items: [[[round(x, 2), round(y, 2)] for x, y in line.coords] for line in items]
    return {
        "footpaths": _rings(s["footpaths"]), "drains": lines(s["drains"]), "water": lines(s["water"]),
        "sewer": lines(s["sewer"]), "wall": lines(s["wall"]),
        "poles": [[*point(p), round(a, 3)] for p, a in s["poles"]],
        "manholes": [point(p) for p in s["manholes"]], "underground": s["underground"], "pits": [point(p) for p in s["pits"]],
        "gates": s["gates"], "schedule": s["schedule"], "missing": s["missing"],
        "utilities": [{**{k: u[k] for k in ("kind", "name", "w", "d", "x", "y", "angle")},
                       "rings": _rings(u["shape"])[0]} for u in s["utilities"]],
    }


def export_levels(site: Site, levels: tuple[np.ndarray, float], spacing: float) -> str:
    """Cut and fill sheet as CSV, with UTM coordinates for setting out."""
    design, topsoil = levels
    lines = ["point,easting_m,northing_m,ground_level_m,after_topsoil_m,finished_level_m,cut_m,fill_m"]
    ox, oy = site.origin
    for n, r in enumerate(grading.level_sheet(site.grid, site.ground, design, site.inside, spacing, topsoil), 1):
        lines.append(f"P{n},{r['x'] + ox:.3f},{r['y'] + oy:.3f},{r['ground']:.3f},{r['stripped']:.3f},{r['finished']:.3f},"
                     f"{r['cut']:.3f},{r['fill']:.3f}")
    return "\r\n".join(lines) + "\r\n"


def export_geojson(site: Site, option: dict) -> dict:
    to_ll = Transformer.from_crs(site.utm, 4326, always_xy=True)

    def convert(geom):
        return shapely.transform(geom, lambda c: np.column_stack(
            to_ll.transform(c[:, 0] + site.origin[0], c[:, 1] + site.origin[1])))

    features = [{"type": "Feature", "properties": {"layer": "boundary"}, "geometry": mapping(convert(site.polygon))}]
    for layer in ("roads", "park", "amenity"):
        if not option[layer].is_empty:
            features.append({"type": "Feature", "properties": {"layer": layer}, "geometry": mapping(convert(option[layer]))})
    for no, p in option["numbered"]:
        features.append({"type": "Feature", "properties": {"layer": "plot", "no": no, "sqm": round(p.area, 1)},
                         "geometry": mapping(convert(p))})
    return {"type": "FeatureCollection", "features": features}


def export_dxf(site: Site, option: dict, path: Path) -> None:
    """DXF in UTM metres with one layer per use."""
    import ezdxf

    doc = ezdxf.new("R2010", setup=True)
    doc.units = 6
    msp = doc.modelspace()
    for name, colour in (("BOUNDARY", 7), ("ROADS", 8), ("PLOTS", 2), ("PARK", 3), ("AMENITY", 5), ("LABELS", 7),
                         ("FOOTPATH", 30), ("DRAIN", 4), ("WATER", 150), ("SEWER", 34), ("COMPOUND_WALL", 1),
                         ("STREET_LIGHT", 40), ("MANHOLE", 9), ("RWH_PIT", 140), ("UTILITIES", 6)):
        doc.layers.add(name, color=colour)
    ox, oy = site.origin

    def draw(geom, layer):
        for g in getattr(geom, "geoms", [geom]):
            if g.geom_type == "Polygon" and not g.is_empty:
                for ring in [g.exterior, *g.interiors]:
                    msp.add_lwpolyline([(x + ox, y + oy) for x, y in ring.coords], close=True,
                                       dxfattribs={"layer": layer})

    draw(site.polygon, "BOUNDARY")
    for layer in ("roads", "park", "amenity"):
        draw(option[layer], layer.upper())
    for no, p in option["numbered"]:
        draw(p, "PLOTS")
        msp.add_text(str(no), height=1.8, dxfattribs={"layer": "LABELS"}).set_placement(
            (p.centroid.x + ox, p.centroid.y + oy), align=ezdxf.enums.TextEntityAlignment.MIDDLE_CENTER)
    s = option["services"]
    draw(s["footpaths"], "FOOTPATH")
    for layer, items in (("DRAIN", s["drains"]), ("WATER", s["water"]), ("SEWER", s["sewer"]), ("COMPOUND_WALL", s["wall"])):
        for line in items:
            msp.add_lwpolyline([(x + ox, y + oy) for x, y in line.coords], dxfattribs={"layer": layer})
    for layer, points, radius in (("STREET_LIGHT", [p for p, _ in s["poles"]], 0.25),
                                  ("MANHOLE", s["manholes"], 0.45), ("RWH_PIT", s["pits"], 0.6)):
        for p in points:
            msp.add_circle((p.x + ox, p.y + oy), radius, dxfattribs={"layer": layer})
    for m in (s["underground"] or {}).get("manholes", []):
        msp.add_text(f"{m['depth']:.2f} m deep", height=0.6, dxfattribs={"layer": "MANHOLE"}).set_placement(
            (m["x"] + ox + 0.7, m["y"] + oy))
    for u in s["utilities"]:
        draw(u["shape"], "UTILITIES")
        msp.add_text(u["name"], height=0.7, dxfattribs={"layer": "LABELS"}).set_placement(
            (u["x"] + ox, u["y"] + oy), align=ezdxf.enums.TextEntityAlignment.MIDDLE_CENTER)
    doc.saveas(path)

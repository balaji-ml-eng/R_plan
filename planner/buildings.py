"""A building described by a few numbers, turned into geometry parts.

The description ("spec") travels inside each generated object, so later requests such as
"make every villa three floors" rebuild it from the same facts.
"""
from __future__ import annotations

import math
import re

from . import components

FT = 0.3048
TYPES = {"house", "villa", "apartment", "commercial"}
RESIDENTIAL = {"house", "villa", "apartment"}
FEATURES = ("garage", "parking", "pool", "garden", "roof_pool")
ROOFS = {"flat", "gable"}
STYLES = {"modern": ("#f2f2ee", "#3d4247", "flat"), "traditional": ("#e8d3b0", "#a4492f", "gable"),
          "contemporary": ("#d9d4cb", "#55606b", "flat")}
DEFAULT_FLOORS = {"house": 2, "villa": 2, "apartment": 3, "commercial": 3}
FIELDS = {"type", "floors", "floor_height_m", "height_m", "width_ft", "depth_ft", "width_m", "depth_m",
          "style", "roof", "wall_color", "roof_color", "features", "setback_m"}
MAX_HEIGHT = 60.0
MIN_SIDE = 3.0
CAR_DEPTH, GARAGE_WIDTH, PARKING_WIDTH, GARDEN_WIDTH = 4.8, 3.0, 2.7, 1.5


class SpecError(ValueError):
    pass


def _number(value, name, low, high) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high:
        raise SpecError(f"The {name} must be between {low:g} and {high:g}.")
    return float(value)


def feature_list(value) -> list:
    if not isinstance(value, list):
        raise SpecError("Features must be a list.")
    out = []
    for item in value:
        name = "pool" if item in ("swimming_pool", "swimming pool") else item
        if name not in FEATURES:
            raise SpecError(f"I can add {', '.join(FEATURES)}; '{item}' is not supported yet.")
        if name not in out:
            out.append(name)
    return out


def clean_spec(raw: dict, base: dict | None = None) -> dict:
    """Validate a building description, optionally as changes on top of an existing one."""
    if not isinstance(raw, dict):
        raise SpecError("The building description must be an object.")
    raw = {k: v for k, v in raw.items() if v is not None}
    unknown = sorted(set(raw) - FIELDS)
    if unknown:
        raise SpecError(f"I cannot set {', '.join(unknown)} on a building yet.")
    merged = {**(base or {}), **raw}
    kind = merged.get("type", "house")
    if kind not in TYPES:
        raise SpecError(f"Building types are {', '.join(sorted(TYPES))}.")
    style = merged.get("style", "modern" if kind in ("villa", "commercial") else "traditional" if kind == "house"
                       else "contemporary")
    if style not in STYLES:
        raise SpecError(f"Styles are {', '.join(STYLES)}.")
    wall, roof_colour, roof = STYLES[style]
    if "style" in raw:  # a new style brings its own colours and roof unless they are given too
        merged = {**{k: v for k, v in merged.items() if k not in ("wall_color", "roof_color", "roof")}, **raw}
    floor_height = _number(merged.get("floor_height_m", 3.0), "floor height", 2.4, 6.0)
    floors = merged.get("floors", DEFAULT_FLOORS[kind])
    if "height_m" in raw and "floors" not in raw:
        floors = max(1, round(_number(raw["height_m"], "height", 2.4, MAX_HEIGHT) / floor_height))
    if type(floors) is not int or not 1 <= floors <= 18:
        raise SpecError("The number of floors must be a whole number from 1 to 18.")
    spec = {"type": kind, "style": style, "floors": floors, "floor_height_m": floor_height,
            "roof": merged.get("roof", roof), "wall_color": merged.get("wall_color", wall),
            "roof_color": merged.get("roof_color", roof_colour),
            "features": feature_list(merged.get("features", []))}
    if spec["roof"] not in ROOFS:
        raise SpecError("The roof can be flat or gable.")
    if "roof_pool" in spec["features"] and spec["roof"] != "flat":
        raise SpecError("A rooftop pool needs a flat roof.")
    for key in ("wall_color", "roof_color"):
        if not isinstance(spec[key], str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", spec[key]):
            raise SpecError("Colours must be written as #rrggbb.")
    for side in ("width", "depth"):
        if f"{side}_ft" in raw:
            merged[f"{side}_m"] = _number(raw[f"{side}_ft"], f"{side} in feet", MIN_SIDE / FT, 190) * FT
        if merged.get(f"{side}_m") is not None:
            spec[f"{side}_m"] = round(_number(merged[f"{side}_m"], side, MIN_SIDE, 60), 3)
    if merged.get("setback_m") is not None:
        spec["setback_m"] = _number(merged["setback_m"], "setback", 0, 10)
    if height(spec) > MAX_HEIGHT:
        raise SpecError(f"That building would be taller than {MAX_HEIGHT:g} m.")
    return spec


def _roof_height(spec: dict, width: float) -> float:
    return min(2.5, max(0.8, 0.25 * width)) if spec["roof"] == "gable" else 0.9


def height(spec: dict) -> float:
    return spec["floors"] * spec["floor_height_m"] + _roof_height(spec, spec.get("width_m", 10))


def _strips(spec: dict, depth: float | None) -> tuple[float, float]:
    """(front strip, rear strip) the features need. depth=None gives the minimum."""
    features = spec["features"]
    front = CAR_DEPTH if {"garage", "parking"} & set(features) else \
        max(GARDEN_WIDTH, 0.18 * (depth or 0)) if "garden" in features else 0.0
    rear = max(3.0, 0.25 * (depth or 0)) if "pool" in features else 0.0
    return front, rear


def _cars(spec: dict) -> float:
    features = spec["features"]
    return GARAGE_WIDTH * ("garage" in features) + PARKING_WIDTH * ("parking" in features)


def lot_options(spec: dict) -> list:
    """Usable rectangles (width, depth) that would hold everything, preferred arrangement first.

    Cars normally stand in front of the building; on a shallow plot they stand beside it.
    """
    features = spec["features"]
    cars = _cars(spec)
    width = spec.get("width_m", MIN_SIDE)
    depth = spec.get("depth_m", MIN_SIDE)

    def total(front_of) -> float:  # the strips grow with the lot, so solve for the depth that fits them
        lot = depth
        for _ in range(20):
            front, rear = front_of(lot)
            lot = depth + front + rear
        return lot

    garden_beside_cars = GARDEN_WIDTH if cars and "garden" in features else 0
    options = [(max(width, cars + garden_beside_cars), total(lambda lot: _strips(spec, lot)))]
    if cars:
        def beside(lot):
            return (GARDEN_WIDTH if "garden" in features else 0), _strips(spec, lot)[1]
        deep = total(beside)
        options.append((cars + width, max(deep, CAR_DEPTH + beside(deep)[1])))
    return options


def build_parts(spec: dict, lot_width: float, lot_depth: float) -> list:
    """Geometry parts filling the usable rectangle. Local origin is its centre, -y the front."""
    cars = _cars(spec)
    front, rear = _strips(spec, lot_depth)
    front_width, front_depth = lot_options(spec)[0]
    beside = bool(cars) and (lot_width < front_width - 1e-2 or lot_depth < front_depth - 1e-2)
    if beside:
        front = GARDEN_WIDTH if "garden" in spec["features"] else 0.0
    zone = lot_depth - front - rear
    room = lot_width - (cars if beside else 0)
    width = spec.get("width_m", room)
    depth = spec.get("depth_m", zone)
    if width > room + 1e-3 or depth > zone + 1e-3 or min(width, depth) < MIN_SIDE - 1e-2:
        raise SpecError("The building and its features do not fit in the usable area.")
    across = cars / 2 if beside else 0.0
    centre = (front - rear) / 2
    face = centre - depth / 2
    parts = []

    def add(shape, size, x, y, z, color, material="matte"):
        x += across
        parts.append({"shape": shape, "size": [round(v, 3) for v in size],
                      "offset": [round(x, 3), round(y, 3), round(z, 3)], "color": color, "material": material})

    floors, level = spec["floors"], spec["floor_height_m"]
    top = floors * level
    wall_width, wall_depth = width - 0.2, depth - 0.2
    add("box", (wall_width, wall_depth, top), 0, centre, 0, spec["wall_color"], "concrete")
    for floor in range(1, floors):
        add("box", (width - 0.1, depth - 0.1, 0.12), 0, centre, floor * level, "#b9b4aa", "concrete")
    front_face = face + 0.08
    add("box", (min(1.2, width * 0.25), 0.1, 2.2), 0, front_face, 0, "#6b4a32", "wood")
    for floor in range(floors):
        sill = floor * level + 0.9
        if spec["type"] == "commercial" or floors > 6:
            if floor or spec["type"] != "commercial":
                add("box", (width * 0.85, 0.1, 1.5), 0, front_face, sill, "#7fb4d6", "glass")
            continue
        for k in (-1, 1):
            add("box", (width * 0.2, 0.1, 1.2), k * width * 0.3, front_face, sill, "#7fb4d6", "glass")
            add("box", (0.1, depth * 0.3, 1.2), k * (width / 2 - 0.08), centre, sill, "#7fb4d6", "glass")
    if spec["type"] == "commercial":
        add("box", (width * 0.7, 0.1, 0.6), 0, front_face, level - 0.7, "#c8372d", "metal")
    if spec["roof"] == "gable":
        add("triangular_prism", (width, depth, _roof_height(spec, width)), 0, centre, top, spec["roof_color"])
    else:
        add("box", (width, depth, 0.25), 0, centre, top, spec["roof_color"], "concrete")
        if "roof_pool" not in spec["features"]:
            add("box", (width * 0.3, depth * 0.3, 0.65), 0, centre, top + 0.25, spec["wall_color"], "concrete")
        else:
            for part in components.parts("swimming_pool", width * 0.7, depth * 0.6):
                x, y, z = part["offset"]
                parts.append({**part, "offset": [x, round(y + centre, 3), round(z + top + 0.25, 3)]})

    across = 0.0  # features are placed in lot coordinates
    features = spec["features"]
    cars_y = -lot_depth / 2 + CAR_DEPTH / 2
    used = -lot_width / 2
    if "garage" in features:
        x = used + GARAGE_WIDTH / 2
        add("box", (GARAGE_WIDTH - 0.2, CAR_DEPTH - 0.4, 2.5), x, cars_y, 0, spec["wall_color"], "concrete")
        add("box", (GARAGE_WIDTH - 0.6, 0.1, 2.1), x, cars_y - CAR_DEPTH / 2 + 0.22, 0, "#8a8f94", "metal")
        add("box", (GARAGE_WIDTH, CAR_DEPTH - 0.2, 0.15), x, cars_y, 2.5, spec["roof_color"], "concrete")
        used += GARAGE_WIDTH
    if "parking" in features:
        x = used + PARKING_WIDTH / 2
        add("box", (PARKING_WIDTH - 0.2, CAR_DEPTH - 0.2, 0.05), x, cars_y, 0, "#55585c", "concrete")
        used += PARKING_WIDTH
    if "garden" in features:
        garden_depth = front if front else GARDEN_WIDTH
        span = lot_width / 2 - used
        add("box", (span, garden_depth - 0.1, 0.08), used + span / 2,
            -lot_depth / 2 + garden_depth / 2, 0, "#5b8c4a")
        for k in (0.25, 0.75):
            add("sphere", (0.7, 0.7, 0.9), used + span * k, -lot_depth / 2 + garden_depth / 2, 0.3, "#3f7a35")
    if "pool" in features:
        y = lot_depth / 2 - rear / 2
        for part in components.parts("swimming_pool", min(lot_width - 0.4, 8.0), rear - 0.4):
            x, offset_y, z = part["offset"]
            parts.append({**part, "offset": [x, round(offset_y + y, 3), z]})
    return parts


def describe(spec: dict) -> str:
    extra = f" with {', '.join(spec['features'])}" if spec["features"] else ""
    floors = f"{spec['floors']}-floor"
    return f"{floors} {spec['style']} {spec['type']}{extra}"


def title(spec: dict) -> str:
    return f"{spec['style'].capitalize()} {spec['type']}"

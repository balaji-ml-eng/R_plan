"""What each generated object is, where it stands, and whether two of them clash."""
from __future__ import annotations

import math
import re

from shapely import affinity
from shapely.geometry import Polygon, box
from shapely.ops import unary_union

BUILDINGS = {"house", "villa", "apartment", "commercial", "building"}
KINDS = BUILDINGS | {"swimming_pool", "garage", "parking", "garden", "tree", "compound_wall",
                     "water_tank", "road", "amenity", "custom"}
LABELS = {"swimming_pool": "swimming pool", "parking": "parking space", "compound_wall": "compound wall",
          "water_tank": "water tank", "commercial": "commercial building", "custom": "object"}
# Checked in this order: "pool house" is a pool structure, not a house.
NAMES = (("swimming_pool", r"pool"), ("garage", r"garage"), ("parking", r"parking|car ?port"),
         ("garden", r"garden|lawn"), ("water_tank", r"tank"), ("compound_wall", r"wall|fence"),
         ("tree", r"trees?"), ("villa", r"villa"), ("apartment", r"apartment|flats?"),
         ("commercial", r"commercial|shop|office"), ("house", r"house|home|residence|bungalow"),
         ("building", r"building|tower block"))


def classify(obj: dict) -> str:
    """The object's category. Never assumes a generated object is a building."""
    spec = obj.get("spec")
    if isinstance(spec, dict) and spec.get("type") in BUILDINGS:
        return spec["type"]
    if obj.get("kind") in KINDS:
        return obj["kind"]
    name = str(obj.get("name", "")).lower()
    return next((kind for kind, words in NAMES if re.search(rf"\b(?:{words})\b", name)), "custom")


def is_building(obj: dict) -> bool:
    return classify(obj) in BUILDINGS


def label(kind: str) -> str:
    return LABELS.get(kind, kind)


def solids(obj: dict) -> list:
    """(footprint, bottom, top) of every part in world coordinates, as the viewer draws them."""
    out = []
    try:
        x, y, angle = float(obj["x"]), float(obj["y"]), float(obj["angle"])
        for part in obj["parts"]:
            w, d, h = part["size"]
            px, py, pz = part["offset"]
            shape = affinity.rotate(box(px - w / 2, py - d / 2, px + w / 2, py + d / 2),
                                    part.get("rotation_deg", 0), origin=(px, py))
            shape = affinity.rotate(shape, angle, origin=(0, 0), use_radians=True)
            out.append((affinity.translate(shape, x, y), pz, pz + h))
    except (KeyError, TypeError, ValueError):
        return []
    return out


def footprint(obj: dict):
    return unary_union([s for s, _, _ in solids(obj)]) if solids(obj) else Polygon()


def collides(a: dict, b: dict) -> bool:
    """True when two objects occupy the same space. Things stacked on each other do not."""
    second = solids(b)
    return any(min(top, other_top) - max(low, other_low) > 0.01 and shape.intersection(other).area > 0.02
               for shape, low, top in solids(a) for other, other_low, other_top in second)


def size_of(obj: dict) -> tuple[float, float, float]:
    """(width, depth, height) in the object's own axes."""
    xs, ys, top = [], [], 0.0
    for part in obj.get("parts", []):
        (w, d, h), (x, y, z) = part["size"], part["offset"]
        xs += [x - w / 2, x + w / 2]
        ys += [y - d / 2, y + d / 2]
        top = max(top, z + h)
    return (max(xs) - min(xs), max(ys) - min(ys), top) if xs else (0.0, 0.0, 0.0)


def heading(obj: dict) -> float:
    """Direction of the object's width axis, degrees anticlockwise from east."""
    return math.degrees(obj.get("angle", 0.0)) % 360

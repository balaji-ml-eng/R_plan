
"""Validated composable geometry for TerraPlot AI."""

from __future__ import annotations

import math
import re
from uuid import uuid4

from shapely.geometry import Polygon, box
from shapely import affinity

from . import entities


SHAPES = {
    "box", "cylinder", "sphere", "cone",
    "extrusion", "triangular_prism"
}

MATERIALS = {
    "matte", "glass", "metal",
    "concrete", "wood", "water"
}
MAX_PARTS = 64

GEOMETRY_ACTIONS = {
    "create_object",
    "update_object",
    "delete_object",
}


def vector(value, name):
    if not isinstance(value, list) or len(value) != 3:
        raise ValueError(f"{name} must contain three numbers")

    if any(
        isinstance(v, bool)
        or not isinstance(v, (int, float))
        or not math.isfinite(v)
        for v in value
    ):
        raise ValueError(f"Invalid {name}")

    return [float(v) for v in value]


def plot_frame(plot):
    polygon = Polygon(
        plot["rings"][0],
        plot["rings"][1:]
    )

    if polygon.is_empty or not polygon.is_valid:
        raise ValueError("Invalid plot boundary")

    a, b = plot["rings"][0][:2]

    angle = math.atan2(
        b[1] - a[1],
        b[0] - a[0]
    )

    centre = polygon.centroid

    # An L-shaped or other concave plot can have its centroid outside it.
    if not polygon.contains(centre):
        centre = polygon.representative_point()

    local = affinity.translate(
        polygon,
        xoff=-centre.x,
        yoff=-centre.y
    )

    local = affinity.rotate(
        local,
        -angle,
        origin=(0, 0),
        use_radians=True
    )

    return local, centre.x, centre.y, angle


def validate_object(action, context, existing=None):
    plot_no = action.get("_plot_no") or (  # set only when the server moves it
        existing["plot_no"]
        if existing
        else action.get("plot_no")
    )

    plot = next(
        (
            p for p in context.get("plot_geometry", [])
            if p.get("no") == plot_no
        ),
        None
    )

    if plot is None:
        raise ValueError("The selected plot does not exist")

    polygon, x, y, angle = plot_frame(plot)

    # A building keeps the position it was placed at; a fresh replacement does not.
    frame = action.get("_frame")

    if frame is None and existing and not action.get("_replace"):
        kept = [existing.get(k) for k in ("x", "y", "angle")]
        if all(isinstance(v, (int, float)) and math.isfinite(v) for v in kept):
            frame = dict(zip(("x", "y", "angle"), kept))

    if frame is not None:
        world = Polygon(plot["rings"][0], plot["rings"][1:])
        x, y, angle = frame["x"], frame["y"], frame["angle"]
        polygon = affinity.rotate(
            affinity.translate(world, -x, -y),
            -angle,
            origin=(0, 0),
            use_radians=True
        )

    parts = action.get(
        "parts",
        existing.get("parts") if existing else None
    )

    if not isinstance(parts, list):
        raise ValueError("Missing geometry parts")

    if not 1 <= len(parts) <= MAX_PARTS:
        raise ValueError("Invalid number of geometry parts")

    clean = []

    for part in parts:
        if not isinstance(part, dict):
            raise ValueError("Invalid geometry part")

        shape = part.get("shape")

        if shape not in SHAPES:
            raise ValueError("Unsupported geometry shape")

        w, d, h = vector(part.get("size"), "size")
        px, py, pz = vector(part.get("offset"), "offset")

        if min(w, d, h) <= 0:
            raise ValueError("Dimensions must be positive")

        if max(w, d, h) > 60:
            raise ValueError("Geometry dimensions exceed limits")

        if pz < 0 or pz + h > 60:
            raise ValueError("Invalid geometry elevation")

        colour = part.get("color", "#d9d9d9")

        if not isinstance(colour, str) or not re.fullmatch(
            r"#[0-9a-fA-F]{6}", colour
        ):
            raise ValueError("Invalid geometry colour")

        rotation = part.get("rotation_deg", 0)

        if (
            isinstance(rotation, bool)
            or not isinstance(rotation, (int, float))
            or not math.isfinite(rotation)
            or abs(rotation) > 360
        ):
            raise ValueError("Invalid component rotation")

        material = part.get("material", "matte")

        if material not in MATERIALS:
            raise ValueError("Unsupported material")

        profile = None

        if shape == "extrusion":
            raw = part.get("profile")

            if not isinstance(raw, list) or not 3 <= len(raw) <= 32:
                raise ValueError("Invalid extrusion profile")

            profile = []

            for point in raw:
                if not isinstance(point, list) or len(point) != 2:
                    raise ValueError("Invalid profile point")

                if any(
                    isinstance(v, bool)
                    or not isinstance(v, (int, float))
                    or not math.isfinite(v)
                    or abs(v) > 0.5
                    for v in point
                ):
                    raise ValueError(
                        "Profile coordinates must be between -0.5 and 0.5"
                    )

                profile.append([float(v) for v in point])

            poly = Polygon(profile)

            if not poly.is_valid or poly.area < 0.0001:
                raise ValueError("Invalid extrusion polygon")

        footprint = box(
            px - w / 2,
            py - d / 2,
            px + w / 2,
            py + d / 2
        )

        footprint = affinity.rotate(
            footprint,
            rotation,
            origin=(px, py)
        )

        if not polygon.buffer(0.001).covers(footprint):
            raise ValueError(
                "Proposed geometry extends outside the plot"
            )

        clean.append({
            "shape": shape,
            "size": [w, d, h],
            "offset": [px, py, pz],
            "color": colour,
            "rotation_deg": float(rotation),
            "material": material,
            **({"profile": profile} if profile is not None else {}),
        })

    name = action.get(
        "name",
        existing.get("name") if existing else "AI object"
    )

    if not isinstance(name, str):
        raise ValueError("Invalid object name")

    spec = action.get("_spec")

    # Edited parts no longer match the old description, so it is dropped with them.
    if spec is None and existing and "parts" not in action:
        spec = existing.get("spec")

    meta = {
        key: existing[key]
        for key in ("kind", "source", "color")
        if existing and key in existing
    }

    if existing and clean != existing.get("parts") and "_meta" not in action:
        meta["source"] = "model"  # the model redrew it

    meta.update(action.get("_meta") or {})
    meta.setdefault("source", "building_engine" if spec else "model")
    meta["kind"] = entities.classify({
        "name": name,
        "spec": spec,
        "kind": meta.get("kind")
    })

    project_id = context.get("project_id")
    width, depth, height = entities.size_of({"parts": clean})

    return {
        **meta,
        **({"project_id": project_id} if project_id else {}),
        "width_m": round(width, 3),
        "depth_m": round(depth, 3),
        "height_m": round(height, 3),
        "elevation_m": min(part["offset"][2] for part in clean),
        **({"spec": spec} if spec else {}),
        "id": existing["id"] if existing else uuid4().hex[:12],
        "name": name[:80],
        "plot_no": plot_no,
        "x": x,
        "y": y,
        "angle": angle,
        "parts": clean,
    }


def _merge_replacements(actions, objects):
    """A delete and a create on the same plot become one atomic update."""
    result = list(actions)

    for deletion in [a for a in result if a.get("type") == "delete_object"]:
        existing = next(
            (o for o in objects if o.get("id") == deletion.get("id")),
            None
        )

        if existing is None:
            continue

        creation = next(
            (
                a for a in result
                if a.get("type") == "create_object"
                and a.get("plot_no") == existing.get("plot_no")
            ),
            None
        )

        if creation is None:
            continue

        # A pool deleted while a house is added are two objects, not one replacement.
        new_kind = entities.classify({
            "name": creation.get("name", existing.get("name", "")),
            "spec": creation.get("_spec"),
            "kind": (creation.get("_meta") or {}).get("kind")
        })
        old_kind = entities.classify(existing)
        both_buildings = (
            new_kind in entities.BUILDINGS and old_kind in entities.BUILDINGS
        )

        if not both_buildings and new_kind != old_kind:
            continue

        result[result.index(creation)] = {
            **creation,
            "type": "update_object",
            "id": existing["id"],
            "_replace": True,
        }
        result.remove(deletion)

    return result


def validate_geometry_actions(actions, context):
    """Validate a whole batch. Any failure raises, so nothing is applied in part."""

    if not actions or not all(isinstance(a, dict) for a in actions):
        raise ValueError("No geometry actions to apply")

    objects = [
        o for o in context.get("generated_objects", [])
        if isinstance(o, dict)
    ]

    actions = _merge_replacements(actions, objects)

    if any(a.get("type") not in GEOMETRY_ACTIONS for a in actions):
        raise ValueError("Unsupported geometry action")

    targets = [a.get("id") for a in actions if a["type"] != "create_object"]

    if len(targets) != len(set(targets)):
        raise ValueError("The same object is changed twice in one request")

    results = []

    for action in actions:
        kind = action["type"]

        if kind == "create_object":
            results.append({
                "type": kind,
                "object": validate_object(action, context),
            })
            continue

        existing = next(
            (o for o in objects if o.get("id") == action.get("id")),
            None
        )

        if existing is None:
            raise ValueError("AI-generated object not found")

        if kind == "delete_object":
            results.append({"type": kind, "id": existing["id"]})
        else:
            results.append({
                "type": kind,
                "object": validate_object(action, context, existing),
            })

    _reject_overlaps(results, objects, set(targets))

    return results


def _reject_overlaps(results, objects, touched):
    """Several objects may share a plot, but not the same space."""
    standing = [o for o in objects if o.get("id") not in touched]

    for result in results:
        new = result.get("object")

        if new is None:
            continue

        for other in standing:
            if other.get("plot_no") == new["plot_no"] and entities.collides(new, other):
                raise ValueError(
                    f"The {entities.label(new['kind'])} would overlap the "
                    f"{entities.label(entities.classify(other))} on plot "
                    f"{new['plot_no']}"
                )

        standing.append(new)

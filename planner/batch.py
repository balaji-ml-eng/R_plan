"""Turn building requests into validated create / update / delete actions, all or nothing."""
from __future__ import annotations

import math
import os
import re

from shapely.geometry import Polygon
from shapely.ops import unary_union

from . import buildings, entities, placement, spatial_query
from .generative import GEOMETRY_ACTIONS, validate_geometry_actions
from .project_intelligence import Project

BUILDING_ACTIONS = {"generate_buildings", "modify_buildings", "remove_buildings", "duplicate_building"}
ALLOWED = {
    "generate_buildings": {"type", "count", "building", "where", "facing", "sort", "allow_partial"},
    "modify_buildings": {"type", "target", "changes"},
    "remove_buildings": {"type", "target"},
    "duplicate_building": {"type", "from_plot", "from_id", "count", "where", "allow_partial"},
}
OFFER = "place only the ones that fit"
PARTIAL_WORDS = re.compile(r"as many|as possible|that fit|which fit|partial")


class BatchError(ValueError):
    pass


def max_batch() -> int:
    try:
        return max(1, int(os.getenv("TERRAPLOT_MAX_BATCH", "25")))
    except ValueError:
        return 25


def _objects(context: dict) -> list:
    raw = context.get("generated_objects")
    return [o for o in raw if isinstance(o, dict) and isinstance(o.get("id"), str)
            and type(o.get("plot_no")) is int] if isinstance(raw, list) else []


def _spec(obj: dict) -> dict | None:
    try:
        return buildings.clean_spec(obj["spec"]) if "spec" in obj else None
    except buildings.SpecError:
        return None


def _listing(numbers) -> str:
    return ", ".join(map(str, sorted(numbers)))


def _partial_allowed(action: dict, context: dict, text: str) -> bool:
    """Placing fewer than asked needs the user's own agreement, not the model's."""
    if action.get("allow_partial") is not True:
        return False
    messages = context.get("recent_messages")
    last = next((m for m in reversed(messages if isinstance(messages, list) else [])
                 if isinstance(m, dict) and m.get("from") == "ai"), None)
    return bool(PARTIAL_WORDS.search(text.lower())) or bool(last and OFFER in str(last.get("text")))


def _candidates(project: Project, action: dict, context: dict, facing) -> tuple[list, str]:
    """Plots the user's filter allows, in the order they should be used."""
    if not project.plots:
        raise BatchError("There is no usable plot data in the current project.")
    where = dict(action.get("where") or {})
    if facing == "main_road" and not {"near", "plots"} & set(where):
        where["near"] = "main_road"
    plots, words, _ = spatial_query.select(project, where)
    sort = action.get("sort")
    if sort not in (None, "area_desc", "area_asc"):
        raise BatchError("Plots can be ordered by area only.")
    selected = context.get("selected_plot")
    plots.sort(key=lambda p: (0 if sort else p.no != selected,
                              -p.area_sqm if sort == "area_desc" else p.area_sqm if sort == "area_asc" else 0,
                              p.no))
    return plots, " ".join(words)


def _fit(plot, spec: dict, project: Project, facing, bearing=None, blocked=None):
    """(placement, parts) for this building on this plot, or (None, reason)."""
    if bearing is None:
        bearing, why = placement.front_bearing(plot.polygon, project.roads, project.public_road, facing)
        if bearing is None:
            return None, why
    for width, depth in buildings.lot_options(spec):
        spot = placement.place(plot.polygon, bearing, width, depth, spec.get("setback_m"), blocked)
        if spot is not None:
            break
    if spot is None:
        return None, f"too small for a building area of {width:.1f} x {depth:.1f} m with setbacks"
    try:
        return spot, buildings.build_parts(spec, spot["width"], spot["depth"])
    except buildings.SpecError:
        return None, "too small for the building and its features"


def _create(plot_no, spec, spot, parts) -> dict:
    return {"type": "create_object", "plot_no": plot_no, "name": buildings.title(spec), "parts": parts,
            "_frame": spot, "_spec": spec}


def _blocked(objects: list, plot_no: int, skip=()):
    """Ground already used on a plot by things that stay."""
    shapes = [entities.footprint(o) for o in objects if o.get("plot_no") == plot_no and o.get("id") not in skip]
    return unary_union(shapes) if shapes else Polygon()


def _count(action: dict):
    count = action.get("count", 1)
    if count in (None, "all"):
        return None
    if type(count) is not int or count < 1:
        raise BatchError("Tell me how many buildings you want.")
    if count > max_batch():
        raise BatchError(f"I can place at most {max_batch()} buildings in one request.")
    return count


def _spread(plots, count, place_one, taken: set, project: Project, partial: bool, label: str, what: str) -> list:
    """Put `count` copies on the first suitable plots, or explain exactly why that is impossible."""
    created, reasons = [], {}
    for plot in plots:
        if count is not None and len(created) == count:
            break
        if plot.no in taken:
            reasons.setdefault("already have a generated building", []).append(plot.no)
        elif plot.built:
            reasons.setdefault("are recorded as physically occupied", []).append(plot.no)
        else:
            made, why = place_one(plot)
            if made:
                taken.add(plot.no)
                created.append(made)
            else:
                reasons.setdefault(f"are unsuitable ({why})", []).append(plot.no)
        if len(created) > max_batch():
            raise BatchError(f"More than {max_batch()} plots qualify. Narrow the selection or give a number.")

    wanted = count if count is not None else len(plots)
    if created and (len(created) == wanted or partial):
        return created
    because = " ".join(f"Plots {_listing(v)} {k}." for k, v in reasons.items())
    matching = f"{len(plots)} plot{' matches' if len(plots) == 1 else 's match'}" + (f" ({label})" if label else "")
    if not created:
        raise BatchError(f"No {what} could be placed. {matching}. {because}".strip())
    asked = f"{count} were requested" if count is not None else "you asked for all of them"
    raise BatchError(f"Nothing was created: {asked}, {matching}, and {len(created)} can take the {what}. "
                     f"{because} Say 'yes' to {OFFER}.")


def _generate(action, context, project, taken, text, standing) -> list:
    spec = buildings.clean_spec(action.get("building") or {})
    facing = action.get("facing")
    if facing not in (None, "road", "main_road", *placement.BEARINGS):
        raise BatchError("Buildings can face the road, the main road or a compass direction.")
    count = _count(action)
    plots, label = _candidates(project, action, context, facing)

    def place_one(plot):
        spot, parts = _fit(plot, spec, project, facing, blocked=_blocked(standing, plot.no))
        return (None, parts) if spot is None else (_create(plot.no, spec, spot, parts), None)

    return _spread(plots, count, place_one, taken, project, _partial_allowed(action, context, text),
                   label, buildings.describe(spec))


def _targets(target, context) -> list:
    if not isinstance(target, dict) or not target:
        raise BatchError("Which buildings do you mean?")
    unknown = sorted(set(target) - {"all", "ids", "plots", "types", "features"})
    if unknown:
        raise BatchError(f"I cannot select buildings by {', '.join(unknown)}.")
    # pools, gardens and the like are not buildings; custom designs might be
    objects = [o for o in _objects(context) if entities.is_building(o) or entities.classify(o) == "custom"]
    if not objects:
        raise BatchError("There are no generated buildings yet.")
    found = list(objects)
    if target.get("all") is not True and not set(target) - {"all"}:
        raise BatchError("Which buildings do you mean?")
    for key, field in (("ids", "id"), ("plots", "plot_no")):
        if key in target:
            wanted = target[key] if isinstance(target[key], list) else [target[key]]
            missing = [w for w in wanted if w not in {o[field] for o in objects}]
            if missing:
                raise BatchError(f"There is no generated building for {_listing(map(str, missing))}.")
            found = [o for o in found if o[field] in wanted]
    for key in ("types", "features"):
        if key not in target:
            continue
        wanted = set(target[key]) if isinstance(target[key], list) else {target[key]}
        if key == "types" and "residential" in wanted:
            wanted = (wanted - {"residential"}) | buildings.RESIDENTIAL
        if key == "features":
            wanted = set(buildings.feature_list(list(wanted)))
        found = [o for o in found if (spec := _spec(o)) and (
            spec["type"] in wanted if key == "types" else wanted & set(spec["features"]))]
    if not found:
        unreadable = sum(_spec(o) is None for o in objects)
        note = f" {unreadable} custom objects have no building details to match." if unreadable else ""
        raise BatchError("No generated building matches that." + note)
    return found


def _modify(action, context, project) -> list:
    changes = action.get("changes")
    if not isinstance(changes, dict) or not changes:
        raise BatchError("What should change?")
    changes = dict(changes)
    add = buildings.feature_list(changes.pop("add_features", None) or [])
    remove = buildings.feature_list(changes.pop("remove_features", None) or [])
    extra = changes.pop("add_floors", None)
    if extra is not None and type(extra) is not int:
        raise BatchError("The number of extra floors must be a whole number.")
    target = action.get("target")
    if remove and not add and not changes and extra is None and isinstance(target, dict) and target.get("all") is True:
        target = {**target, "features": remove}  # "remove all pools" concerns only buildings with one

    out = []
    for obj in _targets(target, context):
        base = _spec(obj)
        if base is None:
            raise BatchError(f"The object on plot {obj['plot_no']} is a custom design without building "
                             "details, so it cannot be changed this way. Nothing was changed.")
        features = [f for f in base["features"] if f not in remove]
        features += [f for f in add if f not in features]
        new = {**changes, "features": features}
        if extra is not None:
            new["floors"] = base["floors"] + extra
        spec = buildings.clean_spec(new, base)
        plot = project.plot(obj["plot_no"])
        if plot is None:
            raise BatchError(f"Plot {obj['plot_no']} is no longer in the layout. Nothing was changed.")
        angle = obj.get("angle")
        bearing = (math.degrees(angle) - 90) % 360 if isinstance(angle, (int, float)) and math.isfinite(angle) else None
        spot, parts = _fit(plot, spec, project, None, bearing, _blocked(_objects(context), plot.no, {obj["id"]}))
        if spot is None:
            raise BatchError(f"Plot {plot.no} is {parts}. Nothing was changed.")
        out.append({"type": "update_object", "id": obj["id"], "name": buildings.title(spec), "parts": parts,
                    "_frame": spot, "_spec": spec})
    return out


def _duplicate(action, context, project, taken, text, standing) -> list:
    key, field = ("from_id", "id") if action.get("from_id") else ("from_plot", "plot_no")
    source = next((o for o in _objects(context) if o[field] == action.get(key)), None)
    if source is None:
        raise BatchError("There is no generated building there to copy.")
    spec = _spec(source)
    count = _count(action)
    plots, label = _candidates(project, action, context, None)
    plots = [p for p in plots if p.no != source["plot_no"]]

    def place_one(plot):
        if spec:
            spot, parts = _fit(plot, spec, project, None, blocked=_blocked(standing, plot.no))
            return (None, parts) if spot is None else (_create(plot.no, spec, spot, parts), None)
        copy = {"type": "create_object", "plot_no": plot.no, "name": source.get("name", "Copy"),
                "parts": source.get("parts")}
        try:
            validate_geometry_actions([copy], {**context, "generated_objects": []})
        except (ValueError, KeyError, TypeError) as exc:
            return None, str(exc).lower()
        return copy, None

    return _spread(plots, count, place_one, taken, project, _partial_allowed(action, context, text),
                   label, "copy")


def run(actions: list, context: dict, project: Project, text: str) -> tuple[list, str]:
    """Validated actions and a summary. Raises ValueError and returns nothing if any step fails."""
    requests = []
    for action in actions:  # operations.expand has already removed model-supplied placement
        if action["type"] in GEOMETRY_ACTIONS:
            requests.append(action)
            continue
        extra = sorted(set(action) - ALLOWED[action["type"]])
        if extra:
            raise BatchError(f"Unsupported building setting: {', '.join(extra)}.")
        requests.append(action)

    objects = _objects(context)
    removals = [a for a in requests if a["type"] == "remove_buildings"]
    expanded = [{"type": "delete_object", "id": o["id"]}
                for a in removals for o in _targets(a.get("target"), context)]
    freed = {a.get("id") for a in expanded + requests if a["type"] == "delete_object"}
    standing = [o for o in objects if o["id"] not in freed]
    taken = {o["plot_no"] for o in standing if entities.is_building(o)}
    # things this same request places are also in the way
    standing += [{**a["_frame"], "parts": a["parts"], "plot_no": a["plot_no"], "id": None}
                 for a in requests if a["type"] == "create_object" and a.get("_frame")]

    # Place the most constrained groups first so a broad request cannot use up their plots.
    def breadth(action):
        try:
            return len(_candidates(project, action, context, action.get("facing"))[0])
        except (ValueError, TypeError):
            return 0

    generators = [a for a in requests if a["type"] in ("generate_buildings", "duplicate_building")]
    for action in sorted(generators, key=breadth):
        make = _generate if action["type"] == "generate_buildings" else _duplicate
        expanded += make(action, context, project, taken, text, standing)
    for action in requests:
        if action["type"] == "modify_buildings":
            expanded += _modify(action, context, project)
        elif action["type"] in GEOMETRY_ACTIONS:
            expanded.append(action)

    if len(expanded) > max_batch():
        raise BatchError(f"That is {len(expanded)} changes; the limit for one request is {max_batch()}.")
    result = validate_geometry_actions(expanded, context)

    if len(result) > 1 and context.get("batch_geometry") is not True:
        raise BatchError(f"That needs {len(result)} objects changed at once, but this viewer can apply only "
                         "one per message. Nothing was changed; ask for one plot at a time.")
    if all(a["type"] in GEOMETRY_ACTIONS and "_frame" not in a for a in actions):
        return result, "Geometry validated for 3D visualization."
    words = []
    for kind, verb in (("create_object", "Created"), ("update_object", "Updated")):
        done = [a["object"] for a in result if a["type"] == kind]
        if done:
            words.append(f"{verb} {len(done)}: " + "; ".join(
                f"{o['name']} on plot {o['plot_no']}" for o in done) + ".")
    gone = [a["id"] for a in result if a["type"] == "delete_object"]
    if gone:
        words.append(f"Removed {len(gone)} object{'s' if len(gone) != 1 else ''}.")
    return result, " ".join(words)

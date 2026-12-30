"""Work on individual objects: add, rotate, move, resize, recolour, improve, copy and delete.

Each request becomes ordinary building or create/update/delete actions, which batch.py validates.
Nothing is changed here. When a detail is missing, NeedInput carries the question and the
half-finished request so the next short reply can complete it.
"""
from __future__ import annotations

import math
import re

from shapely.geometry import Point, Polygon
from shapely.ops import unary_union

from . import components, entities, placement
from .project_intelligence import Project

OBJECT_ACTIONS = {"add_component", "edit_object"}
FEATURES = {"swimming_pool": "pool", "garage": "garage", "parking": "parking", "garden": "garden"}
COLOURS = {"white": "#ffffff", "black": "#222222", "grey": "#8a8f94", "gray": "#8a8f94", "red": "#c8372d",
           "blue": "#2f7fd0", "green": "#3f9a4a", "yellow": "#f2c230", "orange": "#e8852c",
           "purple": "#8b5cf6", "brown": "#7a4a36", "pink": "#e58fb1", "beige": "#e8d3b0", "cream": "#f4ecd8",
           "turquoise": "#2fc4c0"}
OPS = {"rotate", "move", "resize", "recolor", "improve", "delete", "copy"}
EDIT_KEYS = {"type", "op", "target", "degrees", "mode", "clockwise", "direction", "distance_m", "position",
             "beside", "to_plot", "scale", "width_m", "depth_m", "color", "floors"}
ADD_KEYS = {"type", "component", "plot_no", "width_m", "depth_m", "location", "position", "color",
            "on_building", "confirmed"}
POSITIONS = {"front", "back", "left", "right", "centre"}
DIRECTIONS = {"north": (0, 1), "south": (0, -1), "east": (1, 0), "west": (-1, 0)}


class OperationError(ValueError):
    pass


class NeedInput(Exception):
    """A question to ask, the request it belongs to, and which detail the answer fills."""

    def __init__(self, question: str, action: dict, param: str, choices: list | None = None):
        super().__init__(question)
        self.question, self.action, self.param, self.choices = question, action, param, choices


def colour(value) -> str:
    text = str(value).strip().lower()
    if re.fullmatch(r"#[0-9a-f]{6}", text):
        return text
    if text in COLOURS:
        return COLOURS[text]
    raise OperationError(f"I don't know the colour '{value}'. Use a name such as blue, or #rrggbb.")


def _number(value, name, low, high) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high:
        raise OperationError(f"The {name} must be between {low:g} and {high:g}.")
    return float(value)


def _shape(plot) -> Polygon:
    return plot.polygon


def obstacles(objects: list, plot_no: int, skip=()):
    shapes = [entities.footprint(o) for o in objects if o["plot_no"] == plot_no and o["id"] not in skip]
    return unary_union(shapes) if shapes else Polygon()


class Workspace:
    """The request's view of the project: its plots and the objects the client says exist."""

    def __init__(self, context: dict, project: Project, recent: list):
        raw = context.get("generated_objects")
        self.objects = [o for o in raw if isinstance(o, dict) and isinstance(o.get("id"), str)
                        and type(o.get("plot_no")) is int] if isinstance(raw, list) else []
        self.context, self.project, self.recent = context, project, recent
        self.notes: list[str] = []

    def plot(self, no):
        plot = self.project.plot(no) if type(no) is int else None
        if plot is None:
            raise OperationError(f"There is no usable plot {no} in this layout.")
        return plot

    def bearing(self, plot) -> float:
        return placement.front_bearing(plot.polygon, self.project.roads, self.project.public_road, None)[0]

    # --- which object is meant ---------------------------------------------------------------

    def candidates(self, target: dict) -> list:
        """(object, feature) pairs. feature is set when the thing is part of a building."""
        objects = self.objects
        if target.get("id"):
            return [(o, None) for o in objects if o["id"] == target["id"]]
        kind, plot_no = target.get("kind"), target.get("plot_no")
        if plot_no is not None:
            objects = [o for o in objects if o["plot_no"] == plot_no]
        if not kind:
            return [(o, None) for o in objects]
        wanted = entities.BUILDINGS if kind == "building" else {kind}
        found = [(o, None) for o in objects if entities.classify(o) in wanted]
        feature = FEATURES.get(kind)
        for o in objects:
            features = (o.get("spec") or {}).get("features", [])
            if feature and feature in features:
                found.append((o, feature))
            if kind == "swimming_pool" and "roof_pool" in features:
                found.append((o, "roof_pool"))
        return found

    def resolve(self, action: dict) -> list:
        target = action.get("target") or {}
        if not isinstance(target, dict):
            raise OperationError("Which object do you mean?")
        found = self.candidates(target)
        what = entities.label(target["kind"]) if target.get("kind") else "object"
        where = f" on plot {target['plot_no']}" if target.get("plot_no") is not None else ""
        if not found:
            if not self.objects:
                raise OperationError("There are no generated objects yet.")
            raise OperationError(f"I can't find a generated {what}{where}.")
        if target.get("all") is True or len(found) == 1:
            return found
        if not target.get("kind") and target.get("plot_no") is None:  # "it": the latest one touched
            for object_id in reversed(self.recent):
                match = [c for c in found if c[0]["id"] == object_id]
                if match:
                    return match[:1]
            selected = [c for c in found if c[0]["plot_no"] == self.context.get("selected_plot")]
            if len(selected) == 1:
                return selected
        choices = [{"id": o["id"], "plot_no": o["plot_no"], "feature": f,
                    "label": f"{entities.label(f and target['kind'] or entities.classify(o))} on plot {o['plot_no']}"}
                   for o, f in found[:6]]
        listed = "; ".join(f"{i}. {c['label']}" for i, c in enumerate(choices, 1))
        raise NeedInput(f"Which one do you mean? {listed}", action, "choice", choices)

    def warn_about_preview(self, action, plot_no, name) -> None:
        """A plot with nothing generated on it shows a preview house, which the viewer removes."""
        if (type(plot_no) is not int or self.project.plot(plot_no) is None
                or any(o["plot_no"] == plot_no for o in self.objects) or action.get("confirmed")
                or self.context.get("keeps_illustrations") is True
                or entities.classify({"name": name}) in entities.BUILDINGS):
            return
        with_it = "it" if action.get("component") in FEATURES else "it separately"
        choice = (f"Reply 'yes' for the {name} alone, or 'house' to build a house with {with_it}."
                  if action.get("type") == "add_component" else "Reply 'yes' to go ahead, or 'no'.")
        raise NeedInput(f"The house drawn on plot {plot_no} is only a preview, and adding a {name} will remove "
                        f"it from view. {choice}", action,
                        "preview" if action.get("type") == "add_component" else "confirmed")

    # --- adding --------------------------------------------------------------------------------

    def add(self, action: dict) -> list:
        kind = action.get("component")
        kind = "swimming_pool" if kind == "pool" else kind
        if kind not in components.LIBRARY:
            raise OperationError("I can add a swimming pool, garden, parking space, garage, tree, water tank "
                                 "or compound wall.")
        extra = sorted(set(action) - ADD_KEYS)
        if extra:
            raise OperationError(f"Unsupported setting: {', '.join(extra)}.")
        name = entities.label(kind)
        if action.get("plot_no") is None:
            raise NeedInput(f"Which plot should the {name} go on?", action, "plot_no")
        plot = self.plot(action["plot_no"])
        here = [o for o in self.objects if o["plot_no"] == plot.no]
        building = next((o for o in here if entities.is_building(o) and isinstance(o.get("spec"), dict)), None)
        location = action.get("location")
        if location not in (None, "ground", "roof"):
            raise OperationError("It can go on the ground or on the roof.")
        if building and location is None and action.get("on_building"):
            raise NeedInput(f"On plot {plot.no}, should the {name} go on the roof of the building, or on the "
                            "ground behind it? Reply 'roof' or 'ground'.", action, "location")

        if location == "roof":
            if kind != "swimming_pool":
                raise OperationError("Only a swimming pool can go on a roof.")
            if not building:
                raise NeedInput(f"There is no generated building on plot {plot.no} to put it on. Shall I build "
                                "a house with a rooftop pool? Reply 'yes' or 'no'.", action, "house_roof")
            spec = building["spec"]
            if "roof_pool" in spec.get("features", []):
                raise OperationError("That building already has a rooftop pool.")
            changes = {"add_features": ["roof_pool"]}
            if spec.get("roof") != "flat":
                if not action.get("confirmed"):
                    raise NeedInput("That building has a pitched roof. Change it to a flat roof and add the pool? "
                                    "Reply 'yes' or 'no'. This is a concept only, not a structural check.",
                                    action, "confirmed")
                changes["roof"] = "flat"
            return [{"type": "modify_buildings", "target": {"ids": [building["id"]]}, "changes": changes}]

        if building and kind in FEATURES and not (action.get("width_m") or action.get("position")):
            feature = FEATURES[kind]
            if feature in building["spec"].get("features", []):
                raise OperationError(f"The building on plot {plot.no} already has a {name}.")
            if self._rebuild_fits(building, plot, feature):
                self.notes.append(f"The building on plot {plot.no} was refitted to make room for the {name}.")
                return [{"type": "modify_buildings", "target": {"ids": [building["id"]]},
                         "changes": {"add_features": [feature]}}]

        if kind != "compound_wall":
            self.warn_about_preview(action, plot.no, name)
        return [self._standalone(kind, plot, action)]

    def _rebuild_fits(self, building, plot, feature) -> bool:
        from . import buildings  # the same fitting rules the batch will apply
        try:
            spec = buildings.clean_spec(building["spec"])
            spec["features"] = [*spec["features"], feature]
            bearing = (math.degrees(building["angle"]) - 90) % 360
        except (ValueError, KeyError, TypeError):
            return False
        blocked = obstacles(self.objects, plot.no, {building["id"]})
        return any(placement.place(plot.polygon, bearing, w, d, spec.get("setback_m"), blocked)
                   for w, d in buildings.lot_options(spec))

    def _standalone(self, kind, plot, action) -> dict:
        width, depth, min_width, min_depth, preferred = components.LIBRARY[kind]
        angle = math.radians(self.bearing(plot) + 90)
        main = colour(action["color"]) if action.get("color") else None
        blocked = obstacles(self.objects, plot.no)
        if kind == "compound_wall":
            corners = list(plot.polygon.minimum_rotated_rectangle.exterior.coords)
            if not plot.rectangular:
                raise OperationError(f"Plot {plot.no} is irregular; I can only wall rectangular plots so far.")
            along = max(zip(corners[:2], corners[1:3]), key=lambda e: abs(math.cos(
                math.atan2(e[1][1] - e[0][1], e[1][0] - e[0][0]) - angle)))
            width = math.dist(*along) - 0.02  # the wall stands on the boundary
            depth = plot.polygon.minimum_rotated_rectangle.area / math.dist(*along) - 0.02
            centre = plot.polygon.centroid
            spot = (centre.x, centre.y)
        else:
            position = action.get("position") or preferred
            if position not in POSITIONS:
                raise OperationError("A position can be front, back, left, right or centre.")
            asked = action.get("width_m") is not None or action.get("depth_m") is not None
            width = _number(action.get("width_m") or width, "width in metres", min_width, 30)
            depth = _number(action.get("depth_m") or depth, "depth in metres", min_depth, 30)
            near = placement.side_point(plot.polygon, self.bearing(plot), position)
            sizes = [(width, depth, angle)]
            if not asked:  # fall back to smaller sizes, then turned a quarter
                sizes += [((width + min_width) / 2, (depth + min_depth) / 2, angle), (min_width, min_depth, angle),
                          (min_width, min_depth, angle + math.pi / 2)]
            for width, depth, angle in sizes:
                spot = placement.free_spot(plot.polygon, width, depth, angle, blocked, near)
                if spot:
                    break
            if not spot:
                raise OperationError(f"There is no free space on plot {plot.no} for a {width:.1f} x {depth:.1f} m "
                                     f"{entities.label(kind)}.")
        return {"type": "create_object", "plot_no": plot.no, "name": entities.label(kind).capitalize(),
                "parts": components.parts(kind, width, depth, main),
                "_frame": {"x": spot[0], "y": spot[1], "angle": angle},
                "_meta": {"kind": kind, "source": "library", **({"color": main} if main else {})}}

    # --- changing ------------------------------------------------------------------------------

    def edit(self, action: dict) -> list:
        op = action.get("op")
        if op not in OPS:
            raise OperationError("I can rotate, move, resize, recolour, improve, copy or delete an object.")
        extra = sorted(set(action) - EDIT_KEYS)
        if extra:
            raise OperationError(f"Unsupported setting: {', '.join(extra)}.")
        found = self.resolve(action)
        if op == "delete":
            out = []
            for obj, feature in found:
                if feature:
                    out.append({"type": "modify_buildings", "target": {"ids": [obj["id"]]},
                                "changes": {"remove_features": [feature]}})
                else:
                    out.append({"type": "delete_object", "id": obj["id"]})
            return out
        if len(found) > 1:
            raise OperationError("Change one object at a time.")
        obj, feature = found[0]
        if feature:
            if op == "copy":
                return self.add({"type": "add_component", "component": action["target"]["kind"],
                                 "plot_no": action.get("to_plot")})
            raise OperationError(f"That {entities.label(action['target']['kind'])} is part of the building on plot "
                                 f"{obj['plot_no']}. I can remove it, or change the building as a whole.")
        return [getattr(self, f"_{op}")(obj, action)]

    def _update(self, obj, plot_no, parts, x, y, angle, meta=None) -> dict:
        same_parts = parts == obj["parts"]
        return {"type": "update_object", "id": obj["id"], "parts": parts, "_plot_no": plot_no,
                "_frame": {"x": x, "y": y, "angle": angle}, "_meta": meta or {},
                **({"_spec": obj["spec"]} if same_parts and obj.get("spec") else {})}

    def _fit_near(self, obj, plot, angle, near):
        width, depth, _ = entities.size_of(obj)
        spot = placement.free_spot(plot.polygon, width, depth, angle,
                                   obstacles(self.objects, plot.no, {obj["id"]}), near, margin=0.05)
        if not spot:
            raise OperationError(f"The {entities.label(entities.classify(obj))} does not fit there on plot "
                                 f"{plot.no}; nothing was changed.")
        return spot

    def _rotate(self, obj, action):
        if action.get("degrees") is None:
            raise NeedInput("By how many degrees? I turn it anticlockwise, seen from above, unless you say "
                            "clockwise.", action, "degrees")
        degrees = _number(action["degrees"], "angle", -360, 360)
        absolute = action.get("mode") == "absolute"
        turn = -degrees if action.get("clockwise") else degrees
        angle = math.radians(turn) if absolute else obj["angle"] + math.radians(turn)
        plot = self.plot(obj["plot_no"])
        x, y = self._fit_near(obj, plot, angle, Point(obj["x"], obj["y"]))
        moved = math.dist((x, y), (obj["x"], obj["y"]))
        how = f"to a heading of {degrees:g} degrees" if absolute else \
            f"{abs(degrees):g} degrees {'clockwise' if turn < 0 else 'anticlockwise'}"
        self.notes.append(f"Turned {how}." + (f" It was shifted {moved:.1f} m to stay clear." if moved > 0.05 else ""))
        return self._update(obj, plot.no, obj["parts"], x, y, angle)

    def _move(self, obj, action):
        plot = self.plot(action["to_plot"] if action.get("to_plot") is not None else obj["plot_no"])
        angle = obj["angle"]
        if action.get("direction") is not None:
            if action["direction"] not in DIRECTIONS:
                raise OperationError("Move it north, south, east or west.")
            step = _number(action.get("distance_m") or 1.0, "distance in metres", 0.1, 100)
            dx, dy = DIRECTIONS[action["direction"]]
            x, y = obj["x"] + dx * step, obj["y"] + dy * step
            width, depth, _ = entities.size_of(obj)
            shape = placement.world_box(x, y, angle, width, depth)
            if not plot.polygon.buffer(0.02).covers(shape):
                raise OperationError(f"Moving it {step:g} m {action['direction']} would take it off the plot.")
            return self._update(obj, plot.no, obj["parts"], x, y, angle)
        if action.get("beside") is not None:
            others = [o for o, _ in self.candidates({"kind": action["beside"], "plot_no": plot.no})
                      if o["id"] != obj["id"]]
            if not others:
                raise OperationError(f"There is no generated {entities.label(action['beside'])} on plot {plot.no}.")
            near = entities.footprint(others[0]).centroid
        elif action.get("position") is not None:
            if action["position"] not in POSITIONS:
                raise OperationError("A position can be front, back, left, right or centre.")
            near = placement.side_point(plot.polygon, self.bearing(plot), action["position"])
        elif action.get("to_plot") is not None:
            angle = math.radians(self.bearing(plot) + 90)
            near = plot.polygon.representative_point()
        else:
            raise NeedInput("Where should it go? For example 'plot 4', '2 m north' or 'back'.", action, "where")
        x, y = self._fit_near(obj, plot, angle, near)
        return self._update(obj, plot.no, obj["parts"], x, y, angle)

    def _resize(self, obj, action):
        kind = entities.classify(obj)
        if obj.get("spec"):
            changes = {k: action[k] for k in ("width_m", "depth_m") if action.get(k) is not None}
            if action.get("floors"):
                changes["add_floors"] = action["floors"]
            if not changes:
                raise NeedInput("For a building, should I add a floor, or use a new footprint such as 6 x 8 m?",
                                action, "growth")
            return {"type": "modify_buildings", "target": {"ids": [obj["id"]]}, "changes": changes}
        width, depth, _ = entities.size_of(obj)
        scale = _number(action.get("scale") or 1.0, "scale", 0.25, 4)
        new_width = _number(action.get("width_m") or width * scale, "width in metres", 0.5, 30)
        new_depth = _number(action.get("depth_m") or depth * scale, "depth in metres", 0.5, 30)
        if (new_width, new_depth) == (width, depth):
            raise NeedInput("How much? For example 'bigger', 'smaller' or '5 x 3 m'.", action, "size")
        if kind in components.LIBRARY:
            parts = components.parts(kind, new_width, new_depth, obj.get("color"))
        else:
            sx, sy = new_width / width, new_depth / depth
            parts = [{**p, "size": [p["size"][0] * sx, p["size"][1] * sy, p["size"][2]],
                      "offset": [p["offset"][0] * sx, p["offset"][1] * sy, p["offset"][2]]} for p in obj["parts"]]
        plot = self.plot(obj["plot_no"])
        probe = {**obj, "parts": parts}
        x, y = self._fit_near(probe, plot, obj["angle"], Point(obj["x"], obj["y"]))
        self.notes.append(f"Now {new_width:.1f} x {new_depth:.1f} m.")
        return self._update(obj, plot.no, parts, x, y, obj["angle"])

    def _recolor(self, obj, action):
        if not action.get("color"):
            raise NeedInput("Which colour?", action, "color")
        value = colour(action["color"])
        if obj.get("spec"):
            return {"type": "modify_buildings", "target": {"ids": [obj["id"]]}, "changes": {"wall_color": value}}
        kind = entities.classify(obj)
        if kind in components.LIBRARY:
            width, depth, _ = entities.size_of(obj)
            parts = components.parts(kind, width, depth, value)
        else:
            main = max(obj["parts"], key=lambda p: math.prod(p["size"]))
            parts = [{**p, "color": value} if p is main else p for p in obj["parts"]]
        return self._update(obj, obj["plot_no"], parts, obj["x"], obj["y"], obj["angle"], {"color": value})

    def _improve(self, obj, action):
        kind = entities.classify(obj)
        if kind not in components.LIBRARY or obj.get("source") == "library":
            what = entities.label(kind)
            raise OperationError(f"This {what} already uses my standard design. Tell me what should be different: "
                                 "its size, colour, position or direction.")
        width, depth, _ = entities.size_of(obj)
        low_w, low_d = components.LIBRARY[kind][2:4]
        parts = components.parts(kind, max(width, low_w), max(depth, low_d))
        plot = self.plot(obj["plot_no"])
        x, y = self._fit_near({**obj, "parts": parts}, plot, obj["angle"], Point(obj["x"], obj["y"]))
        self.notes.append(f"Rebuilt the {entities.label(kind)} with a clearer design.")
        return self._update(obj, plot.no, parts, x, y, obj["angle"], {"kind": kind, "source": "library"})

    def _copy(self, obj, action):
        plot_no = action.get("to_plot") if action.get("to_plot") is not None else obj["plot_no"]
        if obj.get("spec"):
            if plot_no == obj["plot_no"]:
                raise NeedInput("Which plot should the copy go on?", action, "to_plot")
            return {"type": "duplicate_building", "from_id": obj["id"], "count": 1, "where": {"plots": [plot_no]}}
        plot = self.plot(plot_no)
        width, depth, _ = entities.size_of(obj)
        angle = obj["angle"] if plot.no == obj["plot_no"] else math.radians(self.bearing(plot) + 90)
        spot = placement.free_spot(plot.polygon, width, depth, angle, obstacles(self.objects, plot.no),
                                   Point(obj["x"], obj["y"]) if plot.no == obj["plot_no"] else None)
        if not spot:
            raise OperationError(f"There is no free space on plot {plot.no} for another one.")
        meta = {k: obj[k] for k in ("kind", "source", "color") if k in obj}
        return {"type": "create_object", "plot_no": plot.no, "name": obj.get("name", "Copy"),
                "parts": obj["parts"], "_frame": {"x": spot[0], "y": spot[1], "angle": angle}, "_meta": meta}


def expand(actions: list, context: dict, project: Project, recent: list) -> tuple[list, list]:
    """(actions for batch.py, notes for the reply). Model input can never set placement or metadata."""
    space = Workspace(context, project, recent)
    out = []
    for action in actions:
        clean = {k: v for k, v in action.items() if not k.startswith("_")}
        kind = clean.get("type")
        if kind == "create_object":
            guess = entities.classify({"name": clean.get("name", "")})
            if guess in components.LIBRARY:  # use the standard design instead of improvised parts
                width, depth = entities.size_of(clean)[:2] if _sized(clean) else (0, 0)
                low_w, low_d = components.LIBRARY[guess][2:4]
                clean = {"type": "add_component", "component": guess, "plot_no": clean.get("plot_no"),
                         **({"width_m": max(width, low_w), "depth_m": max(depth, low_d)} if width else {})}
                kind = "add_component"
        if kind == "create_object":
            space.warn_about_preview(clean, clean.get("plot_no"), str(clean.get("name", "object")).lower())
            clean.pop("confirmed", None)
        if kind == "add_component":
            out += space.add(clean)
        elif kind == "edit_object":
            out += space.edit(clean)
        else:
            out.append(clean)
    return out, space.notes


def _sized(action) -> bool:
    try:
        return all(len(p["size"]) == 3 and len(p["offset"]) == 3 for p in action["parts"])
    except (KeyError, TypeError):
        return False

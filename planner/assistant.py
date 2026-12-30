"""Turn a chat request into design actions. The model never draws: it only chooses actions."""
from __future__ import annotations

import json
import os
import re
import math

import httpx
from planner.layout import PLOT_SIZES

from planner.vlm import ask_ai, AIProviderError
from planner.generative import plot_frame
from planner import actions as routing
from planner import spatial_query
from planner import tools
from planner.orchestrator import Turn
from planner.project_intelligence import build_project, matches_size, plot_numbers

OLLAMA = os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434")
MODEL = os.environ.get("OLLAMA_MODEL", "qwen2.5:7b")

RANGES = {"road_width": (6, 24), "park_pct": (0, 30), "amenity_pct": (0, 20),
          "edge_gap": (0, 6), "slope_pct": (0, 3), "max_depth": (0.5, 6)}
NAMES = {"road_width": "Road width", "park_pct": "Park", "amenity_pct": "Amenity",
         "edge_gap": "Boundary gap", "slope_pct": "Drain slope", "max_depth": "Deepest cut or fill"}
UNITS = {"road_width": " m", "park_pct": "%", "amenity_pct": "%", "edge_gap": " m", "slope_pct": "%", "max_depth": " m"}
LAYERS = {"houses": r"house|building|tree", "numbers": r"number|label", "contours": r"contour",
          "cutfill": r"cut|fill", "dimensions": r"length|dimension|measure"}
USES = {"park": "park", "amenity": "amenity", "empty": "left empty", "plot": "a plot again"}


def rules(text: str, context: dict) -> list[dict] | None:
    """Common commands, answered instantly. None means: ask the model."""
    t = text.lower().strip()
    actions: list[dict] = []
    if re.fullmatch(r"(please )?undo.*", t):
        return [{"type": "undo"}]
    if re.match(r"(please )?reset", t):
        return [{"type": "reset"}]
    plots = re.search(r"plots?\s*(?:no\.?|number)?\s*((?:\d+(?:\s*(?:,|and|&)\s*)?)+)", t)
    if plots:
        numbers = [int(n) for n in re.findall(r"\d+", plots.group(1))]
        rest = t.replace(plots.group(0), " ")
        if re.search(r"restore|bring back|add back|put back", rest):
            to = "plot"
        elif re.search(r"amenity|club|community|temple|school|shop|water tank", rest):
            to = "amenity"
        elif re.search(r"park|garden|green|tree", rest):
            to = "park"
        elif re.search(r"remove|delete|clear|empty|drop", rest):
            to = "empty"
        elif re.search(r"\bhouse\b|\badd\b|\bundo\b", rest):
            to = "plot"
        else:
            return None
        return [{"type": "plot", "no": n, "to": to} for n in numbers]
    size = re.search(r"(30|40)\s*(?:x|×|\*|by)\s*(40|50|60)", t)
    if size:
        actions.append({"type": "set", "key": "plot_size", "value": f"{size.group(1)}x{size.group(2)}"})
    for key, word in (("road_width", r"road|street"), ("park_pct", r"park"), ("amenity_pct", r"amenity")):
        unit = r"(?:m\b|metre|meter)" if key == "road_width" else r"(?:%|percent)"
        found = (re.search(rf"(?:{word})\D{{0,25}}?(\d+(?:\.\d+)?)\s*{unit}", t)
                 or re.search(rf"(\d+(?:\.\d+)?)\s*{unit}\s*(?:wide\s*)?(?:{word})", t))
        if found:
            actions.append({"type": "set", "key": key, "value": float(found.group(1))})
    side = re.search(r"(?:public |main )road\D{0,20}?(north|south|east|west)", t)
    if side:
        actions.append({"type": "road_side", "value": side.group(1)})
    switch = re.match(r"(?:please )?(hide|show|remove|add|turn off|turn on)\b(.*)", t)
    if switch and not actions:
        on = switch.group(1) in ("show", "add", "turn on")
        actions += [{"type": "layer", "key": k, "value": on} for k, w in LAYERS.items() if re.search(w, switch.group(2))]
    option = re.search(r"option\s*([123])", t)
    if option:
        actions.append({"type": "option", "value": int(option.group(1))})
    return actions or None


def _frames(context: dict):
    """Each usable plot with its bounds in its own frame, for the model's geometry work."""
    raw = context.get("plot_geometry")
    for plot in raw if isinstance(raw, list) else []:
        try:
            yield plot, plot_frame(plot)[0].bounds
        except (ValueError, KeyError, TypeError, IndexError):
            continue


def _object_summary(obj: dict, mentioned: set, count: int) -> dict:
    """Parts are long, so they are sent only for custom objects the request may be about."""
    out = {key: obj.get(key) for key in ("id", "name", "plot_no")}
    if "spec" in obj:
        out["building"] = obj["spec"]
    elif count <= 3 or obj.get("plot_no") in mentioned:
        out["parts"] = obj.get("parts")
    return out


def ask_model(text: str, context: dict) -> dict:
    system = tools.system_prompt(text, context.get("recent_messages"))

    model_context = dict(context)

    for key in ("plot_geometry", "roads", "park", "amenity", "boundary", "public_road"):
        model_context.pop(key, None)

    project = build_project(context)
    mentioned = {int(n) for n in re.findall(r"\d+", text)}
    mentioned.add(context.get("selected_plot"))
    mentioned.update(project.buildings)

    sizes = {}
    for plot in project.plots:
        name = plot.size or "irregular"
        sizes[name] = sizes.get(name, 0) + 1

    model_context["plots_by_size_ft"] = sizes
    model_context["plot_dimensions"] = [
        {
            "no": plot["no"],
            "width_m": round(x2 - x1, 3),
            "depth_m": round(y2 - y1, 3),
        }
        for plot, (x1, y1, x2, y2) in _frames(context)
        if len(project.plots) <= 60 or plot["no"] in mentioned
    ]

    objects = context.get("generated_objects")
    model_context["generated_objects"] = [
        _object_summary(o, mentioned, len(objects))
        for o in (objects if isinstance(objects, list) else [])
        if isinstance(o, dict)
    ]

    scene_context = json.dumps(
        model_context,
        ensure_ascii=False
    )

    user = (
        "CURRENT PROJECT CONTEXT:\n"
        + scene_context
        + "\n\nUSER REQUEST:\n"
        + text
    )

    return ask_ai(system, user)


def check(actions: list, context: dict) -> tuple[list[dict], list[str]]:
    """Keep only valid actions and describe each one in words we control."""
    good, said = [], []
    for a in actions if isinstance(actions, list) else []:
        if not isinstance(a, dict):
            continue
        kind, key, value = a.get("type"), a.get("key"), a.get("value")
        if not isinstance(key, str):
            key = None
        if kind == "set" and key == "plot_size" and isinstance(value, str) and value in PLOT_SIZES:
            good.append({"type": "set", "key": key, "value": value})
            said.append(f"Plot size set to {value} ft.")
        elif kind == "set" and key in RANGES and not isinstance(value, bool):
            try:
                number = float(value)
            except (TypeError, ValueError):
                continue
            if not math.isfinite(number):
                continue
            lo, hi = RANGES[key]
            kept = min(hi, max(lo, number))
            good.append({"type": "set", "key": key, "value": kept})
            limit = f" ({number:g} is outside the allowed {lo:g} to {hi:g})" if kept != number else ""
            said.append(f"{NAMES[key]} set to {kept:g}{UNITS[key]}{limit}.")
        elif kind == "road_side" and value in ("north", "south", "east", "west"):
            good.append({"type": kind, "value": value})
            said.append(f"Public road moved to the {value} side.")
        elif kind == "plot" and isinstance(a.get("to"), str) and a["to"] in USES:
            no = a.get("no")
            if no in context.get("plot_numbers", []):
                good.append({"type": kind, "no": no, "to": a["to"]})
                said.append(f"Plot {no} is now {USES[a['to']]}.")
            else:
                said.append(f"There is no plot {no} in this layout.")
        elif kind == "layer" and key in LAYERS and isinstance(value, bool):
            good.append({"type": kind, "key": key, "value": value})
            said.append(f"{'Showing' if value else 'Hiding'} {'houses and trees' if key == 'houses' else key}.")
        elif kind == "option" and type(value) is int and value in (1, 2, 3):
            good.append({"type": kind, "value": value})
            said.append(f"Showing option {value}.")
        elif kind in ("undo", "reset"):
            good.append({"type": kind})
            said.append("Undone." if kind == "undo" else "Back to the automatic design.")
    return good, said


def filter_result(plots, context, provider, used_model):
    valid = context.get("plot_numbers", [])

    if plots is not None:
        if (
            not isinstance(plots, list)
            or not plots
            or any(
                type(n) is not int or n not in valid
                for n in plots
            )
        ):
            return {
                "actions": [],
                "model": used_model,
                "provider": provider,
                "reply": "One or more selected plots do not exist."
            }

        plots = sorted(set(plots))

    return {
        "actions": [{
            "type": "filter_houses",
            "plots": plots
        }],
        "model": used_model,
        "provider": provider,
        "reply": (
            "Showing all plot structures."
            if plots is None else
            "Showing structures on plots "
            + ", ".join(map(str, plots))
            + ". Other plot structures are temporarily hidden."
        )
    }


def local_house_filter(text, context):
    text = text.lower().strip()

    match = re.fullmatch(
        r"(?:please\s+)?(?:remove|hide)\s+all\s+"
        r"(?:the\s+)?(?:houses?|buildings?)\s+"
        r"except\s+plot\s+(\d+)[.!]?",
        text
    )

    if not match:
        match = re.fullmatch(
            r"(?:please\s+)?(?:show only|isolate)\s+"
            r"(?:the\s+)?(?:house|building|structure)\s+"
            r"on\s+plot\s+(\d+)[.!]?",
            text
        )

    if match:
        return filter_result(
            [int(match.group(1))],
            context,
            "local_view",
            False
        )

    if re.fullmatch(
        r"(?:please\s+)?(?:show|restore)\s+all\s+"
        r"(?:houses?|buildings?)[.!]?",
        text
    ):
        return filter_result(
            None, context, "local_view", False
        )

    return None


def plot_filter_result(plots, context, provider, used_model):
    valid = plot_numbers(context)

    if plots is not None:
        if not isinstance(plots, list) or any(
            type(n) is not int or n not in valid
            for n in plots
        ):
            return {
                "actions": [],
                "model": used_model,
                "provider": provider,
                "reply": "Invalid plot selection."
            }

        plots = sorted(set(plots))

    if plots is None:
        reply = "Showing all plots."
    elif not plots:
        reply = "No existing plots match the requested dimensions."
    else:
        reply = (
            f"Showing {len(plots)} matching plots: "
            + ", ".join(map(str, plots))
        )

    return {
        "actions": [{
            "type": "filter_plots",
            "plots": plots
        }],
        "model": used_model,
        "provider": provider,
        "reply": reply
    }


def filter_by_dimensions(width_ft, depth_ft, context,
                         provider="local_view", used_model=False):

    dimensions = [width_ft, depth_ft]

    if any(
        isinstance(v, bool)
        or not isinstance(v, (int, float))
        or not math.isfinite(v)
        or v <= 0
        for v in dimensions
    ):
        return {
            "actions": [],
            "provider": provider,
            "model": used_model,
            "reply": "Invalid plot dimensions."
        }

    project = build_project(context)

    if not project.plots:
        return _no_plot_data(provider, used_model)

    matches = [
        plot.no for plot in project.plots
        if matches_size(plot, width_ft, depth_ft)
    ]

    return plot_filter_result(
        matches, context, provider, used_model
    )


def _no_plot_data(provider, used_model):
    return {
        "actions": [],
        "model": used_model,
        "provider": provider,
        "reply": "There is no usable plot data in the current project."
    }


def local_plot_filter(text, context):
    """Plain "show / highlight <sizes> plots" wording, answered without the model."""
    text = text.lower().strip().rstrip(".!?").strip()

    if re.fullmatch(r"(?:please\s+)?(?:show|restore)\s+all\s+(?:plots|sites)", text):
        return plot_filter_result(None, context, "local_view", False)

    size = r"\d+(?:\.\d+)?\s*(?:x|by|\*|\u00d7)\s*\d+(?:\.\d+)?\s*(?:ft|feet)?"
    match = re.fullmatch(
        r"(?:please\s+)?(show|display|highlight)\s+(?:only\s+)?(?:all\s+)?(?:the\s+)?"
        rf"({size}(?:\s*(?:,|and|&|\+)\s*{size})*)\s*(?:plots|sites)"
        r"(?:\s+in\s+(\w+|#[0-9a-f]{6}))?",
        text
    )

    if not match:
        return None

    verb, listed, color = match.groups()

    if color and verb != "highlight":
        return None

    sizes = [s.replace("ft", "").replace("feet", "").strip()
             for s in re.findall(size, listed)]

    if len(sizes) == 1 and verb != "highlight":
        width, depth = re.findall(r"\d+(?:\.\d+)?", sizes[0])
        return filter_by_dimensions(float(width), float(depth), context)

    if color:
        color = VIEW_COLORS.get(color, color)
        if not color.startswith("#"):
            return None

    project = build_project(context)

    if not project.plots:
        return _no_plot_data("local_view", False)

    found, reply = spatial_query.run([{
        "type": "query_plots",
        "intent": "highlight" if verb == "highlight" else "show",
        "where": {"sizes": sizes},
        "color": color,
    }], project, context, None)

    return {"actions": found, "model": False, "provider": "local_view", "reply": reply}


VIEW_COLORS = {
    "blue": "#1688ff",
    "red": "#ff3333",
    "green": "#22c55e",
    "yellow": "#ffcc00",
    "orange": "#ff8800",
    "purple": "#a855f7",
    "white": "#ffffff"
}


def view_result(action, context, provider="local_view",
                used_model=False):

    valid = plot_numbers(context)

    kind = action.get("type")
    result = []
    reply = "Invalid visualization request."

    if kind == "highlight":
        plots = action.get("plots")
        color = action.get("color", "#1688ff")

        if (
            isinstance(plots, list)
            and all(type(n) is int and n in valid for n in plots)
            and isinstance(color, str)
            and re.fullmatch(r"#[0-9a-fA-F]{6}", color)
        ):
            plots = sorted(set(plots))

            result = [{
                "type": "highlight",
                "plots": plots,
                "color": color
            }]

            reply = (
                "Highlighted plots: "
                + ", ".join(map(str, plots))
                if plots else "Highlights cleared."
            )

    elif kind == "camera":
        mode = action.get("mode")
        number = action.get("plot_no")

        if mode in ("home", "top"):
            result = [{"type": "camera", "mode": mode}]
            reply = (
                "Showing top view."
                if mode == "top" else
                "Showing complete project overview."
            )

        elif (
            mode == "plot"
            and type(number) is int
            and number in valid
        ):
            result = [{
                "type": "camera",
                "mode": "plot",
                "plot_no": number
            }]
            reply = f"Focusing camera on plot {number}."

    return {
        "actions": result,
        "model": used_model,
        "provider": provider,
        "reply": reply
    }


def local_navigation(text, context):
    text = text.lower().strip().rstrip(".!?")

    match = re.fullmatch(
        r"highlight\s+plots?\s+"
        r"(\d+(?:\s*(?:,|and|&)\s*\d+)*)"
        r"(?:\s+in\s+(\w+|#[0-9a-f]{6}))?",
        text
    )

    if match:
        numbers = [
            int(n) for n in re.findall(
                r"\d+", match.group(1)
            )
        ]

        color = match.group(2) or "blue"
        color = VIEW_COLORS.get(color, color)

        return view_result(
            {
                "type": "highlight",
                "plots": numbers,
                "color": color
            },
            context
        )

    match = re.fullmatch(
        r"(?:zoom into|zoom in on|focus on|navigate to)\s+"
        r"(?:the building on\s+)?plot\s+(\d+)",
        text
    )

    if match:
        return view_result(
            {
                "type": "camera",
                "mode": "plot",
                "plot_no": int(match.group(1))
            },
            context
        )

    if text in (
        "show top view",
        "top view",
        "show the project from above"
    ):
        return view_result(
            {"type": "camera", "mode": "top"},
            context
        )

    if text in (
        "reset camera",
        "show the entire project",
        "project overview"
    ):
        return view_result(
            {"type": "camera", "mode": "home"},
            context
        )

    if text in (
        "clear highlights",
        "remove all highlights"
    ):
        return view_result(
            {"type": "highlight", "plots": []},
            context
        )

    return None


QUANTITY = re.compile(r"\b(?:how many|how much|percentage|total|largest|smallest|biggest|count)\b")
SUBJECT = re.compile(r"\b(?:plots?|sites?|roads?|parks?|amenit\w+|land|project|layout|area)\b")


def answer(text: str, context: dict, server: dict | None = None) -> dict:
    """`server` is the loaded project behind this context (project_intelligence.resolve)."""
    text = text.strip()
    turn = Turn(text, context, server)

    # A reply to our last question comes first; anything else drops that question.
    followed = turn.follow_up()

    if followed is not None:
        return followed

    navigation = local_navigation(text, context)

    if navigation is not None:
        return navigation

    selected_plots = local_plot_filter(text, context)

    if selected_plots is not None:
        return selected_plots

    local_view = local_house_filter(text, context)

    if local_view is not None:
        return local_view

    if not text:
        return {
            "actions": [],
            "model": False,
            "provider": "none",
            "reply": "Please enter a design instruction."
        }

    command = turn.command()

    if command is not None:
        return command

    reply = ""
    provider = "none"
    used_model = False

    try:
        data = ask_model(text, context)
        found = data.get("actions", [])
        reply = str(data.get("reply", ""))
        provider = data.get("provider", "unknown")
        used_model = True

    except AIProviderError:
        simple = re.fullmatch(
            r"(?:please )?(?:undo|reset|hide houses|show houses|"
            r"remove plot \d+|make plot \d+ a park|"
            r"make roads \d+(?:\.\d+)? m)[.!]?",
            text.lower()
        )
        found = rules(text, context) if simple else None
        provider = "local_rules"

        if found is None:
            return {
                "actions": [],
                "model": False,
                "provider": provider,
                "reply": (
                    "AI providers are temporarily unavailable. "
                    "Please try again later."
                )
            }

    def respond(actions, message):
        return {"actions": actions, "model": used_model, "provider": provider, "reply": message}

    found = found if isinstance(found, list) else []
    problem = routing.conflict(found) or routing.needs_confirmation(text, found)

    if problem:
        return respond([], problem)

    if not found:
        asked = text.lower()
        # A number the model wrote about this project was never calculated.
        if QUANTITY.search(asked) and SUBJECT.search(asked) and re.search(r"\d", reply):
            return respond([], "I could not calculate that from the project data. "
                               "Try asking for a plot count, plot areas or a land-use summary.")
        return respond([], reply or "This operation is not supported yet.")

    kinds = [a["type"] for a in found]

    if routing.family(found[0]) == "query":
        return respond(*spatial_query.run(
            found, build_project(context, server), context, server
        ))

    if kinds[0] in ("highlight", "camera"):
        return view_result(
            found[0], context, provider, used_model
        )

    if kinds[0] == "filter_plots_by_size":
        return filter_by_dimensions(
            found[0].get("width_ft"),
            found[0].get("depth_ft"),
            context,
            provider,
            used_model
        )

    if kinds[0] == "filter_plots":
        return plot_filter_result(
            found[0].get("plots"),
            context,
            provider,
            used_model
        )

    if kinds[0] == "filter_houses":
        return filter_result(
            found[0].get("plots"),
            context,
            provider,
            used_model
        )

    if routing.family(found[0]) == "geometry":
        return turn.geometry(found, used_model, provider)

    # All or nothing: one bad step must not leave the others half applied.
    actions, said, refused = [], [], []
    for action in found:
        good, words = check([action], context)
        actions += good
        said += words
        if not good:
            refused += words or ["One of the requested values is not valid."]

    if refused:
        return respond([], " ".join(refused) + " Nothing was changed.")

    return respond(actions, " ".join(said))

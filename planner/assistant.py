"""Turn a chat request into design actions. The model never draws: it only chooses actions."""
from __future__ import annotations

import json
import os
import re

import httpx

from . import layout

OLLAMA = os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434")
MODEL = os.environ.get("OLLAMA_MODEL", "qwen2.5:7b")

RANGES = {"road_width": (6, 24), "park_pct": (0, 30), "amenity_pct": (0, 20),
          "edge_gap": (0, 6), "slope_pct": (0, 3), "max_depth": (0.5, 6)}
NAMES = {"road_width": "Road width", "park_pct": "Park", "amenity_pct": "Amenity",
         "edge_gap": "Boundary gap", "slope_pct": "Drain slope", "max_depth": "Deepest cut or fill"}
UNITS = {"road_width": " m", "park_pct": "%", "amenity_pct": "%", "edge_gap": " m", "slope_pct": "%", "max_depth": " m"}
LAYERS = {"houses": r"house|building|tree", "numbers": r"number|label", "contours": r"contour",
          "cutfill": r"cut|fill", "dimensions": r"length|dimension|measure",
          "underground": r"under ?ground|sewer|pipe|manhole"}
USES = {"park": "park", "amenity": "amenity", "empty": "left empty", "plot": "a plot again"}


def rules(text: str, context: dict) -> list[dict] | None:
    """Common commands, answered instantly. None means: ask the model."""
    t = text.lower().strip()
    actions: list[dict] = []
    if re.fullmatch(r"(please )?undo.*", t):
        return [{"type": "undo"}]
    if re.match(r"(please )?reset", t):
        return [{"type": "reset"}]
    if re.search(r"va+stu|vasthu", t):
        off = re.search(r"\b(off|without|remove|no|stop|disable)\b", t)
        return [{"type": "set", "key": "vastu", "value": not off}]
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
    sizes = [f"{w}x{d}" for w, d in re.findall(r"(?<!\d)(\d{2,3})\s*(?:x|×|\*|by)\s*(\d{2,3})(?!\d)", t)]
    if sizes and layout.plot_sizes(",".join(sizes)):
        actions.append({"type": "set", "key": "plot_size", "value": ",".join(sizes)})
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


def ask_model(text: str, context: dict) -> list[dict]:
    system = (
        "You control a plotted land layout tool. Turn the request into JSON "
        '{"actions":[...],"reply":"short answer"}. Allowed actions: '
        '{"type":"set","key":"plot_size","value":"frontage x depth in feet like 30x40, several joined by commas"}; '
        '{"type":"set","key":"road_width|park_pct|amenity_pct|edge_gap|slope_pct|max_depth","value":number}; '
        '{"type":"road_side","value":"north|south|east|west"}; '
        '{"type":"plot","no":number,"to":"park|amenity|empty|plot"}; '
        '{"type":"layer","key":"houses|numbers|contours|cutfill|dimensions|underground","value":true|false}; '
        '{"type":"undo"}; {"type":"reset"}. '
        "For a question, use no actions and answer from the facts. Never invent numbers. "
        "If the tool cannot do it, say so and use no actions.\nFacts: " + json.dumps(context))
    response = httpx.post(f"{OLLAMA}/api/chat", timeout=150, json={
        "model": MODEL, "stream": False, "format": "json", "keep_alive": "30m", "options": {"temperature": 0},
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": text}]})
    response.raise_for_status()
    return json.loads(response.json()["message"]["content"])


def check(actions: list, context: dict) -> tuple[list[dict], list[str]]:
    """Keep only valid actions and describe each one in words we control."""
    good, said = [], []
    for a in actions if isinstance(actions, list) else []:
        if not isinstance(a, dict):
            continue
        kind, key, value = a.get("type"), a.get("key"), a.get("value")
        if kind == "set" and key == "plot_size" and layout.plot_sizes(value):
            good.append({"type": "set", "key": key, "value": value})
            said.append(f"Plot size set to {value} ft.")
        elif kind == "set" and key == "vastu" and isinstance(value, bool):
            good.append({"type": "set", "key": key, "value": value})
            said.append(f"Vastu rules turned {'on' if value else 'off'}.")
        elif kind == "set" and key in RANGES:
            try:
                number = float(value)
            except (TypeError, ValueError):
                continue
            lo, hi = RANGES[key]
            kept = min(hi, max(lo, number))
            good.append({"type": "set", "key": key, "value": kept})
            limit = f" ({number:g} is outside the allowed {lo:g} to {hi:g})" if kept != number else ""
            said.append(f"{NAMES[key]} set to {kept:g}{UNITS[key]}{limit}.")
        elif kind == "road_side" and value in ("north", "south", "east", "west"):
            good.append({"type": kind, "value": value})
            said.append(f"Public road moved to the {value} side.")
        elif kind == "plot" and a.get("to") in USES:
            no = a.get("no")
            if no in context.get("plot_numbers", []):
                good.append({"type": kind, "no": no, "to": a["to"]})
                said.append(f"Plot {no} is now {USES[a['to']]}.")
            else:
                said.append(f"There is no plot {no} in this layout.")
        elif kind == "layer" and key in LAYERS and isinstance(value, bool):
            good.append({"type": kind, "key": key, "value": value})
            said.append(f"{'Showing' if value else 'Hiding'} {'houses and trees' if key == 'houses' else key}.")
        elif kind == "option" and value in (1, 2, 3):
            good.append({"type": kind, "value": value})
            said.append(f"Showing option {value}.")
        elif kind in ("undo", "reset"):
            good.append({"type": kind})
            said.append("Undone." if kind == "undo" else "Back to the automatic design.")
    return good, said


def answer(text: str, context: dict) -> dict:
    found = rules(text, context)
    reply, used_model = "", False
    if found is None:
        used_model = True
        try:
            data = ask_model(text, context)
        except (httpx.HTTPError, ValueError, KeyError):
            return {"actions": [], "model": True, "reply": "The AI model did not answer. Check that Ollama is running, "
                    "or use a command like “remove plot 5” or “make roads 12 m”."}
        found, reply = data.get("actions", []), str(data.get("reply", ""))
    actions, said = check(found, context)
    return {"actions": actions, "model": used_model,
            "reply": " ".join(said) or reply or "I can’t do that yet."}

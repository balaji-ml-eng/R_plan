"""Read short object commands and follow-up answers without the model.

A sentence is only handled here when every word in it is understood. Anything else returns None
and goes to the model, so a half-understood request is never acted on.
"""
from __future__ import annotations

import re

from .operations import COLOURS

NOUNS = (  # longest first, so "water tank" is not read as "water"
    ("swimming_pool", r"(?:swim+ing |swiming )?pool"), ("parking", r"parking(?: space| area)?|car ?port"),
    ("garage", r"garage"), ("garden", r"garden|lawn"), ("water_tank", r"(?:overhead )?water tank"),
    ("compound_wall", r"(?:compound|boundary) wall|fence"), ("tree", r"tree"), ("villa", r"villa"),
    ("apartment", r"apartment(?: building| block)?"), ("commercial", r"commercial building|shop"),
    ("house", r"house|home"), ("building", r"building"))
HOUSING = {"villa", "apartment", "commercial", "house"}
VERBS = (("add", r"create|add|build|put|place|generate|construct|i want|i need|make"),
         ("rotate", r"rotate|turn|spin"), ("move", r"move|shift"), ("delete", r"delete|remove"),
         ("recolor", r"colou?r|paint|change (?:the |its )?colou?r(?: of)?"),
         ("improve", r"improve|redesign"), ("copy", r"copy|duplicate"))
FILLER = {"a", "an", "the", "please", "can", "could", "you", "me", "on", "in", "at", "to", "into", "for", "of",
          "by", "one", "its", "it's", "new", "also", "now", "there", "here", "just", "kindly", "that", "this",
          "is", "still", "with", "colour", "color", "degrees", "degree", "deg"}
YES = r"yes|yes please|yeah|yep|ok|okay|sure|go ahead|do it|confirm"
NO = r"no|no thanks|nope|cancel|stop|never ?mind|forget it|leave it"
ORDINALS = {"first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5, "sixth": 6, "last": -1}
SIZE = r"(\d+(?:\.\d+)?)\s*(?:x|by|\*|\u00d7)\s*(\d+(?:\.\d+)?)\s*(?:m\b|metres?|meters?)"


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", text.lower().replace("\u00b0", " degrees ").strip().rstrip(".!?").replace(",", " "))


def is_cancel(text: str) -> bool:
    return bool(re.fullmatch(NO, _clean(text)))


class _Words:
    """A sentence from which recognised phrases are removed one by one."""

    def __init__(self, text: str):
        self.rest = f" {text} "

    def take(self, pattern: str):
        found = re.search(rf"(?<![\w#])(?:{pattern})(?![\w])", self.rest)
        if found:
            self.rest = self.rest[:found.start()] + " " + self.rest[found.end():]
        return found

    def leftover(self) -> list:
        return [w for w in self.rest.split() if w not in FILLER]


def parse(text: str, has_objects: bool) -> dict | None:
    """One building or object action for a plain command, or None."""
    words = _Words(_clean(text))
    plot = words.take(r"plot(?: number| no\.?)? ?(\d+)")
    plot = int(plot[1]) if plot else None
    here = bool(words.take(r"here|(?:this|the selected|selected) plot"))

    look = words.take(r"(?:(?:it|that|this) )?(?:does not|doesn't|doesnt|do not|don't) look (?:like|good|right)(?: at all)?"
                      r"|not looking (?:like|good|right)|make it (?:look )?(?:better|realistic)")
    verb = "improve" if look else next((name for name, pattern in VERBS if words.take(pattern)), None)
    size_words = words.take(r"bigger|larger|wider|smaller|taller|shorter")
    if size_words and verb in (None, "add"):
        verb = "resize"
    if verb is None:
        return None

    size = words.take(SIZE)
    beside = None
    near = words.take(r"(?:beside|next to|near) (?:the )?(house|villa|building|pool|swimming pool|garage)")
    if near:
        beside = "swimming_pool" if "pool" in near[1] else near[1]
        beside = "building" if beside in ("house", "villa") else beside
    on_building = bool(words.take(r"(?:on|in|at) (?:the )?(?:building|house|villa) (?:on|in|at)"))
    roof = bool(words.take(r"(?:on )?(?:the )?(?:roof|rooftop|terrace)(?: of)?(?: the)?(?: building| house| villa)?"
                           r"|on top(?: of (?:the )?(?:building|house|villa|it))?"))
    degrees = words.take(r"(-?\d+(?:\.\d+)?)(?= degrees?\b| deg\b|\s*$)") if verb == "rotate" else None
    absolute = bool(words.take(r"to face|heading of")) or (verb == "rotate" and bool(re.search(r" to -?\d", _clean(text))))
    clockwise = False
    if words.take(r"anti ?-?clockwise|counter ?-?clockwise"):
        clockwise = False
    elif words.take(r"clockwise"):
        clockwise = True
    distance = words.take(r"(\d+(?:\.\d+)?) ?(?:m|metres?|meters?)") if verb == "move" else None
    direction = words.take(r"north|south|east|west") if verb == "move" else None
    position = words.take(r"front|back|rear|behind|left|right|cent(?:re|er)|middle")
    tint = words.take("|".join(COLOURS) + r"|#[0-9a-f]{6}")
    everything = bool(words.take(r"all(?: of)?(?: the)?"))

    kind = None
    for name, pattern in NOUNS:
        if words.take(rf"(?:{pattern})s?" if everything else pattern):
            kind = name
            break
    if kind is None and near and verb == "add":
        return None
    pronoun = bool(words.take(r"its|it|that one|this one")) or (kind is None and (
        size_words is not None or bool(re.search(r"\bits\b", _clean(text)))))
    if verb == "improve" and kind:  # "the pool does not look like a pool" names it twice
        words.take(rf"(?:{dict(NOUNS)[kind]})")
    if verb == "add" and tint and re.search(r"\bmake (?:it|the|that|this)\b", _clean(text)):
        verb = "recolor"  # "make the pool blue" changes the one that exists
    if words.leftover():
        return None
    if position:
        position = {"rear": "back", "behind": "back", "center": "centre", "middle": "centre"}.get(position[0], position[0])

    if verb == "add":
        if kind in HOUSING:
            if plot is None or size or position or tint:
                return None
            return {"type": "generate_buildings", "count": 1, "building": {"type": kind},
                    "where": {"plots": [plot]}}
        if kind is None or kind == "building":
            return None
        return {"type": "add_component", "component": kind, "plot_no": plot, **({"_here": True} if here else {}),
                **({"width_m": float(size[1]), "depth_m": float(size[2])} if size else {}),
                **({"location": "roof"} if roof else {}), **({"position": position} if position else {}),
                **({"color": tint[0]} if tint else {}), **({"on_building": True} if on_building else {})}

    # everything else changes something that exists, so it must name it or say "it"
    if kind is None and not (pronoun or plot is not None and verb in ("rotate", "delete")):
        return None
    if not has_objects and kind is None:
        return None
    if kind is None and verb == "delete" and plot is not None and not pronoun:
        return None  # "remove plot 5" edits the layout
    target = {}
    if kind:
        target["kind"] = "building" if kind == "house" else kind
    if plot is not None and not (verb in ("move", "copy") and re.search(rf"to plot(?: number| no\.?)? ?{plot}\b", _clean(text))):
        target["plot_no"] = plot
        plot = None
    if everything:
        target["all"] = True
    action = {"type": "edit_object", "op": verb, "target": target}
    if plot is not None:
        action["to_plot"] = plot
    if degrees:
        action["degrees"] = float(degrees[1])
        if absolute:
            action["mode"] = "absolute"
    if clockwise:
        action["clockwise"] = True
    if direction:
        action["direction"] = direction[0]
        action["distance_m"] = float(distance[1]) if distance else 1.0
    if position and verb == "move":
        action["position"] = position
    if beside:
        action["beside"] = beside
    if tint:
        action["color"] = tint[0]
    if size:
        action["width_m"], action["depth_m"] = float(size[1]), float(size[2])
    if size_words:
        if size_words[0] in ("taller", "shorter"):
            action["floors"] = 1 if size_words[0] == "taller" else -1
        else:
            action["scale"] = 0.8 if size_words[0] == "smaller" else 1.25
    return action


def answer_to(pending: dict, text: str) -> dict | None:
    """The pending request completed by this short reply, or None if the reply is something else."""
    words = _clean(text)
    action, param = dict(pending["action"]), pending["param"]
    plot = re.fullmatch(r"(?:(?:put it |make it |it's |its )?(?:on|in|at|to) )?(?:the )?"
                        r"(?:plot(?: number| no\.?)? ?)?(\d+)(?: please)?", words)
    if param in ("plot_no", "to_plot"):
        if not plot:
            return None
        action[param] = int(plot[1])
    elif param == "degrees":
        if re.fullmatch(r"clockwise|anti ?-?clockwise", words):  # direction first, angle still missing
            action["clockwise"] = words == "clockwise"
            return action
        found = re.fullmatch(r"(?:by |to )?(-?\d+(?:\.\d+)?)(?: degrees?| deg)?(?: (clockwise|anti ?-?clockwise))?", words)
        if not found:
            return None
        action["degrees"] = float(found[1])
        if words.startswith("to "):
            action["mode"] = "absolute"
        if found[2] == "clockwise":
            action["clockwise"] = True
    elif param == "color":
        found = re.fullmatch(rf"(?:make it )?({'|'.join(COLOURS)}|#[0-9a-f]{{6}})(?: please)?", words)
        if not found:
            return None
        action["color"] = found[1]
    elif param == "location":
        if re.fullmatch(r"(?:on )?(?:the )?(?:roof|rooftop|top|terrace)", words):
            action["location"] = "roof"
        elif re.fullmatch(r"(?:on )?(?:the )?(?:ground|yard|garden|back|behind(?: it| the house)?)", words):
            action["location"] = "ground"
        else:
            return None
    elif param in ("confirmed", "preview", "house_roof"):
        wants_house = re.fullmatch(r"(?:build |add )?(?:a |the )?(?:house|home|villa)(?: too| with it| please)?", words)
        if param == "preview" and wants_house or param == "house_roof" and (wants_house or re.fullmatch(YES, words)):
            kind = action.get("component")
            feature = {"swimming_pool": "roof_pool" if param == "house_roof" else "pool"}.get(kind, kind)
            house = {"type": "generate_buildings", "count": 1, "where": {"plots": [action["plot_no"]]},
                     "building": {"type": "house", **({"roof": "flat"} if param == "house_roof" else {})}}
            if feature in ("pool", "roof_pool", "garage", "parking", "garden"):
                house["building"]["features"] = [feature]
                return house
            return {"__also__": [house, {**action, "confirmed": True}]}
        if not re.fullmatch(YES, words):
            return None
        action["confirmed"] = True
    elif param == "choice":
        found = re.fullmatch(r"(?:the )?(?:number )?(\d+|first|second|third|fourth|fifth|sixth|last)(?: one)?", words)
        by_plot = re.fullmatch(r"(?:the one )?(?:on )?plot ?(\d+)", words)
        choices = pending["choices"]
        if found:
            number = ORDINALS.get(found[1]) or int(found[1])
            if not -1 <= number <= len(choices) or number == 0:
                return None
            picked = choices[number - 1 if number > 0 else -1]
        elif by_plot and len(matching := [c for c in choices if c["plot_no"] == int(by_plot[1])]) == 1:
            picked = matching[0]
        else:
            return None
        target = {"id": picked["id"]}
        if picked.get("feature"):
            target = {"plot_no": picked["plot_no"], "kind": action["target"]["kind"]}
        action["target"] = target
    elif param == "where":
        step = re.fullmatch(r"(\d+(?:\.\d+)?) ?(?:m|metres?|meters?)? (?:to the )?(north|south|east|west)", words)
        spot = re.fullmatch(r"(?:to )?(?:the )?(front|back|left|right|centre)", words)
        if plot:
            action["to_plot"] = int(plot[1])
        elif step:
            action["distance_m"], action["direction"] = float(step[1]), step[2]
        elif spot:
            action["position"] = spot[1]
        else:
            return None
    elif param in ("growth", "size"):
        found = re.fullmatch(r"(?:add )?(?:a |one )?floor|taller", words)
        size = re.fullmatch(SIZE, words)
        if param == "growth" and found:
            action["floors"] = 1
        elif size:
            action["width_m"], action["depth_m"] = float(size[1]), float(size[2])
        elif words in ("bigger", "larger", "smaller") and param == "size":
            action["scale"] = 0.8 if words == "smaller" else 1.25
        else:
            return None
    return action

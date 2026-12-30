"""Sort the model's actions into families and refuse combinations that cannot run together."""
from __future__ import annotations

import re

from .tools import TOOLS

VIEW = {name for name, tool in TOOLS.items() if tool.family == "visualization" and name != "layer"}


def family(action) -> str:
    kind = action.get("type") if isinstance(action, dict) else None
    tool = TOOLS.get(kind) if isinstance(kind, str) else None
    return tool.family if tool else "unsupported"


def conflict(actions: list) -> str | None:
    """Why this set of actions must not run, or None when it may."""
    if not actions:
        return None
    families = [family(a) for a in actions]
    if "unsupported" in families:
        return "Part of that request is not supported yet, so nothing was changed."
    kinds = [a["type"] for a in actions]
    found = set(families)
    if "geometry" in found and len(found) > 1:
        return "Build or edit 3D objects separately from other changes."
    if "query" in found and len(found) > 1:
        return "Ask about the project separately from changing it."
    views = [k for k in kinds if k in VIEW]
    if views:
        if "planning" in found:
            if any(k.startswith("filter_plots") for k in views):
                return "Filter plots separately from design changes."
            if "filter_houses" in views:
                return "Filter the scene separately from design changes."
            return "Perform navigation separately from design changes."
        if len(actions) > 1:
            return "Do one view change at a time."
    if ("undo" in kinds or "reset" in kinds) and len(actions) > 1:
        return "Undo and reset must be done on their own."
    if "plot" in kinds and ("set" in kinds or "road_side" in kinds or "option" in kinds):
        return ("Changing the layout renumbers the plots. Change the layout first, "
                "then edit individual plots.")
    return None


READS = re.compile(r"(?:please\s+|can you\s+|could you\s+)?(?:show|display|highlight|list|find|which|what|"
                   r"how many|how much|count)\b")
CHANGES = re.compile(r"\b(?:generate|create|make|redesign|regenerate|re-?plan|change|set|use|switch|increase|"
                     r"decrease|add|remove|delete|turn|convert|replace|reset|undo|apply|build|restore|move|widen)\b")


LAND_USE = re.compile(r"\bpark\b|amenity|empty|remove|delete|clear|drop|restore|bring back|put back|add back|"
                      r"club|community|temple|school|\bgreen\b")


def needs_confirmation(text: str, actions: list) -> str | None:
    """Guard against the model changing the project when the user only asked to look."""
    words = text.lower().strip()
    if any(a.get("type") == "plot" for a in actions) and not LAND_USE.search(words):
        return ("That would change what the plot is used for, which you didn't ask for. Nothing was changed. "
                "Tell me what to put on the plot, or say for example 'make plot 3 an amenity'.")
    if not READS.match(words) or CHANGES.search(words):
        return None
    if any(family(a) in ("planning", "geometry") for a in actions):
        return ("That sounds like a question about the current layout, but the answer would have changed it. "
                "Do you want to inspect the existing plots, or generate a new layout?")
    return None

"""Short-lived conversation state for one loaded project.

Kept in server memory. Every loaded project has its own id (a new one per page load), so that id
separates both projects and browser sessions. Nothing here is a source of truth about objects:
remembered ids are only used if the client still reports those objects.
"""
from __future__ import annotations

import hashlib
import json
import threading
import time
from collections import OrderedDict

TTL = 600  # seconds a question stays open
LIMIT = 200  # conversations kept

_states: OrderedDict = OrderedDict()
_lock = threading.Lock()


def _digest(value) -> str:
    return hashlib.sha1(json.dumps(value, sort_keys=True, default=str).encode()).hexdigest()


def key_for(context: dict, server: dict | None) -> tuple[str, str]:
    """(conversation key, layout fingerprint)."""
    layout = _digest(context.get("plot_geometry"))
    project = (server or {}).get("project_id") or context.get("project_id")
    return f"{project or layout}|{context.get('session_id', '')}", layout


def load(key: str, layout: str, now: float | None = None) -> dict:
    """The state for this conversation. A changed layout or an old one starts afresh."""
    now = time.monotonic() if now is None else now
    with _lock:
        state = _states.get(key)
        if state is None or state["layout"] != layout or now - state["at"] > TTL:
            state = {"layout": layout, "pending": None, "recent": [], "at": now}
        _states[key] = state
        _states.move_to_end(key)
        while len(_states) > LIMIT:
            _states.popitem(last=False)
        state["at"] = now
        return state


def remember(state: dict, actions: list) -> None:
    """Note which objects were just created or changed, newest last."""
    for action in actions:
        obj = action.get("object")
        object_id = obj["id"] if obj else action.get("id")
        if object_id:
            state["recent"] = [i for i in state["recent"] if i != object_id]
            if action["type"] != "delete_object":
                state["recent"].append(object_id)
    state["recent"] = state["recent"][-10:]


def clear() -> None:
    with _lock:
        _states.clear()

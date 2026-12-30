"""One chat turn about objects: continue a pending question, or read a plain command, then
resolve, validate and report. The model is only called (by assistant.py) when this cannot.

Pipeline for 3D work: operations.expand (resolve objects, ask for what is missing) ->
batch.run (place and simulate) -> generative.validate_geometry_actions (all or nothing).
"""
from __future__ import annotations

import time

from . import batch, buildings, commands, memory, operations
from .project_intelligence import build_project, plot_numbers


def _reply(actions, message, model=False, provider="local_tools") -> dict:
    return {"actions": actions, "model": model, "provider": provider, "reply": message}


class Turn:
    def __init__(self, text: str, context: dict, server: dict | None):
        self.text, self.context, self.server = text, context, server
        key, layout = memory.key_for(context, server)
        self.state = memory.load(key, layout)

    def geometry(self, actions: list, model=False, provider="local_tools") -> dict:
        """Run 3D actions, or ask for the missing detail and remember the request."""
        if model:  # only the user can give a confirmation
            actions = [{k: v for k, v in a.items() if k != "confirmed"} for a in actions]
        try:
            project = build_project(self.context, self.server)
            expanded, notes = operations.expand(actions, self.context, project, self.state["recent"])
            result, message = batch.run(expanded, self.context, project, self.text)
        except operations.NeedInput as need:
            index = next((i for i, a in enumerate(actions) if a.get("type") == need.action.get("type")), 0)
            self.state["pending"] = {"actions": list(actions), "index": index, "action": need.action,
                                     "param": need.param, "choices": need.choices, "at": time.monotonic()}
            return _reply([], need.question, model, provider)
        except (operations.OperationError, batch.BatchError, buildings.SpecError) as exc:
            return _reply([], str(exc), model, provider)  # already written for the user
        except (ValueError, KeyError, TypeError, IndexError) as exc:
            return _reply([], f"Geometry rejected: {exc}", model, provider)
        memory.remember(self.state, result)
        return _reply(result, " ".join([message, *notes]), model, provider)

    def follow_up(self) -> dict | None:
        """Answer to the question asked last, if this message is one."""
        pending, self.state["pending"] = self.state["pending"], None  # any other message drops it
        if not pending or time.monotonic() - pending["at"] > memory.TTL:
            return None
        if commands.is_cancel(self.text):
            return _reply([], "Cancelled. Nothing was changed.")
        filled = commands.answer_to(pending, self.text)
        if filled is None:
            return None
        replacement = filled.get("__also__", [filled])
        actions = list(pending["actions"])
        actions[pending["index"]:pending["index"] + 1] = replacement
        return self.geometry(actions)

    def command(self) -> dict | None:
        """A plain object command that needs no model."""
        objects = self.context.get("generated_objects")
        action = commands.parse(self.text, bool(objects) and isinstance(objects, list))
        if action is None:
            return None
        if action.pop("_here", False) and action.get("plot_no") is None:
            action["plot_no"] = self.context.get("selected_plot")
        plots = plot_numbers(self.context)
        named = [action.get("plot_no"), action.get("to_plot"), (action.get("target") or {}).get("plot_no"),
                 *((action.get("where") or {}).get("plots") or [])]
        if not plots or any(n is not None and n not in plots for n in named):
            return None  # not a plot the viewer reported: let the model decide what was meant
        if action.get("op") == "delete":
            # "remove the house on plot 2" with no generated house means the layout, not an object
            project = build_project(self.context, self.server)
            if not operations.Workspace(self.context, project, []).candidates(action["target"]):
                return None
        return self.geometry([action])

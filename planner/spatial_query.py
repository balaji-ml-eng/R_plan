"""Read-only questions about a project. The model only fills in the query; Python answers it.

Nothing here changes the layout. Show and highlight return view actions the frontend
already understands (filter_plots, highlight).
"""
from __future__ import annotations

import re
from collections import defaultdict
from statistics import median

from . import layout, project as planning
from .project_intelligence import FT, SQFT_PER_SQM, Project, facing, matches_size

QUERY_ACTIONS = {"query_plots", "project_summary", "feasibility"}
INTENTS = {"show", "highlight", "count", "total_area", "list", "details"}
WHERE_KEYS = {"sizes", "min_area_sqft", "max_area_sqft", "inclusive", "status", "near", "within_m",
              "has_building", "rectangular", "plots", "category"}
NEAR = {"main_road": "the public road", "road": "a road", "park": "the park", "amenity": "the amenity area"}
SHOWN = 40  # plot numbers written out in a reply; actions always carry all of them
AREA_SLACK = 1.0  # sq ft lost or gained by coordinate rounding


class QueryError(ValueError):
    """The query is malformed, or the project lacks the information to answer it."""


def _size(text) -> tuple[float, float]:
    found = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*(?:x|\u00d7|\*|by)\s*(\d+(?:\.\d+)?)\s*", str(text).lower())
    if not found or min(map(float, found.groups())) <= 0:
        raise QueryError(f"'{text}' is not a plot size such as 30x40.")
    return float(found[1]), float(found[2])


def _positive(value, name) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value < 1e12:
        raise QueryError(f"Invalid {name}.")
    return float(value)


def _listing(numbers: list) -> str:
    text = ", ".join(map(str, numbers[:SHOWN]))
    return text + (f" and {len(numbers) - SHOWN} more" if len(numbers) > SHOWN else "")


def _plural(count: int, word: str = "plot") -> str:
    return f"{count} {word}{'' if count == 1 else 's'}"


def _area(sqm: float) -> str:
    return f"{sqm * SQFT_PER_SQM:,.0f} sq ft ({sqm:,.1f} m\u00b2)"


def _status_gap(plots: list) -> str:
    unknown = sum(p.status is None for p in plots)
    if unknown == len(plots):
        return "This project has no sale or occupancy records, so I cannot tell which plots are available or occupied."
    return f"Occupancy is not recorded for {_plural(unknown)}, so those are left out." if unknown else ""


def select(project: Project, where: dict) -> tuple[list, list, list]:
    """(matching plots, words describing the filter, notes about limitations)."""
    if not isinstance(where, dict):
        raise QueryError("The filter must be an object.")
    where = {k: v for k, v in where.items() if v is not None}
    unknown = sorted(set(where) - WHERE_KEYS)
    if unknown:  # ignoring a condition would show the wrong plots
        raise QueryError(f"I cannot filter by {', '.join(unknown)} yet.")
    plots, words, notes = list(project.plots), [], []

    if "plots" in where:
        numbers = where["plots"]
        if not isinstance(numbers, list) or any(type(n) is not int for n in numbers):
            raise QueryError("Plot numbers must be whole numbers.")
        missing = sorted(set(numbers) - {p.no for p in plots})
        if missing:
            raise QueryError(f"There is no usable plot {_listing(missing)} in this layout.")
        plots = [p for p in plots if p.no in numbers]
        words.append("numbered " + _listing(sorted(set(numbers))))
    if "sizes" in where:
        raw = where["sizes"]
        if not isinstance(raw, list) or not raw:
            raise QueryError("Give at least one plot size.")
        sizes = [_size(s) for s in raw]
        plots = [p for p in plots if any(matches_size(p, w, d) for w, d in sizes)]
        words.append("of size " + " or ".join(f"{w:g}x{d:g}" for w, d in sizes) + " ft")
    inclusive = where.get("inclusive") is True
    if "min_area_sqft" in where:
        low = _positive(where["min_area_sqft"], "minimum area")
        edge = low - AREA_SLACK if inclusive else low + AREA_SLACK
        plots = [p for p in plots if p.area_sqft > edge]
        words.append(f"{'of at least' if inclusive else 'larger than'} {low:,.0f} sq ft")
    if "max_area_sqft" in where:
        high = _positive(where["max_area_sqft"], "maximum area")
        edge = high + AREA_SLACK if inclusive else high - AREA_SLACK
        plots = [p for p in plots if p.area_sqft < edge]
        words.append(f"{'of at most' if inclusive else 'smaller than'} {high:,.0f} sq ft")
    if "rectangular" in where:
        wanted = where["rectangular"] is True
        plots = [p for p in plots if p.rectangular is wanted]
        words.append("that are rectangular" if wanted else "that are irregular")
    if "category" in where:
        raw = where["category"]
        wanted = {str(c).lower() for c in (raw if isinstance(raw, list) else [raw])}
        if not any(p.category for p in project.plots):
            raise QueryError("This project has no plot category metadata. Plots can be grouped by size instead.")
        plots = [p for p in plots if p.category and p.category.lower() in wanted]
        words.append("in category " + " or ".join(sorted(wanted)))
    if "status" in where:
        status = where["status"]
        if status not in ("available", "occupied"):
            raise QueryError("Status must be available or occupied.")
        gap = _status_gap(project.plots)
        if project.plots and all(p.status is None for p in project.plots):
            raise QueryError(gap)
        if gap:
            notes.append(gap)
        plots = [p for p in plots if p.status == status]
        words.append("marked " + status)
    if "has_building" in where:
        wanted = where["has_building"] is True
        plots = [p for p in plots if (p.no in project.buildings) is wanted]
        words.append("with an AI-generated building" if wanted else "without an AI-generated building")
    if "near" in where:
        plots, phrase = _near(project, plots, where)
        words.append(phrase)
    elif "within_m" in where:
        raise QueryError("A distance needs something to measure from, such as the main road or the park.")
    return plots, words, notes


def _near(project: Project, plots: list, where: dict) -> tuple[list, str]:
    target = where["near"]
    if target not in NEAR:
        raise QueryError("I can measure distance to the main road, any road, the park or the amenity area.")
    shape = {"main_road": project.public_road, "road": project.roads,
             "park": project.park, "amenity": project.amenity}[target]
    if shape is None or shape.is_empty:
        raise QueryError(f"The location of {NEAR[target]} is not available for this project, "
                         "so distance to it cannot be measured.")
    if "within_m" in where:
        limit = _positive(where["within_m"], "distance")
    elif target == "road":
        limit = 1.0
    else:  # one typical plot depth, so it scales with the layout
        limit = median(p.depth_ft for p in project.plots) * FT if project.plots else 0.0
    return ([p for p in plots if p.polygon.distance(shape) <= limit + 0.05],
            f"within {limit:.1f} m of {NEAR[target]}")


def query_plots(action: dict, project: Project) -> tuple[list, str]:
    intent = action.get("intent", "show")
    if intent not in INTENTS:
        raise QueryError("Unsupported plot query.")
    extra = sorted(set(action) - {"type", "intent", "where", "sort", "limit", "color"})
    if extra:
        raise QueryError(f"Unsupported query setting: {', '.join(extra)}.")
    where = action.get("where") or {}
    sort, limit = action.get("sort"), action.get("limit")
    if sort not in (None, "area_desc", "area_asc"):
        raise QueryError("Plots can be ranked by area only.")
    if limit is not None and (type(limit) is not int or limit < 1):
        raise QueryError("The number of plots to return must be a positive whole number.")
    color = action.get("color") or "#1688ff"
    if not isinstance(color, str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", color):
        raise QueryError("Invalid highlight colour.")
    if not project.plots:
        raise QueryError("There is no usable plot data in the current project.")

    plots, words, notes = select(project, where)
    if project.invalid:
        notes.append(f"{_plural(len(project.invalid))} with missing or invalid geometry could not be checked.")
    what = " ".join(words)
    ranked = ""
    if sort:
        plots = sorted(plots, key=lambda p: (-p.area_sqm if sort == "area_desc" else p.area_sqm, p.no))
        if limit and plots:
            cut = plots[min(limit, len(plots)) - 1].area_sqm
            tied = [p for p in plots if abs(p.area_sqm - cut) * SQFT_PER_SQM <= AREA_SLACK]
            extreme = "largest" if sort == "area_desc" else "smallest"
            # "the largest plot" names every plot that shares the area; "the five largest" stops at five
            if limit == 1:
                plots = tied
            else:
                if len(plots) > limit and plots[limit] in tied:
                    notes.append(f"{_plural(len(tied))} share the area {_area(cut)}; "
                                 "the lowest plot numbers were taken to make up the count.")
                plots = plots[:limit]
            ranked = f"{extreme.capitalize()} by area: "
    elif limit:
        plots = plots[:limit]

    numbers = [p.no for p in plots]
    ordered = numbers if sort else sorted(numbers)
    note = (" " + " ".join(notes)) if notes else ""
    label = f"{_plural(len(plots))} {what}".strip()

    if not plots:
        reply = f"No existing plots {what}.".replace(" .", ".")
        actions = [{"type": "filter_plots", "plots": []}] if intent == "show" else []
        return actions, reply + note
    if intent == "count":
        return [], f"{label}: {_listing(ordered)}.{note}"
    if intent == "total_area":
        return [], f"Total area of {label}: {_area(sum(p.area_sqm for p in plots))}.{note}"
    if intent in ("list", "details"):
        if len(plots) <= 8 or intent == "details":
            lines = "; ".join(_describe(p, project) for p in plots[:8])
            more = f"; and {len(plots) - 8} more" if len(plots) > 8 else ""
            return [], f"{ranked}{lines}{more}.{note}"
        return [], f"{ranked}{label}: {_listing(ordered)}.{note}"

    ids = sorted(numbers)
    detail = (" " + "; ".join(_describe(p, project) for p in plots[:8]) + ".") if ranked and len(plots) <= 8 else ""
    if intent == "highlight":
        return ([{"type": "highlight", "plots": ids, "color": color}],
                f"Highlighted {label}: {_listing(ordered)}.{detail}{note}")
    return ([{"type": "filter_plots", "plots": ids}],
            f"Showing {label}: {_listing(ordered)}.{detail}{note}")


def _describe(p, project: Project) -> str:
    size = f"{p.size} ft" if p.size else f"irregular (about {p.width_ft:.1f} x {p.depth_ft:.1f} ft overall)"
    extra = [f"faces {side}"] if (side := facing(p, project.roads)) else []
    if p.status:
        extra.append(p.status)
    if p.no in project.buildings:
        extra.append(f"has {project.buildings[p.no]}")
    return f"Plot {p.no}: {size}, {_area(p.area_sqm)}" + "".join(f", {e}" for e in extra)


def _categories(project: Project) -> str:
    if not project.plots:
        raise QueryError("There is no usable plot data in the current project.")
    groups = defaultdict(list)
    for p in project.plots:
        name = "irregular" if not p.size else p.size + " ft" + ("" if p.standard else " (non-standard)")
        groups[p.category or name].append(p)
    rows = "; ".join(f"{name}: {_plural(len(g))}, {_area(sum(p.area_sqm for p in g))}"
                     for name, g in sorted(groups.items(), key=lambda kv: -len(kv[1])))
    bad = f" {_plural(len(project.invalid))} had unusable geometry." if project.invalid else ""
    return f"{_plural(len(project.plots))} in {_plural(len(groups), 'category').replace('categorys', 'categories')}. {rows}.{bad}"


def _land_use(project: Project, use: str | None) -> str:
    rows = project.areas
    if not rows and project.area_sqm:  # derive what the geometry allows
        shapes = {"Roads": project.roads, "Park": project.park, "Amenity": project.amenity}
        if project.plots:
            shapes = {"Plots": None, **shapes}
        rows = []
        for name, shape in shapes.items():
            if name == "Plots":
                sqm = sum(p.area_sqm for p in project.plots)
            elif shape is not None:
                sqm = shape.area
            else:
                continue
            rows.append({"use": name, "sqm": sqm, "pct": round(100 * sqm / project.area_sqm, 1)})
    if use:
        row = next((r for r in rows if r["use"].lower().startswith(use.rstrip("s"))), None)
        if row is None:
            raise QueryError(f"The area given to {use} is not available for this project.")
        total = f" of {project.area_sqm:,.0f} m\u00b2 total" if project.area_sqm else ""
        return f"{row['use']}: {row['pct']:g}% of the land, {_area(row['sqm'])}{total}."
    if not rows:
        raise QueryError("Land-use areas are not available for this project.")
    return "Land use: " + "; ".join(f"{r['use']} {r['pct']:g}% ({r['sqm']:,.0f} m\u00b2)" for r in rows) + "."


def project_summary(action: dict, project: Project) -> str:
    topic = action.get("topic", "overview")
    if topic == "categories":
        return _categories(project)
    if topic == "land_use":
        use = action.get("use")
        if use not in (None, "plots", "roads", "park", "amenity"):
            raise QueryError("Land use covers plots, roads, park and amenity.")
        return _land_use(project, use)
    if topic == "occupancy":
        if not project.plots:
            raise QueryError("There is no usable plot data in the current project.")
        known = [p for p in project.plots if p.status]
        if not known:
            raise QueryError(_status_gap(project.plots))
        taken = sum(p.status == "occupied" for p in known)
        return f"{taken} occupied and {len(known) - taken} available. {_status_gap(project.plots)}".strip()
    if topic != "overview":
        raise QueryError("Unsupported project summary.")
    parts = []
    if project.name or project.identifier:
        parts.append(f"Project: {project.name or project.identifier}.")
    if project.area_sqm:
        parts.append(f"Total land area: {_area(project.area_sqm)}, {project.area_sqm / 4046.8564224:.2f} acres.")
    if project.plots:
        parts.append(_categories(project))
    if project.areas:
        parts.append(_land_use(project, None))
    if project.buildings:
        parts.append(f"AI-generated buildings on plots {_listing(sorted(project.buildings))}.")
    if not parts:
        raise QueryError("No project is loaded.")
    return " ".join(parts)


def feasibility(action: dict, project: Project, context: dict, server: dict | None) -> str:
    """Run the planning engine for another plot size without touching the current project."""
    size = str(action.get("size", "")).lower().replace(" ", "").replace("\u00d7", "x")
    if size not in layout.PLOT_SIZES:
        raise QueryError(f"I can plan these plot sizes: {', '.join(layout.PLOT_SIZES)} ft.")
    if project.boundary is None or project.public_road is None:
        raise QueryError("The land boundary and public road are not available, so capacity cannot be calculated.")
    settings = context.get("settings") if isinstance(context.get("settings"), dict) else {}
    try:
        clean = planning._clean({**settings, "plot_size": size})
        land = server["site"].polygon if server and server.get("site") else project.boundary
        options = layout.design_layouts(land, project.public_road, clean)
    except (ValueError, TypeError) as exc:
        raise QueryError("The capacity calculation failed for these settings.") from exc
    if not options:
        return f"No layout with {size} ft plots passes every check on this land with the current settings."
    found = ", ".join(f"{o['count']} ({o['label'].lower()})" for o in options)
    return (f"With the current road, park and amenity settings, {size} ft plots could fit as: {found}. "
            "This is a calculation only; your current layout is unchanged.")


def run(actions: list, project: Project, context: dict, server: dict | None) -> tuple[list, str]:
    """Answer one or more queries. At most one of them may change the view."""
    views, replies = [], []
    for action in actions:
        try:
            if action["type"] == "query_plots":
                found, reply = query_plots(action, project)
                views += found
            elif action["type"] == "project_summary":
                reply = project_summary(action, project)
            else:
                reply = feasibility(action, project, context, server)
        except QueryError as exc:
            reply = str(exc)
        replies.append(reply)
    if len(views) > 1:
        return [], "Please ask for one view change at a time."
    return views, " ".join(replies)

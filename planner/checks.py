"""The questions a site engineer asks before fixing levels, each answered from the survey or marked unknown.

Limits are typical Indian practice and are stated in the text, so the engineer can confirm them.
"""
from __future__ import annotations

import numpy as np
import shapely

from . import surroundings

SEWER_COVER = 1.05      # ground to sewer invert at the far end, m
SEWER_FALL = 150        # 200 mm sewer at 1 in 150
ROAD_SEWER_DEPTH = 1.5  # assumed depth of the public sewer below the road, m
WALL_DESIGN = 1.5       # retaining walls above this need a structural design, m


def _item(title: str, status: str, text: str) -> dict:
    return {"title": title, "status": status, "text": text}


def run(site, earth: dict, design: np.ndarray, road: int) -> list[dict]:
    inside = site.inside
    x, y, z = site.grid.X[inside], site.grid.Y[inside], site.ground[inside]
    finished = design[inside]
    out = []

    a, b, _ = np.linalg.lstsq(np.column_stack([x, y, np.ones_like(x)]), z, rcond=None)[0]
    slope = float(np.hypot(a, b) * 100)
    towards = surroundings.compass(site.polygon.centroid.x - a * 1000, site.polygon.centroid.y - b * 1000, site.polygon)
    out.append(_item("Natural slope", "ok" if slope <= 5 else "act",
                     f"The land falls {slope:.1f}% towards the {towards}." +
                     ("" if slope <= 5 else " Steep land: plan stepped plots and ramps.")))

    ground = site.around.ground if site.around else np.where(inside, site.ground, np.nan)
    within = site.around.inside if site.around else inside
    cell = site.around.cell if site.around else site.grid.cell
    hollow = surroundings._fill(ground) - ground
    ponds = float((within & np.isfinite(hollow) & (hollow > 0.15)).sum() * cell * cell)
    out.append(_item("Low spots that hold water", "ok" if ponds < 0.02 * site.polygon.area else "act",
                     "No real hollow on the land." if ponds < 0.02 * site.polygon.area else
                     f"About {ponds:,.0f} m² holds water today. Fill it in layers and compact each one."))

    around = earth.get("around")
    if around is None:
        out.append(_item("Water channel and outside rain", "unknown", "Needs a DTM reaching 100 m beyond the boundary."))
    else:
        channel = around["largest_entry_sqm"]
        out.append(_item("Natural water channel", "act" if channel >= 2000 else "ok",
                         f"A flow path draining {channel:,.0f} m² enters the land. Do not block it: keep a drain along its line."
                         if channel >= 2000 else "No large flow path crosses the land."))
        water = earth["water"]
        out.append(_item("Rain from neighbouring land", "act" if water["drain_length_m"] else "ok",
                         f"Needs a {water['drain_length_m']} m cut-off drain ({water['flow_lps']} l/s)."
                         if water["drain_length_m"] else "Does not run into the finished land."))

    out.append(_item("Rain leaves the land", "ok" if earth["safe"] else "act",
                     "By gravity, at the chosen outlet." if earth["safe"] else " ".join(earth["problems"])))

    # Sewage goes to the public road whichever way the rain goes.
    edge = site.edges[road]
    away = shapely.distance(shapely.points(x, y), edge)
    far = int(np.argmax(away))
    invert = float(finished[far]) - SEWER_COVER - float(away[far]) / SEWER_FALL
    public = earth["road_level_m"] - ROAD_SEWER_DEPTH
    out.append(_item("Public sewer by gravity", "ok" if invert >= public else "act",
                     f"The sewer reaches the road side at {invert:.2f} m. The public sewer is assumed at {public:.2f} m " +
                     ("so it can flow without a pump." if invert >= public else
                      f"({public - invert:.2f} m higher than ours), so it needs a pump or its own treatment plant.")))

    deep = float((finished - z > 1.0).mean() * 100)
    out.append(_item("Houses on new soil", "ok" if deep < 5 else "act",
                     "Little of the land gets more than 1 m of new soil." if deep < 5 else
                     f"{deep:.0f}% of the land gets more than 1 m of new soil. Houses there need deeper footings, "
                     "and the fill must be laid in 200 mm compacted layers and tested."))

    wall = earth["edge_max_m"]
    out.append(_item("Retaining walls", "ok" if wall <= WALL_DESIGN else "act",
                     f"Tallest step at the boundary is {wall:.1f} m." +
                     ("" if wall <= WALL_DESIGN else " Walls this tall need a structural design and weep holes.")))

    if around is not None:
        above = [r for r in around["sides"] if r["ours_m"] - r["outside_m"] > 1.0]
        names = ", ".join(dict.fromkeys(r["side"] for r in above))
        out.append(_item("Neighbours", "act" if above else "ok",
                         f"Your land will stand more than 1 m above the {names}. Agree the wall and drainage with those owners."
                         if above else "No side stands more than 1 m above a neighbour."))

    if site.surface is not None:
        standing = float(((site.surface - site.ground > 0.5) & inside).sum() * site.grid.cell ** 2)
        out.append(_item("Trees and structures on the land", "act" if standing > 20 else "ok",
                         f"About {standing:,.0f} m² stands above ground. Survey it and get permission before clearing."
                         if standing > 20 else "Nothing much to clear."))

    out.append(_item("Flood level", "ok" if earth.get("flood_given") else "unknown",
                     "Land is set above the flood level you entered." if earth.get("flood_given") else
                     "Enter the highest flood level from local records or old residents."))
    out.append(_item("Soil strength", "unknown", "A soil test (2 to 3 trial pits) decides footings and whether cut soil can be reused."))
    out.append(_item("Ground water depth", "unknown", "Check nearby wells. High water affects footings, sewer and recharge pits."))
    out.append(_item("Legal setbacks", "unknown", "Confirm power lines, canal, river, railway and road widening with the authority."))
    return out

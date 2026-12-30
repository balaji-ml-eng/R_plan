"""Fixed, recognisable shapes for common objects, so their look never depends on the model.

Local axes: x across, y towards the back, metres. Every part stays inside width x depth.
"""
from __future__ import annotations

# kind -> (default width, default depth, smallest width, smallest depth, preferred place on the plot)
LIBRARY = {
    "swimming_pool": (6.0, 3.0, 2.4, 1.8, "back"),
    "garden": (4.0, 2.0, 1.0, 1.0, "front"),
    "parking": (2.7, 4.8, 2.4, 4.5, "front"),
    "garage": (3.0, 4.8, 2.8, 4.5, "front"),
    "tree": (2.0, 2.0, 0.8, 0.8, "back"),
    "water_tank": (2.0, 2.0, 1.0, 1.0, "back"),
    "compound_wall": (0.0, 0.0, 2.0, 2.0, "centre"),  # sized from the plot
}
DEFAULT_COLOURS = {"swimming_pool": "#2f9fd0", "garden": "#5b8c4a", "parking": "#55585c",
                   "garage": "#e8d3b0", "tree": "#3f7a35", "water_tank": "#c9ccd1", "compound_wall": "#b08d74"}


def parts(kind: str, width: float, depth: float, colour: str | None = None) -> list:
    main = colour or DEFAULT_COLOURS[kind]
    out = []

    def add(shape, size, x, y, z, color, material="matte"):
        out.append({"shape": shape, "size": [round(v, 3) for v in size],
                    "offset": [round(x, 3), round(y, 3), round(z, 3)], "color": color, "material": material})

    w, d = width, depth
    if kind == "swimming_pool":
        rim = min(0.45, w * 0.1, d * 0.14)
        for y in (-(d - rim) / 2, (d - rim) / 2):  # stone coping all round the water
            add("box", (w, rim, 0.45), 0, y, 0, "#e4dccb", "concrete")
        for x in (-(w - rim) / 2, (w - rim) / 2):
            add("box", (rim, d - 2 * rim, 0.45), x, 0, 0, "#e4dccb", "concrete")
        inner_w, inner_d = w - 2 * rim, d - 2 * rim
        add("box", (inner_w, inner_d, 0.08), 0, 0, 0, "#1b6f9c", "matte")  # tiled floor
        add("box", (inner_w, inner_d, 0.24), 0, 0, 0.08, main, "water")
        for i in (1, 2):  # entry steps in one corner
            add("box", (min(0.9, inner_w * 0.25), 0.25, 0.4 - 0.1 * i), -inner_w / 2 + min(0.9, inner_w * 0.25) / 2,
                -inner_d / 2 + 0.25 * i - 0.125, 0.0, "#d5ebf5", "concrete")
        for x in (inner_w / 2 - 0.55, inner_w / 2 - 0.15):  # ladder rails
            add("cylinder", (0.07, 0.07, 1.1), x, inner_d / 2 - 0.05, 0.1, "#c4c9ce", "metal")
        for z in (0.55, 0.85):
            add("box", (0.4, 0.05, 0.04), inner_w / 2 - 0.35, inner_d / 2 - 0.05, z, "#c4c9ce", "metal")
    elif kind == "garden":
        add("box", (w, d, 0.08), 0, 0, 0, main)
        for x in (-w * 0.3, 0, w * 0.3):
            add("sphere", (min(0.6, w * 0.2), min(0.6, d * 0.6), 0.6), x, 0, 0.08, "#3f7a35")
    elif kind == "parking":
        add("box", (w, d, 0.05), 0, 0, 0, main, "concrete")
        for x in (-(w - 0.1) / 2, (w - 0.1) / 2):
            add("box", (0.1, d, 0.02), x, 0, 0.05, "#f2f2ee")
    elif kind == "garage":
        add("box", (w - 0.2, d - 0.4, 2.5), 0, 0, 0, main, "concrete")
        add("box", (w - 0.6, 0.1, 2.1), 0, -d / 2 + 0.22, 0, "#8a8f94", "metal")
        add("box", (w, d - 0.2, 0.15), 0, 0, 2.5, "#3d4247", "concrete")
    elif kind == "tree":
        add("cylinder", (min(0.3, w * 0.2), min(0.3, d * 0.2), 1.4), 0, 0, 0, "#6b4a32", "wood")
        add("sphere", (w, d, min(2.2, w * 1.2)), 0, 0, 1.4, main)
    elif kind == "water_tank":
        for x in (-w * 0.3, w * 0.3):
            for y in (-d * 0.3, d * 0.3):
                add("cylinder", (0.2, 0.2, 3.0), x, y, 0, "#8a8f94", "concrete")
        add("cylinder", (w, d, 1.6), 0, 0, 3.0, main, "concrete")
        add("cone", (w, d, 0.5), 0, 0, 4.6, "#8a8f94", "concrete")
    elif kind == "compound_wall":
        for x in (-(w - 0.15) / 2, (w - 0.15) / 2):
            add("box", (0.15, d, 1.5), x, 0, 0, main, "concrete")
        add("box", (w - 0.3, 0.15, 1.5), 0, (d - 0.15) / 2, 0, main, "concrete")
        gate = min(3.0, w * 0.5)
        side = (w - 0.3 - gate) / 2
        for x in (-(gate + side) / 2, (gate + side) / 2):
            add("box", (side, 0.15, 1.5), x, -(d - 0.15) / 2, 0, main, "concrete")
    return out

"""Renders the opening film in Blender (Cycles) from the app's own planned layout.

blender -b -P render.py -- <assets> <plan.json> <out> <frames|film> [samples] [width]
"""
import json
import math
import random
import sys

import bmesh
import bpy
from mathutils import Vector, noise
from mathutils.geometry import tessellate_polygon

ASSETS, PLAN, OUT, WHAT, *REST = sys.argv[sys.argv.index("--") + 1:]
SAMPLES = int(REST[0]) if REST else 48
WIDTH = int(REST[1]) if len(REST) > 1 else 1600
FPS, LENGTH = 24, 24.0

data = json.load(open(PLAN, encoding="utf-8"))
site, plan = data["site"], data["plan"]
option = plan["options"][0]
services = option["services"]
terrain, earth = site["terrain"], plan["earthwork"]
LEVEL = earth["levels_m"][0]
rng = random.Random(7)

# Everything is built in a frame where the public road runs along x and the land lies towards +y.
(ex0, ey0), (ex1, ey1) = site["edges"][option.get("road_edge", site["default_edge"])]
ang = math.atan2(ey1 - ey0, ex1 - ex0)
ox, oy = (ex0 + ex1) / 2, (ey0 + ey1) / 2
ca, sa = math.cos(-ang), math.sin(-ang)


def P(x, y):
    x, y = x - ox, y - oy
    return (x * ca - y * sa, x * sa + y * ca)


boundary = [P(*p) for p in site["boundary"][:-1]]
BX0, BX1 = min(p[0] for p in boundary), max(p[0] for p in boundary)
BY0, BY1 = min(p[1] for p in boundary), max(p[1] for p in boundary)


def inside(ring, x, y):
    hit, j = False, len(ring) - 1
    for i in range(len(ring)):
        (ax, ay), (bx, by) = ring[i], ring[j]
        if (ay > y) != (by > y) and x < (bx - ax) * (y - ay) / (by - ay) + ax:
            hit = not hit
        j = i
    return hit


def edge_distance(x, y):
    best = 1e9
    for i in range(len(boundary)):
        a, b = Vector(boundary[i - 1]), Vector(boundary[i])
        t = max(0, min(1, (Vector((x, y)) - a).dot(b - a) / (b - a).length_squared))
        best = min(best, (Vector((x, y)) - a - (b - a) * t).length)
    return best


# Survey ground, looked up in the original coordinates.
XS, YS, GROUND = terrain["xs"], terrain["ys"], terrain["ground"]
NX = len(XS) if isinstance(XS, list) else XS
if GROUND and not isinstance(GROUND[0], list):
    GROUND = [GROUND[i:i + NX] for i in range(0, len(GROUND), NX)]


def survey(px, py):
    """Ground height above the finished level at a point of the rotated frame."""
    x, y = px * ca + py * sa + ox, -px * sa + py * ca + oy
    fx = (x - XS[0]) / (XS[1] - XS[0])
    fy = (y - YS[0]) / (YS[1] - YS[0])
    i, j = max(0, min(len(XS) - 2, int(fx))), max(0, min(len(YS) - 2, int(fy)))
    u, v = max(0, min(1, fx - i)), max(0, min(1, fy - j))
    near = [GROUND[j + b][i + a] for a in (0, 1) for b in (0, 1) if GROUND[j + b][i + a] is not None]
    if not near:
        return 0.0
    g = lambda a, b: GROUND[j + b][i + a] if GROUND[j + b][i + a] is not None else sum(near) / len(near)
    return (g(0, 0) * (1 - u) + g(1, 0) * u) * (1 - v) + (g(0, 1) * (1 - u) + g(1, 1) * u) * v - LEVEL


def smooth(a, b, v):
    x = max(0.0, min(1.0, (v - a) / (b - a)))
    return x * x * (3 - 2 * x)


ROAD_Y = -9.5
LAKE = (BX0 - 42, BY1 + 36, 40.0, 24.0)


def lake_r(x, y):
    """1 on the water's edge, smaller inside."""
    cx, cy, rx, ry = LAKE
    wobble = 1 + 0.18 * noise.noise((x / 17, y / 17, 8.0))
    return math.hypot((x - cx) / rx, (y - cy) / ry) / wobble


def natural(x, y):
    """Open country: broken, hilly ground that is only flat where the road and the city stand."""
    n = lambda scale, seed: noise.noise((x / scale + seed, y / scale - seed, seed * 1.7))
    z = n(38, 1) * 7.0 + n(15, 5) * 3.0 + n(6, 9) * 1.1 + n(2.2, 3) * 0.3
    z *= smooth(8, 30, abs(y - ROAD_Y))
    z *= 1 - 0.85 * smooth(95, 135, y) * (1 - smooth(420, 490, y))
    if 1.12 < lake_r(x, y) < 2.1:
        z = max(z, -0.45)
    ridge = 1 - abs(noise.noise((x / 420 + 4, y / 420, 2.0))) * 0.8
    peaks = 0.65 + 0.35 * noise.noise((x / 240, y / 240, 5.0))
    z = z * smooth(0.95, 1.6, lake_r(x, y)) - 2.4 * (1 - smooth(0.8, 1.15, lake_r(x, y)))
    if True:
        flat_ = smooth(52, 68, abs(x)) * (1 - smooth(325, 350, abs(x))) * smooth(-175, -150, y) * (1 - smooth(108, 124, y))
        z *= 1 - 0.85 * flat_ * (1 if x > 0 else smooth(170, 185, -x))
    return z + ridge ** 2 * 34 * peaks * smooth(560, 1150, math.hypot(x, y)) * smooth(60, 260, y)


def rough(x, y):
    """The plot before work: the surveyed shape, heightened for the film, with mounds and gullies."""
    n = lambda scale, seed: noise.noise((x / scale + seed, y / scale, seed))
    own = survey(x, y) * 2.4 + n(17, 6) * 3.6 + n(7, 0) * 1.7 + n(2.2, 3) * 0.35
    edge = smooth(0, 9, edge_distance(x, y))
    return own * edge + natural(x, y) * (1 - edge)


bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene


def collection(name, parent=None):
    c = bpy.data.collections.new(name)
    (parent or scene.collection).children.link(c)
    return c


TOWN, ROUGH, PLANC, BUILT, GUIDE = (collection(n) for n in ("town", "rough", "plan", "built", "guide"))


# ---------------------------------------------------------------- materials
def material(name, colour=(1, 1, 1), tex=None, scale=2.0, rough_=0.8, metal=0.0, emit=0.0, mix=1.0, bump=0.6):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    n, L = m.node_tree.nodes, m.node_tree.links
    bsdf = n["Principled BSDF"]
    lin = [c ** 2.2 for c in colour]
    bsdf.inputs["Base Color"].default_value = (*lin, 1)
    bsdf.inputs["Roughness"].default_value = rough_
    bsdf.inputs["Metallic"].default_value = metal
    if emit:
        bsdf.inputs["Emission Color"].default_value = (*lin, 1)
        bsdf.inputs["Emission Strength"].default_value = emit
    if tex:
        geo = n.new("ShaderNodeNewGeometry")
        mapping = n.new("ShaderNodeMapping")
        mapping.inputs["Scale"].default_value = (1 / scale,) * 3
        L.new(geo.outputs["Position"], mapping.inputs["Vector"])

        def image(kind, data_):
            t = n.new("ShaderNodeTexImage")
            t.image = bpy.data.images.load(f"{ASSETS}/tex/{tex}_{kind}.jpg", check_existing=True)
            t.projection, t.projection_blend = "BOX", 0.25
            if data_:
                t.image.colorspace_settings.name = "Non-Color"
            L.new(mapping.outputs["Vector"], t.inputs["Vector"])
            return t

        diff = image("diff", False)
        tint = n.new("ShaderNodeMix")
        tint.data_type, tint.blend_type = "RGBA", "MULTIPLY"
        tint.inputs["Factor"].default_value = 1.0
        base = n.new("ShaderNodeMix")
        base.data_type = "RGBA"
        base.inputs["Factor"].default_value = mix
        base.inputs["A"].default_value = (0.8, 0.8, 0.8, 1)
        L.new(diff.outputs["Color"], base.inputs["B"])
        L.new(base.outputs["Result"], tint.inputs["A"])
        tint.inputs["B"].default_value = (*lin, 1)
        L.new(tint.outputs["Result"], bsdf.inputs["Base Color"])
        normal = n.new("ShaderNodeNormalMap")
        normal.inputs["Strength"].default_value = bump
        L.new(image("nor", True).outputs["Color"], normal.inputs["Color"])
        L.new(normal.outputs["Normal"], bsdf.inputs["Normal"])
        L.new(image("rough", True).outputs["Color"], bsdf.inputs["Roughness"])
    return m


def wild_ground(name, tint=(1, 1, 1)):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    n, L = m.node_tree.nodes, m.node_tree.links
    bsdf = n["Principled BSDF"]
    pos = n.new("ShaderNodeNewGeometry").outputs["Position"]

    def image(tex, kind, scale, data_=False):
        mp = n.new("ShaderNodeMapping")
        mp.inputs["Scale"].default_value = (1 / scale,) * 3
        L.new(pos, mp.inputs["Vector"])
        t = n.new("ShaderNodeTexImage")
        t.image = bpy.data.images.load(f"{ASSETS}/tex/{tex}_{kind}.jpg", check_existing=True)
        if data_:
            t.image.colorspace_settings.name = "Non-Color"
        L.new(mp.outputs["Vector"], t.inputs["Vector"])
        return t.outputs["Color"]

    def mix(a, b, factor, kind="MIX"):
        x = n.new("ShaderNodeMix")
        x.data_type, x.blend_type = "RGBA", kind
        for socket, value in (("A", a), ("B", b), ("Factor", factor)):
            if isinstance(value, (int, float)):
                x.inputs[socket].default_value = value
            elif isinstance(value, tuple):
                x.inputs[socket].default_value = (*value, 1)
            else:
                L.new(value, x.inputs[socket])
        return x.outputs["Result"]

    def patches(scale, lo, hi, seed):
        mp = n.new("ShaderNodeMapping")
        mp.inputs["Location"].default_value = (seed, seed * 2, 0)
        L.new(pos, mp.inputs["Vector"])
        t = n.new("ShaderNodeTexNoise")
        t.inputs["Scale"].default_value, t.inputs["Detail"].default_value = 1 / scale, 6.0
        L.new(mp.outputs["Vector"], t.inputs["Vector"])
        r = n.new("ShaderNodeMapRange")
        r.interpolation_type = "SMOOTHSTEP"
        r.inputs["From Min"].default_value, r.inputs["From Max"].default_value = lo, hi
        L.new(t.outputs["Fac"], r.inputs["Value"])
        return r.outputs["Result"]

    grain = n.new("ShaderNodeRGBToBW")
    L.new(image("leafy_grass", "diff", 4), grain.inputs["Color"])
    detail = n.new("ShaderNodeMapRange")
    detail.inputs["From Min"].default_value, detail.inputs["From Max"].default_value = 0.0, 0.35
    detail.inputs["To Min"].default_value, detail.inputs["To Max"].default_value = 0.55, 1.35
    L.new(grain.outputs["Val"], detail.inputs["Value"])
    green = mix((0.035, 0.062, 0.018), (0.098, 0.128, 0.040), patches(34, 0.40, 0.60, 41))
    green = mix(green, (0.200, 0.165, 0.070), patches(11, 0.50, 0.68, 5))
    green = mix(green, (0.022, 0.046, 0.014), patches(5, 0.55, 0.68, 17))
    green = mix(green, (0.245, 0.170, 0.095), patches(2.6, 0.63, 0.74, 29))
    colour = mix(green, mix(image("forrest_ground_01", "diff", 6), (1.0, 0.62, 0.36), 1.0, "MULTIPLY"), patches(10, 0.57, 0.66, 3))
    colour = mix(colour, detail.outputs["Result"], 1.0, "MULTIPLY")
    L.new(mix(colour, tint, 1.0, "MULTIPLY"), bsdf.inputs["Base Color"])
    normal = n.new("ShaderNodeNormalMap")
    normal.inputs["Strength"].default_value = 1.0
    L.new(image("forrest_ground_01", "nor", 6, True), normal.inputs["Color"])
    L.new(normal.outputs["Normal"], bsdf.inputs["Normal"])
    bsdf.inputs["Roughness"].default_value = 0.92
    return m


def earth_ground(name):
    m = material(name, (0.80, 0.57, 0.40), "forrest_ground_01", 6, mix=0.85, bump=1.0)
    n, L = m.node_tree.nodes, m.node_tree.links
    bsdf = n["Principled BSDF"]
    base = bsdf.inputs["Base Color"].links[0].from_socket
    pos = n.new("ShaderNodeNewGeometry").outputs["Position"]
    for scale, lo, hi, tone in ((13, 0.42, 0.62, (0.55, 0.47, 0.42)), (3.5, 0.50, 0.68, (1.45, 1.35, 1.2)),
                                (1.1, 0.55, 0.72, (0.6, 0.55, 0.5))):
        t = n.new("ShaderNodeTexNoise")
        t.inputs["Scale"].default_value, t.inputs["Detail"].default_value = 1 / scale, 5.0
        L.new(pos, t.inputs["Vector"])
        r = n.new("ShaderNodeMapRange")
        r.inputs["From Min"].default_value, r.inputs["From Max"].default_value = lo, hi
        L.new(t.outputs["Fac"], r.inputs["Value"])
        x = n.new("ShaderNodeMix")
        x.data_type, x.blend_type = "RGBA", "MULTIPLY"
        L.new(r.outputs["Result"], x.inputs["Factor"])
        L.new(base, x.inputs["A"])
        x.inputs["B"].default_value = (*tone, 1)
        base = x.outputs["Result"]
    L.new(base, bsdf.inputs["Base Color"])
    return m


wild = wild_ground("wild")
soil = material("soil", (0.92, 0.82, 0.68), "forrest_ground_01", 7, mix=0.9)
dirt = material("dirt", (1.0, 0.86, 0.68), "rocks_ground_02", 5)
cleared = earth_ground("cleared")
grass = material("grass", (0.46, 0.57, 0.27), "leafy_grass", 3, mix=0.7)
field = material("field", (0.42, 0.62, 0.20), "leafy_grass", 14, mix=0.6)
asphalt = material("asphalt", (0.72, 0.72, 0.74), "asphalt_02", 4)
paving = material("paving", (0.92, 0.80, 0.70), "brick_wall_006", 1.4, mix=0.6)
concrete = material("concrete", (0.92, 0.9, 0.86), "concrete_floor_02", 3)
townground = material("townground", (0.46, 0.56, 0.36), "concrete_floor_02", 9, mix=0.7)
rockmat = material("rock", (0.72, 0.74, 0.74), "rocks_ground_02", 2.2)
line = material("line", (0.95, 0.95, 0.92), rough_=0.6)
yellow = material("yellow", (0.95, 0.75, 0.2), rough_=0.6)
glass = material("glass", (0.10, 0.16, 0.20), rough_=0.04, metal=0.75)
frame = material("frame", (0.14, 0.14, 0.15), rough_=0.4, metal=0.6)
wood = material("wood", (0.48, 0.30, 0.18), rough_=0.55)
metal = material("metal", (0.62, 0.64, 0.66), rough_=0.3, metal=1.0)
black = material("black", (0.09, 0.09, 0.09), rough_=0.5)
tank = material("tank", (0.93, 0.92, 0.9), rough_=0.5)
solar = material("solar", (0.08, 0.12, 0.3), rough_=0.1, metal=0.6)
roofred = material("roofred", (0.95, 0.66, 0.52), "roof_09", 2.5)
WALLS = [material(f"plaster{i}", c, "white_plaster_02", 2.5, mix=0.35, bump=0.3) for i, c in enumerate([
    (0.95, 0.93, 0.89), (0.93, 0.86, 0.74), (0.86, 0.72, 0.60), (0.80, 0.82, 0.82), (0.96, 0.92, 0.82), (0.74, 0.60, 0.50)])]
ACCENTS = [material(f"accent{i}", c, "white_plaster_02", 2.5, mix=0.35, bump=0.3) for i, c in enumerate([
    (0.62, 0.27, 0.19), (0.30, 0.34, 0.36), (0.78, 0.55, 0.26), (0.36, 0.42, 0.34)])]
CARS = [material(f"car{i}", c, rough_=0.18, metal=0.5) for i, c in enumerate([
    (0.92, 0.92, 0.93), (0.10, 0.11, 0.13), (0.55, 0.07, 0.07), (0.12, 0.24, 0.48), (0.66, 0.68, 0.70)])]
blue = material("blue", (0.15, 0.55, 1.0), emit=4.0)
lit = material("lit", (0.10, 0.16, 0.20), rough_=0.05, metal=0.6)
lamp = material("lamp", (0.93, 0.92, 0.9), rough_=0.4)
for m_lit, tone in ((lit, (1.0, 0.45, 0.09)), (lamp, (1.0, 0.72, 0.38))):
    m_lit.node_tree.nodes["Principled BSDF"].inputs["Emission Color"].default_value = (*tone, 1)
red = material("red", (0.9, 0.12, 0.06), emit=1.0)


# ---------------------------------------------------------------- geometry
def add(name, verts, faces, mat, coll, smooth=False):
    me = bpy.data.meshes.new(name)
    me.from_pydata(verts, [], faces)
    me.materials.append(mat)
    if smooth:
        for p in me.polygons:
            p.use_smooth = True
    ob = bpy.data.objects.new(name, me)
    coll.objects.link(ob)
    return ob


CUBES = {}


def cube_mesh(mat):
    if mat.name not in CUBES:
        bm = bmesh.new()
        bmesh.ops.create_cube(bm, size=1)
        me = bpy.data.meshes.new("cube_" + mat.name)
        bm.to_mesh(me)
        bm.free()
        me.materials.append(mat)
        CUBES[mat.name] = me
    return CUBES[mat.name]


def box(coll, mat, x, y, z, w, d, h, rz=0.0, bevel=0.0):
    """A box standing on z."""
    ob = bpy.data.objects.new("b", cube_mesh(mat))
    ob.location, ob.scale, ob.rotation_euler = (x, y, z + h / 2), (w, d, h), (0, 0, rz)
    coll.objects.link(ob)
    if bevel:
        mod = ob.modifiers.new("bevel", "BEVEL")
        mod.width, mod.segments = bevel, 2
    return ob


def cylinder(coll, mat, x, y, z, r, h, segments=16):
    bm = bmesh.new()
    bmesh.ops.create_cone(bm, cap_ends=True, segments=segments, radius1=r, radius2=r, depth=h)
    me = bpy.data.meshes.new("cyl")
    bm.to_mesh(me)
    bm.free()
    me.materials.append(mat)
    ob = bpy.data.objects.new("cyl", me)
    ob.location = (x, y, z + h / 2)
    coll.objects.link(ob)
    return ob


def polygon(coll, mat, rings, z, thick=0.0):
    """A flat shape with holes, given in the app's coordinates, optionally with a raised edge."""
    loops = [[Vector((*P(*p), 0)) for p in r[:-1]] for r in rings]
    flat = [v for r in loops for v in r]
    faces = [list(t) for t in tessellate_polygon(loops)]
    for t in faces:
        a, b, c = (flat[i] for i in t)
        if (b - a).cross(c - a).z < 0:
            t.reverse()
    n = len(flat)
    verts = [(v.x, v.y, z) for v in flat]
    if thick:
        verts += [(v.x, v.y, z - thick) for v in flat]
        start = 0
        for r in loops:
            for i in range(len(r)):
                a, b = start + i, start + (i + 1) % len(r)
                faces.append([a, b, b + n, a + n])
            start += len(r)
    return add("poly", verts, faces, mat, coll)


def segment(coll, mat, a, b, z, w, h):
    (ax, ay), (bx, by) = a, b
    length = math.hypot(bx - ax, by - ay)
    if length < 0.05:
        return None
    return box(coll, mat, (ax + bx) / 2, (ay + by) / 2, z, length, w, h, math.atan2(by - ay, bx - ax))


# ---------------------------------------------------------------- trees and rocks
def load_model(name, leaf=(0.51, 1.05, 1.1)):
    with bpy.data.libraries.load(f"{ASSETS}/models/{name}/{name}.blend") as (src, dst):
        dst.objects = src.objects
    meshes = [o for o in dst.objects if o and o.type == "MESH"]
    for mat_ in {sl.material for o in meshes for sl in o.material_slots if sl.material and sl.material.use_nodes}:
        nodes, links = mat_.node_tree.nodes, mat_.node_tree.links
        for shader in [x for x in nodes if x.type == "BSDF_PRINCIPLED"]:
            socket = shader.inputs["Base Color"]
            if not socket.is_linked or "trunk" in mat_.name or "bark" in mat_.name:
                continue
            fresh = nodes.new("ShaderNodeHueSaturation")
            fresh.inputs["Hue"].default_value = leaf[0]
            fresh.inputs["Saturation"].default_value, fresh.inputs["Value"].default_value = leaf[1], leaf[2]
            links.new(socket.links[0].from_socket, fresh.inputs["Color"])
            links.new(fresh.outputs["Color"], socket)
    if any("LOD0" in o.name for o in meshes):
        meshes = [o for o in meshes if "LOD1" not in o.name and "LOD2" not in o.name]
    c = bpy.data.collections.new("m_" + name)
    for o in meshes:
        c.objects.link(o)
        o.parent = None
    bpy.context.view_layer.update()
    pts = [o.matrix_world @ Vector(v) for o in meshes for v in o.bound_box]
    lo = Vector((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts)))
    hi = Vector((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts)))
    c.instance_offset = ((lo.x + hi.x) / 2, (lo.y + hi.y) / 2, lo.z)
    print("model", name, len(meshes), "parts", round(hi.z - lo.z, 2), "m high",
          sum(len(o.data.polygons) for o in meshes), "faces")
    return c, hi.z - lo.z


TREES = [load_model("island_tree_02"), load_model("tree_small_02")]
SHRUBS = [load_model("shrub_01"), load_model("shrub_02")]


def plant(coll, model, x, y, z, height, rz=None):
    c, h = model
    e = bpy.data.objects.new("t", None)
    e.instance_type, e.instance_collection = "COLLECTION", c
    e.location = (x, y, z)
    e.rotation_euler = (0, 0, rng.uniform(0, 6.3) if rz is None else rz)
    e.scale = (height / h,) * 3
    coll.objects.link(e)
    return e


def palm_model(seed):
    r = random.Random(seed)
    c = bpy.data.collections.new(f"palm{seed}")
    bark = material(f"palmbark{seed}", (0.45, 0.38, 0.29), rough_=0.95)
    ringm = material(f"palmring{seed}", (0.30, 0.24, 0.17), rough_=0.95)
    shaft = material(f"palmshaft{seed}", (0.30, 0.40, 0.16), rough_=0.5)
    leaves = [material(f"palmleaf{seed}_{i}", col, rough_=0.45) for i, col in enumerate(
        [(0.17, 0.30, 0.09), (0.24, 0.37, 0.11), (0.36, 0.38, 0.13)])]
    height, lean = 6.0, r.uniform(0.3, 0.9)

    def ring_cone(mat, t, rad1, rad2, depth, z):
        bm = bmesh.new()
        bmesh.ops.create_cone(bm, cap_ends=True, segments=12, radius1=rad1, radius2=rad2, depth=depth)
        me = bpy.data.meshes.new("trunk")
        bm.to_mesh(me)
        bm.free()
        me.materials.append(mat)
        ob = bpy.data.objects.new("trunk", me)
        ob.location = (lean * t * t, 0, z)
        c.objects.link(ob)

    for i in range(26):
        t = i / 26
        rad = 0.19 - 0.08 * t + (0.07 if i < 2 else 0)
        ring_cone(bark, t, rad, rad * 0.93, height / 26 * 1.03, height * (i + 0.5) / 26)
        ring_cone(ringm, t, rad * 1.05, rad * 1.05, 0.03, height * (i + 1) / 26)
    ring_cone(shaft, 1.0, 0.14, 0.09, 0.9, height + 0.4)
    crown = Vector((lean, 0, height + 0.75))
    for k in range(19):
        a = k / 19 * 6.283 * 3.1 + r.uniform(-0.25, 0.25)
        age = k / 19  # young fronds stand up, old ones hang
        rise, droop, reach = 1.9 - 1.7 * age, 0.9 + 1.6 * age, r.uniform(2.3, 3.0)
        direction, side_ = Vector((math.cos(a), math.sin(a), 0)), Vector((-math.sin(a), math.cos(a), 0))
        spine = lambda t: crown + direction * reach * t + Vector((0, 0, rise * t * 1.7 - droop * t * t * 1.5))
        verts, faces = [], []
        for i in range(12):
            p0, p1 = spine(i / 12), spine((i + 1) / 12)
            base = len(verts)
            verts += [tuple(p0 - side_ * 0.025), tuple(p0 + side_ * 0.025), tuple(p1 + side_ * 0.02), tuple(p1 - side_ * 0.02)]
            faces.append([base, base + 1, base + 2, base + 3])
        for i in range(34):
            t = 0.08 + i / 34 * 0.92
            long_ = 0.85 * math.sin(math.pi * (t * 0.8 + 0.12))
            along = (spine(min(1, t + 0.05)) - spine(t)).normalized()
            for s_ in (-1, 1):
                p = spine(t)
                out = (side_ * s_ * 0.85 + along * 0.55 - Vector((0, 0, r.uniform(0.25, 0.6)))).normalized()
                mid, tip = p + out * long_ * 0.55, p + out * long_ - Vector((0, 0, long_ * 0.18))
                base = len(verts)
                verts += [tuple(p), tuple(mid - along * 0.045), tuple(tip), tuple(mid + along * 0.045)]
                faces.append([base, base + 1, base + 2, base + 3])
        add("frond", verts, faces, leaves[2 if age > 0.85 else k % 2], c)
    return c, height + 1.4


PALMS = [palm_model(3), palm_model(11)]


def palm_at(coll, x, y, z, height):
    return plant(coll, rng.choice(PALMS), x, y, z, height)


BLOOM = load_model("island_tree_02", (0.3, 1.3, 1.4))

ROCKS = []
for k in range(6):
    bm = bmesh.new()
    bmesh.ops.create_icosphere(bm, subdivisions=4, radius=0.5)
    for v in bm.verts:
        v.co *= 1 + noise.noise(v.co * 2.3 + Vector((k * 9, 0, 0))) * 0.75 + noise.noise(v.co * 7) * 0.18
        v.co.z *= 0.65
    me = bpy.data.meshes.new(f"rock{k}")
    bm.to_mesh(me)
    bm.free()
    me.materials.append(rockmat)
    ROCKS.append(me)


def rock(coll, x, y, z, size):
    ob = bpy.data.objects.new("r", rng.choice(ROCKS))
    ob.location, ob.scale = (x, y, z + size * 0.1), (size,) * 3
    ob.rotation_euler = (rng.uniform(-0.3, 0.3), rng.uniform(-0.3, 0.3), rng.uniform(0, 6.3))
    coll.objects.link(ob)
    return ob


# ---------------------------------------------------------------- buildings
def hip_roof(coll, x, y, z, w, d, rise, rz, over=0.5):
    w, d = w / 2 + over, d / 2 + over
    ridge = max(0.0, w - d)
    ridge_d = max(0.0, d - w)
    local = [(-w, -d, 0), (w, -d, 0), (w, d, 0), (-w, d, 0), (-ridge, -ridge_d, rise), (ridge, ridge_d, rise)]
    c, s_ = math.cos(rz), math.sin(rz)
    verts = [(x + lx * c - ly * s_, y + lx * s_ + ly * c, z + lz) for lx, ly, lz in local]
    if w >= d:
        faces = [[0, 1, 5, 4], [1, 2, 5], [2, 3, 4, 5], [3, 0, 4]]
    else:
        faces = [[0, 1, 4], [1, 2, 5, 4], [2, 3, 5], [3, 0, 4, 5]]
    return add("roof", verts, faces, roofred, coll)


def window(coll, x, y, z, w, h, face, rz, ox_, oy_):
    """A framed pane on the wall facing `face` (local unit vector)."""
    fx, fy = face
    along_w, depth = (w, 0.06) if fy else (0.06, w)
    pane = lit if (math.sin(ox_ * 12.9 + x * 78.2 + z * 37.7 + oy_ * 4.1) * 43758.5453) % 1 < 0.26 else glass
    for mat, grow, out in ((frame, 0.14, 0.02), (pane, 0.0, 0.05)):
        lx, ly = x + fx * out, y + fy * out
        c, s = math.cos(rz), math.sin(rz)
        box(coll, mat, ox_ + lx * c - ly * s, oy_ + lx * s + ly * c, z - grow / 2,
            along_w + (grow if fy else 0), depth + (grow if fx else 0), h + grow, rz)


def house(coll, hx, hy, rz, w, d, z=0.0, floors=2, detail=True, seed=0):
    """A flat-roofed villa; its front faces local -y."""
    r = random.Random(seed)
    wall, accent = r.choice(WALLS), r.choice(ACCENTS)
    c, s = math.cos(rz), math.sin(rz)

    def at(lx, ly):
        return hx + lx * c - ly * s, hy + lx * s + ly * c

    def b(mat, lx, ly, lz, bw, bd, bh, bevel=0.03):
        x, y = at(lx, ly)
        return box(coll, mat, x, y, z + lz, bw, bd, bh, rz, bevel if detail else 0)

    fh = 3.1
    b(concrete, 0, 0, 0, w + 0.3, d + 0.3, 0.35)
    b(wall, 0, 0, 0.35, w, d, fh)
    top = 0.35 + fh
    uw, ud, ux, uy = w, d, 0.0, 0.0
    if floors > 1:
        b(concrete, 0, 0, top, w + 0.2, d + 0.2, 0.18)
        uw, ud = w * r.uniform(0.68, 0.92), d * r.uniform(0.72, 0.88)
        ux, uy = r.choice([-1, 1]) * (w - uw) / 2, (d - ud) / 2
        b(wall, ux, uy, top + 0.18, uw, ud, fh)
        top += 0.18 + fh
    # parapet
    for lx, ly, bw, bd in ((0, -ud / 2, uw, 0.16), (0, ud / 2, uw, 0.16), (-uw / 2, 0, 0.16, ud), (uw / 2, 0, 0.16, ud)):
        b(wall, ux + lx, uy + ly, top, bw, bd, 0.9)
    b(concrete, ux, uy, top, uw - 0.1, ud - 0.1, 0.08)
    b(accent if detail else wall, ux - uw * 0.3, uy + ud * 0.28, top, uw * 0.3, ud * 0.32, 2.4)
    if detail and seed % 2 == 0:
        x, y = at(ux, uy)
        hip_roof(coll, x, y, z + top + 0.9, uw, ud, 1.7, rz)
    x, y = at(ux + uw * 0.25, uy + ud * 0.25)
    if not (detail and seed % 2 == 0):
        cylinder(coll, black if r.random() < 0.7 else tank, x, y, z + top + 0.45, 0.6, 1.1)
        b(concrete, ux + uw * 0.25, uy + ud * 0.25, top, 1.3, 1.3, 0.45)
    if not detail:
        for lv in range(floors):
            face_y = -d / 2 if lv == 0 else uy - ud / 2
            span, mid = (w, 0.0) if lv == 0 else (uw, ux)
            b(concrete, mid, face_y - 0.3, 2.55 + lv * (fh + 0.18), span * 0.9, 0.65, 0.1, 0)
            zz = 1.2 + lv * (fh + 0.18)
            bw, bd, bx, by = (w, d, 0.0, 0.0) if lv == 0 else (uw, ud, ux, uy)
            window(coll, bx - bw / 2, by, zz, 1.3, 1.2, (-1, 0), rz, hx, hy)
            window(coll, bx + bw / 2, by, zz, 1.3, 1.2, (1, 0), rz, hx, hy)
            window(coll, bx, by + bd / 2, zz, 1.3, 1.2, (0, 1), rz, hx, hy)
        b(wood, -w * 0.02, -d / 2 - 0.05, 0.36, 1.1, 0.08, 2.2, 0)
        if floors > 1:
            front = uy - ud / 2
            b(concrete, ux, front - 0.55, fh + 0.38, uw * 0.75, 1.1, 0.14, 0)
            b(accent, ux, front - 1.08, fh + 0.52, uw * 0.75, 0.08, 0.9, 0)
        if r.random() < 0.35:
            x, y = at(ux, uy)
            hip_roof(coll, x, y, z + top + 0.9, uw, ud, 1.9, rz)
        for lv in range(floors):
            for k in (-0.25, 0.25):
                window(coll, k * w if lv == 0 else ux + k * uw, -d / 2 if lv == 0 else uy - ud / 2,
                       1.2 + lv * (fh + 0.18), 1.3, 1.3, (0, -1), rz, hx, hy)
        for k in range(r.randrange(1, 4)):
            b(r.choice([concrete, metal, solar, tank]), ux + r.uniform(-0.32, 0.32) * uw, uy + r.uniform(-0.32, 0.32) * ud,
              top + 0.08, r.uniform(0.6, 1.9), r.uniform(0.6, 1.4), r.uniform(0.2, 0.7), 0)
        for side_x in (-1, 1):
            b(wall if r.random() < 0.5 else accent, side_x * (w / 2 + 1.6), 0, 0, 0.18, d + 2.5, 1.1, 0)
        b(wall, 0, d / 2 + 1.3, 0, w + 3.4, 0.18, 1.1, 0)
        return
    if r.random() < 0.6 and seed % 2:
        for k in range(3):
            b(solar, ux - uw * 0.15 + k * 1.05, uy - ud * 0.2, top + 0.35, 0.95, 1.6, 0.06, 0)
    # front: door, windows, balcony, sunshades
    door_x = -w * 0.24
    window(coll, door_x, -d / 2, 0.36, 1.15, 2.35, (0, -1), rz, hx, hy)
    b(wood, door_x, -d / 2 - 0.09, 0.36, 1.05, 0.05, 2.3)
    b(accent, door_x, -d / 2 - 0.45, 2.85, 1.9, 0.9, 0.14)
    b(lamp, door_x + 0.85, -d / 2 - 0.08, 2.1, 0.16, 0.1, 0.26, 0)
    for k in (-0.11, 0.0, 0.11):
        b(frame, w * 0.22 + w * k, -d / 2 - 0.085, 1.15, 0.05, 0.03, 1.5, 0)
    b(concrete, w * 0.22, -d / 2 - 0.1, 1.05, w * 0.36, 0.2, 0.09, 0)
    window(coll, w * 0.22, -d / 2, 1.15, w * 0.32, 1.5, (0, -1), rz, hx, hy)
    b(concrete, w * 0.22, -d / 2 - 0.22, 2.75, w * 0.38, 0.5, 0.1)
    if floors > 1:
        uf = 0.35 + fh + 0.18
        front = uy - ud / 2
        window(coll, ux, front, uf + 0.1, uw * 0.42, 2.25, (0, -1), rz, hx, hy)
        for k in (-0.105, 0.0, 0.105):
            b(frame, ux + uw * k, front - 0.085, uf + 0.1, 0.05, 0.03, 2.25, 0)
        b(concrete, ux, front - 0.6, uf - 0.12, uw * 0.7, 1.2, 0.14)
        for k in range(12):
            b(frame, ux - uw * 0.34 + k * uw * 0.68 / 11, front - 1.17, uf, 0.04, 0.04, 0.95, 0)
        b(frame, ux, front - 1.17, uf + 0.95, uw * 0.7, 0.07, 0.06, 0)
        b(accent, ux + uw * 0.4, front - 0.12, uf, uw * 0.14, 0.24, fh)
    # side and back windows
    for lv in range(floors):
        zz = 1.3 + lv * (fh + 0.18)
        bw, bd, bx, by = (w, d, 0.0, 0.0) if lv == 0 else (uw, ud, ux, uy)
        for k in (-0.22, 0.22):
            window(coll, bx - bw / 2, by + k * bd, zz, 1.2, 1.15, (-1, 0), rz, hx, hy)
            window(coll, bx + bw / 2, by + k * bd, zz, 1.2, 1.15, (1, 0), rz, hx, hy)
            window(coll, bx + k * bw, by + bd / 2, zz, 1.2, 1.15, (0, 1), rz, hx, hy)


def profile(coll, mat, pts, width, x, y, z, rz, bevel):
    """A side outline (x along the car, z up) given some width."""
    n = len(pts)
    verts = [(px, -width / 2, pz) for px, pz in pts] + [(px, width / 2, pz) for px, pz in pts]
    faces = [list(range(n)), list(range(2 * n - 1, n - 1, -1))]
    faces += [[i, i + n, (i + 1) % n + n, (i + 1) % n] for i in range(n)]
    ob = add("body", verts, faces, mat, coll)
    ob.location, ob.rotation_euler = (x, y, z), (0, 0, rz)
    mod = ob.modifiers.new("bevel", "BEVEL")
    mod.width, mod.segments, mod.limit_method = bevel, 3, "ANGLE"
    return ob


def car(coll, x, y, rz, z=0.0, mat=None):
    mat = mat or rng.choice(CARS)
    c, s = math.cos(rz), math.sin(rz)
    at = lambda lx, ly: (x + lx * c - ly * s, y + lx * s + ly * c)
    profile(coll, mat, [(-2.12, 0.34), (2.1, 0.34), (2.18, 0.68), (1.95, 0.86), (1.05, 0.98), (-1.75, 1.02), (-2.14, 0.9)],
            1.82, x, y, z, rz, 0.14)
    profile(coll, glass, [(-1.72, 1.0), (1.05, 0.97), (0.36, 1.45), (-1.02, 1.49)], 1.62, x, y, z, rz, 0.1)
    profile(coll, mat, [(-1.08, 1.45), (0.42, 1.42), (0.2, 1.54), (-0.9, 1.56)], 1.6, x, y, z, rz, 0.05)
    for ly in (-0.62, 0.62):
        px, py = at(2.17, ly)
        box(coll, lamp, px, py, z + 0.62, 0.05, 0.34, 0.11, rz)
        px, py = at(-2.14, ly)
        box(coll, red, px, py, z + 0.72, 0.05, 0.36, 0.11, rz)
    for lx in (-1.38, 1.38):
        for ly in (-0.84, 0.84):
            for mat_, rad, thick in ((black, 0.36, 0.24), (metal, 0.21, 0.26)):
                px, py = at(lx, ly)
                w = cylinder(coll, mat_, px, py, z, rad, thick, 20)
                w.rotation_euler = (math.pi / 2, 0, rz)
                w.location.z = z + 0.36


def pole(coll, x, y, rz, z=0.0):
    cylinder(coll, metal, x, y, z, 0.09, 6.0, 8)
    box(coll, metal, x + math.cos(rz) * 0.6, y + math.sin(rz) * 0.6, z + 5.9, 1.3, 0.12, 0.1, rz)
    box(coll, lamp, x + math.cos(rz) * 1.2, y + math.sin(rz) * 1.2, z + 5.82, 0.45, 0.24, 0.1, rz)


# ---------------------------------------------------------------- roadside country, with the city beyond
MAIN_Y, MAIN_W = ROAD_Y, 11.0
terrain_shape = []  # (before, after) height of each country vertex


def axis(lo, hi):
    """Grid lines: fine around the plot, coarser with distance."""
    out, v = [0.0], 0.0
    for direction, limit in ((1, hi), (-1, lo)):
        v = 0.0
        while abs(v) < abs(limit):
            d = abs(v)
            v += direction * (1.1 if d < 70 else 2.5 if d < 160 else 7 if d < 420 else 28)
            out.append(v)
    return sorted(out)


def nearest_edge(x, y):
    best = None
    for k in range(len(boundary)):
        a, b = Vector(boundary[k - 1]), Vector(boundary[k])
        t = max(0, min(1, (Vector((x, y)) - a).dot(b - a) / (b - a).length_squared))
        q = a + (b - a) * t
        d = (q - Vector((x, y))).length
        if best is None or d < best[0]:
            best = (d, q)
    return best


def country():
    xs, ys = axis(-2100, 2100), axis(-700, 1800)
    verts, index, faces = [], {}, []

    def vid(i, j):
        if (i, j) not in index:
            x, y = xs[i], ys[j]
            d = 1e9
            if BX0 - 20 < x < BX1 + 20 and BY0 - 20 < y < BY1 + 20:
                d, q = nearest_edge(x, y)
                if inside(boundary, x, y):
                    (x, y), d = (q.x, q.y), 0.0
            z = natural(x, y)
            # once the plot is level, the ground beside it is banked down to meet it
            after = z * smooth(0.3, 14, d)
            index[(i, j)] = len(verts)
            terrain_shape.append((z, after))
            verts.append((x, y, z))
        return index[(i, j)]

    for i in range(len(xs) - 1):
        for j in range(len(ys) - 1):
            if not all(inside(boundary, xs[a_], ys[b_]) for a_ in (i, i + 1) for b_ in (j, j + 1)):
                faces.append([vid(i, j), vid(i + 1, j), vid(i + 1, j + 1), vid(i, j + 1)])
    ob = add("land", verts, faces, townground, TOWN, smooth=True)
    ob.data.materials.clear()
    ob.data.materials.append(wild)
    ob.data.materials.append(material("hills", (0.14, 0.24, 0.30), rough_=1.0))
    for poly in ob.data.polygons:
        if math.hypot(poly.center.x, poly.center.y) > 540:
            poly.material_index = 1
    return ob


def road(along_x, at, width, start, end, markings=True):
    mid, length = (start + end) / 2, end - start
    place = lambda off, z, w, h, mat: box(TOWN, mat, mid if along_x else at + off, at + off if along_x else mid, z,
                                          length if along_x else w, w if along_x else length, h)
    place(0, -0.5, width, 0.53, asphalt)
    for s_ in (-1, 1):
        place(s_ * (width / 2 + 0.8), -0.5, 1.6, 0.56, paving)
    if markings:
        for i in range(int(length // 6)):
            p = start + i * 6 + 1.5
            box(TOWN, yellow if at == MAIN_Y else line, p if along_x else at, at if along_x else p, 0.035,
                3.0 if along_x else 0.14, 0.14 if along_x else 3.0, 0.004)


def tree_at(x, y, low, high):
    plant(TOWN, BLOOM if rng.random() < 0.09 else rng.choice(TREES), x, y, natural(x, y) - 0.15, rng.uniform(low, high))


TUFTS, fields = [], []


def in_field(x, y):
    return any(a <= x <= c_ and b <= y <= d for a, b, c_, d in fields)


def surroundings():
    country_ob = country()
    road(True, MAIN_Y, MAIN_W, -900, 900)
    for s_ in (-1, 1):
        box(TOWN, line, 0, MAIN_Y + s_ * (MAIN_W / 2 - 0.35), 0.035, 1800, 0.12, 0.004)
    openings = [P(g["x"], g["y"])[0] for g in services["gates"]]
    for i in range(-200, 200):
        x = i * 3.0
        if any(abs(x - g) < 6 for g in openings):
            continue
        box(TOWN, concrete, x, MAIN_Y, 0.0, 3.02, 1.5, 0.22)
        box(TOWN, grass, x, MAIN_Y, 0.2, 3.02, 1.2, 0.08)
        if i % 3 == 0 and abs(x) < 260:
            palm_at(TOWN, x, MAIN_Y, 0.25, rng.uniform(4.2, 5.2))
        elif i % 3 == 1:
            plant(TOWN, SHRUBS[0], x, MAIN_Y, 0.28, rng.uniform(0.5, 0.8))
    water = material("water", (0.10, 0.19, 0.17), rough_=0.08, metal=0.25)
    wn, wl = water.node_tree.nodes, water.node_tree.links
    ripple = wn.new("ShaderNodeTexNoise")
    ripple.inputs["Scale"].default_value, ripple.inputs["Detail"].default_value = 0.7, 3.0
    wl.new(wn.new("ShaderNodeNewGeometry").outputs["Position"], ripple.inputs["Vector"])
    wave = wn.new("ShaderNodeBump")
    wave.inputs["Strength"].default_value, wave.inputs["Distance"].default_value = 0.25, 0.25
    wl.new(ripple.outputs["Fac"], wave.inputs["Height"])
    wl.new(wave.outputs["Normal"], wn["Principled BSDF"].inputs["Normal"])
    ring_ = [(LAKE[0] + math.cos(a / 60 * 6.283) * LAKE[2] * 1.5, LAKE[1] + math.sin(a / 60 * 6.283) * LAKE[3] * 1.5, -0.9) for a in range(60)]
    add("lake", ring_, [list(range(60))], water, TOWN)
    for i in range(2600):
        a = rng.uniform(0, 6.283)
        k = rng.uniform(0.94, 1.16)
        x, y = LAKE[0] + math.cos(a) * LAKE[2] * k * 1.05, LAKE[1] + math.sin(a) * LAKE[3] * k * 1.05
        if 0.97 < lake_r(x, y) < 1.14:
            if i % 9 == 0:
                rock(TOWN, x, y, natural(x, y), rng.uniform(0.4, 1.3))
            else:
                plant(TOWN, rng.choice(SHRUBS), x, y, natural(x, y) - 0.1, rng.uniform(0.5, 1.5))
    for i in range(90):
        a = i / 90 * 6.283
        x, y = LAKE[0] + math.cos(a) * LAKE[2] * 1.22, LAKE[1] + math.sin(a) * LAKE[3] * 1.22
        if i % 2:
            palm_at(TOWN, x, y, natural(x, y) - 0.1, rng.uniform(5, 8))
        else:
            tree_at(x + rng.uniform(-3, 3), y + rng.uniform(-3, 3), 4, 6.5)
    # the city starts a short way behind and to both sides
    streets_x = [i * 46 for i in range(-9, 10)]
    for x in streets_x:
        road(False, x, 6.5, 136, 420, False)
    road(False, -148, 7.0, MAIN_Y + 8, 136)
    for y in range(136, 430, 46):
        road(True, y, 6.5, -414, 414, False)
    for x0 in streets_x[:-1]:
        for y0 in range(136, 400, 46):
            for i in range(3):
                for j in range(2):
                    x, y = x0 + 9 + i * 14, y0 + 13 + j * 20
                    seed = rng.randrange(1 << 30)
                    pick = rng.random()
                    if pick < 0.12:
                        tree_at(x, y, 5, 8)
                    elif pick < 0.34 and y > 170:
                        tower(x, y, rng.randrange(4, 8), seed)
                    else:
                        house(TOWN, x, y, 0 if j == 0 else math.pi, rng.uniform(8, 11), rng.uniform(8, 12),
                              floors=rng.choice([1, 2, 2, 3]), detail=False, seed=seed)
                    if rng.random() < 0.5:
                        tree_at(x + 6.5, y + rng.uniform(-6, 6), 4, 7)
    # a few buildings along the road, farther from the plot
    for x, y in ((-112, 12), (-128, 14), (-176, 13), (-196, 11), (-222, 13), (132, 13), (150, 12), (206, 14), (228, 12),
                 (-70, -28), (-150, -27), (96, -30), (118, -29), (182, -28), (-240, -29), (262, 12)):
        house(TOWN, x, y, 0 if y > 0 else math.pi, rng.uniform(9, 12), rng.uniform(8, 10),
              floors=rng.choice([1, 2, 2]), detail=False, seed=rng.randrange(1 << 30))
    # street trees, lights and traffic
    for i in range(-55, 56):
        x = i * 9 + 4
        if i % 2 == 0:
            palm_at(TOWN, x, MAIN_Y - MAIN_W / 2 - 2.6, 0, rng.uniform(5.5, 7.5))
        else:
            plant(TOWN, BLOOM if i % 5 == 0 else rng.choice(TREES), x, MAIN_Y - MAIN_W / 2 - 3.2, 0, rng.uniform(4.5, 6))
        if i % 3 == 0:
            pole(TOWN, x + 3, MAIN_Y - MAIN_W / 2 - 0.9, math.pi / 2)
    for x, lane in ((-150, -2.6), (-92, 2.6), (-41, -2.6), (18, 2.6), (57, -2.6), (121, 2.6), (188, -2.6), (-230, 2.6)):
        car(TOWN, x, MAIN_Y + lane, 0 if lane < 0 else math.pi, 0.03)
    # patchwork fields and dirt tracks, as seen around any town
    crops = [material(f"crop{i}", col, "forrest_ground_01", 5, mix=0.55) for i, col in enumerate(
        [(0.62, 0.50, 0.34), (0.74, 0.62, 0.34), (0.40, 0.50, 0.20), (0.52, 0.36, 0.24), (0.30, 0.42, 0.18)])]

    def drape(mat, x0, y0, x1, y1, lift):
        nx_, ny_ = max(1, int((x1 - x0) / 2.2)), max(1, int((y1 - y0) / 2.2))
        verts = [(x0 + (x1 - x0) * i / nx_, y0 + (y1 - y0) * j / ny_) for j in range(ny_ + 1) for i in range(nx_ + 1)]
        verts = [(px, py, natural(px, py) + lift) for px, py in verts]
        faces = [[j * (nx_ + 1) + i, j * (nx_ + 1) + i + 1, (j + 1) * (nx_ + 1) + i + 1, (j + 1) * (nx_ + 1) + i]
                 for j in range(ny_) for i in range(nx_)]
        add("field", verts, faces, mat, TOWN, smooth=True)

    for fx0 in (-330, -292, -254, -216, -178, 62, 100, 138, 176, 214, 252, 290):
        for fy0 in (-150, -118, -86, -54, 22, 54, 86):
            if rng.random() < 0.35:
                continue
            mat = rng.choice(crops)
            w_, h_ = rng.uniform(28, 35), rng.uniform(22, 29)
            drape(mat, fx0, fy0, fx0 + w_, fy0 + h_, 0.09)
            fields.append((fx0 - 1, fy0 - 1, fx0 + w_ + 1, fy0 + h_ + 1))
            for k in range(1, int(h_ / 2.4) if rng.random() < 0.4 else 1):
                drape(soil, fx0 + 0.8, fy0 + k * 2.4, fx0 + w_ - 0.8, fy0 + k * 2.4 + 0.45, 0.13)
            for k in range(int(w_ / 3.5)):
                if rng.random() < 0.6:
                    plant(TOWN, rng.choice(SHRUBS), fx0 + k * 3.5, fy0 - 0.8, natural(fx0 + k * 3.5, fy0) - 0.1, rng.uniform(0.7, 1.5))
    drape(dirt, BX0 - 17, MAIN_Y + 8, BX0 - 14, 128, 0.12)
    drape(dirt, BX1 + 24, MAIN_Y + 8, BX1 + 26.6, 128, 0.12)
    # grass tufts close to the camera so the ground is not a flat carpet
    tuft = bpy.data.collections.new("tuft")
    blade_mats = [material(f"blade{i}", col, rough_=0.7) for i, col in enumerate([(0.28, 0.37, 0.14), (0.52, 0.46, 0.25)])]
    for m_ in range(2):
        verts, faces = [], []
        for i in range(60):
            a, rad = rng.uniform(0, 6.283), rng.uniform(0, 0.35)
            bx_, by_, hh = math.cos(a) * rad, math.sin(a) * rad, rng.uniform(0.14, 0.38)
            bend = rng.uniform(0.04, 0.16)
            n_ = len(verts)
            verts += [(bx_ - 0.014, by_, 0), (bx_ + 0.014, by_, 0), (bx_ + math.cos(a) * bend, by_ + math.sin(a) * bend, hh)]
            faces.append([n_, n_ + 1, n_ + 2])
        sub_ = bpy.data.collections.new(f"tuftm{m_}")
        add("tuft", verts, faces, blade_mats[m_], sub_)
        TUFTS.append((sub_, 0.3))
    count = 0
    while count < 26000:
        x, y = rng.uniform(BX0 - 110, BX1 + 110), rng.uniform(-100, 100)
        if abs(y - MAIN_Y) < 8.6 or (BX0 - 2 < x < BX1 + 2 and BY0 - 1 < y < BY1 + 2) or lake_r(x, y) < 1.05 or in_field(x, y):
            continue
        count += 1
        dry = noise.noise((x / 9, y / 9, 12)) > 0.15
        plant(TOWN, TUFTS[1 if dry else 0], x, y, natural(x, y) - 0.03, rng.uniform(0.22, 0.55))
    # trees, bushes and boulders over the open country
    made = 0
    while made < 11000:
        x, y = rng.gauss(BX0 / 2 + BX1 / 2, 130), rng.uniform(-260, 620)
        if abs(y - MAIN_Y) < 12 or (128 < y < 426 and abs(x) < 418):
            continue
        if BX0 - 2 < x < BX1 + 2 and BY0 - 1 < y < BY1 + 2:
            continue
        if lake_r(x, y) < 1.12 or in_field(x, y):
            continue
        clump = noise.noise((x / 26, y / 26, 4))
        if clump < -0.05 and rng.random() < 0.8:
            continue
        made += 1
        kind = rng.random()
        if kind < 0.34:
            tree_at(x, y, 3.5, 7.5)
        elif kind < 0.8:
            plant(TOWN, rng.choice(SHRUBS), x, y, natural(x, y) - 0.1, rng.uniform(0.6, 1.9))
        else:
            rock(TOWN, x, y, natural(x, y), 0.4 + rng.random() ** 3 * 3.2)
    return country_ob


def tower(x, y, floors, seed):
    r = random.Random(seed)
    wall, accent = r.choice(WALLS), r.choice(ACCENTS)
    w, d = r.uniform(11, 15), r.uniform(10, 13)
    box(TOWN, wall, x, y, 0, w, d, floors * 3.1)
    bays = r.choice([3, 4])
    for f in range(floors):
        z = f * 3.1
        box(TOWN, concrete, x, y, z + 3.0, w + 0.2, d + 0.2, 0.14)
        for face in (-1, 1):
            for k in range(bays):
                wx = x - w / 2 + (k + 0.5) * w / bays
                pane = lit if r.random() < 0.16 else glass
                box(TOWN, frame, wx, y + face * d / 2, z + 0.8, w / bays * 0.62, 0.08, 1.75)
                box(TOWN, pane, wx, y + face * (d / 2 + 0.04), z + 0.87, w / bays * 0.55, 0.06, 1.6)
            for k in (-0.22, 0.22):
                pane = lit if r.random() < 0.16 else glass
                box(TOWN, pane, x + face * (w / 2 + 0.02), y + k * d, z + 0.9, 0.08, 1.5, 1.5)
        for k in range(bays):
            if k % 2 == seed % 2:
                wx = x - w / 2 + (k + 0.5) * w / bays
                box(TOWN, concrete, wx, y - d / 2 - 0.55, z + 0.1, w / bays * 0.9, 1.1, 0.12)
                box(TOWN, accent, wx, y - d / 2 - 1.08, z + 0.2, w / bays * 0.9, 0.07, 0.95)
    top = floors * 3.1 + 0.1
    for lx, ly, bw, bd in ((0, -d / 2, w, 0.2), (0, d / 2, w, 0.2), (-w / 2, 0, 0.2, d), (w / 2, 0, 0.2, d)):
        box(TOWN, wall, x + lx, y + ly, top, bw, bd, 1.0)
    box(TOWN, accent, x - w * 0.2, y, top, w * 0.3, d * 0.35, 2.4)
    for k in range(3):
        cylinder(TOWN, black if k else tank, x + w * 0.08 + k * 1.5, y + d * 0.22, top, 0.6, 1.2)
    for k in range(4):
        box(TOWN, solar, x + w * 0.05 + k * 1.15, y - d * 0.2, top + 0.4, 1.0, 1.8, 0.06)


country_ob = surroundings()


# ---------------------------------------------------------------- the land before work
def ground_grid(coll, mat, height, step=0.45, lift=0.0):
    nx, ny = int((BX1 - BX0) / step) + 2, int((BY1 - BY0) / step) + 2
    verts, index, faces = [], {}, []

    def vid(i, j):
        if (i, j) not in index:
            x, y = BX0 + i * step, BY0 + j * step
            if not inside(boundary, x, y):
                # pull outside corners onto the boundary so the edge is clean
                best = None
                for k in range(len(boundary)):
                    a, b = Vector(boundary[k - 1]), Vector(boundary[k])
                    t = max(0, min(1, (Vector((x, y)) - a).dot(b - a) / (b - a).length_squared))
                    q = a + (b - a) * t
                    if best is None or (q - Vector((x, y))).length < best[0]:
                        best = ((q - Vector((x, y))).length, q)
                x, y = best[1]
            index[(i, j)] = len(verts)
            verts.append((x, y, height(x, y) + lift))
        return index[(i, j)]

    for i in range(nx - 1):
        for j in range(ny - 1):
            if any(inside(boundary, BX0 + (i + a_) * step, BY0 + (j + b_) * step) for a_ in (0, 0.5, 1) for b_ in (0, 0.5, 1)):
                faces.append([vid(i, j), vid(i + 1, j), vid(i + 1, j + 1), vid(i, j + 1)])
    return add("ground", verts, faces, mat, coll, smooth=True)


ground = ground_grid(PLANC, wild, rough)
flat_z = [(v.co.x, v.co.y, v.co.z) for v in ground.data.vertices]

# a soil skirt under the plot edge closes the joint between the plot and the country
skirt_points = []
for k in range(len(boundary)):
    a, b = boundary[k - 1], boundary[k]
    count = int(math.dist(a, b) // 0.55) + 1
    skirt_points += [(a[0] + (b[0] - a[0]) * i / count, a[1] + (b[1] - a[1]) * i / count) for i in range(count)]
skirt_z = [rough(*p) for p in skirt_points]
m_ = len(skirt_points)
skirt = add("skirt", [(x, y, z) for (x, y), z in zip(skirt_points, skirt_z)] +
            [(x, y, z - 2.0) for (x, y), z in zip(skirt_points, skirt_z)],
            [[i, (i + 1) % m_, (i + 1) % m_ + m_, i + m_] for i in range(m_)], wild, TOWN)

standing = []  # (object, x): everything that is cleared away
def scatter(count, test, make):
    made = tries = 0
    while made < count and tries < count * 30:
        tries += 1
        x, y = rng.uniform(BX0, BX1), rng.uniform(BY0, BY1)
        if inside(boundary, x, y) and edge_distance(x, y) > 0.8 and test(x, y):
            standing.append((make(x, y, rough(x, y)), x))
            made += 1


# things just outside the plot ride down with the bank
near = [(o, o.location.z) for o in TOWN.objects
        if BX0 - 15 < o.location.x < BX1 + 15 and BY0 - 15 < o.location.y < BY1 + 15 and o.location.y > ROAD_Y + 9]
scatter(34, lambda x, y: noise.noise((x / 11, y / 11, 2)) > 0.05,
        lambda x, y, z: plant(ROUGH, rng.choice(TREES), x, y, z - 0.1, rng.uniform(3, 6.5)))
scatter(520, lambda x, y: noise.noise((x / 8, y / 8, 5)) > -0.1,
        lambda x, y, z: plant(ROUGH, rng.choice(SHRUBS), x, y, z - 0.05, rng.uniform(0.35, 1.5)))
scatter(340, lambda x, y: noise.noise((x / 7, y / 7, 8)) > 0.0,
        lambda x, y, z: rock(ROUGH, x, y, z, 0.25 + rng.random() ** 3 * 2.2))


# ---------------------------------------------------------------- earthworks
work = []  # objects seen only while the land is cleared and levelled
jcb = material("jcb", (0.96, 0.68, 0.08), rough_=0.4, metal=0.2)
track_mat = material("tyre", (0.36, 0.25, 0.18), rough_=0.95)


def excavator(x, y, rz):
    c_, s_ = math.cos(rz), math.sin(rz)
    at = lambda lx, ly: (x + lx * c_ - ly * s_, y + lx * s_ + ly * c_)
    made = set(ROUGH.objects)
    for ly in (-1.05, 1.05):
        box(ROUGH, black, *at(0, ly), 0.0, 4.4, 0.6, 0.85, rz, 0.3)
    box(ROUGH, jcb, *at(-0.3, 0), 0.9, 3.0, 2.2, 1.0, rz, 0.2)
    box(ROUGH, jcb, *at(-1.6, 0), 0.9, 0.8, 2.2, 1.3, rz, 0.35)
    box(ROUGH, glass, *at(0.2, 0.55), 1.9, 1.5, 1.0, 1.35, rz, 0.12)
    box(ROUGH, jcb, *at(0.2, 0.55), 3.25, 1.6, 1.1, 0.12, rz, 0.04)

    def arm(p0, p1, th):
        dx, dz = p1[0] - p0[0], p1[1] - p0[1]
        o = box(ROUGH, jcb, *at((p0[0] + p1[0]) / 2, -0.35), (p0[1] + p1[1]) / 2 - th / 2, math.hypot(dx, dz), th * 0.8, th, rz, 0.08)
        o.rotation_euler = (0, -math.atan2(dz, dx), rz)

    arm((0.8, 1.7), (3.4, 3.9), 0.55)
    arm((3.4, 3.9), (5.1, 1.3), 0.4)
    box(ROUGH, frame, *at(5.25, -0.35), 0.35, 1.1, 1.3, 0.85, rz, 0.25)
    return [o for o in ROUGH.objects if o not in made]


def tipper(x, y, rz):
    c_, s_ = math.cos(rz), math.sin(rz)
    at = lambda lx, ly: (x + lx * c_ - ly * s_, y + lx * s_ + ly * c_)
    made = set(ROUGH.objects)
    box(ROUGH, frame, *at(0, 0), 0.7, 6.0, 1.3, 0.35, rz, 0.05)
    box(ROUGH, jcb, *at(2.2, 0), 1.0, 1.8, 2.3, 1.9, rz, 0.35)
    box(ROUGH, glass, *at(2.95, 0), 2.0, 0.4, 2.1, 0.75, rz, 0.15)
    box(ROUGH, ACCENTS[1], *at(-0.9, 0), 1.15, 3.8, 2.3, 1.2, rz, 0.1)
    box(ROUGH, soil, *at(-0.9, 0), 2.3, 3.3, 1.9, 0.4, rz, 0.3)
    for lx in (-2.1, -0.8, 2.2):
        for ly in (-1.05, 1.05):
            w = cylinder(ROUGH, black, *at(lx, ly), 0.0, 0.58, 0.45, 20)
            w.rotation_euler = (math.pi / 2, 0, rz)
            w.location.z = 0.58
    return [o for o in ROUGH.objects if o not in made]


def heap(x, y, size):
    bm = bmesh.new()
    bmesh.ops.create_cone(bm, cap_ends=False, segments=36, radius1=0.5, radius2=0.04, depth=0.5)
    bmesh.ops.subdivide_edges(bm, edges=bm.edges[:], cuts=4, use_grid_fill=True)
    for v in bm.verts:
        v.co *= 1 + noise.noise(v.co * 5 + Vector((x, y, 0))) * 0.3 + noise.noise(v.co * 17) * 0.1
    me = bpy.data.meshes.new("heap")
    bm.to_mesh(me)
    bm.free()
    me.materials.append(cleared)
    ob = bpy.data.objects.new("heap", me)
    ob.location, ob.scale = (x, y, size * 0.2), (size, size * 0.85, size * 0.85)
    ROUGH.objects.link(ob)
    return [ob]


mx, my = (BX0 + BX1) / 2, (BY0 + BY1) / 2
machines = []
for dx, dy, turn in ((-13, 6, 0.6), (11, -5, 2.5)):
    machines += excavator(mx + dx, my + dy, turn)
for dx, dy, turn in ((-2, -10, 0.15), (17, 10, 3.6)):
    machines += tipper(mx + dx, my + dy, turn)
for dx, dy, size in ((-19, 1, 4.5), (-7, 12, 3.2), (5, 2, 2.6), (15, -12, 3.8), (2, -3, 2.0), (-12, -9, 2.8)):
    machines += heap(mx + dx, my + dy, size)
for k in range(9):
    x0, y0, a = rng.uniform(BX0 + 6, BX1 - 6), rng.uniform(BY0 + 6, BY1 - 6), rng.uniform(0, 6.3)
    bend = rng.uniform(-0.09, 0.09)
    for i in range(34):
        a += bend
        x0, y0 = x0 + math.cos(a) * 0.9, y0 + math.sin(a) * 0.9
        if not inside(boundary, x0, y0) or edge_distance(x0, y0) < 1.6:
            break
        for side_ in (-0.7, 0.7):
            machines.append(box(ROUGH, track_mat, x0 - math.sin(a) * side_, y0 + math.cos(a) * side_, 0.0,
                                0.95, 0.34, 0.035, a))
work = [(o, o.location.z) for o in machines]


# ---------------------------------------------------------------- the plan on the ground
planned = []  # (object, x): revealed by the sweep
def keep(before, coll):
    for o in coll.objects:
        if o not in before:
            planned.append((o, o.location.x if o.type != "MESH" or o.location.length else
                            sum(v.co.x for v in o.data.vertices) / len(o.data.vertices)))


before = set(PLANC.objects)
for rings in option["park"]:
    polygon(PLANC, grass, rings, 0.05, 0.06)
for rings in option["amenity"]:
    polygon(PLANC, grass, rings, 0.052, 0.06)
for plot in option["plots"]:
    polygon(PLANC, grass, plot["rings"], 0.06, 0.07)
    pts = [P(*p) for p in plot["rings"][0]]
    for a, b in zip(pts, pts[1:]):
        segment(PLANC, line, a, b, 0.06, 0.16, 0.03)
# every plot gets its number and a stone at each corner, as on a real layout site
for number, plot in enumerate(option["plots"], 1):
    pts = [P(*p) for p in plot["rings"][0][:-1]]
    cx_, cy_ = sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts)
    cu = bpy.data.curves.new("plot", "FONT")
    cu.body, cu.size, cu.align_x, cu.align_y = str(number), 2.6, "CENTER", "CENTER"
    cu.materials.append(line)
    text = bpy.data.objects.new("plot", cu)
    text.location = (cx_, cy_, 0.09)
    PLANC.objects.link(text)
    for px, py in pts:
        box(PLANC, concrete, px, py, 0.05, 0.32, 0.32, 0.55, 0, 0.05)
        box(PLANC, red, px, py, 0.6, 0.34, 0.34, 0.08)
for rings in option["roads"]:
    polygon(PLANC, asphalt, rings, 0.09, 0.1)
for rings in services["footpaths"]:
    polygon(PLANC, paving, rings, 0.16, 0.1)
for ln in services["water"]:
    pts = [P(*p) for p in ln]
    for a, b in zip(pts, pts[1:]):
        segment(PLANC, line, a, b, 0.09, 0.1, 0.008)
for gate in services["gates"]:
    gx, gy = P(gate["x"], gate["y"])
    box(PLANC, asphalt, gx, (gy + MAIN_Y + MAIN_W / 2) / 2, -0.01, gate["width"], gy - (MAIN_Y + MAIN_W / 2) + 1.2, 0.1)
keep(before, PLANC)


# ---------------------------------------------------------------- the development
rising = []  # (parent empty, x, delay)
def group(x, y):
    c = collection(f"g{len(rising)}", BUILT)
    return c


def grow(c, x):
    parent = bpy.data.objects.new("grow", None)
    BUILT.objects.link(parent)
    for o in c.objects:
        o.parent = parent
    rising.append((parent, x, (x - BX0) / (BX1 - BX0) * 0.7 + rng.random() * 0.15))


roads_local = [[[P(*p) for p in r] for r in rings] for rings in option["roads"]]


def on_road(x, y):
    return any(inside(r[0], x, y) and not any(inside(h, x, y) for h in r[1:]) for r in roads_local)


for n, plot in enumerate(option["plots"]):
    p = [Vector(P(*q)) for q in plot["rings"][0][:4]]
    centre = sum(p, Vector((0, 0))) / 4
    sides = []
    for i in range(4):
        a, b = p[i], p[(i + 1) % 4]
        out = (a + b) / 2 - centre
        depth = out.length * 2
        out.normalize()
        sides.append((on_road(*((a + b) / 2 + out * 2)), out, depth, (b - a).length))
    road, out, depth, width = next((s for s in sides if s[0]), sides[0])
    rz = math.atan2(out.x, -out.y)  # local -y points at the road
    side = Vector((-out.y, out.x))
    c = group(centre.x, centre.y)
    home = centre - out * depth * 0.06
    house(c, home.x, home.y, rz, width * 0.74, depth * 0.62, 0.12, floors=2, detail=True, seed=100 + n * 7)
    # compound wall with a gate towards the road
    for s in (-1, 1):
        a = centre + side * s * (width / 2 - 0.12)
        segment(c, WALLS[0], tuple(a - out * depth / 2), tuple(a + out * depth / 2), 0.1, 0.18, 1.2)
    back = centre - out * (depth / 2 - 0.1)
    segment(c, WALLS[0], tuple(back - side * width / 2), tuple(back + side * width / 2), 0.1, 0.18, 1.2)
    front = centre + out * (depth / 2 - 0.12)
    segment(c, WALLS[2], tuple(front - side * width / 2), tuple(front - side * width * 0.12), 0.1, 0.2, 1.2)
    segment(c, frame, tuple(front - side * width * 0.1), tuple(front + side * width * 0.28), 0.1, 0.07, 1.25)
    segment(c, WALLS[2], tuple(front + side * width * 0.3), tuple(front + side * width / 2), 0.1, 0.2, 1.2)
    drive = centre + out * depth * 0.36 + side * width * 0.1
    box(c, paving, drive.x, drive.y, 0.1, width * 0.34, depth * 0.24, 0.05, rz)
    if n % 3 != 1:
        car(c, drive.x - out.x * 0.2, drive.y - out.y * 0.2, math.atan2(out.y, out.x), 0.14)
    for k in range(5):
        q = front - out * 0.55 - side * (width * 0.42 - k * 0.45)
        plant(c, rng.choice(SHRUBS), q.x, q.y, 0.1, rng.uniform(0.45, 0.75))
    if n % 2 == 0:
        q = centre + out * depth * 0.34 - side * width * 0.3
        plant(c, TREES[1], q.x, q.y, 0.1, rng.uniform(3.8, 4.8))
    q = centre + out * (depth / 2 + 0.75) - side * width * 0.33
    palm_at(c, q.x, q.y, 0.15, rng.uniform(4.0, 4.8))
    q = centre + out * (depth / 2 + 0.75) + side * width * 0.33
    plant(c, BLOOM if n % 3 == 0 else TREES[1], q.x, q.y, 0.15, rng.uniform(3.2, 4.2))
    grow(c, centre.x)

# park, trees and shared buildings
for rings in option["park"]:
    ring = [P(*p) for p in rings[0]]
    xs, ys = [p[0] for p in ring], [p[1] for p in ring]
    c = group(0, 0)
    y = min(ys) + 2
    while y < max(ys):
        x = min(xs) + 2
        while x < max(xs):
            qx, qy = x + rng.uniform(-1.2, 1.2), y + rng.uniform(-1.2, 1.2)
            if inside(ring, qx, qy) and inside(ring, qx + 1.2, qy) and inside(ring, qx - 1.2, qy):
                if rng.random() < 0.6:
                    plant(c, rng.choice(TREES), qx, qy, 0.1, rng.uniform(3.5, 6))
                else:
                    plant(c, rng.choice(SHRUBS), qx, qy, 0.1, rng.uniform(0.5, 1.1))
            x += 4.2
        y += 4.6
    grow(c, sum(xs) / len(xs))
for u in services["utilities"]:
    ux_, uy_ = P(u["x"], u["y"])
    c = group(ux_, uy_)
    rz = u["angle"] - ang
    w, d = u["w"], u["d"]
    if u["kind"] == "club":
        house(c, ux_, uy_, rz, w * 0.92, d * 0.9, 0.1, floors=1, detail=True, seed=5)
        box(c, roofred, ux_, uy_, 4.55, w + 0.8, d + 0.8, 0.25, rz, 0.05)
    elif u["kind"] == "tank":
        for dx in (-1.2, 1.2):
            for dy in (-1.2, 1.2):
                cylinder(c, concrete, ux_ + dx, uy_ + dy, 0.1, 0.18, 8.5, 10)
        cylinder(c, tank, ux_, uy_, 8.6, 2.1, 3.2, 32)
        cylinder(c, ACCENTS[1], ux_, uy_, 9.9, 2.13, 0.5, 32)
    elif u["kind"] == "cabin":
        house(c, ux_, uy_, rz, w, d, 0.1, floors=1, detail=False, seed=9)
    elif u["kind"] == "transformer":
        box(c, concrete, ux_, uy_, 0.1, w, d, 0.15, rz)
        box(c, metal, ux_, uy_, 0.25, 1.4, 1.1, 1.6, rz, 0.06)
        for i in range(9):
            segment(c, frame, (ux_ - w / 2 + i * w / 8, uy_ - d / 2), (ux_ - w / 2 + i * w / 8 + 0.08, uy_ - d / 2), 0.1, 0.08, 1.5)
    elif u["kind"] == "stp":
        box(c, concrete, ux_, uy_, 0.1, w, d, 0.7, rz, 0.05)
        for i in (-1, 0, 1):
            box(c, solar, ux_ + i * w * 0.3, uy_, 0.78, w * 0.24, d * 0.7, 0.05, rz)
    elif u["kind"] == "play":
        box(c, dirt, ux_, uy_, 0.08, w, d, 0.05, rz)
        for dx in (-1.6, 1.6):
            cylinder(c, ACCENTS[0], ux_ + dx, uy_, 0.1, 0.09, 2.4, 8)
        box(c, ACCENTS[0], ux_, uy_, 2.45, 3.4, 0.14, 0.14)
        for dx in (-0.6, 0.6):
            box(c, wood, ux_ + dx, uy_, 0.7, 0.55, 0.3, 0.06)
    grow(c, ux_)
for x, y, facing in services["poles"]:
    px, py = P(x, y)
    c = group(px, py)
    pole(c, px, py, facing - ang, 0.15)
    grow(c, px)
# compound wall and entrance
c = group(0, 0)
for ln in services["wall"]:
    pts = [P(*p) for p in ln]
    for a, b in zip(pts, pts[1:]):
        segment(c, WALLS[0], a, b, 0.0, 0.25, 1.8)
        segment(c, ACCENTS[0], a, b, 1.8, 0.34, 0.12)
        length = math.dist(a, b)
        for i in range(int(length // 4) + 1):
            t = min(1, i * 4 / max(length, 0.1))
            box(c, WALLS[1], a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, 0, 0.45, 0.45, 2.1)
grow(c, BX0 + 1)
for gate in services["gates"]:
    gx, gy = P(gate["x"], gate["y"])
    c = group(gx, gy)
    half = gate["width"] / 2
    for s in (-1, 1):
        box(c, WALLS[4], gx + s * half, gy, 0, 1.5, 1.5, 6.0, 0, 0.08)
        box(c, concrete, gx + s * half, gy, 6.0, 1.9, 1.9, 0.25, 0, 0.05)
        hip_roof(c, gx + s * half, gy, 6.25, 1.5, 1.5, 1.0, 0, 0.35)
        palm_at(c, gx + s * (half + 1.6), gy - 1.0, 0, 6.5)
        plant(c, BLOOM, gx + s * (half + 3.8), gy - 0.4, 0, 3.6)
    box(c, WALLS[4], gx, gy, 4.3, gate["width"], 0.8, 1.2, 0, 0.06)
    box(c, ACCENTS[3], gx, gy - 0.42, 4.5, gate["width"] * 0.66, 0.08, 0.8)
    hip_roof(c, gx, gy, 5.5, gate["width"] - 1.2, 0.8, 0.8, 0, 0.3)
    cu = bpy.data.curves.new("name", "FONT")
    cu.body, cu.size, cu.align_x, cu.align_y = "AAKAR ENCLAVE", 0.62, "CENTER", "CENTER"
    cu.materials.append(line)
    text = bpy.data.objects.new("name", cu)
    text.location, text.rotation_euler = (gx, gy - 0.48, 4.9), (math.pi / 2, 0, 0)
    c.objects.link(text)
    grow(c, gx)


# ---------------------------------------------------------------- guides: boundary line and sweep
guides = []
ring = boundary + boundary[:1]
for a, b in zip(ring, ring[1:]):
    n = int(math.dist(a, b) // 1.0) + 1
    for i in range(n):
        p = [(a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t) for t in (i / n, (i + 1) / n)]
        za, zb = rough(*p[0]) + 0.45, rough(*p[1]) + 0.45
        o = box(GUIDE, red, (p[0][0] + p[1][0]) / 2, (p[0][1] + p[1][1]) / 2, (za + zb) / 2,
                math.dist(*p) + 0.12, 0.32, 0.14, math.atan2(p[1][1] - p[0][1], p[1][0] - p[0][0]))
        guides.append(o)
guide_z = [o.location.z for o in guides]
sweep = box(GUIDE, blue, BX0, (BY0 + BY1) / 2, 2.6, 0.22, BY1 - BY0 + 3, 0.18)
points = []
step = 0.95
y = BY0
while y < BY1:
    x = BX0
    while x < BX1:
        qx, qy = x + rng.uniform(-0.3, 0.3), y + rng.uniform(-0.3, 0.3)
        if inside(boundary, qx, qy):
            points.append((qx, qy, rough(qx, qy) + 0.3))
        x += step
    y += step
dots = [box(GUIDE, blue, px, py, pz, 0.13, 0.13, 0.13) for px, py, pz in points]


# ---------------------------------------------------------------- evening lamps
evening_lights = []


def glow(x, y, z, power, radius=0.35):
    data_ = bpy.data.lights.new("glow", "POINT")
    data_.color, data_.shadow_soft_size, data_.energy = (1.0, 0.62, 0.28), radius, 0.0
    ob = bpy.data.objects.new("glow", data_)
    ob.location = (x, y, z)
    scene.collection.objects.link(ob)
    evening_lights.append((data_, power))


for x, y, facing in services["poles"]:
    px, py = P(x, y)
    glow(px + math.cos(facing - ang) * 1.2, py + math.sin(facing - ang) * 1.2, 5.6, 260)
for i in range(-12, 13):
    glow(i * 12 + 7, MAIN_Y - MAIN_W / 2 + 0.3, 5.6, 340)
for gate in services["gates"]:
    gx, gy = P(gate["x"], gate["y"])
    glow(gx, gy - 1.3, 4.0, 200)
    for s_ in (-1, 1):
        glow(gx + s_ * gate["width"] * 0.62, gy - 1.2, 0.6, 90, 0.15)
for u in services["utilities"]:
    if u["kind"] in ("club", "play"):
        ux_, uy_ = P(u["x"], u["y"])
        glow(ux_, uy_ - u["d"] * 0.7, 2.6, 180)


# ---------------------------------------------------------------- light, camera, render
world = bpy.data.worlds.new("sky")
scene.world = world
world.use_nodes = True
n, L = world.node_tree.nodes, world.node_tree.links
coords = n.new("ShaderNodeTexCoord")


def sky_image(name, spin):
    env = n.new("ShaderNodeTexEnvironment")
    env.image = bpy.data.images.load(f"{ASSETS}/{name}")
    turn = n.new("ShaderNodeMapping")
    turn.inputs["Rotation"].default_value = (0, 0, math.radians(spin))
    L.new(coords.outputs["Generated"], turn.inputs["Vector"])
    L.new(turn.outputs["Vector"], env.inputs["Vector"])
    return env.outputs["Color"]


skies = n.new("ShaderNodeMix")
skies.data_type = "RGBA"
L.new(sky_image("sky_day.hdr", 120), skies.inputs["A"])
L.new(sky_image("sky_eve.hdr", 200), skies.inputs["B"])
def rgb_mix(a, b, factor):
    x = n.new("ShaderNodeMix")
    x.data_type = "RGBA"
    for key, value in (("A", a), ("B", b), ("Factor", factor)):
        if isinstance(value, tuple):
            x.inputs[key].default_value = (*value, 1)
        elif isinstance(value, float):
            x.inputs[key].default_value = value
        else:
            L.new(value, x.inputs[key])
    return x


up = n.new("ShaderNodeSeparateXYZ")
L.new(coords.outputs["Generated"], up.inputs["Vector"])


def band(lo, hi):
    r = n.new("ShaderNodeMapRange")
    r.interpolation_type = "SMOOTHSTEP"
    r.inputs["From Min"].default_value, r.inputs["From Max"].default_value = lo, hi
    L.new(up.outputs["Z"], r.inputs["Value"])
    return r.outputs["Result"]


day_low = rgb_mix((0.66, 0.78, 0.92), (0.22, 0.42, 0.78), band(0.0, 0.16))
eve_low = rgb_mix((1.6, 0.62, 0.16), (0.95, 0.30, 0.28), band(0.035, 0.085))
eve_high = rgb_mix(eve_low.outputs["Result"], (0.09, 0.14, 0.40), band(0.08, 0.17))
seen = rgb_mix(day_low.outputs["Result"], eve_high.outputs["Result"], 0.0)
# soft streaks of cloud
stretch_ = n.new("ShaderNodeMapping")
stretch_.inputs["Scale"].default_value = (1.6, 1.6, 14.0)
L.new(coords.outputs["Generated"], stretch_.inputs["Vector"])
cloud_noise = n.new("ShaderNodeTexNoise")
cloud_noise.inputs["Scale"].default_value, cloud_noise.inputs["Detail"].default_value = 2.2, 8.0
L.new(stretch_.outputs["Vector"], cloud_noise.inputs["Vector"])
cover = n.new("ShaderNodeMapRange")
cover.inputs["From Min"].default_value, cover.inputs["From Max"].default_value = 0.48, 0.72
L.new(cloud_noise.outputs["Fac"], cover.inputs["Value"])
cloud_colour = rgb_mix((1.05, 1.05, 1.08), (1.5, 0.72, 0.42), 0.0)
clouded = rgb_mix(seen.outputs["Result"], cloud_colour.outputs["Result"], cover.outputs["Result"])
rays = n.new("ShaderNodeLightPath")
chosen_sky = rgb_mix(skies.outputs["Result"], clouded.outputs["Result"], rays.outputs["Is Camera Ray"])
L.new(chosen_sky.outputs["Result"], n["Background"].inputs["Color"])
sun_data = bpy.data.lights.new("sun", "SUN")
sun_data.energy, sun_data.color, sun_data.angle = 4.2, (1.0, 0.89, 0.74), math.radians(1.5)
sun = bpy.data.objects.new("sun", sun_data)
sun.rotation_euler = (math.radians(66), 0, math.radians(-62))
scene.collection.objects.link(sun)
world.mist_settings.start, world.mist_settings.depth = 100, 3200
world.mist_settings.falloff = "LINEAR"

cam_data = bpy.data.cameras.new("cam")
cam_data.lens, cam_data.clip_end = 29, 6000
cam = bpy.data.objects.new("cam", cam_data)
scene.collection.objects.link(cam)
scene.camera = cam

scene.render.engine = "CYCLES"
prefs = bpy.context.preferences.addons["cycles"].preferences
try:
    prefs.compute_device_type = "OPTIX"
    prefs.get_devices()
except (TypeError, RuntimeError):
    pass
gpu = any(d.type == "OPTIX" for d in prefs.devices)
for d in prefs.devices:
    d.use = d.type == "OPTIX"
    print("device", d.name, d.type, d.use)
cy = scene.cycles
cy.device, cy.samples, cy.use_adaptive_sampling, cy.adaptive_threshold = "GPU" if gpu else "CPU", SAMPLES, True, 0.02
cy.use_denoising, cy.denoiser, cy.max_bounces = True, "OPTIX" if gpu else "OPENIMAGEDENOISE", 6
scene.render.resolution_x, scene.render.resolution_y = WIDTH, WIDTH * 9 // 16
scene.render.image_settings.file_format, scene.render.image_settings.quality = "JPEG", 94
scene.render.use_persistent_data = True
scene.view_settings.view_transform = "AgX"
scene.view_settings.look = "AgX - Medium High Contrast"
scene.view_settings.exposure = 0.3

# distance haze
scene.view_layers[0].use_pass_mist = True
scene.use_nodes = True
tree = scene.node_tree
tree.nodes.clear()
layers = tree.nodes.new("CompositorNodeRLayers")
haze = tree.nodes.new("CompositorNodeMixRGB")
haze.inputs[2].default_value = (0.36, 0.54, 0.80, 1)
amount = tree.nodes.new("CompositorNodeMath")
amount.operation = "MULTIPLY"
amount.inputs[1].default_value = 1.6
sky_mask = tree.nodes.new("CompositorNodeMath")
sky_mask.operation = "LESS_THAN"
sky_mask.inputs[1].default_value = 0.999
both = tree.nodes.new("CompositorNodeMath")
both.operation = "MULTIPLY"
out_node = tree.nodes.new("CompositorNodeComposite")
tree.links.new(layers.outputs["Mist"], amount.inputs[0])
tree.links.new(layers.outputs["Mist"], sky_mask.inputs[0])
tree.links.new(amount.outputs[0], both.inputs[0])
tree.links.new(sky_mask.outputs[0], both.inputs[1])
tree.links.new(both.outputs[0], haze.inputs[0])
tree.links.new(layers.outputs["Image"], haze.inputs[1])
bloom = tree.nodes.new("CompositorNodeGlare")
bloom.glare_type = "FOG_GLOW"
for key, value in (("Threshold", 1.6), ("Strength", 0.55), ("Size", 0.55)):
    if key in bloom.inputs:
        bloom.inputs[key].default_value = value
tree.links.new(haze.outputs[0], bloom.inputs[0])
grade = tree.nodes.new("CompositorNodeHueSat")
tree.links.new(bloom.outputs[0], grade.inputs["Image"])
grade.inputs["Saturation"].default_value = 0.94
tree.links.new(grade.outputs["Image"], out_node.inputs[0])


def ease(t, a, b):
    x = max(0, min(1, (t - a) / (b - a)))
    return x * x * (3 - 2 * x)


def show(o, yes):
    # writing a value, even an unchanged one, costs a scene update
    if o.hide_render == yes:
        o.hide_render = not yes


shape_now = [None]
cut_now = [None]


def pose(t, camera_t=None):
    dusk = ease(t, 17.0, 22.5)
    skies.inputs["Factor"].default_value = dusk
    seen.inputs["Factor"].default_value = dusk
    cloud_colour.inputs["Factor"].default_value = dusk
    n["Background"].inputs["Strength"].default_value = 0.75 - 0.1 * dusk
    sun_data.energy = 4.2 + 1.8 * dusk
    sun_data.color = (1.0, 0.89 - 0.34 * dusk, 0.74 - 0.52 * dusk)
    sun.rotation_euler = (math.radians(62 + 14 * dusk), 0, math.radians(-62 - 22 * dusk))
    for m_lit, power in ((lit, 3.2), (lamp, 9.0)):
        m_lit.node_tree.nodes["Principled BSDF"].inputs["Emission Strength"].default_value = power * dusk
    scene.view_settings.exposure = 0.3 + 0.18 * dusk
    for data_, power in evening_lights:
        data_.energy = power * dusk
    haze.inputs[2].default_value = (0.36 + 0.34 * dusk, 0.54 - 0.22 * dusk, 0.80 - 0.50 * dusk, 1)
    clear, flat, paint = ease(t, 6.8, 9.0), ease(t, 9.0, 11.4), ease(t, 12.4, 14.8)
    build = max(0, min(1, (t - 15.0) / 5.6))
    at = lambda k: BX0 - 1 + (BX1 - BX0 + 2) * k
    for o, x in standing:
        show(o, x > at(clear) or clear <= 0)
    if shape_now[0] != flat:
        shape_now[0] = flat
        for v, (x, y, z) in zip(ground.data.vertices, flat_z):
            v.co.z = z * (1 - flat) + 0.0 * flat
        ground.data.update()
        for v, (before_z, after_z) in zip(country_ob.data.vertices, terrain_shape):
            v.co.z = before_z * (1 - flat) + after_z * flat
        country_ob.data.update()
        for o, z in near:
            d = 0 if inside(boundary, o.location.x, o.location.y) else edge_distance(o.location.x, o.location.y)
            o.location.z = z - natural(o.location.x, o.location.y) * flat * (1 - smooth(0.3, 14, d))
        for i, v in enumerate(skirt.data.vertices):
            v.co.z = skirt_z[i % m_] * (1 - flat) - (2.0 if i >= m_ else 0.02)
        skirt.data.update()
        for o, z in zip(guides, guide_z):
            o.location.z = z * (1 - flat) + 0.5 * flat
    cut = at(clear) if clear > 0 else -1e9
    if cut != cut_now[0]:
        cut_now[0] = cut
        ground.data.polygons.foreach_set("material_index", [1 if x < cut else 0 for x in centres_x])
        ground.data.update()
    for o, z in work:
        # they arrive as clearing passes, ride the ground down and leave before the layout
        show(o, t > 7.4 and t < 12.4 and o.location.x < at(clear) - 1)
        ride = rough(o.location.x, o.location.y) * (1 - flat)
        o.location.z = z + ride + 0.03
    for o, x in planned:
        show(o, paint > 0 and x < at(paint))
    for parent, x, delay in rising:
        k = max(0, min(1, (build * 1.3 - delay) / 0.3))
        e = 0 if k == 0 else 1 + 2.0 * (k - 1) ** 3 + 1.0 * (k - 1) ** 2
        parent.scale.z = max(0.001, e)
        for o in parent.children:
            show(o, k > 0)
    scan = ease(t, 2.4, 5.4)
    drawn = ease(t, 0.8, 2.8)
    for i, o in enumerate(guides):
        show(o, i < drawn * len(guides) and t < 12.4 and camera_t is None)
    for o, (px, py, _) in zip(dots, points):
        show(o, 2.4 < t < 6.4 and px < at(scan) and camera_t is None)
    active = next((k for k in (scan, clear, paint, build) if 0.001 < k < 0.999), None)
    show(sweep, active is not None and camera_t is None)
    if active is not None:
        sweep.location.x = at(active)
    # camera: comes down the street side, then rises and turns to read the plan
    T = t if camera_t is None else camera_t
    u = ease(T, 0, 22)
    azimuth = math.radians(-40 + 58 * u)
    distance = 134 - 18 * ease(T, 14, 23)
    height = 26 + 38 * ease(T, 5, 13) - 23 * ease(T, 15, 23)
    target = Vector((0, (BY0 + BY1) / 2 + 8 + 9 * ease(T, 15, 23) - 8 * ease(T, 6, 11) * (1 - ease(T, 15, 19)), 4.0 + 5.0 * ease(T, 15, 23)))
    cam_data.lens = 29 - 4.5 * ease(T, 14, 23)
    cam.location = target + Vector((math.sin(azimuth) * distance, -math.cos(azimuth) * distance, height))
    cam.rotation_euler = (target - cam.location).to_track_quat("-Z", "Y").to_euler()
    # leave room for the headline on the left while the film runs
    cam_data.shift_x = -0.1 if camera_t is None else 0.0


ground.data.materials.append(cleared)
centres_x = [p.center.x for p in ground.data.polygons]
STILLS = {"before": (0.4, 23), "scan": (4.6, None), "level": (10.2, None), "layout": (14.9, None), "after": (23.0, 23),
          "intro": (23.0, None)}


def render(name, t, camera_t=None):
    pose(t, camera_t)
    scene.render.filepath = f"{OUT}/{name}.jpg"
    bpy.ops.render.render(write_still=True)
    print("rendered", name, flush=True)


if WHAT == "film":
    import os
    for f in range(int(FPS * LENGTH)):
        if not os.path.exists(f"{OUT}/{f:04d}.jpg"):
            render(f"{f:04d}", f / FPS)
else:
    for name in WHAT.split(","):
        render(name, *STILLS[name])

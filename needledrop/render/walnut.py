"""Blender scene for the walnut hi-fi deck. Run: blender -b --factory-startup -P walnut.py -- <white.png> <folder>
Writes, for 12", 10" and 7" records, the deck with a blank white label and the same with the arm at each step across the
record, plus meta.json saying where things are. pack.py turns these into what the app ships. One unit is 10 cm."""
import json
import math
import os
import sys

import bpy
from mathutils import Vector

ART, OUT = sys.argv[sys.argv.index("--") + 1:][:2]
# inches: record radius, label radius
SIZES = {12: (1.51, 0.50), 10: (1.25, 0.50), 7: (0.875, 0.455)}

bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
deck = []                                                    # what the camera has to fit in


def material(name, colour=(0.5, 0.5, 0.5), metal=0.0, rough=0.4, **more):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    b = m.node_tree.nodes["Principled BSDF"]
    for key, value in {"Base Color": (*colour, 1), "Metallic": metal, "Roughness": rough, **more}.items():
        b.inputs[key].default_value = value
    return m


def node(m, kind, **props):
    n = m.node_tree.nodes.new(kind)
    for k, v in props.items():
        setattr(n, k, v)
    return n


def link(m, a, b):
    m.node_tree.links.new(a, b)


def ramp(m, stops):
    n = node(m, "ShaderNodeValToRGB")
    e = n.color_ramp.elements
    while len(e) < len(stops):
        e.new(0.5)
    for element, (at, colour) in zip(e, stops):
        element.position, element.color = at, (*colour, 1)
    return n


def noise(m, scale, detail=8.0, stretch=(1, 1, 1), rough=0.6):
    co, mapping = node(m, "ShaderNodeTexCoord"), node(m, "ShaderNodeMapping")
    mapping.inputs["Scale"].default_value = stretch
    n = node(m, "ShaderNodeTexNoise")
    n.inputs["Scale"].default_value, n.inputs["Detail"].default_value, n.inputs["Roughness"].default_value = scale, detail, rough
    link(m, co.outputs["Object"], mapping.inputs["Vector"])
    link(m, mapping.outputs["Vector"], n.inputs["Vector"])
    return n


def bump(m, height, strength, distance=0.01):
    n = node(m, "ShaderNodeBump")
    n.inputs["Strength"].default_value, n.inputs["Distance"].default_value = strength, distance
    link(m, height, n.inputs["Height"])
    link(m, n.outputs["Normal"], m.node_tree.nodes["Principled BSDF"].inputs["Normal"])


def walnut():
    m = material("walnut", rough=0.42, **{"Coat Weight": 0.18, "Coat Roughness": 0.18})
    b = m.node_tree.nodes["Principled BSDF"]
    warp = noise(m, 0.9, 6, (0.35, 2.2, 2.2))
    grain = noise(m, 2.2, 12, (0.12, 5.0, 5.0), 0.68)
    mix = node(m, "ShaderNodeMath", operation="ADD")
    link(m, warp.outputs["Fac"], mix.inputs[0])
    link(m, grain.outputs["Fac"], mix.inputs[1])
    half = node(m, "ShaderNodeMath", operation="MULTIPLY")
    half.inputs[1].default_value = 0.5
    link(m, mix.outputs[0], half.inputs[0])
    colours = ramp(m, [(0.38, (0.018, 0.006, 0.002)), (0.46, (0.085, 0.030, 0.010)), (0.52, (0.045, 0.015, 0.005)), (0.60, (0.160, 0.062, 0.022))])
    link(m, half.outputs[0], colours.inputs["Fac"])
    link(m, colours.outputs["Color"], b.inputs["Base Color"])
    bump(m, noise(m, 30, 4, (0.15, 3, 3)).outputs["Fac"], 0.12)
    return m


def brushed(name, colour, rough, rings=False):
    m = material(name, colour, 1.0, rough)
    fine = noise(m, 6, 3, (0.4, 40, 1) if not rings else (8, 8, 8))
    bump(m, fine.outputs["Fac"], 0.08, 0.004)
    return m


CHROME = material("chrome", (0.78, 0.79, 0.82), 1.0, 0.08)
ALU = brushed("aluminium", (0.55, 0.56, 0.58), 0.34)
SATIN = material("satin", (0.62, 0.63, 0.66), 1.0, 0.26)
BLACK = material("black", (0.008, 0.008, 0.009), 0.0, 0.32)
RUBBER = material("rubber", (0.012, 0.012, 0.013), 0.0, 0.75)
RED = material("red", (0.55, 0.004, 0.012), 0.0, 0.12, **{"Coat Weight": 1.0})
WOOD = walnut()


def finish(o, m, bevel=0.0, segments=3, smooth=True):
    o.data.materials.append(m)
    if bevel:
        mod = o.modifiers.new("bevel", "BEVEL")
        mod.width, mod.segments, mod.limit_method = bevel, segments, "ANGLE"
    if smooth:
        for p in o.data.polygons:
            p.use_smooth = True
        o.data.set_sharp_from_angle(angle=math.radians(35))
    return o


def box(size, at, m, bevel=0.02, turn=0.0):
    bpy.ops.mesh.primitive_cube_add(size=1, location=at, rotation=(0, 0, turn))
    o = bpy.context.object
    for v in o.data.vertices:
        v.co = Vector((v.co.x * size[0], v.co.y * size[1], v.co.z * size[2]))
    return finish(o, m, bevel)


def disc(radius, low, high, m, at=(0, 0), bevel=0.01, sides=192):
    bpy.ops.mesh.primitive_cylinder_add(vertices=sides, radius=radius, depth=high - low, location=(at[0], at[1], (low + high) / 2))
    return finish(bpy.context.object, m, bevel)


def rod(points, radius, m):
    curve = bpy.data.curves.new("rod", "CURVE")
    curve.dimensions, curve.bevel_depth, curve.bevel_resolution, curve.use_fill_caps = "3D", radius, 8, True
    s = curve.splines.new("BEZIER")
    s.bezier_points.add(len(points) - 1)
    for p, co in zip(s.bezier_points, points):
        p.co, p.handle_left_type, p.handle_right_type = co, "AUTO", "AUTO"
    o = bpy.data.objects.new("rod", curve)
    scene.collection.objects.link(o)
    o.data.materials.append(m)
    return o


# ---- the plinth, its feet and knobs (top of the plinth is z = 0)
deck.append(box((4.55, 3.65, 0.52), (0.28, 0, -0.26), WOOD, 0.07))
for x in (-1.72, 2.28):
    for y in (-1.5, 1.5):
        disc(0.2, -0.66, -0.52, BLACK, (x, y))
for i, x in enumerate((-1.72, -1.40)):
    disc(0.125, 0.0, 0.03, SATIN, (x, -1.56), 0.008)
    disc(0.10, 0.03, 0.15, ALU, (x, -1.56), 0.02)
    box((0.012, 0.07, 0.008), (x, -1.53, 0.153), BLACK, 0.002)

# ---- platter with its strobe dots, the mat and the record
disc(1.64, 0.02, 0.20, ALU, bevel=0.025)
for i in range(120):
    a = i * math.tau / 120
    bpy.ops.mesh.primitive_uv_sphere_add(radius=0.014, segments=8, ring_count=5, location=(1.641 * math.cos(a), 1.641 * math.sin(a), 0.11))
    finish(bpy.context.object, BLACK)
disc(1.56, 0.20, 0.225, RUBBER)

vinyl = material("vinyl", (0.0025, 0.0025, 0.003), 0.0, 0.26, **{"Anisotropic": 0.9, "IOR": 1.5, "Specular IOR Level": 0.16})
tangent = node(vinyl, "ShaderNodeTangent", direction_type="RADIAL", axis="Z")
link(vinyl, tangent.outputs["Tangent"], vinyl.node_tree.nodes["Principled BSDF"].inputs["Tangent"])
co, far = node(vinyl, "ShaderNodeTexCoord"), node(vinyl, "ShaderNodeVectorMath", operation="LENGTH")
link(vinyl, co.outputs["Object"], far.inputs[0])


def along(scale):
    """Noise that only changes outwards from the centre: rings."""
    mul = node(vinyl, "ShaderNodeMath", operation="MULTIPLY")
    mul.inputs[1].default_value = scale
    link(vinyl, far.outputs["Value"], mul.inputs[0])
    n = node(vinyl, "ShaderNodeTexNoise", noise_dimensions="1D")
    n.inputs["Scale"].default_value, n.inputs["Detail"].default_value = 1.0, 2.0
    link(vinyl, mul.outputs[0], n.inputs["W"])
    return n


shine = ramp(vinyl, [(0.35, (0.22, 0.22, 0.22)), (0.65, (0.32, 0.32, 0.32))])
link(vinyl, along(38).outputs["Fac"], shine.inputs["Fac"])
link(vinyl, shine.outputs["Color"], vinyl.node_tree.nodes["Principled BSDF"].inputs["Roughness"])
bump(vinyl, along(95).outputs["Fac"], 0.06, 0.004)
label = material("label", rough=0.5)
image = node(label, "ShaderNodeTexImage", image=bpy.data.images.load(os.path.abspath(ART)), extension="EXTEND")
co, mapping = node(label, "ShaderNodeTexCoord"), node(label, "ShaderNodeMapping")
mapping.inputs["Scale"].default_value = (1 / 1.0, 1 / 1.0, 1)
mapping.inputs["Location"].default_value = (0.5, 0.5, 0)
link(label, co.outputs["Object"], mapping.inputs["Vector"])
link(label, mapping.outputs["Vector"], image.inputs["Vector"])
link(label, image.outputs["Color"], label.node_tree.nodes["Principled BSDF"].inputs["Base Color"])
GAP = material("gap", (0.012, 0.012, 0.013), 0.0, 0.12)


def record(radius, labelled):
    """The record and its label; returns them so that they can be taken away again."""
    made = [disc(radius, 0.225, 0.249, vinyl, bevel=0.008)]
    for ring in (0.60, 0.89, 1.13, radius - 0.05):          # the smoother gaps between tracks, and the lead in
        if labelled + 0.06 < ring < radius - 0.03:
            bpy.ops.mesh.primitive_torus_add(major_radius=ring, minor_radius=0.004, major_segments=256, location=(0, 0, 0.249))
            made.append(finish(bpy.context.object, GAP))
    mapping.inputs["Scale"].default_value = (0.5 / labelled, 0.5 / labelled, 1)
    made.append(disc(labelled, 0.249, 0.2525, label, bevel=0.001))
    return made


disc(0.036, 0.25, 0.40, CHROME, bevel=0.02, sides=48)

# ---- the arm: base, bearing, S-shaped tube, counterweight, headshell and cartridge
P, L = Vector((1.96, 0.98, 0)), 2.20
TOP = 0.54


def arm(r):
    """The arm with its stylus r from the centre."""
    before = set(bpy.data.objects)
    d = P.length
    a = math.atan2(P.y, P.x)
    b = math.acos((r * r + d * d - L * L) / (2 * r * d))
    tip = Vector((r * math.cos(a - b), r * math.sin(a - b), 0))
    u = (tip - P).normalized()
    side = Vector((-u.y, u.x, 0))                                 # towards the spindle side of the arm
    if side.dot(-P) < 0:
        side = -side
    on = lambda along_, across=0.0, z=TOP: P + u * along_ + side * across + Vector((0, 0, z))

    disc(0.34, 0.0, 0.07, SATIN, (P.x, P.y), 0.015)
    disc(0.25, 0.07, 0.13, BLACK, (P.x, P.y), 0.012)
    disc(0.13, 0.13, TOP - 0.11, CHROME, (P.x, P.y), 0.01, 64)
    bpy.ops.mesh.primitive_torus_add(major_radius=0.15, minor_radius=0.035, major_segments=96, location=(P.x, P.y, TOP))
    finish(bpy.context.object, SATIN)
    disc(0.055, TOP - 0.11, TOP + 0.02, CHROME, (P.x, P.y), 0.008, 32)
    rod([on(0), on(0.7), on(1.25, -0.10), on(1.72, 0.03), on(L - 0.30, 0.0, TOP - 0.02)], 0.042, CHROME)
    rod([on(0), on(-0.34)], 0.036, SATIN)
    heavy = rod([on(-0.33), on(-0.62)], 0.165, ALU)
    heavy.data.bevel_resolution = 24
    rod([on(-0.29), on(-0.33)], 0.150, BLACK)
    rod([on(-0.62), on(-0.65)], 0.120, SATIN)
    for i in range(48):                                           # marks on the tracking force dial
        t = i * math.tau / 48
        mark = on(-0.31) + side * (0.152 * math.cos(t)) + Vector((0, 0, 0.152 * math.sin(t)))
        rod([mark - u * 0.012, mark + u * (0.014 if i % 4 else 0.02)], 0.004, SATIN)
    rod([on(L - 0.31, 0, TOP - 0.02), on(L - 0.22, 0, TOP - 0.025)], 0.058, SATIN)
    turn = math.atan2(u.y, u.x)
    box((0.30, 0.17, 0.03), on(L - 0.09, 0, TOP - 0.045), BLACK, 0.012, turn)
    rod([on(L - 0.12, -0.08, TOP - 0.04), on(L - 0.07, -0.17, TOP - 0.015), on(L + 0.03, -0.19, TOP)], 0.009, CHROME)
    box((0.20, 0.14, 0.085), on(L - 0.085, 0, TOP - 0.105), BLACK, 0.014, turn)
    box((0.11, 0.135, 0.095), on(L - 0.01, 0, TOP - 0.135), RED, 0.03, turn)
    for across in (-0.05, 0.05):
        disc(0.017, TOP - 0.035, TOP - 0.018, CHROME, (on(L - 0.12, across).x, on(L - 0.12, across).y), 0.003, 16)
    rod([on(L, 0, TOP - 0.17), on(L + 0.012, 0, 0.253)], 0.006, CHROME)
    return [o for o in bpy.data.objects if o not in before]


# ---- light, floor shadow and camera
world = bpy.data.worlds.new("studio")
scene.world = world
world.use_nodes = True
env = world.node_tree.nodes.new("ShaderNodeTexEnvironment")
env.image = bpy.data.images.load(os.path.join(bpy.utils.system_resource("DATAFILES"), "studiolights", "world", "interior.exr"))
back = world.node_tree.nodes["Background"]
back.inputs["Strength"].default_value = 0.55
world.node_tree.links.new(env.outputs["Color"], back.inputs["Color"])


def lamp(at, power, size, colour):
    data = bpy.data.lights.new("lamp", "AREA")
    data.energy, data.size, data.color = power, size, colour
    o = bpy.data.objects.new("lamp", data)
    scene.collection.objects.link(o)
    o.location = at
    o.rotation_euler = (-Vector(at)).to_track_quat("-Z", "Y").to_euler()


lamp((-4.0, 1.0, 4.0), 260, 2.5, (1.0, 0.91, 0.80))
lamp((3.0, 4.0, 2.5), 180, 1.2, (0.82, 0.88, 1.0))
lamp((1.0, -3.0, 5.0), 60, 4.0, (1.0, 1.0, 1.0))
bpy.ops.mesh.primitive_plane_add(size=40, location=(0, 0, -0.661))
bpy.context.object.is_shadow_catcher = True

camera = bpy.data.cameras.new("camera")
camera.lens = 85
eye = bpy.data.objects.new("camera", camera)
scene.collection.objects.link(eye)
scene.camera = eye
tilt = math.radians(40)
eye.rotation_euler = (tilt, 0, 0)
scene.render.resolution_x, scene.render.resolution_y = 1320, 1200
bpy.context.view_layer.update()
points = [c for o in deck for v in o.bound_box for c in o.matrix_world @ Vector(v)]
points += [c for v in ((P.x + 0.5, P.y + 0.8, 0.75), (-2.0, -1.9, -0.66), (2.9, -1.9, -0.66)) for c in v]
at, _ = eye.camera_fit_coords(bpy.context.evaluated_depsgraph_get(), points)
eye.location = at + (at - Vector((0.28, 0, 0))).normalized() * 0.45

scene.render.engine = "CYCLES"
scene.cycles.samples = 48
scene.cycles.use_denoising = True
scene.cycles.seed = 1
scene.render.use_persistent_data = True
scene.render.film_transparent = True
scene.view_settings.view_transform = "AgX"
scene.view_settings.look = "AgX - Medium High Contrast"
scene.render.image_settings.color_mode = "RGBA"
scene.render.resolution_x, scene.render.resolution_y = 990, 900
bpy.context.view_layer.update()

from bpy_extras.object_utils import world_to_camera_view


def pixel(x, y, z):
    v = world_to_camera_view(scene, eye, Vector((x, y, z)))
    return [round(v.x * 990, 2), round((1 - v.y) * 900, 2)]


def circle(r, z, n=90):
    return [pixel(r * math.cos(i * math.tau / n), r * math.sin(i * math.tau / n), z) for i in range(n)]


def shoot(name):
    scene.render.filepath = os.path.join(os.path.abspath(OUT), name)
    bpy.ops.render.render(write_still=True)


def take(objects):
    for o in objects:
        bpy.data.objects.remove(o, do_unlink=True)


meta = {"spindle": circle(0.05, 0.2525, 16) + circle(0.04, 0.40, 16), "sizes": {}}
os.makedirs(OUT, exist_ok=True)
for inches, (radius, labelled) in SIZES.items():
    made = record(radius, labelled)
    shoot(f"base-{inches}.png")
    outer, inner = radius - 0.06, labelled + 0.16
    steps = max(2, round((outer - inner) / 0.03) + 1)
    for k in range(steps):
        parts = arm(outer - k * (outer - inner) / (steps - 1))
        shoot(f"arm-{inches}-{k:02d}.png")
        take(parts)
    s_ = labelled
    meta["sizes"][str(inches)] = {"steps": steps, "record": circle(radius, 0.249), "label": circle(labelled, 0.2525),
                                  # where the corners of the square the label fits in land, clockwise from top left
                                  "square": [pixel(x, y, 0.2525) for x, y in ((-s_, s_), (s_, s_), (s_, -s_), (-s_, -s_))]}
    take(made)
with open(os.path.join(OUT, "meta.json"), "w") as f:
    json.dump(meta, f)
print("ALL DONE")

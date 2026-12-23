"""A wind-up gramophone: an oak case, a winding handle, a soundbox on a nickel arm and a brass flower horn."""
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from studio import *
from parts import *


def oak():
    m = material("oak", rough=0.36, **{"Coat Weight": 0.25, "Coat Roughness": 0.15})
    grain = noise(m, 3.0, 10, (0.14, 6.0, 6.0), 0.66)
    colours = ramp(m, [(0.38, (0.055, 0.022, 0.006)), (0.50, (0.19, 0.085, 0.026)), (0.62, (0.30, 0.15, 0.05))])
    link(m, grain.outputs["Fac"], colours.inputs["Fac"])
    link(m, colours.outputs["Color"], m.node_tree.nodes["Principled BSDF"].inputs["Base Color"])
    bump(m, grain.outputs["Fac"], 0.1)
    return m


OAK = oak()
brass = material("brass", (0.72, 0.48, 0.15), 1.0, 0.22)
bump(brass, noise(brass, 5, 3).outputs["Fac"], 0.06, 0.02)
felt = material("felt", (0.008, 0.055, 0.022), 0.0, 0.95)
P, L, TOP = Vector((1.96, 0.98, 0)), 2.20, 0.62

deck.append(box((4.45, 3.55, 0.64), (0.28, 0, -0.39), OAK, 0.05))
box((4.62, 3.72, 0.10), (0.28, 0, -0.66), OAK, 0.035)
box((4.55, 3.65, 0.07), (0.28, 0, -0.030), OAK, 0.012)
box((3.5, 0.04, 0.38), (0.28, -1.79, -0.36), OAK, 0.02)
platter(CHROME, mat=felt)
spindle()
disc(0.24, 0.0, TOP - 0.07, CHROME, (P.x, P.y), 0.04)
rod([(2.50, -0.5, -0.33), (2.86, -0.5, -0.33), (2.90, -0.5, -0.36), (2.90, -0.5, -0.02)], 0.035, CHROME)     # winding handle
rod([(2.90, -0.5, -0.02), (3.22, -0.5, -0.02)], 0.085, material("handle", (0.03, 0.012, 0.004), 0.0, 0.25))


def horn(path, width):
    """A surface swept along path, its radius given by width(t), scalloped towards the mouth."""
    pts = [Vector(p) for p in path]

    def at(t):                                               # a Bezier through the control points
        q = pts
        while len(q) > 1:
            q = [a.lerp(b, t) for a, b in zip(q, q[1:])]
        return q[0]

    n, m, petals = 90, 120, 10
    verts, faces = [], []
    for i in range(n + 1):
        t = i / n
        along = (at(min(1, t + 0.005)) - at(max(0, t - 0.005))).normalized()
        a = along.orthogonal().normalized() if i == 0 else (a - along * a.dot(along)).normalized()
        b = along.cross(a)
        for j in range(m):
            w = j * math.tau / m
            lobe = abs(math.sin(w * petals / 2))
            rad = width(t) * (1 + 0.10 * t ** 4 * lobe - 0.04 * t ** 2 * (1 - lobe))
            verts.append(at(t) + a * (rad * math.cos(w)) + b * (rad * math.sin(w)))
    for i in range(n):
        for j in range(m):
            k = (j + 1) % m
            faces.append((i * m + j, i * m + k, (i + 1) * m + k, (i + 1) * m + j))
    mesh = bpy.data.meshes.new("horn")
    mesh.from_pydata(verts, [], faces)
    o = bpy.data.objects.new("horn", mesh)
    scene.collection.objects.link(o)
    o.data.materials.append(brass)
    for p in mesh.polygons:
        p.use_smooth = True
    solid = o.modifiers.new("thick", "SOLIDIFY")
    solid.thickness = 0.018
    return o


disc(0.20, 0.0, 0.16, brass, (-1.72, -1.30), 0.03)
deck.append(horn([(-1.72, -1.30, 0.1), (-2.45, -1.10, 0.9), (-2.60, 0.0, 1.7), (-2.35, 1.15, 1.8), (-2.05, 0.55, 2.0)],
                 lambda t: 0.08 + 0.09 * t + 0.62 * t ** 4))


def arm(r):
    before = set(bpy.data.objects)
    u, side = pivoted(P, L, r)
    on = lambda along, across=0.0, z=TOP: P + u * along + side * across + Vector((0, 0, z))
    disc(0.15, TOP - 0.10, TOP + 0.09, CHROME, (P.x, P.y), 0.05)
    rod([on(0), on(0.7), on(1.5, 0.06), on(L - 0.20, 0.0, TOP - 0.02)], 0.070, CHROME)
    head = on(L - 0.05, 0, TOP - 0.11)
    for radius, depth, m in ((0.27, 0.12, CHROME), (0.21, 0.15, SATIN), (0.13, 0.17, BLACK), (0.06, 0.19, CHROME)):
        disc(radius, head.z - depth / 2, head.z + depth / 2, m, (head.x, head.y), 0.02)
    rod([on(L - 0.05, 0, TOP - 0.22), on(L, 0, 0.253)], 0.014, CHROME)
    return new(before)


run(arm, deck, extra=([(-2.0, -1.9, -0.72), (3.2, -1.9, -0.72)],))

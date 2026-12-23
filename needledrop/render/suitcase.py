"""A 1960s portable: a red case with its lid up, a cream motor board and a chunky arm."""
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from studio import *
from parts import *


def leather(name, colour):
    m = material(name, colour, 0.0, 0.42)
    bump(m, noise(m, 38, 2).outputs["Fac"], 0.5, 0.012)
    return m


red = leather("red", (0.23, 0.006, 0.012))
cream = material("cream", (0.62, 0.52, 0.34), 0.0, 0.3, **{"Coat Weight": 0.3})
cloth = leather("cloth", (0.45, 0.38, 0.24))
gold = material("gold", (0.55, 0.38, 0.12), 1.0, 0.28)
P, L, TOP = Vector((1.96, 0.98, 0)), 2.20, 0.56

deck.append(box((4.55, 3.65, 0.62), (0.28, 0, -0.33), red, 0.16))
deck.append(box((4.25, 3.35, 0.06), (0.28, 0, -0.025), cream, 0.05))
# the lid, standing a little past upright behind the case
lean = math.radians(-16)


def lid(size, up, out, m, bevel):
    o = box(size, (0.28, 1.87 - up * math.sin(lean) - out * math.cos(lean), up * math.cos(lean) - out * math.sin(lean)), m, bevel)
    o.rotation_euler = (lean, 0, 0)
    return o


deck.append(lid((4.55, 0.22, 1.75), 0.86, 0.0, red, 0.10))
lid((4.15, 0.03, 1.40), 0.92, 0.12, cloth, 0.012)
for i in range(1, 12):
    o = box((0.012, 0.012, 1.34), (0, 0, 0), cream, 0.004)
    o.location = (0.28 - 2.07 + i * 4.15 / 12, 1.87 - 0.92 * math.sin(lean) - 0.14 * math.cos(lean), 0.92 * math.cos(lean) - 0.14 * math.sin(lean))
    o.rotation_euler = (lean, 0, 0)
box((2.7, 0.05, 0.40), (0.28, -1.825, -0.34), gold, 0.02)               # speaker grille
for i in range(34):
    box((0.022, 0.03, 0.34), (-1.04 + i * 0.08, -1.855, -0.34), BLACK, 0.006)
for x in (-1.65, 2.21):                                                 # catches
    box((0.26, 0.07, 0.20), (x, -1.84, -0.20), CHROME, 0.03)
    box((0.10, 0.05, 0.16), (x, -1.88, -0.27), ALU, 0.015)
platter(ALU, mat=leather("red mat", (0.12, 0.004, 0.008)))
spindle()
for i, x in enumerate((-1.62, -1.20)):
    disc(0.17, 0.0, 0.05, CHROME, (x, -1.42), 0.01)
    disc(0.13, 0.05, 0.22, cream if i else CHROME, (x, -1.42), 0.035)
disc(0.30, 0.0, TOP - 0.06, cream, (P.x, P.y), 0.06)


def arm(r):
    before = set(bpy.data.objects)
    u, side = pivoted(P, L, r)
    on = lambda along, across=0.0, z=TOP: P + u * along + side * across + Vector((0, 0, z))
    disc(0.17, TOP - 0.08, TOP + 0.08, cream, (P.x, P.y), 0.05)
    rod([on(-0.30), on(0.6), on(1.4, 0.05), on(L - 0.36, 0, TOP - 0.05)], 0.085, cream)
    turn = math.atan2(u.y, u.x)
    box((0.46, 0.25, 0.17), on(L - 0.14, 0, TOP - 0.09), cream, 0.075, turn)
    box((0.14, 0.12, 0.02), on(L - 0.14, 0, TOP + 0.0), RED, 0.008, turn)
    box((0.12, 0.10, 0.09), on(L - 0.02, 0, TOP - 0.21), BLACK, 0.02, turn)
    rod([on(L, 0, TOP - 0.24), on(L + 0.012, 0, 0.253)], 0.008, CHROME)
    return new(before)


run(arm, deck, extra=([(-2.0, -1.9, -0.66), (2.6, -1.9, -0.66)],))

"""The classic silver direct-drive DJ deck, in the manner of the Technics SL-1200. No maker's name."""
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from studio import *
from parts import *

silver = brushed("silver deck", (0.42, 0.43, 0.45), 0.38)
dark = material("dark base", (0.02, 0.02, 0.022), 0.0, 0.45)
lamp_red = material("strobe lamp", (0.5, 0.01, 0.01), 0.0, 0.2, **{"Emission Color": (1, 0.05, 0.02, 1), "Emission Strength": 5.0})
P, L, TOP = Vector((1.92, 0.98, 0)), 2.20, 0.54

deck.append(box((4.55, 3.65, 0.20), (0.28, 0, -0.10), silver, 0.09))
deck.append(box((4.45, 3.55, 0.34), (0.28, 0, -0.37), dark, 0.12))
for x in (-1.65, 2.2):
    for y in (-1.45, 1.45):
        disc(0.27, -0.66, -0.54, RUBBER, (x, y), 0.03)
        disc(0.20, -0.56, -0.50, ALU, (x, y))
platter(ALU, dots=4)
spindle()
disc(0.20, 0.0, 0.10, SATIN, (-1.62, -0.98), 0.02)                      # strobe: the knob and its red lamp
disc(0.15, 0.10, 0.19, BLACK, (-1.62, -0.98), 0.03)
box((0.07, 0.09, 0.06), (-1.44, -0.85, 0.05), lamp_red, 0.02, 0.7)
box((0.42, 0.36, 0.05), (-1.68, -1.50, 0.02), SATIN, 0.02)              # start / stop
for x in (-1.30, -1.02):                                                # 33 and 45
    box((0.22, 0.14, 0.045), (x, -1.62, 0.015), SATIN, 0.015)
    box((0.03, 0.02, 0.01), (x, -1.52, 0.012), lamp_red, 0.003)
box((0.36, 1.45, 0.02), (2.22, -0.80, 0.008), BLACK, 0.008)             # pitch slider and its scale
box((0.05, 1.25, 0.012), (2.20, -0.80, 0.022), RUBBER, 0.003)
for i in range(17):
    box((0.07 if i % 4 else 0.12, 0.008, 0.004), (2.33, -1.40 + i * 0.075, 0.02), SATIN, 0.001)
box((0.20, 0.11, 0.10), (2.20, -0.80, 0.07), ALU, 0.025)
disc(0.22, 0.0, 0.16, ALU, (-1.62, 1.35), 0.03)                         # 45 adapter
disc(0.06, 0.16, 0.19, BLACK, (-1.62, 1.35))
disc(0.09, 0.0, 0.30, SATIN, (1.98, -0.10), 0.02)                       # arm rest
box((0.20, 0.07, 0.07), (1.93, -0.10, 0.33), BLACK, 0.02)
bearing(P, TOP)
bpy.ops.mesh.primitive_torus_add(major_radius=0.42, minor_radius=0.022, major_segments=96, location=(P.x, P.y, 0.02))
finish(bpy.context.object, SATIN)

run(lambda r: s_arm(P, L, TOP, r, weight=BLACK), deck, extra=([(2.45, 1.8, 0.75), (-2.0, -1.9, -0.66), (2.9, -1.9, -0.66)],))

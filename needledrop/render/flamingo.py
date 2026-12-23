"""An upright portable linear tracking player in the manner of Sony's PS-F9 "Flamingo", without the maker's name. The
record stands upright, facing the camera; the stylus carriage climbs the window down the front."""
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from studio import *
from parts import *

white = material("white", (0.70, 0.68, 0.62), 0.0, 0.34, **{"Coat Weight": 0.25})
navy = material("navy", (0.008, 0.016, 0.055), 0.0, 0.25, **{"Coat Weight": 0.5})
blue = material("blue", (0.02, 0.07, 0.28), 0.0, 0.25)
grey = material("grey", (0.16, 0.17, 0.18), 0.0, 0.45)
amber = material("amber", (0.8, 0.4, 0.05), 0.0, 0.2, **{"Emission Color": (1, 0.5, 0.08, 1), "Emission Strength": 3.0})
HALF, FOOT = 0.50, -1.92
FRONT = 0.70


def column(half, top_z, low_z, m, bevel, y0=FOOT):
    """A slab with a round head centred on the record's centre."""
    a = disc(half, low_z, top_z, m, (0, 0), bevel)
    b = box((2 * half, -y0, top_z - low_z), (0, y0 / 2, (top_z + low_z) / 2), m, bevel)
    return [a, b]


deck.extend(column(HALF, FRONT, 0.30, white, 0.05))
for side in (-1, 1):
    deck.append(box((0.34, 0.17, 0.62), (side * (HALF - 0.04), FOOT - 0.07, 0.50), grey, 0.05))
for radius, top, m in ((0.43, FRONT + 0.03, navy), (0.37, FRONT + 0.05, BLACK), (0.24, FRONT + 0.07, SATIN), (0.19, FRONT + 0.085, ALU)):
    disc(radius, FRONT - 0.02, top, m, (0, 0), 0.015)
box((0.44, 0.92, 0.02), (0, -1.02, FRONT + 0.004), BLACK, 0.008)         # the window
for i in range(10):
    box((0.11, 0.008, 0.004), (-0.13, -0.62 - i * 0.085, FRONT + 0.017), SATIN, 0.001)
rod([(0.09, -0.60, FRONT + 0.025), (0.09, -1.44, FRONT + 0.025)], 0.012, CHROME)
box((2 * HALF - 0.01, 0.025, 0.02), (0, -1.55, FRONT + 0.004), navy, 0.004)
box((0.46, 0.20, 0.05), (-0.17, -1.73, FRONT + 0.012), SATIN, 0.018)
for i in range(3):
    box((0.21, 0.058, 0.05), (0.30, -1.65 - i * 0.082, FRONT + 0.012), ALU, 0.012)


def stylus(r):
    before = set(bpy.data.objects)
    y = -min(1.42, max(0.56, r))
    box((0.30, 0.13, 0.08), (0.03, y, FRONT + 0.055), blue, 0.02)
    box((0.09, 0.05, 0.02), (-0.04, y, FRONT + 0.10), CHROME, 0.006)
    disc(0.022, FRONT + 0.08, FRONT + 0.11, amber, (0.11, y), 0.006, 20)
    return new(before)


run(stylus, deck, extra=([(1.55, 1.55, 0.25), (-1.55, 1.55, 0.25)],), tilt=-9.0, yaw=-26.0, floor=((0, FOOT - 0.16, 0), (math.radians(-90), 0, 0)),
    lamps=(((-4.0, 2.5, 4.0), 240, 2.5, (1.0, 0.92, 0.82)), ((4.0, 2.0, 1.5), 130, 1.5, (0.82, 0.88, 1.0)), ((0.5, 4.0, 3.0), 90, 3.0, (1, 1, 1))))

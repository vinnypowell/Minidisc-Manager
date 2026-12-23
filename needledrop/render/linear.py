"""A linear tracking deck: the arm hangs from a carriage that runs on two chrome rails behind the spindle."""
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from studio import *
from parts import *

silver = brushed("silver deck", (0.40, 0.41, 0.43), 0.36)
WOOD = walnut()
amber = material("amber", (0.8, 0.4, 0.05), 0.0, 0.2, **{"Emission Color": (1, 0.5, 0.08, 1), "Emission Strength": 4.0})
RAIL = 0.80

deck.append(box((4.55, 3.65, 0.42), (0.20, 0, -0.29), WOOD, 0.06))
deck.append(box((4.40, 3.50, 0.10), (0.20, 0, -0.045), silver, 0.03))
for x in (-1.75, 2.15):
    for y in (-1.5, 1.5):
        disc(0.2, -0.66, -0.50, BLACK, (x, y))
platter(ALU)
spindle()
for i in range(3):
    box((0.20, 0.32, 0.07), (1.55 + i * 0.25, -1.50, 0.035), SATIN, 0.018)
for x in (-1.82, 2.10):                                                 # the posts and rails
    deck.append(box((0.30, 0.46, 0.72), (x, RAIL, 0.36), SATIN, 0.06))
for y in (RAIL - 0.11, RAIL + 0.09):
    rod([(-1.80, y, 0.60), (2.10, y, 0.60)], 0.038, CHROME)


def arm(r):
    before = set(bpy.data.objects)
    box((0.52, 0.42, 0.26), (r, RAIL, 0.63), BLACK, 0.05)
    box((0.34, 0.22, 0.02), (r, RAIL, 0.765), ALU, 0.006)
    disc(0.035, 0.76, 0.79, amber, (r, RAIL - 0.16), 0.008, 24)
    rod([(r, RAIL - 0.20, 0.56), (r, 0.30, 0.54)], 0.045, CHROME)
    box((0.17, 0.30, 0.03), (r, 0.19, 0.50), BLACK, 0.012)
    box((0.14, 0.20, 0.085), (r, 0.15, 0.44), BLACK, 0.014)
    box((0.135, 0.11, 0.095), (r, 0.05, 0.41), RED, 0.03)
    rod([(r + 0.08, 0.20, 0.50), (r + 0.17, 0.12, 0.52), (r + 0.19, 0.02, 0.54)], 0.009, CHROME)
    rod([(r, 0.02, 0.37), (r, 0.0, 0.253)], 0.006, CHROME)
    return new(before)


run(arm, deck, extra=([(-2.0, -1.9, -0.66), (2.6, -1.9, -0.66)],))

"""The classic turntable seen from above: a charcoal deck with a silver arm."""
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from studio import *
from parts import *

slate = material("slate", (0.018, 0.017, 0.022), 0.0, 0.5)
bump(slate, noise(slate, 60, 2).outputs["Fac"], 0.2, 0.006)
P, L, TOP = Vector((1.96, 0.98, 0)), 2.20, 0.54

deck.append(box((4.55, 3.65, 0.40), (0.28, 0, -0.20), slate, 0.14))
platter(ALU)
spindle()
bearing(P, TOP)
run(lambda r: s_arm(P, L, TOP, r), deck, extra=([(2.45, 1.8, 0.75)],), tilt=6.0, floor=((0, 0, -0.41), (0, 0, 0)))

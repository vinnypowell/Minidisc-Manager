"""Pieces used by more than one deck."""
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from studio import *


def platter(metal, mat=RUBBER, dots=1, radius=1.64):
    disc(radius, 0.02, 0.20, metal, bevel=0.025)
    for row in range(dots):
        count = 120 - row * 4
        for i in range(count):
            a = i * math.tau / count
            bpy.ops.mesh.primitive_uv_sphere_add(radius=0.014 if dots == 1 else 0.012, segments=8, ring_count=5,
                                                 location=((radius + 0.001) * math.cos(a), (radius + 0.001) * math.sin(a), 0.055 + row * 0.038 if dots > 1 else 0.11))
            finish(bpy.context.object, BLACK if dots == 1 else CHROME)
    disc(1.56, 0.20, 0.225, mat)


def spindle():
    disc(0.036, 0.25, 0.40, CHROME, bevel=0.02, sides=48)


def bearing(P, TOP, base=SATIN, collar=BLACK):
    """The still foot of a pivoted arm."""
    disc(0.34, 0.0, 0.07, base, (P.x, P.y), 0.015)
    disc(0.25, 0.07, 0.13, collar, (P.x, P.y), 0.012)
    disc(0.13, 0.13, TOP - 0.11, CHROME, (P.x, P.y), 0.01, 64)


def s_arm(P, L, TOP, r, weight=ALU, shell=BLACK):
    """A hi-fi arm: gimbal, S-shaped tube, counterweight with its dial, headshell and red cartridge."""
    before = set(bpy.data.objects)
    u, side = pivoted(P, L, r)
    on = lambda along, across=0.0, z=TOP: P + u * along + side * across + Vector((0, 0, z))
    bpy.ops.mesh.primitive_torus_add(major_radius=0.15, minor_radius=0.035, major_segments=96, location=(P.x, P.y, TOP))
    finish(bpy.context.object, SATIN)
    disc(0.055, TOP - 0.11, TOP + 0.02, CHROME, (P.x, P.y), 0.008, 32)
    rod([on(0), on(0.7), on(1.25, -0.10), on(1.72, 0.03), on(L - 0.30, 0.0, TOP - 0.02)], 0.042, CHROME)
    rod([on(0), on(-0.34)], 0.036, SATIN)
    rod([on(-0.33), on(-0.62)], 0.165, weight).data.bevel_resolution = 24
    rod([on(-0.29), on(-0.33)], 0.150, BLACK)
    rod([on(-0.62), on(-0.65)], 0.120, SATIN)
    for i in range(48):
        t = i * math.tau / 48
        mark = on(-0.31) + side * (0.152 * math.cos(t)) + Vector((0, 0, 0.152 * math.sin(t)))
        rod([mark - u * 0.012, mark + u * (0.014 if i % 4 else 0.02)], 0.004, SATIN)
    rod([on(L - 0.31, 0, TOP - 0.02), on(L - 0.22, 0, TOP - 0.025)], 0.058, SATIN)
    turn = math.atan2(u.y, u.x)
    box((0.30, 0.17, 0.03), on(L - 0.09, 0, TOP - 0.045), shell, 0.012, turn)
    rod([on(L - 0.12, -0.08, TOP - 0.04), on(L - 0.07, -0.17, TOP - 0.015), on(L + 0.03, -0.19, TOP)], 0.009, CHROME)
    box((0.20, 0.14, 0.085), on(L - 0.085, 0, TOP - 0.105), BLACK, 0.014, turn)
    box((0.11, 0.135, 0.095), on(L - 0.01, 0, TOP - 0.135), RED, 0.03, turn)
    for across in (-0.05, 0.05):
        p = on(L - 0.12, across)
        disc(0.017, TOP - 0.035, TOP - 0.018, CHROME, (p.x, p.y), 0.003, 16)
    rod([on(L, 0, TOP - 0.17), on(L + 0.012, 0, 0.253)], 0.006, CHROME)
    return new(before)

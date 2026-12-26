"""A void base: an eight-sided deck around an open centre, four reactors on its diagonals, an outer ring walk
joined by eight bridges, railings and lamps all round, and a hollow keel underneath.

Plans (flat shapes) are combined first and built afterwards, so floor, bevel and railing always agree.
You walk on top of layer 0; the centre is block 0 0 0; a quarter turn changes nothing.
"""

from math import sqrt

import numpy as np
from studio_gen import arch, curve, disc, octagon, param, pattern, rect, revolve, shape, stack, strip

PARAMS = {
    "radius": param(100, 60, 200, "blocks from the centre to the outermost block; 100 makes it 201 wide"),
    "corner": param(10, 0, 30, "how much further out the slanted sides lie than the straight ones"),
    "hole": param(26, 8, 60, "reach of the open centre"),
    "ring_width": param(9, 5, 20, "width of the outer ring walk"),
    "ring_gap": param(7, 3, 20, "open air between the deck and the ring"),
    "bridge": param(7, 3, 15, "width of the bridges, best odd"),
    "reactor": param(14, 9, 30, "reach of a reactor tower at its foot"),
    "height": param(36, 20, 80, "height of the reactor towers"),
    "keel": param(4, 1, 12, "steps of the keel under the deck"),
}


def build(p, b):
    ring_out = octagon(p.radius, p.radius + p.corner)
    ring_in = octagon(p.radius - p.ring_width, p.radius + p.corner - p.ring_width)
    side = p.radius - p.ring_width - p.ring_gap  # reach of the deck's straight sides ...
    slant = side + p.corner  # ... and of its slanted ones
    deck = octagon(side, slant) - octagon(p.hole)
    ring = ring_out - ring_in
    bridges = spokes(p.radius + p.corner, p.bridge) & (ring_in - octagon(side, slant))
    walk = deck | ring | bridges

    floor(b, p, walk, deck, ring, slant)
    lamps = (
        posts(p.radius, p.radius + p.corner, 12) | posts(side, slant, 12) | posts(p.hole + 1, p.hole + 1, 9)
    )
    b.edge(walk, -1, "@TRIM", "in", "top")  # a bevel under every edge
    b.railing(walk, 1, "@RAIL:wall")
    b.fill((lamps & walk.outline()).up(2), "@LAMP")

    for i in range(p.keel):  # hollow: each step only as wide as what shows, the last one closed
        step = deck.inset(5 + 4 * i)
        b.fill((step if i == p.keel - 1 else step.outline(6)).up(-2 - i), "@STRUCTURE")
        b.edge(step, -2 - i, "@TRIM", "in", "top")
    b.fill((ring.inset(2) | bridges.inset(2)).up(-2), "@STRUCTURE")
    b.fill((ring.inset(4) & spokes(2 * p.radius, 3)).up(-2), "@LIGHT")

    pad = p.reactor + 7
    middle = round((p.hole + slant) / 2 / sqrt(2))  # halfway between the open centre and the deck's edge
    for i in b.around():
        with b.at(middle, 0, middle):
            reactor(b, p, pad)
            b.mark(f"reactor_{i + 1}", (-pad, 1, -pad), (pad, p.height + 3, pad))
    b.mark("centre", (-p.hole, 0, -p.hole), (p.hole, 0, p.hole))


def floor(b, p, walk, deck, ring, slant):
    panels = pattern(["@FLOOR", "@FLOOR_LINE"], lambda x, y, z: (abs(x) % 10 == 5) | (abs(z) % 10 == 5))
    b.fill(walk.up(-1), "@FLOOR")
    b.fill(walk.up(0), panels)
    middle = (p.hole + slant) // 2
    circle = octagon(middle + 1) - octagon(middle - 2)
    rays = spokes(p.radius + p.corner, 3) & walk
    border = deck.inset(3).outline() | ring.inset(p.ring_width // 2)
    b.fill((rays | (circle & deck) | border).up(0), "@INLAY")
    b.fill((spokes(p.radius + p.corner, 1) & (circle | ring.inset(3))).up(0), "@LIGHT")
    b.fill(walk.outline().up(0), "@EDGE")


def spokes(end, width):
    """Eight straight bands from the centre: four along the axes, four along the diagonals."""
    d = round(end / sqrt(2))
    lines = [((0, -end), (0, end)), ((-end, 0), (end, 0)), ((-d, -d), (d, d)), ((-d, d), (d, -d))]
    first, *rest = (strip(a, c, width) for a, c in lines)
    for band in rest:
        first |= band
    return first


def posts(reach, slant, step):
    """Single blocks at even distances along the edge of an octagon."""
    corner = int(slant * sqrt(2))

    def test(x, z):
        near, far = np.minimum(abs(x), abs(z)), np.maximum(abs(x), abs(z))
        return (near % step == 0) & ((far == reach) | (near + far == corner))

    return shape(-reach, -reach, reach, reach, test)


def reactor(b, p, pad):
    """One tower on its round pad, drawn around 0 0 0."""
    r, top = p.reactor, p.height
    b.edge(disc(pad), 1, "@TRIM", "in")
    b.fill(disc(pad).inset(1).up(1), "@STRUCTURE")
    b.fill((disc(pad - 2) - disc(pad - 3)).up(1), "@INLAY")

    waist = curve([(2, r), (2 + 0.6 * top, 0.68 * r), (top, 0.8 * r)])
    body = revolve(waist)
    wall = body.shell(2, open="both")
    skin = stack(2, top, lambda y: body.layer(y).grow(1) - body.layer(y))
    band = wall.between(round(0.3 * top), round(0.72 * top))
    b.fill(wall, "@TOWER")
    b.fill(band, "@GLASS")
    b.fill(wall & spokes(2 * r, 4).up(2, top), "@TOWER")
    b.fill(skin & spokes(2 * r, 2).up(2, top), "@RIB")
    for y in (round(0.3 * top) - 1, round(0.72 * top) + 1):
        b.fill((body.layer(y).grow(1) - body.layer(y).inset(2)).up(y), "@RIB")

    rim = body.layer(top)
    b.edge(rim.grow(1), top - 1, "@TRIM", "in", "top")
    b.edge(rim.grow(2), top, "@TRIM", "in", "top")
    b.fill((rim.grow(2) - rim.inset(3)).up(top + 1), "@STRUCTURE")
    b.fill((rim.inset(1) - rim.inset(3)).up(top + 1), "@LIGHT")
    b.railing(rim.grow(2), top + 2, "@RAIL:wall")

    core(b, body, r // 5, top)
    for _ in b.around():  # four doors, one on every side
        with b.at(0, 2, r + 2):
            porch = rect(-3, -4, 3, 0)
            b.fill(porch.up(0, 6), "@TRIM")
            b.roof(porch, 7, "@TRIM", ridge="z", gable="@TRIM")
            b.window(arch(3, 6).shift(-1, 0), depth=6, frame="@RIB")
            b.soffit(arch(3, 6).shift(-1, 0), -5, 0, "@TRIM")


def core(b, body, thick, top):
    """The glowing column inside, held by rings on cross beams."""
    b.fill(disc(thick).up(2, top - 3), "@CORE")
    b.fill((disc(thick + 3) - disc(thick + 2)).up(1), "@LIGHT")
    b.fill((disc(thick + 1) - disc(thick - 1)).up(top - 3), "@RIB")
    for y in range(9, top - 4, 7):
        inside = body.layer(y).inset(2)
        b.fill(((inside & spokes(top, 2)) - disc(thick)).up(y), "@STRUCTURE")
        b.fill((disc(thick + 2) - disc(thick + 1)).up(y), "@RIB")

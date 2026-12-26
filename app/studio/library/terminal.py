"""A railway terminal: a glazed train shed on iron ribs, and before it a head house with one great arched window
between two towers, and a wing on either side. Streets, platforms and floors are layer 0; the tracks lie two lower.
It faces south; the trains leave to the north, where z is negative. x = 0 is the middle.

The tools it shows: `facade` for whole walls with a free place for doors, `dormer`, `door`, `tree`, a barrel roof
from `roof` with a curve, and one upright shape used for the glass, the gable and the great window.
"""

from math import cos, pi, sqrt

from studio_gen import arch, bays, checker, curve, disc, line, mix, param, rect, shape

PARAMS = {
    "pairs": param(2, 1, 4, "pairs of tracks; each makes the shed 16 blocks wider"),
    "ribs": param(12, 4, 30, "bays of the shed, 8 blocks long each"),
    "rise": param(17, 12, 34, "height of the shed's arch over its side walls"),
    "wing": param(27, 15, 80, "width of the wings beside the towers"),
}

BAY, SPRING, DEEP = 8, 11, 15  # length of a bay; where the arch starts; depth of the head house


def build(p, b):
    half = 8 * p.pairs + 2  # from the middle to the side walls
    north = -BAY * p.ribs - 1
    vault = arched(half, p.rise)
    b.fill(rect(-half, north, half, DEEP).up(-2), "@BASE")
    square(b, half + 10 + p.wing)
    platforms(b, p, half, north)
    shed(b, p, half, north, vault)
    hall(b, half, p.rise + 3)
    for _ in b.both("x"):
        with b.at(half + 1, 0, 0):
            wing(b, p.wing + 9, DEEP - 3)
        with b.at(half + 5, 0, DEEP - 4):
            tower(b, SPRING + p.rise + 6)
    b.mark("shed", (-half, -2, north), (half, SPRING + p.rise, -1))
    b.mark("hall", (-half, 0, 0), (half, SPRING + p.rise + 3, DEEP))


def arched(half, rise):
    """The curve of a barrel vault for `roof`: how far in from the eave -> how high."""
    steps = [i / 24 for i in range(25)]
    return curve([(half * t, rise * sqrt(1 - (1 - t) ** 2)) for t in steps] + [(half + 1, rise)])


def under(vault, half):
    """The upright shape under a vault that starts at y 0."""
    return shape(-half, 0, half, 99, lambda x, y: y + 0.5 <= vault(half + 0.5 - abs(x)))


# the shed


def platforms(b, p, half, north):
    b.fill(rect(-half, north, half, -1).up(-1, 0), "@PAVING")
    for i in range(p.pairs):
        x = 16 * i - 8 * (p.pairs - 1)  # the middle between two tracks
        bed = rect(x - 4, north, x + 4, -10)
        b.fill((bed.grow(1, sharp=True) & rect(-half, north, half, -1)).up(0), "@EDGE")
        b.carve(bed.up(-1, 0))
        b.fill(bed.up(-2), mix({"@BALLAST": 3, "@BALLAST_DARK": 1}))
        for track in (x - 2, x + 2):
            b.box((track, -1, north), (track, -1, -11), "@RAILS")
            b.box((track - 1, -1, -10), (track + 1, 0, -10), "@IRON")
        with b.at(x - 2 if x > 0 else x + 2, 0, -12):
            for _ in b.repeat((-north - 12) // 26, (0, 0, -19)):
                carriage(b)
    for x in range(-8 * p.pairs, 8 * p.pairs + 1, 16):  # a row of lamps on every platform
        with b.at(x, 1, -BAY - BAY // 2):
            for _ in b.repeat(p.ribs - 1, (0, 0, -BAY)):
                b.box((0, 0, 0), (0, 2, 0), "@LAMP:fence")
                b.set((0, 3, 0), "@LIGHT")


def carriage(b):
    """18 long to the north of 0 0 0, on its track."""
    body = rect(-1, -17, 1, 0)
    b.fill(body.up(0) | body.outline().up(1, 3), "@TRAIN")
    b.fill(shape(-1, -16, 1, -1, lambda x, z: (x != 0) & (z % 4 != 3)).up(2), "@GLASS")
    b.edge(body, 4, "@IRON", "in")
    b.fill(body.inset(1).up(4), "@IRON")
    b.set((0, 0, -18), "@IRON")


def shed(b, p, half, north, vault):
    for side in b.sides(-half, north, half, -1):
        if side.name in ("east", "west"):
            b.facade(side.width, [(SPRING, arch(3, 6, rise=2).shift(0, 2))], bay=BAY, cornice=1)
    glass = under(vault, half)
    skin = glass.outline() - rect(-half + 1, 0, half - 1, 0)
    end = glass & shape(-half, 0, half, 99, lambda x, y: (x % 4 == 0) | (y % 6 == 0))
    with b.at(0, SPRING, 0):
        b.fill(skin.deep(north, -1), "@GLASS")
        b.fill(glass.deep(north), "@GLASS")  # the end over the tracks
        b.fill(end.deep(north), "@IRON")
        for i in range(1, 12):  # purlins along the shed
            x = half * cos(pi * i / 12)
            y = vault(half - abs(x)) - 1
            b.fill(line([(x, y, north), (x, y, -1)]), "@IRON")
        for i in range(p.ribs + 1):
            with b.at(0, 0, -BAY * i - 1):
                b.roof(rect(-half - 1, 0, half + 1, 0), 0, "@IRON", arched(half + 1, p.rise + 1), ridge="z")
        ridge = rect(-3, north, 3, -1)
        b.fill(ridge.outline().up(p.rise, p.rise + 2), "@GLASS")
        b.roof(ridge, p.rise + 2, "@IRON", 0.5, ridge="z", overhang=1, gable="@IRON")


# the head house


def hall(b, half, rise):
    """The middle: a gable in the shape of the shed, nearly all of it one window, over a row of doors."""
    front = rect(-half, 0, half, SPRING - 1) | under(arched(half, rise), half).shift(0, SPRING)
    inner = half - 6
    big = under(arched(inner, rise - 5), inner).shift(0, SPRING) | rect(-inner, SPRING - 1, inner, SPRING)
    floor = rect(-half, 0, half, DEEP)
    b.fill(floor.up(0), checker("@PAVING", "@EDGE", 3))
    b.fill(floor.outline().up(1, SPRING), "@WALL")
    b.roof(rect(-half, 1, half, DEEP - 1), SPRING, "@ROOF", arched(half, rise - 1), ridge="z")
    b.fill(front.deep(0), "@WALL")  # towards the shed: the same window, and the way to the trains
    b.window(big, "@GLASS")
    b.window(rect(-half + 5, 1, half - 5, 7), frame="@TRIM")
    with b.at(0, 0, DEEP):
        b.fill(front.deep(-1, 0), "@WALL")
        b.fill((front.outline(2) - rect(-half, 0, half, SPRING)).deep(0, 1), "@TRIM")
        b.window(big, "@GLASS", frame="@TRIM", depth=2, recess=1)
        b.fill((big.grow(2) - big).deep(1), "@TRIM")
        b.fill((big & shape(*big.bounds, lambda x, y: (x % 5 == 0) | (y % 5 == 0))).deep(-1, 0), "@IRON")
        for x in bays(2 * half + 1, 4, 3, margin=5):
            b.window(arch(4, 6).shift(x - half, 1), "@GLASS:pane", frame="@TRIM", depth=2, recess=1)
            with b.at(0, 0, -1):
                b.door(x - half + 1, 1, width=2)
        canopy(b, half - 4)
        clock(b, SPRING + rise - 1)


def canopy(b, reach):
    roof = rect(-reach, 1, reach, 6)
    b.fill(roof.up(9), "@GLASS")
    b.fill((roof.outline() | (roof & shape(*roof.bounds, lambda x, z: x % 5 == 0))).up(9), "@IRON")
    b.edge(roof.grow(1, sharp=True) - rect(-reach - 1, 0, reach + 1, 0), 9, "@IRON", "in", "top")
    for x in range(-(reach // 5) * 5, reach + 1, 5):
        b.box((x, 1, 6), (x, 8, 6), "@LAMP:fence")


def clock(b, y):
    b.fill(disc(4).shift(0, y).deep(1, 2), "@TRIM")
    b.fill(disc(3).shift(0, y).deep(2), "@CLOCK")
    b.box((0, y, 2), (0, y + 2, 2), "@HAND")
    b.box((0, y, 2), (1, y, 2), "@HAND")


def tower(b, height):
    """A square tower round its own middle, with a copper spire."""
    plan = rect(-4, -4, 4, 4)
    window = arch(3, 5, rise=2)
    upper = max((height - 11) // 9, 1)
    top = 11 + 9 * upper
    b.carve(plan.up(1, top))
    beside = {  # where the wing and the great gable touch it, it stays plain
        "west": rect(-1, 0, 9, SPRING + 8),
        "north": rect(-1, 0, 9, 20),
        "east": rect(3, 0, 9, 20),
    }
    for side in b.sides(*plan.bounds):
        storeys = [(11, window.shift(0, 3))] + [(9, window.shift(0, 1))] * upper
        b.facade(side.width, storeys, free=beside.get(side.name))
    b.fill(plan.up(0) | plan.up(top), "@TRIM")
    b.edge(plan.grow(1, sharp=True), top, "@TRIM", "out")
    tip = b.roof(plan, top + 1, "@SPIRE", pitch=curve([(0, 0), (1.5, 3), (5, 18)]))
    b.box((0, tip + 1, 0), (0, tip + 4, 0), "@LAMP:fence")


def wing(b, long, deep):
    """Two storeys of rooms to furnish, under a mansard roof; the hall stands at x = -1."""
    plan = rect(0, 0, long - 1, deep)
    window = arch(3, 6, rise=2)
    b.fill(plan.up(0) | plan.up(10), "@PAVING")
    b.carve(rect(-1, 3, -1, 5).up(1, 3))  # the way in from the hall
    b.roof(plan, 21, "@ROOF", pitch=curve([(0, 0), (4, 7), (9, 9)], smooth=False), overhang=1)
    for side in b.sides(*plan.bounds):
        if side.name == "west":
            continue
        row = b.facade(side.width, [(11, window.shift(0, 2)), (10, window.shift(0, 1))], ["@BASE", "@WALL"])
        if side.name in ("south", "north"):
            for x in row[1:-1]:
                b.dormer(arch(3, 4, rise=2).shift(x, 23))


def square(b, reach):
    """The street in front, with a row of trees."""
    b.fill(rect(-reach, 0, reach, DEEP + 20).up(-1), "@BASE")
    b.fill(rect(-reach, DEEP - 2, reach, DEEP + 20).up(0), "@PAVING")
    for _ in b.both("x"):
        for x in range(8, reach - 4, 14):
            with b.at(x, 0, DEEP + 15):
                b.edge(rect(-2, -2, 2, 2), 1, "@TRIM", "in")
                b.tree(11, seed=x)

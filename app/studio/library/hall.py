"""A town hall: two storeys of arched windows between pilasters, a mansard roof with dormers, and a clock tower
with an open belfry and a copper spire over the entrance. It stands on layer 0 and faces south.

The tools it shows: `facade` and `dormer` inside `sides`, `window` and `door` by hand where one opening is special,
`column`, `steps`, and `roof` with a curve, with a gable and as a spire.
"""

from studio_gen import arch, curve, disc, octagon, param, rect

PARAMS = {
    "bays": param(3, 2, 10, "windows on the front to each side of the tower"),
    "depth": param(12, 12, 36, "reach of the building from its middle line to the front and to the back"),
    "tower": param(37, 34, 64, "height of the tower's square shaft"),
}

STOREY, BAY = 11, 8
EAVES = 2 * STOREY


def build(p, b):
    wide, deep = BAY * (p.bays + 1), p.depth
    plan = rect(-wide, -deep, wide, deep)
    b.fill(plan.up(0) | plan.up(STOREY), "@FLOOR")
    steep = curve([(0, 0), (4, 8), (deep, 11)], smooth=False)
    ridge = b.roof(plan, EAVES, "@ROOF", pitch=steep, overhang=1)
    b.edge(plan.inset(7), ridge, "@TRIM")

    storeys = [(STOREY, arch(3, 6, rise=2).shift(0, 2)), (STOREY, arch(3, 7, rise=2).shift(0, 1))]
    for side in b.sides(*plan.bounds):
        middle = rect(wide - 7, 0, wide + 7, EAVES) if side.name == "south" else None  # the tower comes here
        row = b.facade(side.width, storeys, ["@BASE", "@WALL"], bay=BAY, depth=2, free=middle)
        for x in row[1:-1]:
            b.dormer(arch(3, 4, rise=2).shift(x, EAVES + 2))

    with b.at(0, 0, deep - 2):
        tower(b, p.tower)
    b.mark("hall", (-wide, 0, -deep), (wide, ridge, deep))


def tower(b, height):
    """The clock tower around its own middle, front to the south. Its lower storeys are those of the hall."""
    shaft = rect(-6, -6, 6, 6)
    b.carve(shaft.up(0, height))
    b.fill(shaft.up(0) | shaft.up(STOREY) | shaft.up(EAVES) | shaft.up(height), "@FLOOR")
    storeys = [(STOREY, None), (STOREY, arch(5, 7, rise=3).shift(0, 1)), (height - EAVES, None)]
    indoors = {  # what stands inside the hall gets no window, and nothing that would stick into its front wall
        "west": rect(-1, 0, 8, EAVES - 1),
        "north": rect(-1, 0, 13, EAVES - 1),
        "east": rect(4, 0, 13, EAVES - 1),
    }
    for side in b.sides(*shaft.bounds):
        free = indoors.get(side.name)
        b.facade(side.width, storeys, ["@BASE", "@WALL", "@WALL"], bay=11, pilaster=2, depth=2, free=free)
        with b.at(side.width // 2, 0, 0):
            clock(b, EAVES + (height - EAVES) // 2 - 1)
            if side.name == "south":
                portal(b)
    belfry(b, height)


def clock(b, y):
    b.fill(disc(4).shift(0, y).deep(1), "@TRIM")
    b.fill(disc(3).shift(0, y).deep(1), "@CLOCK")
    b.box((0, y, 1), (0, y + 2, 1), "@HAND")
    b.box((0, y, 1), (1, y, 1), "@HAND")


def portal(b):
    """The way in: a tall arch between columns under a small pediment, and steps up to it."""
    b.box((-4, 0, 1), (4, 0, 4), "@BASE")
    b.window(arch(5, 7).shift(-2, 1), "@GLASS:pane", frame="@TRIM", depth=2, recess=1)
    with b.at(0, 0, -1):
        b.box((-1, 1, 0), (1, 3, 0), "@TRIM")
        b.door(0, 1)
    for x in (-4, 4):
        b.column(rect(x, 4, x, 4), 1, 8, "@COLUMN:pillar[axis=y]", capital="@TRIM", base="@TRIM")
    b.box((-4, 9, 1), (4, 9, 4), "@TRIM")
    b.roof(rect(-4, 1, 4, 4), 10, "@ROOF", pitch=0.5, ridge="z", overhang=1, gable="@TRIM")
    with b.at(-3, 0, 5):
        b.steps(7, 1, "@BASE")


def belfry(b, y):
    """Four open arches with the bell inside, an eight-sided lantern on top, and the spire."""
    stage = rect(-5, -5, 5, 5)
    b.fill(stage.outline().up(y, y + 9), "@WALL")
    b.railing(rect(-7, -7, 7, 7), y, "@RAIL:wall")
    for _ in b.sides(*stage.bounds):
        b.window(arch(5, 8).shift(3, y), frame="@TRIM")
        b.soffit(arch(5, 8).shift(3, y), 0, 0, "@TRIM")
    b.edge(stage.grow(1, sharp=True), y + 9, "@TRIM", "in", "top")
    b.fill(stage.up(y + 10), "@TRIM")
    b.edge(stage.grow(1, sharp=True), y + 10, "@TRIM", "in")
    b.set((0, y + 9, 0), "@BELL")
    lantern = octagon(4)
    b.fill(lantern.outline().up(y + 11, y + 15), "@TRIM")
    for _ in b.around():
        with b.at(0, 0, 4):
            b.window(arch(3, 4, rise=2).shift(-1, y + 11), "@GLASS:pane")
    b.edge(lantern.grow(1), y + 15, "@TRIM", "in", "top")
    tip = b.roof(lantern, y + 16, "@SPIRE", pitch=curve([(0, 0), (1, 1.5), (5.5, 19)]), overhang=1)
    b.box((0, tip + 1, 0), (0, tip + 4, 0), "@IRON:fence")
    b.mark("spire", (0, tip + 4, 0))

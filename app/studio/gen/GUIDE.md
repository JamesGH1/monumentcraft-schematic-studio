# Writing a generator

Python in a sandbox: numpy and the standard library, no files, no network, 40 s, 1.5 GB, 8 million blocks,
4,096 different values. It declares PARAMS and has `build(p, b)`.

**The idea.** A *shape* says where, a *value* says what, `b` puts it there. The last write to a cell wins: walls
before windows, a roof before its dormers. Combine plans first and build floor, wall and railing from one plan.

**Space.** x east, y up, z south, whole blocks; boxes and layer ranges include both ends. **Every `r` is a reach**
from a centre to the outermost block: `disc(5)` is x -5..5, 11 wide. Even widths sit on halves:
`disc(4.5, (.5, .5))` is -4..5, 10 wide. `width`, `height` and `depth` count blocks.

**Values.** Roles, so that a palette can change materials: `"@WALL"`, `"@ROOF:stairs[facing=south,half=top]"`.
Kinds: block (default) slab stairs wall fence fence_gate pane door trapdoor pillar button pressure_plate carpet.
Exact blocks work too: `"minecraft:oak_log[axis=x]"`. `AIR` carves, also through the parts below. Fences, panes,
walls and stair corners join by themselves: never write their `shape`, `north`, …. `facing` of a stair is its tall
side. Helpers that take a `role` want it bare (`"@ROOF"`) and use its block, stairs and slab.

## The library (`from studio_gen import …`)

```
param(default, low, high, help)   choice(default, [words], help)   flag(default, help)     read as p.name

PLANS over (x, z), or upright outlines over (x, y)
  rect(x0,z0,x1,z1)  disc(r, at)  ellipse(rx,rz, at)  octagon(r, diagonal=r, at)  polygon([(x,z),…])
  strip(a, b, width)   shape(x0,z0,x1,z1, lambda x,z: test)
  arch(width, height, rise=width/2)   opening from 0,0; rise 0 flat, > width/2 pointed (3 wide: rise=2)
  a|b  a&b  a-b  a^b   .shift(dx,dz)  .turned(quarters, about)  .mirrored("x", about)
  .bounds -> (x0,z0,x1,z1)   .points() -> array of its cells   (x,z) in plan -> is that cell part of it?
  .grow(n, sharp=False)  .inset(n)  .outline(width=1)
  .up(y0, y1) stands a plan up;  .deep(z0, z1) pushes an outline through a wall. Both give solids
  bays(length, width, gap, margin) -> starts of evenly spaced things, mirror-symmetric
SOLIDS   the same operators, and .shell(thickness, open="top|bottom|both") .between(y0,y1) .layer(y) .shadow()
  box(p, q)  ellipsoid(centre, r or (rx,ry,rz))  revolve([(y,r),…] or curve, at)  stack(y0, y1, lambda y: plan)
  tube(path, r)  line(path)  hull([(x, [(y, half_width),…]),…])  solid(p, q, lambda x,y,z: test)
  .lifted(lambda x,z: dy)  moves every column: humped bridges, a ship's sheer
  curve([(at, value),…], smooth=True) -> function
MIXED VALUES   mix({"@A": 5, "@B": 1}, seed)  blend(["@MOSSY", "@WALL"], y0, y1, seed)  checker("@A", "@B", size)
  pattern(["@A", "@B"], lambda x,y,z: number)      lambdas get whole numpy arrays: use np.where, & and |
PUTTING   b.fill(solid, value)  b.box(p, q, value)  b.set((x,y,z), value)  b.put(positions, value)  b.carve(solid)
  b.mark(name, p, q=None)   names a place, to be measured later
PLACING   blocks turn along; these nest
  with b.at(x,y,z):   with b.turned(quarters, about=(0,0)):   with b.mirrored("x", about=0):
  for i in b.repeat(n, (dx,dy,dz)):   for i in b.around(4, about):   for i in b.both("x", about):
  for side in b.sides(x0,z0,x1,z1):   the four walls, each as if it faced you: x 0..side.width-1 from left to
      right, z 0 the wall, z 1 a block out, z -1 a block in; side.name "south" "west" "north" "east"
ALONG A PLAN
  b.edge(plan, y, role, facing="out", half="bottom")   stairs on the outline's own cells.  out: kerb, parapet
      in: step, plinth.  in + top: cornice, bevel. To stick out, use plan.grow(1, sharp=True)
  b.railing(plan, y, "@RAIL:fence", gaps=plan)
  b.roof(plan, y, role, pitch=1, ridge=None, overhang=0, gable=value) -> top layer.  y: first layer over the wall
      hip or cone; ridge "x" or "z": gable, its ends open without `gable`. pitch 0.5, 2, or curve(distance in -> height)
UPRIGHT, in the wall at z 0
  b.facade(width, [(height, window or None),…], wall, trim, glass, y=0, bay=8, pilaster=1, cornice=2, depth=1,
      free=None, wrap=True) -> x of the top windows.  Storeys from the ground up, wall one value or a list; a window
      is drawn from its storey's floor: arch(3,5).shift(0,2). free: an outline kept plain, for a door or where
      another building touches (bands and sills would bite into it). wrap: round the corner to the next side
  b.window(opening, glass=None, frame=None, sill=role, depth=1, recess=0)    recess < depth
  b.door(x, y, "@DOOR", width=1)   both halves; 2 is a pair     b.soffit(opening, z0, z1, role)   rounds an arch
  b.dormer(window, trim, roof, glass, depth)   runs back from z 0 into the roof
STANDING
  b.column(plan, y0, y1, value, capital=role, base=role)     b.spiral(r, y0, y1, role, post, at)
  b.steps(width, rise, role, solid=value)   from 0 0 0 up to the north
  b.tree(height, reach, trunk, leaves, seed, conifer=False)
```

## Example 1: a town house

```python
"""A town house facing south."""

from studio_gen import arch, param, rect

PARAMS = {"wide": param(25, 15, 61, "width, best odd"), "deep": param(17, 11, 41, "depth, best odd")}


def build(p, b):
    plan = rect(0, 0, p.wide - 1, p.deep - 1)
    b.fill(plan.up(0) | plan.up(10), "@FLOOR")
    b.roof(plan, 20, "@ROOF", overhang=1)
    middle = p.wide // 2
    for side in b.sides(*plan.bounds):
        front = side.name == "south"
        door = rect(middle - 2, 0, middle + 2, 6) if front else None
        storeys = [(10, arch(3, 5, rise=2).shift(0, 2)), (10, arch(3, 5, rise=2).shift(0, 1))]
        for x in b.facade(side.width, storeys, free=door):
            if front:
                b.dormer(arch(3, 3, rise=2).shift(x, 22))
        if front:
            b.window(arch(3, 4, rise=0).shift(middle - 1, 1), "@GLASS", frame="@TRIM")
            b.door(middle, 1)
```

## Example 2: a garden rotunda

```python
"""An open round temple under a dome, on three steps."""

from studio_gen import curve, disc, param

PARAMS = {"reach": param(8, 6, 20, "to the outer columns"), "height": param(8, 5, 20, "of the columns")}


def build(p, b):
    for i in range(3):
        b.edge(disc(p.reach + 4 - i), i, "@STONE", "in")
        b.fill(disc(p.reach + 3 - i).up(i), "@STONE")
    top, d = 3 + p.height, round(p.reach * 0.7)
    for _ in b.around():
        for x, z in ((0, p.reach), (d, d)):
            post = disc(0).shift(x, z)
            b.column(post, 3, top - 1, "@COLUMN:pillar[axis=y]", capital="@STONE", base="@STONE")
    b.fill((disc(p.reach + 1) - disc(p.reach - 2)).up(top), "@STONE")
    b.edge(disc(p.reach + 2), top + 1, "@STONE", "in")
    r = p.reach + 1
    dome = curve([(0, 0.5), (0.15 * r, 0.5 * r), (0.5 * r, 0.85 * r), (r, r)])
    b.mark("peak", (0, b.roof(disc(r), top + 2, "@ROOF", pitch=dome), 0))
```

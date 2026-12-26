"""RMS Olympic as she was in 1911, at any scale: hull, decks, superstructure, funnels, masts, boats.

Everything is given in metres above the bottom of the keel and in parts of the length from the bow; `scale`
turns that into blocks. The bow points east; x = 0 is the middle of the ship, z = 0 its centre line. All decks
are drawn level and then lifted at the ends, which gives the ship her sheer.

Where the numbers come from (docs/olympic-reference.md has the links):
  BOT  British Wreck Commissioner's report, 1912: official deck heights, extents and sheer
  W    Wikipedia, RMS Olympic, Titanic and Olympic-class ocean liner
  MM   model makers' measurements of the Harland & Wolff plans
  est  estimate from memory of photographs; no source found yet
"""

from math import cos, floor, radians, sin, sqrt, tan

import numpy as np
from studio_gen import (
    box,
    curve,
    disc,
    ellipse,
    ellipsoid,
    flag,
    hull,
    line,
    param,
    polygon,
    rect,
    shape,
    stack,
    tube,
)

PARAMS = {
    "scale": param(1.0, 0.4, 4.0, "blocks per metre: 1 makes her 269 blocks long, 2 makes her 538"),
    "solid": flag(False, "fill the inside instead of laying the decks"),
    "funnel_top": param(
        53.3, 45.0, 60.0, "keel to funnel tops, metres: 53.3 is 175 ft (W), plans say 50 (MM)"
    ),
    "rake": param(8.0, 0.0, 12.0, "how far the funnels lean back, in degrees: 8 to 9.5 (MM)"),
}

# fmt: off
LENGTH, BEAM, DRAUGHT = 269.06, 28.19, 10.54  # 882 ft 9 in (W), 92 ft 6 in (BOT), 34 ft 7 in (BOT)
HULL_DECKS = {"tank": 1.52, "orlop": 6.43, "G": 8.87, "F": 11.30, "E": 13.89, "D": 16.64, "C": 19.84, "B": 22.58}  # BOT
DECKS = HULL_DECKS | {"A": 25.32, "boat": 28.22}  # BOT
SHEER_BOW, SHEER_STERN = 3.51, 1.22  # rise of C deck and all above (BOT); the decks below it rise 0.4 more
WELLS = ((0.142, 0.198), (0.821, 0.878))  # C deck open to the sky, before and behind the bridge deck (BOT)
BRIDGE_DECK = (0.198, 0.821)  # B deck, 550 ft (BOT); the side is white from C deck up here (est)
BOAT_DECK = (0.215, 0.78)  # A deck and boat deck, 500 ft, starting 190 ft from the bow (BOT)
HOUSES = ((0.225, 0.325, 11), (0.362, 0.425, 9), (0.455, 0.527, 11), (0.553, 0.64, 9), (0.68, 0.74, 8))  # last: width; est
HOUSE_HEIGHT = 2.6  # est; the bridge stood 8 ft above the deck (BOT)
DOMES = (0.343, 0.54)  # the glass domes over the two grand staircases (est)
FUNNELS = (0.29, 0.39, 0.49, 0.59)  # est
FUNNEL_LONG, FUNNEL_WIDE = 7.47, 5.79  # 24 ft 6 in by 19 ft (several secondary sources)
FUNNEL_BLACK = 5.64  # the black top, 18 ft 6 in (MM)
MASTS, MAST_TOP, NEST = (0.135, 0.845), 62.5, 41  # places est; 205 ft above the keel (W); crow's nest est
BOATS = (0.243, 0.6)  # where each group of four begins on either side (groups BOT, places est)
BOAT_LONG, BOAT_WIDE, BOAT_HIGH = 9.14, 2.74, 1.22  # 30 by 9 by 4 ft (BOT)
HATCHES = (("B", 0.095, 6, 5), ("C", 0.162, 6, 6), ("C", 0.184, 4, 6),
           ("C", 0.836, 5, 5), ("C", 0.862, 5, 5), ("B", 0.915, 5, 4))  # deck, place, length, width; est
RUDDER = ((0, 1), (-2.8, 0.8), (-4.65, 3), (-4.65, 6), (-2.3, 11.5), (0, 11.5))  # 15 ft 3 in long (W); outline est

# The lines of the hull, by place from the stern (est): half the width as a part of half the
# beam at the deck, at the waterline and at the flat of the bottom; then how full the section is (2 is an oval,
# 4 nearly a box) and where the keel runs, in metres.
AT_DECK = curve([(0, 0.05), (0.006, 0.36), (0.016, 0.55), (0.03, 0.72), (0.05, 0.84), (0.08, 0.92), (0.12, 0.97), (0.2, 1),
                 (0.65, 1), (0.75, 0.99), (0.82, 0.95), (0.88, 0.86), (0.93, 0.68), (0.965, 0.45), (0.985, 0.25), (1, 0.03)])
AT_WATER = curve([(0.035, 0), (0.05, 0.18), (0.08, 0.45), (0.12, 0.68), (0.18, 0.86), (0.26, 0.96), (0.34, 1), (0.64, 1),
                  (0.72, 0.97), (0.8, 0.88), (0.87, 0.7), (0.93, 0.45), (0.97, 0.24), (1, 0.03)])
AT_BOTTOM = curve([(0.04, 0), (0.1, 0.15), (0.18, 0.45), (0.28, 0.75), (0.36, 0.86), (0.62, 0.86), (0.7, 0.74), (0.8, 0.45),
                   (0.9, 0.12), (0.96, 0), (1, 0)])
FULLNESS = curve([(0, 1.6), (0.2, 2.5), (0.35, 4), (0.62, 4), (0.75, 2.6), (1, 1.5)])
KEEL = curve([(0, 15.5), (0.02, 12.5), (0.036, 11), (0.042, 0), (0.985, 0), (1, 2.5)], smooth=False)
STATIONS = (0, 0.006, 0.016, 0.026, 0.036, 0.042, 0.06, 0.08, 0.12, 0.16, 0.2, 0.26, 0.32, 0.38, 0.5, 0.62, 0.68, 0.74,
            0.8, 0.85, 0.89, 0.92, 0.945, 0.965, 0.985, 1)
# fmt: on


def build(p, b):
    ship = Ship(b, p.scale)
    ship.hull(p.solid)
    ship.superstructure(p.solid)
    ship.boat_deck()
    for i, part in enumerate(FUNNELS):
        ship.funnel(i, part, p.funnel_top, tan(radians(p.rake)))
    for part in MASTS:
        ship.mast(part)
    ship.fore_and_aft()
    ship.stern_gear()


class Ship:
    def __init__(self, b, scale):
        self.b, self.scale, self.long = b, scale, round(LENGTH * scale)
        self.deck = {name: self.layer(height) for name, height in DECKS.items()}
        self.fine = scale >= 1  # below this, rails, portholes and other small things are left out

    # metres and parts of the length to blocks

    def size(self, metres):
        return max(round(metres * self.scale), 1)

    def layer(self, height):
        """The layer whose top is nearest to this height amidships."""
        return round(height * self.scale) - 1

    def x(self, part):
        return floor(self.long * (1 - part)) - self.long // 2

    def sheer(self, x, z=0):
        """How many blocks the ends of the ship rise there."""
        ahead = 2 * (x + self.long // 2 + 0.5) / self.long - 1  # -1 at the stern, 1 at the bow
        return self.scale * np.where(ahead > 0, SHEER_BOW, SHEER_STERN) * ahead**2

    def put(self, solid, value):
        self.b.fill(solid.lifted(self.sheer), value)

    def part_of(self, plan, ends):
        """The piece of a plan between two parts of the length."""
        _, z0, _, z1 = plan.bounds
        return plan & rect(self.x(ends[1]), z0, self.x(ends[0]), z1)

    # the hull

    def lines(self):
        """The hull as one solid, up to its rail, without decks or wells."""
        stations = []
        for s in STATIONS:
            x = s * self.long - 0.5 - self.long // 2
            keel, rail = KEEL(s), DECKS["B"] + (self.sheer(x) + 1) / self.scale
            deck, water, bottom = (c(s) * BEAM / 2 for c in (AT_DECK, AT_WATER, AT_BOTTOM))
            section = []
            for height in np.linspace(keel, rail, 25):
                if keel > DRAUGHT:  # the overhanging stern curves up out of its underside
                    up = min(2.2 * (height - keel) / (rail - keel), 1)
                    half = deck * sqrt(1 - (1 - up) ** 2)
                elif height < DRAUGHT:  # flat bottom, round bilge, up to the waterline
                    up, n = (height - keel) / (DRAUGHT - keel), FULLNESS(s)
                    half = bottom + (water - bottom) * (1 - (1 - up) ** n) ** (1 / n)
                else:
                    half = water + (deck - water) * (height - DRAUGHT) / (rail - DRAUGHT)
                section.append((height * self.scale - 0.5, half * self.scale))
            stations.append((x, section))
        return hull(stations)

    def hull(self, filled):
        deck, body = self.deck, self.lines()
        x0, _, z0, x1, _, z1 = body.bounds
        body &= box((x0, -99, z0), (x1, deck["B"], z1)).lifted(self.sheer)
        self.body, self.plan = body, body.shadow()
        plan, within = self.plan, body & body.shift(0, 0, 1) & body.shift(0, 0, -1)
        bulwark = min(deck["C"] + 1 + self.size(1.1), deck["B"])
        for ends in WELLS:
            well = self.part_of(plan, ends)
            body -= within & well.up(deck["C"] + 1, deck["B"]).lifted(self.sheer)
            body -= well.up(bulwark, deck["B"]).lifted(self.sheer)
        middle = self.part_of(plan, BRIDGE_DECK)
        self.ends = ends = plan - self.part_of(plan, (WELLS[0][0], WELLS[1][1]))  # forecastle and poop

        shell = body.shell(open="top")
        if filled:
            self.b.fill(body - shell, "@FILL")
        else:
            for name in HULL_DECKS:
                self.b.fill((body - shell) & plan.up(deck[name]).lifted(self.sheer), "@FLOOR")
        self.b.fill(shell, "@HULL")
        self.b.fill(shell.between(-9, self.layer(DRAUGHT)), "@BOTTOM")
        self.b.fill(shell & middle.up(deck["C"] + 1, deck["B"]).lifted(self.sheer), "@WHITE")
        if self.scale >= 2:  # the gold line on top of the black; at smaller scales it would be too thick
            stripe = (plan - ends).up(deck["C"]) | ends.up(deck["B"])
            self.b.fill(shell & stripe.lifted(self.sheer), "@GOLD")
        if self.fine:
            holes = plan & shape(*plan.bounds, lambda x, z: x % self.size(3) == 0)
            for name in "FEDC":
                row = shell & holes.up(deck[name] + self.size(1.7)).lifted(self.sheer)
                self.b.fill(row.between(self.layer(DRAUGHT) + 2, 999), "@PORTHOLE")
        outside = (plan - ends - middle).up(deck["C"]) | ends.up(deck["B"])
        self.b.fill(within & outside.lifted(self.sheer), "@DECK")

    # above the hull

    @staticmethod
    def along(plan, test):
        """The blocks of a plan where `test` passes, counting along its sides, and across at its two ends."""
        x0, _, x1, _ = plan.bounds
        return plan & shape(*plan.bounds, lambda x, z: test(np.where((x == x0) | (x == x1), abs(z), x - x0)))

    def house(self, plan, y0, y1, pitch, roof="@DECK", filled=False):
        """Walls on top of layer y0 with a row of windows every `pitch` metres, and a deck over them at y1."""
        if filled:
            self.put(plan.up(y0 + 1, y1), "@FILL")
        walls = plan.outline()
        self.put(plan.up(y1), roof)
        self.put(walls.up(y0 + 1, y1), "@WHITE")
        every = max(self.size(pitch), 2)
        if y1 > y0 + 1:
            panes = self.along(plan, lambda at: at % every >= (every + 1) // 2)
            sill = min(y0 + 1 + round(0.3 * (y1 - y0)), y1 - 1)
            self.put((walls & panes).up(sill, max(y1 - 1 - (y1 - y0 > 4), sill)), "@WINDOW")

    def superstructure(self, filled):
        deck = self.deck
        self.house(self.part_of(self.plan, BRIDGE_DECK), deck["B"], deck["A"], 1.9, filled=filled)
        self.top = top = self.part_of(self.plan, BOAT_DECK)
        self.house(top.inset(self.size(3)), deck["A"], deck["boat"], 2.4, filled=filled)
        self.put(top.up(deck["boat"]), "@DECK")
        # the promenade around that house, open along its whole length (Titanic's was glazed forward: BOT)
        edge, every = top.outline(), max(self.size(3), 2)
        posts = self.along(edge, lambda at: at % every == 0)
        self.put(edge.up(deck["A"] + 1, deck["A"] + self.size(1.1)), "@WHITE")
        self.put(posts.up(deck["A"] + 1, deck["boat"]), "@WHITE")
        self.put(edge.up(deck["boat"]), "@WHITE")
        if self.fine:
            rails = self.part_of(self.plan, BRIDGE_DECK).outline() - top
            self.put(rails.up(deck["A"] + 1), "@RAIL:pane")

    def boat_deck(self):
        """Deckhouses, the bridge across the front, lifeboats, and a rail wherever nothing else stands."""
        y, top, high = self.deck["boat"], self.top, self.size(HOUSE_HEIGHT)
        for start, end, width in HOUSES:
            half = max(round(width * self.scale / 2 - 0.5), 1)
            self.house(rect(self.x(end), -half, self.x(start), half), y, y + high, 2.4, "@ROOF")
        front, half = self.x(BOAT_DECK[0] + 0.004), self.size(4.5)
        wheelhouse = rect(front - self.size(4), -half, front, half)
        self.house(wheelhouse, y, y + self.size(HOUSE_HEIGHT + 0.7), 1.6, "@ROOF")
        boats = self.lifeboats()
        if not self.fine:
            return
        bridge = self.part_of(top, (0, BOAT_DECK[0] + 0.01))
        self.put((top.outline() & bridge).up(y + 1, y + self.size(1.1)), "@WHITE")
        self.put((top.outline() - bridge - boats).up(y + 1), "@RAIL:pane")
        _, z0, x1, z1 = bridge.bounds
        cab = self.size(2.2)
        for z in (z0, z1 - cab):  # the cabs at the ends of the bridge wings
            self.house(rect(x1 - cab, z, x1, z + cab) & top, y, y + high, 1.6, "@ROOF")
        for part in DOMES:
            x, r = self.x(part), self.size(2.5)
            low = y + 1 + round(self.sheer(x))
            self.b.fill(rect(x - r, -r, x + r, r).up(low), "@WHITE")
            dome = ellipsoid((x, low, 0), (r - 1, self.size(1.5), r - 1))
            self.b.fill(dome.between(low + 1, dome.hi[1]), "@GLASS")

    def lifeboats(self):
        """Two groups of four on each side; returns the plan they take up."""
        long, wide, high = self.size(BOAT_LONG), self.size(BOAT_WIDE), self.size(BOAT_HIGH)
        hull = ellipse(
            (long - 1) / 2, (wide - 1) / 2, at=((long - 1) / 2, -(wide - 1) / 2)
        )  # outer side at z = 0
        taken = rect(0, 0, -1, -1)
        for i in range(8):
            x = self.x(BOATS[i // 4]) - (i % 4 + 1) * (long + self.size(1.3))
            edge = (self.top & rect(x, 0, x, 99999)).hi[1]
            y = self.deck["boat"] + 1 + round(self.sheer(x + long / 2))
            plan = hull.shift(x, edge)
            for _ in self.b.both("z"):
                self.b.fill(plan.up(y, y + high - 1), "@BOAT")
                self.b.fill(plan.inset(1).up(y + high - 1), "@CANVAS")
                for end in (plan.lo[0], plan.hi[0]) if self.scale >= 2 else ():  # the davits
                    foot, head = (end, y, plan.lo[1] - 1), (end, y + high + 1, plan.lo[1] - 1)
                    self.b.fill(line([foot, head, (end, y + high + 1, edge - wide // 2)]), "@DAVIT")
            taken |= plan | plan.mirrored("z")
        return taken

    def funnel(self, number, part, top, lean):
        long, wide = self.size(FUNNEL_LONG), 2 * round((FUNNEL_WIDE * self.scale - 1) / 2) + 1
        x = self.x(part)
        foot = self.deck["boat"] + round(self.sheer(x))
        head = self.layer(top + (0.45 if number in (1, 2) else 0))  # the middle two are a little higher (MM)
        rows, steps = head - foot, round((head - foot) * lean)
        if steps < 2:
            steps = 0  # one single step looks like a kink, not like a rake
        plan = ellipse((long - 1) / 2, (wide - 1) / 2, at=((long - 1) % 2 / 2, 0))
        pipe = plan.outline() if self.scale >= 1 else plan

        def leaning(section):
            return stack(foot + 1, head, lambda y: section.shift(x - (y - foot - 1) * (steps + 1) // rows, 0))

        self.b.fill(leaning(pipe), "@FUNNEL")
        self.b.fill(leaning(pipe).between(head + 1 - self.size(FUNNEL_BLACK), head), "@FUNNEL_TOP")
        self.b.fill(leaning(plan).between(head - self.size(1), head - self.size(1)), "@FUNNEL_TOP")
        self.b.mark(f"funnel_{number + 1}", (x, foot, 0), (x, head, 0))

    def mast(self, part):
        x, foot, head = self.x(part), self.deck["C"], self.layer(MAST_TOP)
        self.b.fill(line([(x, foot, 0), (x - 0.12 * (head - foot), head, 0)]), "@MAST:pillar[axis=y]")
        if part < 0.5:  # the crow's nest
            y = self.layer(NEST)
            nest = disc(self.size(0.9)).shift(round(x - 0.12 * (y - foot)), 0)
            self.b.fill(nest.up(y) | nest.outline().up(y + 1), "@WHITE")

    # the ends of the ship

    def fore_and_aft(self):
        """Hatches, the docking bridge on the poop, rails."""
        for name, part, long, wide in HATCHES:
            x, r, half = self.x(part), self.size(long / 2), self.size(wide / 2)
            self.put(rect(x - r, -half, x + r, half).up(self.deck[name] + 1), "@HATCH")
        if not self.fine:
            return
        y, x = self.deck["B"], self.x(0.945)
        self.put(self.ends.outline().up(y + 1), "@RAIL:pane")
        bridge = self.part_of(self.plan, (0.945 - 1.1 / LENGTH, 0.945 + 1.1 / LENGTH))
        high = y + self.size(2.6)
        self.put(bridge.up(high), "@DECK")
        self.put(bridge.outline().up(high + 1), "@RAIL:pane")
        posts = shape(*bridge.bounds, lambda px, pz: (px == x) & (abs(pz) % self.size(4) == self.size(2)))
        self.put(posts.up(y + 1, high - 1), "@WHITE")

    def stern_gear(self):
        """Rudder, and three screws: two on the sides, one before the rudder (est)."""
        post, s = self.x(1 - 0.036), self.scale
        self.b.fill(polygon([(post + x * s, y * s) for x, y in RUDDER]).deep(0), "@BOTTOM")
        if not self.fine:
            return
        self.screw(post + 1, 0, 2.5 * s)
        for _ in self.b.both("z"):
            x, y, z = self.x(1 - 0.07), round(4 * s), round(5 * s)
            self.screw(x, z, 3.5 * s)
            shaft = tube([(x, y, z), (x + 22 * s, y, 0.9 * z)], max(0.7 * s - 0.5, 0))
            self.b.fill(shaft - self.body, "@BOTTOM")

    def screw(self, x, z, reach):
        y, wide = round(4 * self.scale), self.scale // 2
        for angle in (90, 210, 330):
            tip = (x, y + reach * sin(radians(angle)), z + reach * cos(radians(angle)))
            blade = tube([(x, y, z), tip], wide)
            self.b.fill(blade & box((x, 0, -999), (x, 999, 999)), "@SCREW")
        self.b.box((x - wide, y, z), (x + wide, y, z), "@SCREW")

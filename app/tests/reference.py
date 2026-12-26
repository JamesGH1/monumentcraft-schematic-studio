"""The rules of a session once more, as slow and plain as possible: every cell in a dict, everything computed
anew each time. `test_model.py` compares the two."""

from __future__ import annotations

import copy
from dataclasses import dataclass, field, replace
from typing import Any

AIR, FENCE = "minecraft:air", "~minecraft:oak_fence[waterlogged=false]"
SIDES = {"east": (1, 0), "north": (0, -1), "south": (0, 1), "west": (-1, 0)}

Spot = tuple[int, int, int]
Edit = tuple[str, str, str]
"""Value, what was underneath, and `james` or `ai`."""


class Wrong(Exception):
    """This can't be done."""


class Unheard(Exception):
    """An AI must first hear what James decided."""


def spots(box: list[int]) -> list[Spot]:
    (x1, x2), (y1, y2), (z1, z2) = (sorted((box[a], box[a + 3])) for a in range(3))
    return [(x, y, z) for x in range(x1, x2 + 1) for y in range(y1, y2 + 1) for z in range(z1, z2 + 1)]


@dataclass
class Plain:
    """A design. Parts are `{width, height, depth, value, at, palette}`, all made by the `box` generator."""

    parts: dict[str, dict[str, Any]] = field(default_factory=dict)
    order: list[str] = field(default_factory=list)
    palettes: dict[str, dict[str, dict[str, str]]] = field(default_factory=dict)
    palette: str = "main"
    area: list[int] | None = None
    hand: dict[Spot, Edit] = field(default_factory=dict)

    # looking

    def resolve(self, value: str, palette: str | None = None) -> str:
        if palette and palette not in self.palettes:
            raise Wrong(palette)
        if not value.startswith("@"):
            return value
        for name in (palette, self.palette, "main"):
            if name and value[1:] in self.palettes[name]:
                return self.palettes[name][value[1:]]["block"]
        raise Wrong(value)

    def given(self) -> dict[Spot, tuple[str, str]]:
        """What the parts give: source value and resolved value."""
        out = {}
        for name in self.order:
            part = self.parts[name]
            value, (ax, ay, az) = part["value"], part["at"]
            raw = self.resolve(value, part["palette"])
            size = part["width"] - 1, part["height"] - 1, part["depth"] - 1
            for x, y, z in spots([0, 0, 0, *size]):
                out[ax + x, ay + y, az + z] = value, raw
        return out

    def raw(self) -> dict[Spot, str]:
        cells = {spot: raw for spot, (_, raw) in self.given().items()}
        cells |= {spot: self.resolve(value) for spot, (value, _, _) in self.hand.items()}
        return {spot: value for spot, value in cells.items() if value != AIR}

    def blocks(self) -> dict[Spot, str]:
        """Every other block here is a full cube, and a fence joins those and other fences."""
        raw, out = self.raw(), {}
        for (x, y, z), value in raw.items():
            if value == FENCE:
                sides = [f"{s}={str((x + dx, y, z + dz) in raw).lower()}" for s, (dx, dz) in SIDES.items()]
                value = f"minecraft:oak_fence[{','.join(sorted([*sides, 'waterlogged=false']))}]"
            out[x, y, z] = value
        return out

    def stale(self) -> list[tuple]:
        given = self.given()
        return [
            (*spot, value, under, now, by)
            for spot, (value, under, by) in self.hand.items()
            if (now := given.get(spot, ("-", AIR))[0]) != under
        ]

    # editing

    def edited(self, actor: str, ops: list[dict[str, Any]], before: dict[Spot, Edit] | None = None) -> Plain:
        """`before` are the hand edits the AI must respect, when those aren't the ones here."""
        out = copy.deepcopy(self)
        for op in ops:
            getattr(out, op["op"])(op, actor, self.hand if before is None else before)
        out.blocks()  # raises when a role is missing
        return out

    def write(self, cells: dict[Spot, str], actor: str, before: dict[Spot, Edit]) -> None:
        given = self.given()
        for spot, value in cells.items():
            source, there = given.get(spot, ("-", AIR))
            raw, his = self.resolve(value), before.get(spot)
            if actor != "james" and his and his[2] == "james" and self.resolve(his[0]) == raw:
                self.hand[spot] = his
            elif raw == there and (actor != "james" or source == "-"):
                self.hand.pop(spot, None)
            else:
                self.hand[spot] = value, source, "james" if actor == "james" else "ai"

    def set(self, op, *who):
        self.write({(x, y, z): value for x, y, z, value in op["cells"]}, *who)

    def fill(self, op, *who):
        self.resolve(op["value"])
        now, where = self.blocks(), op["where"]
        chosen = [s for s in spots(op["box"]) if where == "all" or (s in now) == (where == "solid")]
        self.write(dict.fromkeys(chosen, op["value"]), *who)

    def replace(self, op, *who):
        self.resolve(op["to"])
        found = [spot for spot, block in self.blocks().items() if block.partition("[")[0] in op["from"]]
        self.write(dict.fromkeys(found, op["to"]), *who)

    def copy(self, op, *who):
        now, given, raw, cells = self.blocks(), self.given(), self.raw(), {}
        low = [min(op["box"][a], op["box"][a + 3]) for a in range(3)]
        for spot in spots(op["box"]):
            if spot in now:
                source = self.hand[spot][0] if spot in self.hand else given[spot][0]
                try:
                    same = self.resolve(source) == raw[spot]
                except Wrong:
                    same = False
                target = tuple(s - a + b for s, a, b in zip(spot, low, op["to"], strict=True))
                cells[target] = source if same else raw[spot]
        if not cells:
            raise Wrong("nothing to copy")
        self.write(cells, *who)

    def clear_edits(self, op, *_):
        for spot in spots(op["box"]):
            self.hand.pop(spot, None)

    def keep_edits(self, op, *_):
        given = self.given()
        for spot in set(spots(op["box"])) & self.hand.keys():
            value, _, by = self.hand[spot]
            self.hand[spot] = value, given.get(spot, ("-", AIR))[0], by

    def part_put(self, op, *_):
        new = {**op["params"], "at": op["at"], "palette": op["palette"]}
        self.parts[op["id"]] = self.parts.get(op["id"], {}) | new
        if op["id"] not in self.order:
            self.order.append(op["id"])
        if op["below"] is not None:
            others = [name for name in self.order if name != op["id"]]
            if op["below"] not in others:
                raise Wrong(op["below"])
            others.insert(others.index(op["below"]), op["id"])
            self.order = others

    def part_remove(self, op, *_):
        if op["id"] not in self.parts:
            raise Wrong(op["id"])
        del self.parts[op["id"]]
        self.order.remove(op["id"])

    def part_order(self, op, *_):
        if sorted(op["ids"]) != sorted(self.order):
            raise Wrong("order")
        self.order = list(op["ids"])

    def palette_put(self, op, *_):
        roles = self.palettes.setdefault(op["name"], {})
        for role, kinds in op["roles"].items():
            if kinds is None:
                roles.pop(role, None)
            else:
                roles[role] = {**roles.get(role, {}), **kinds}

    def use_palette(self, op, *_):
        if op["name"] not in self.palettes:
            raise Wrong(op["name"])
        self.palette = op["name"]

    def settings(self, op, *_):
        self.area = op["area"]


def changed(a: dict, b: dict) -> list:
    return [key for key in a.keys() | b.keys() if a.get(key) != b.get(key)]


def entries(state: Plain) -> dict[tuple, Any]:
    out = {("part", name): part for name, part in state.parts.items()}
    out |= {("palette", name): roles for name, roles in state.palettes.items()}
    return out | {("set", "palette"): state.palette, ("set", "area"): state.area}


def his_lost(old: Plain, new: Plain) -> int:
    """How many of James's hand edits are gone or others."""
    return sum(1 for s in changed(old.hand, new.hand) if s in old.hand and old.hand[s][2] == "james")


@dataclass
class Step:
    version: int
    actor: str
    by: str
    old: Plain
    new: Plain


@dataclass
class Waiting:
    actor: str
    before: dict[Spot, Edit]
    undoes: Step | None = None
    work: list = field(default_factory=list)
    touched: set[Spot] = field(default_factory=set)


class Reference:
    """The state, the changes that can be taken back or brought back, and the proposal that waits."""

    def __init__(self, limit: int):
        self.now, self.limit, self.version = Plain(), limit, 0
        self.done: list[Step] = []
        self.undone: list[Step] = []
        self.waiting: Waiting | None = None
        self.untold: set[str] = set()

    def needs_james(self, actor: str, new: Plain) -> bool:
        if actor == "james":
            return False
        self.stay_inside(new)
        old = self.now
        size = max(len(changed(old.blocks(), new.blocks())), len(changed(old.hand, new.hand)))
        return size > self.limit or his_lost(old, new) > 0

    def stay_inside(self, new: Plain) -> None:
        old = self.now
        cells = changed(old.raw(), new.raw())
        cells += changed({s: e[0] for s, e in old.hand.items()}, {s: e[0] for s, e in new.hand.items()})
        if old.area and set(cells) - set(spots(old.area)):
            raise Wrong("outside the area")

    def hear(self, actor: str) -> None:
        if actor in self.untold:
            self.untold.remove(actor)
            raise Unheard

    def land(self, new: Plain, by: str) -> bool:
        if new == self.now:
            return False
        if by == "james" and self.waiting:
            self.waiting.touched |= set(changed(self.now.hand, new.hand))
        self.now, self.version = new, self.version + 1
        return True

    def land_new(self, new: Plain, actor: str, by: str) -> None:
        old = self.now
        if self.land(new, by):
            self.done.append(Step(self.version, actor, by, old, new))
            self.undone = [step for step in self.undone if step.by != by]

    def submit(self, actor: str, ops: list[dict[str, Any]]) -> tuple[str, Plain]:
        """Whether it `landed` or James is `asked`, and the design that gives."""
        self.hear(actor)
        if self.waiting and self.waiting.actor == actor:
            return "asked", self.added(ops)
        new = self.now.edited(actor, ops)
        if self.needs_james(actor, new):
            self.ask(Waiting(actor, dict(self.now.hand), work=list(ops)))
            return "asked", new
        self.land_new(new, actor, actor)
        return "landed", new

    def ask(self, waiting: Waiting) -> None:
        if self.waiting:
            raise Wrong("only one")
        self.waiting = waiting

    def turn(self, by: str, redo: bool, version: int | None = None) -> tuple[str, Plain]:
        """Undo or redo."""
        self.hear(by)
        source, target = (self.undone, self.done) if redo else (self.done, self.undone)
        if redo or (by == "james" and version is None):
            mine = [step for step in source if step.by == by]
        else:
            mine = [
                step for step in source if by in ("james", step.actor) and version in (None, step.version)
            ]
        if not mine or (self.waiting and self.waiting.actor == by):
            raise Wrong("nothing to undo")
        step = mine[-1]
        new = self.taken_back(step.old, step.new)
        try:
            new.blocks()
        except Wrong:
            source.remove(step)
            raise
        needs = self.needs_james(by, new)
        if new != self.now and by != "james" and (needs or step.by == "james"):
            self.ask(Waiting(by, dict(self.now.hand), undoes=step))
            return "asked", new
        source.remove(step)
        old = self.now
        if self.land(new, by):
            target.append(Step(self.version, step.actor, by, old, new))
        return "landed", new

    def taken_back(self, old: Plain, was: Plain) -> Plain:
        """The design as it is now, with what a step wrote put back where it still stands."""
        new = copy.deepcopy(self.now)
        for spot in changed(old.hand, was.hand):
            if self.now.hand.get(spot) == was.hand.get(spot):
                new.hand.pop(spot, None)
                if spot in old.hand:
                    new.hand[spot] = old.hand[spot]
        before, after, now = entries(old), entries(was), entries(self.now)
        made = []
        for kind, name in changed(before, after):
            if now.get((kind, name)) != after.get((kind, name)):
                continue
            value = copy.deepcopy(before.get((kind, name)))
            if kind == "set":
                setattr(new, name, value)
            elif value is not None:
                (new.parts if kind == "part" else new.palettes)[name] = value
            elif kind == "part":
                del new.parts[name]
            else:
                made.append(name)
        for name in made:
            if name not in {new.palette, *(p["palette"] for p in new.parts.values())}:
                del new.palettes[name]
        order = [p for p in (old.order if self.now.order == was.order else self.now.order) if p in new.parts]
        for i, name in enumerate(old.order):
            if name in new.parts and name not in order:
                below = [order.index(p) for p in old.order[:i] if p in order]
                order.insert(max(below) + 1 if below else 0, name)
        new.order = order + sorted(new.parts.keys() - set(order))
        return new

    # the proposal

    def proposed(self) -> Plain:
        waiting, new = self.waiting, self.now
        if waiting.undoes:
            new = self.taken_back(waiting.undoes.old, waiting.undoes.new)
        new = new.edited(waiting.actor, waiting.work, self.now.hand)
        for spot in waiting.touched:
            if self.now.hand.get(spot) != waiting.before.get(spot):
                new.hand.pop(spot, None)
                if spot in self.now.hand:
                    new.hand[spot] = self.now.hand[spot]
        new.blocks()
        self.stay_inside(new)
        if new == self.now:
            raise Wrong("nothing changes")
        return new

    def added(self, ops: list[dict[str, Any]]) -> Plain:
        before = self.waiting
        try:
            shown = self.proposed()
        except Wrong:
            shown = None
        self.waiting = replace(before, work=before.work + ops)
        try:
            new = self.proposed()
            if new == shown:
                raise Wrong("nothing new")
        except Wrong:
            self.waiting = before
            raise
        return new

    def accept(self) -> None:
        new, actor, self.waiting = self.proposed(), self.waiting.actor, None
        self.untold.add(actor)
        self.land_new(new, actor, "james")

    def reject(self, by: str) -> None:
        if by == "james":
            self.untold.add(self.waiting.actor)
        self.waiting = None

    def reopen(self, version: int) -> None:
        """Only the design, what waits and what nobody was told of outlive the session."""
        self.done, self.undone, self.version = [], [], version
        if self.waiting and self.waiting.undoes:
            self.reject("james")  # lost, and that must be told too
        elif self.waiting:
            self.waiting = Waiting(self.waiting.actor, dict(self.now.hand), work=self.waiting.work)

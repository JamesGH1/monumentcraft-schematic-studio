"""Block states as text: exact (`minecraft:x[...]`), auto (`~minecraft:x[...]`) and role (`@ROLE:kind[...]`).

An auto value leaves out the properties a block takes from its neighbours (`Registry.derived`); connect.py
fills them in. A role value names a material of the palette. Ids of other namespaces than `minecraft` are
kept as they are given: nothing is known about them.
"""

from __future__ import annotations

import difflib
import json
import re
from collections.abc import Iterable
from functools import cache, lru_cache
from pathlib import Path

from .config import MINECRAFT

DATA = Path(__file__).resolve().parent / "data"
KINDS = (
    *("block", "slab", "stairs", "wall", "fence", "fence_gate", "pane"),
    *("door", "trapdoor", "pillar", "button", "pressure_plate", "carpet"),
)
ANY_BLOCK = ("block", "pillar")
"""Kinds every block may fill: a role is a material, and concrete can stand where a log could."""
SIDES = ("north", "east", "south", "west")
_DERIVED = {
    "fence": frozenset(SIDES),
    "pane": frozenset(SIDES),
    "wall": frozenset((*SIDES, "up")),
    "stairs": frozenset(("shape",)),
    "fence_gate": frozenset(("in_wall",)),
}
_AIR = {f"minecraft:{name}": "minecraft:air" for name in ("cave_air", "void_air")}
"""The game's names for air it made itself. In a build they mean nothing else than air."""
_ID = re.compile(r"[a-z0-9_.-]+:[a-z0-9_./-]+")
_PROPERTY = re.compile(r"[a-z0-9_]+")
_ROLE = re.compile(r"@([A-Z][A-Z0-9_]{0,63})(?::([a-z_]+))?")


class StateError(ValueError):
    """A block or value the game does not have. `suggestions` holds near matches, best first."""

    def __init__(self, message: str, suggestions: Iterable[str] = ()):
        self.suggestions = list(suggestions)
        self.message = message
        hint = f" (did you mean {', '.join(self.suggestions)}?)" if self.suggestions else ""
        super().__init__(message + hint)


def _shown(text: object) -> str:
    text = str(text)
    return repr(text if len(text) <= 120 else text[:117] + "...")


def split(text: str) -> tuple[str, dict[str, str]]:
    """`head[k=v,...]` -> head and properties; the head keeps its `~` or `@`."""
    head, bracket, body = text.strip().partition("[")
    if not bracket:
        return head, {}
    if not body.endswith("]"):
        raise StateError(f"{_shown(text)} has '[' without a closing ']' at the end")
    props: dict[str, str] = {}
    for part in filter(None, body[:-1].split(",")):
        key, equals, value = (p.strip() for p in part.partition("="))
        if not (equals and _PROPERTY.fullmatch(key) and _PROPERTY.fullmatch(value)):
            raise StateError(f"{_shown(part)} in {_shown(text)} is not 'property=value'")
        if key in props:
            raise StateError(f"{key} is given twice in {_shown(text)}")
        props[key] = value
    return head.strip(), props


def parse(text: str) -> tuple[str, dict[str, str]]:
    """Split an exact state into its namespaced id and its properties. Nothing is looked up."""
    head, props = split(text)
    block = head if ":" in head else f"minecraft:{head}"
    if not _ID.fullmatch(block):
        raise StateError(f"{_shown(text)} is not a block state like 'minecraft:oak_log[axis=y]'")
    return block, props


def fmt(block: str, props: dict[str, str]) -> str:
    """The canonical text: properties sorted by name (the game's own order), no brackets when there are none."""
    if not props:
        return block
    return f"{block}[{','.join(f'{k}={props[k]}' for k in sorted(props))}]"


class Registry:
    """The blocks of one Minecraft version. Get it with `Registry.load()`."""

    def __init__(self, blocks: dict[str, tuple[dict[str, list[str]], dict[str, str]]], tabs: list):
        self._blocks = blocks
        self._tabs = tabs
        self._kinds = {block: _kind(block, props) for block, (props, _) in blocks.items()}
        self._role_props: dict[str, dict[str, set[str]]] = {kind: {} for kind in KINDS}
        for block, (props, _) in blocks.items():
            for kind in {self._kinds[block], *ANY_BLOCK}:
                for name, values in props.items():
                    self._role_props[kind].setdefault(name, set()).update(values)
        # each instance keeps its own memory of texts it has seen; the same few hundred come back constantly
        self.canonical = lru_cache(1 << 16)(self.canonical)  # type: ignore[method-assign]
        self.normal_value = lru_cache(1 << 16)(self.normal_value)  # type: ignore[method-assign]

    @staticmethod
    @cache
    def load(version: str = MINECRAFT) -> Registry:
        """The registry of a version, read once."""
        raw = json.loads((DATA / f"blocks_{version}.json").read_text())
        facts = json.loads((DATA / f"block_facts_{version}.json").read_text())
        return Registry({f"minecraft:{name}": tuple(entry) for name, entry in raw.items()}, facts["tabs"])

    # looking blocks up

    def known(self, block: str) -> bool:
        return block in self._blocks

    def props(self, block: str) -> dict[str, list[str]]:
        """Property -> allowed values; empty for a block of another namespace."""
        return self._entry(block)[0]

    def defaults(self, block: str) -> dict[str, str]:
        return self._entry(block)[1]

    def kind_of(self, block: str) -> str:
        """One of KINDS; `block` for everything without a kind of its own, and for unknown blocks."""
        return self._kinds.get(block, "block")

    def derived(self, block: str) -> frozenset[str]:
        """The properties this block takes from its neighbours; empty for most blocks."""
        return _DERIVED.get(self.kind_of(block), frozenset())

    def placeable(self) -> list[dict[str, str]]:
        """What the game's creative menu offers, in its order: `{"id", "state", "group"}`, group being the tab."""
        return [
            {"id": block, "state": fmt(block, self.defaults(block)), "group": tab}
            for tab, names in self._tabs
            for block in (f"minecraft:{name}" for name in names)
        ]

    def _entry(self, block: str) -> tuple[dict[str, list[str]], dict[str, str]]:
        entry = self._blocks.get(block)
        if entry is not None:
            return entry
        if not block.startswith("minecraft:"):
            return {}, {}
        near = _alike(block, self._blocks)
        raise StateError(f"Minecraft {MINECRAFT} has no block {_shown(block)}", near)

    # normal forms

    def canonical(self, text: str) -> str:
        """An exact state with every property (missing ones get the game's default). Raises StateError."""
        block, props = parse(text)
        return fmt(_AIR.get(block, block), self._filled(block, props))

    def normal_value(self, text: str) -> str:
        """The one spelling of an exact, `~auto` or `@ROLE[:kind][props]` value. Raises StateError.

        `~` on a block that takes nothing from its neighbours gives the exact state."""
        text = text.strip()
        if text.startswith("@"):
            role, kind, props = self._role(text)
            return fmt(f"@{role}" if kind == "block" else f"@{role}:{kind}", props)
        if text.startswith("~"):
            return self._auto(*parse(text[1:]))
        return self.canonical(text)

    def resolve_role(self, value: str, palette: dict[str, dict[str, str]]) -> str:
        """Turn a role value into an exact or auto value using `{role: {kind: block}}`. Raises StateError.

        A palette entry may carry properties of its own (`quartz_pillar[axis=y]`); the role value's win.
        For the kinds in ANY_BLOCK a property the block lacks is dropped: `@BEAM[axis=x]` works for logs
        and for concrete."""
        role, kind, wanted = self._role(value)
        if role not in palette:
            raise StateError(
                f"the palette has no role {role}", difflib.get_close_matches(role, palette, cutoff=0.5)
            )
        if kind not in palette[role]:
            has = ", ".join(sorted(palette[role])) or "nothing"
            raise StateError(f"role {role} has no {kind} in the palette (it has {has})")
        block, own = parse(palette[role][kind])
        props = own | wanted
        if self.known(block):
            if kind in ANY_BLOCK:
                props = {k: v for k, v in props.items() if k in own or v in self.props(block).get(k, ())}
            elif self.kind_of(block) != kind:
                raise StateError(
                    f"role {role}: {block} is a {self.kind_of(block)}, the palette lists it as {kind}"
                )
        derived = self.derived(block)
        return self._auto(block, {k: v for k, v in props.items() if k not in derived})

    def _auto(self, block: str, props: dict[str, str]) -> str:
        derived = self.derived(block)
        if given := sorted(derived & props.keys()):
            raise StateError(
                f"{', '.join(given)} of ~{block}: the neighbours decide that, leave it out or drop the '~'"
            )
        full = self._filled(block, props)
        if not derived:
            return fmt(_AIR.get(block, block), full)
        return "~" + fmt(block, {k: v for k, v in full.items() if k not in derived})

    def _filled(self, block: str, given: dict[str, str]) -> dict[str, str]:
        allowed, defaults = self._entry(block)
        if not self.known(block):
            return given
        for name, value in given.items():
            if name not in allowed:
                has = f"it has {', '.join(sorted(allowed))}" if allowed else "it has none"
                raise StateError(f"{block} has no property {_shown(name)} ({has})")
            if value not in allowed[name]:
                raise StateError(f"{name} of {block} cannot be {_shown(value)}: {', '.join(allowed[name])}")
        return defaults | given

    def _role(self, text: str) -> tuple[str, str, dict[str, str]]:
        head, props = split(text)
        match = _ROLE.fullmatch(head)
        if not match:
            raise StateError(f"{_shown(text)} is not a role like '@FLOOR' or '@ROOF:stairs[facing=south]'")
        role, kind = match[1], match[2] or "block"
        if kind not in KINDS:
            raise StateError(
                f"{_shown(kind)} is not a kind of block: {', '.join(KINDS)}",
                difflib.get_close_matches(kind, KINDS),
            )
        if given := sorted(_DERIVED.get(kind, frozenset()) & props.keys()):
            raise StateError(
                f"{', '.join(given)} in {_shown(text)}: the neighbours decide that, leave it out"
            )
        for name, value in props.items():
            if value not in self._role_props[kind].get(name, ()):
                raise StateError(f"no {kind} has {name}={value} (in {_shown(text)})")
        return role, kind, props


def _alike(block: str, blocks: Iterable[str]) -> list[str]:
    """The three blocks whose names come closest, counting both letters and whole words: `chain` finds
    `iron_chain`, `smooth_quartz_wall` finds `smooth_quartz_stairs`."""
    name = block.partition(":")[2]
    if len(name) > 64:
        return []
    words = set(name.split("_"))
    match = difflib.SequenceMatcher(b=name)
    scores = {}
    for candidate in blocks:
        other = candidate.partition(":")[2]
        others = set(other.split("_"))
        match.set_seq1(other)
        scores[candidate] = match.ratio() + len(words & others) / len(words | others)
    return [c for c in sorted(scores, key=lambda c: (-scores[c], c))[:3] if scores[c] > 0.75]


def _kind(block: str, props: dict[str, list[str]]) -> str:
    """The kind of a block of the game, by its name; `pillar` is whatever stands along an axis."""
    if set(props) == {"axis"} and "y" in props["axis"]:
        return "pillar"
    if block.endswith("_bars"):
        return "pane"
    return next((kind for kind in KINDS if kind not in ANY_BLOCK and block.endswith(f"_{kind}")), "block")

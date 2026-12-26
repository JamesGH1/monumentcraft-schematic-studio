"""Rotate and mirror block values and positions.

Every property is recognised by its name and value, so exact, auto and role values turn alike, and blocks of
mods as far as they use the game's own names. A rotation never swaps left and right; a mirror always does.
Where the game's own mirror breaks things (it splits double chests and bends stair corners the wrong way) this
gives the result a mirror would show. The one exception is the chiseled bookshelf, whose slots stay as they
are, like in the game.
"""

from __future__ import annotations

from collections.abc import Callable
from functools import lru_cache

import numpy as np

from .states import SIDES, fmt, split

_FLIP = {"x": {"east": "west", "west": "east"}, "z": {"north": "south", "south": "north"}}
_HANDED = ("shape", "hinge", "type", "side_chain")  # stairs, doors, chests, shelves
_OTHER_HAND = {"left": "right", "right": "left"}


def _check(rotate: int, mirror: str | None) -> None:
    if rotate not in (0, 90, 180, 270):
        raise ValueError(f"rotate must be 0, 90, 180 or 270, not {rotate!r}")
    if mirror not in (None, "x", "z"):
        raise ValueError(
            f'mirror must be "x" (flips east and west), "z" (north and south) or none, not {mirror!r}'
        )


def turn_positions(pos: np.ndarray, rotate: int, mirror: str | None = None) -> np.ndarray:
    """int[N,3] positions mirrored, then turned clockwise seen from above, about the cell 0 0 0."""
    _check(rotate, mirror)
    x, y, z = pos[:, 0], pos[:, 1], pos[:, 2]
    if mirror == "x":
        x = -x
    elif mirror == "z":
        z = -z
    for _ in range(rotate // 90):
        x, z = -z, x
    return np.stack((x, y, z), axis=1)


@lru_cache(1 << 16)
def turn(value: str, rotate: int, mirror: str | None = None) -> str:
    """`value` (exact, auto or role) mirrored (`"x"` flips east and west, `"z"` north and south), then turned
    clockwise seen from above by `rotate` degrees (0, 90, 180, 270)."""
    _check(rotate, mirror)
    head, props = split(value)
    if mirror:
        flip = _FLIP[mirror]
        half_turn = 16 if mirror == "x" else 8  # signs: 0 faces south, 4 west, 8 north, 12 east
        props = _moved(props, lambda d: flip.get(d, d), lambda r: half_turn - r, swap_hands=True)
    if rotate:
        quarters = rotate // 90
        props = _moved(props, lambda d: _turned(d, quarters), lambda r: r + 4 * quarters, swap_hands=False)
    return fmt(head, props)


def _turned(direction: str, quarters: int) -> str:
    return SIDES[(SIDES.index(direction) + quarters) % 4] if direction in SIDES else direction


def _moved(
    props: dict[str, str], move: Callable[[str], str], move_sixteenth: Callable[[int], int], swap_hands: bool
) -> dict[str, str]:
    out = {}
    for name, value in props.items():
        if name == "rotation" and value.isdigit():
            value = str(move_sixteenth(int(value)) % 16)
        elif name == "axis" and value in ("x", "z"):
            value = "x" if move("east" if value == "x" else "south") in ("east", "west") else "z"
        elif name in ("facing", "vertical_direction", "orientation", "shape"):
            value = _in_order([move(word) for word in value.split("_")])
        if swap_hands and name in _HANDED:
            value = "_".join(_OTHER_HAND.get(word, word) for word in value.split("_"))
        out[move(name)] = value
    return out


def _in_order(words: list[str]) -> str:
    """Rail shapes name north or south first, and `north_south`, `east_west` as such."""
    if len(words) == 2 and set(words) <= set(SIDES):
        words.sort(key=("north", "south", "east", "west").index)
    return "_".join(words)

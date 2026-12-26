"""The directions a picture can be taken from, and how several of them share one sheet."""

from __future__ import annotations

import math
import re
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np
from PIL import ImageFont

from .grid import Box
from .tool_specs import VIEWS

MAX_SCALE = 48
FIELD_OF_VIEW = 70
"""Up and down, in degrees: what the game uses unless one changes it."""
GAP, LINE = 10, 17
FONT = ImageFont.load_default(12)
FOOTER = 4 * LINE

_YAW = {"south": 0, "se": 45, "east": 90, "ne": 135, "north": 180, "nw": 225, "west": 270, "sw": 315}
_ISO_PITCH = math.degrees(math.atan(1 / math.sqrt(2)))
_TOP_PITCH = 89.9  # at exactly 90 the renderer turns the picture upside down
_SLICE = re.compile(r"slice ([xyz]) ?= ?(-?\d{1,6})")
_EYE = re.compile(r"eye (-?\d{1,6}) (-?\d{1,6}) (-?\d{1,6}) to (-?\d{1,6}) (-?\d{1,6}) (-?\d{1,6})")

Spot = tuple[int, int, int]
Cut = tuple[int, int] | None
"""(axis, highest coordinate kept)"""


@dataclass(frozen=True)
class View:
    """A direction to look from, and what is cut away first."""

    caption: str
    yaw: float
    pitch: float
    cut: Cut = None
    eye: Spot | None = None
    """Set for a view with perspective, as a player has it: from the middle of this block…"""
    target: Spot | None = None
    """…to the middle of this one. All other views have none: far things are as big as near ones."""

    @property
    def axes(self) -> np.ndarray:
        """Unit vectors to the right, up, and towards the viewer."""
        yaw, pitch = math.radians(self.yaw), math.radians(self.pitch)
        right = np.array([math.cos(yaw), 0, -math.sin(yaw)])
        near = np.array([math.sin(yaw) * math.cos(pitch), math.sin(pitch), math.cos(yaw) * math.cos(pitch)])
        return np.stack([right, np.cross(near, right), near])


def parse_view(text: str) -> View:
    name = " ".join(text.lower().replace(",", " ").split())
    if found := _SLICE.fullmatch(name):
        axis, at = "xyz".index(found[1]), int(found[2])
        side = ("the east", "above", "the south")[axis]
        yaw, pitch = ((90, 0), (0, _TOP_PITCH), (0, 0))[axis]
        return View(f"slice {found[1]}={at}, from {side}", yaw, pitch, (axis, at))
    if found := _EYE.fullmatch(name):
        numbers = [int(n) for n in found.groups()]
        return _from_eye(tuple(numbers[:3]), tuple(numbers[3:]))  # type: ignore[arg-type]
    if name == "top":
        return View("top, north up", 0, _TOP_PITCH)
    if name in ("north", "south", "east", "west"):
        return View(f"from the {name}", _YAW[name], 0)
    corner = {"iso": "se"}.get(name, name.removeprefix("iso "))
    if name.startswith("iso") and corner in ("ne", "nw", "se", "sw"):
        return View(f"iso from the {corner.upper()}", _YAW[corner], _ISO_PITCH)
    raise ValueError(f"unknown view {text[:60]!r}; use one of: {VIEWS}")


def _from_eye(eye: Spot, target: Spot) -> View:
    x, y, z = (e - t for e, t in zip(eye, target, strict=True))
    if not (x or y or z):
        raise ValueError("an eye view must look at another block than the one it is in")
    pitch = math.degrees(math.atan2(y, math.hypot(x, z)))
    caption = f"eye at {' '.join(map(str, eye))}, looking at {' '.join(map(str, target))}"
    yaw = math.degrees(math.atan2(x, z))
    return View(caption, yaw, max(-_TOP_PITCH, min(pitch, _TOP_PITCH)), None, eye, target)


# laying out


@dataclass(frozen=True)
class Tile:
    view: View
    box: Box
    left: int
    top: int
    width: int
    height: int
    scale: float

    def at(self, points: np.ndarray) -> np.ndarray:
        """Where points of the design fall in this tile, in pixels. Not for eye views."""
        right, up, _ = self.view.axes
        away = points - (np.array(self.box[:3]) + np.array(self.box[3:]) + 1) / 2
        x, y = away @ right * self.scale + self.width / 2, self.height / 2 - away @ up * self.scale
        return np.stack([x, y], axis=-1)


def extent(view: View, box: Box) -> tuple[float, float]:
    """Width and height of the whole box in a view, in blocks."""
    size = np.array(box[3:]) - box[:3] + 1
    right, up, _ = np.abs(view.axes)
    return float(right @ size), float(up @ size)


def best_layout(views: Sequence[View], box: Box, limit: int) -> list[Tile]:
    """The biggest scale at which everything fits. An eye view has no scale: it takes a fixed share."""
    best = _layout(views, box, MAX_SCALE, limit)
    if best:
        return best
    low, high = 0.0, float(MAX_SCALE)
    for _ in range(24):
        middle = (low + high) / 2
        tiles = _layout(views, box, middle, limit)
        if tiles:
            low, best = middle, tiles
        else:
            high = middle
    if not best:
        raise ValueError(f"{len(views)} views don't fit in {limit} pixels; ask for fewer or a bigger picture")
    return best


def _layout(views: Sequence[View], box: Box, scale: float, limit: int) -> list[Tile] | None:
    """Tiles in rows, each with room for its caption above it, or None when they don't fit."""
    tiles = []
    left = top = GAP
    row = 0
    eye_width = limit - 2 * GAP if len(views) == 1 else limit // 2 - 2 * GAP
    for view in views:
        if view.eye:
            width, height = eye_width, eye_width * 3 // 4
        else:
            width, height = (max(1, math.ceil(n * scale)) for n in extent(view, box))
        needed = max(width, math.ceil(FONT.getlength(view.caption)))
        if left > GAP and left + needed + GAP > limit:
            left, top, row = GAP, top + LINE + row + GAP, 0
        if left + needed + GAP > limit or top + LINE + height + GAP + FOOTER > limit:
            return None
        tiles.append(Tile(view, box, left, top + LINE, width, height, scale))
        left, row = left + needed + 2 * GAP, max(row, height)
    return tiles

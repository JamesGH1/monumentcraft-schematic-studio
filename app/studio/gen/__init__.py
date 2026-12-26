"""The language generators are written in. GUIDE.md beside this file teaches it."""

from .build import Build, Side
from .cells import Cells
from .paint import AIR, Paint, blend, checker, mix, pattern
from .params import choice, flag, param
from .shapes import Shape, arch, bays, disc, ellipse, octagon, polygon, rect, shape, strip
from .solids import (
    Curve,
    Solid,
    box,
    curve,
    ellipsoid,
    hull,
    line,
    revolve,
    solid,
    stack,
    tube,
)

__all__ = [
    "AIR",
    "Build",
    "Cells",
    "Curve",
    "Paint",
    "Shape",
    "Side",
    "Solid",
    "arch",
    "bays",
    "blend",
    "box",
    "checker",
    "choice",
    "curve",
    "disc",
    "ellipse",
    "ellipsoid",
    "flag",
    "hull",
    "line",
    "mix",
    "octagon",
    "param",
    "pattern",
    "polygon",
    "rect",
    "revolve",
    "shape",
    "solid",
    "stack",
    "strip",
    "tube",
]

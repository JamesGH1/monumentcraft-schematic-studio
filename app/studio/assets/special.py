"""Blocks the game draws with code instead of a model file: chests, beds, signs, banners, heads, fluids…

Box sizes, texture offsets and placements are the numbers of the game's own renderers (26.1.2), closed and at rest.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Iterable
from typing import NamedTuple

import numpy as np

from .shapes import DOWN, EAST, NORTH, SIZE, SOUTH, UP, WEST, Face, face_uv, on_side

Props = dict[str, str]
ALL = frozenset(range(6))
YAW = {"south": 0, "west": 90, "north": 180, "east": 270}
STEP = {"south": (0, 1), "west": (-1, 0), "north": (0, -1), "east": (1, 0)}


def _move(x: float, y: float, z: float) -> np.ndarray:
    out = np.eye(4)
    out[:3, 3] = x, y, z
    return out


def _scale(x: float, y: float, z: float) -> np.ndarray:
    return np.diag([x, y, z, 1.0])


def _spin(axis: str, degrees: float) -> np.ndarray:
    c, s = math.cos(math.radians(degrees)), math.sin(math.radians(degrees))
    a, b = {"x": (1, 2), "y": (2, 0), "z": (0, 1)}[axis]
    out = np.eye(4)
    out[a, a], out[a, b], out[b, a], out[b, b] = c, -s, s, c
    return out


def _about(x: float, y: float, z: float, turn: np.ndarray) -> np.ndarray:
    return _move(x, y, z) @ turn @ _move(-x, -y, -z)


class Box(NamedTuple):
    """A box of an entity model: where its unfolded texture starts, its low corner and its size."""

    offset: tuple[int, int]
    low: tuple[float, float, float]
    size: tuple[float, float, float]
    faces: frozenset[int] = ALL
    pose: np.ndarray = np.eye(4)
    grow: float = 0
    mirror: bool = False


def _box_faces(
    box: Box, texture: str, sheet: tuple[int, int], place: np.ndarray, tint: int = -1
) -> list[Face]:
    """The game's own unfolding of a box (ModelPart.Cube), placed in the block."""
    (tx, ty), (w, h, d) = box.offset, box.size
    x0, y0, z0 = (n - box.grow for n in box.low)
    x1, y1, z1 = (n + s + box.grow for n, s in zip(box.low, box.size, strict=True))
    if box.mirror:
        x0, x1 = x1, x0
    u = (tx, tx + d, tx + d + w, tx + d + w + w, tx + d + w + d, tx + d + w + d + w)
    v = (ty, ty + d, ty + d + h)
    unfolded = {
        DOWN: ([(x1, y0, z1), (x0, y0, z1), (x0, y0, z0), (x1, y0, z0)], (u[1], v[0], u[2], v[1])),
        UP: ([(x1, y1, z0), (x0, y1, z0), (x0, y1, z1), (x1, y1, z1)], (u[2], v[1], u[3], v[0])),
        WEST: ([(x0, y0, z0), (x0, y0, z1), (x0, y1, z1), (x0, y1, z0)], (u[0], v[1], u[1], v[2])),
        NORTH: ([(x1, y0, z0), (x0, y0, z0), (x0, y1, z0), (x1, y1, z0)], (u[1], v[1], u[2], v[2])),
        EAST: ([(x1, y0, z1), (x1, y0, z0), (x1, y1, z0), (x1, y1, z1)], (u[2], v[1], u[4], v[2])),
        SOUTH: ([(x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)], (u[4], v[1], u[5], v[2])),
    }
    matrix = place @ box.pose
    out = []
    for side in sorted(box.faces):
        corners, (u0, v0, u1, v1) = unfolded[side]
        if u0 == u1 or v0 == v1:
            continue
        points = np.array(corners, float) @ matrix[:3, :3].T + matrix[:3, 3]
        uv = np.array([(u1, v0), (u0, v0), (u0, v1), (u1, v1)], float) * SIZE / sheet
        if box.mirror:
            points, uv = points[::-1], uv[::-1]
        out.append(Face(points, uv, texture, tint=tint))
    return out


def _built(boxes: Iterable[Box], texture: str, sheet: tuple[int, int], place: np.ndarray) -> list[Face]:
    return [face for box in boxes for face in _box_faces(box, texture, sheet, place)]


def _yaw(props: Props) -> float:
    """Degrees the block looks away from south, from `facing` or a sign's sixteen `rotation` steps."""
    return YAW[props["facing"]] if "facing" in props else int(props["rotation"]) * 22.5


# chests


def _chest_boxes(left: int, width: int, latch: tuple[int, int], open_side: int | None) -> list[Box]:
    faces = ALL - {open_side}
    return [
        Box((0, 19), (left, 0, 1), (width, 10, 14), faces),
        Box((0, 0), (left, 9, 1), (width, 5, 14), faces),
        Box((0, 0), (latch[0], 7, 15), (latch[1], 4, 1), faces),
    ]


CHESTS = {
    "single": _chest_boxes(1, 14, (7, 2), None),
    "right": _chest_boxes(1, 15, (15, 1), EAST),
    "left": _chest_boxes(0, 15, (0, 1), WEST),
}


def _chest(block: str, props: Props) -> list[Face]:
    half = props.get("type", "single")
    if "copper" in block:
        age = next((a for a in ("exposed", "weathered", "oxidized") if a in block), None)
        kind = f"copper_{age}" if age else "copper"
    else:
        kind = {"chest": "normal", "trapped_chest": "trapped", "ender_chest": "ender"}[block]
    texture = f"entity/chest/{kind}" + ("" if half == "single" else f"_{half}")
    return _built(CHESTS[half], texture, (64, 64), _about(8, 0, 8, _spin("y", -_yaw(props))))


# beds


def _leg(offset: tuple[int, int], x: float, z: float, turn: float) -> Box:
    return Box(offset, (x, 6, z), (3, 3, 3), ALL - {DOWN}, _spin("z", turn) @ _spin("x", 90))


BEDS = {
    "head": [
        Box((0, 0), (0, 0, 0), (16, 16, 6), ALL - {UP}),
        _leg((50, 6), 0, 0, 90),
        _leg((50, 18), -16, 0, 180),
    ],
    "foot": [
        Box((0, 22), (0, 0, 0), (16, 16, 6), ALL - {DOWN}),
        _leg((50, 0), 0, -16, 0),
        _leg((50, 12), -16, -16, 270),
    ],
}


def _bed(block: str, props: Props) -> list[Face]:
    place = _move(0, 9, 0) @ _spin("x", 90) @ _about(8, 8, 8, _spin("z", 180 + _yaw(props)))
    return _built(BEDS[props["part"]], f"entity/bed/{block.removesuffix('_bed')}", (64, 64), place)


# signs

SIGN_BOARD = Box((0, 0), (-12, -14, -1), (24, 12, 2))
SIGN_POST = Box((0, 14), (-1, -2, -1), (2, 14, 2))
HANGING_BOARD = Box((0, 12), (-7, 0, -1), (14, 10, 2))
HANGING_PLANK = Box((0, 0), (-8, -6, -2), (16, 2, 4))
STRAIGHT_CHAINS = [
    Box((u, 6), (-1.5, 0, 0), (3, 6, 0), ALL, _move(x, -6, 0) @ _spin("y", turn))
    for x in (-5, 5)
    for u, turn in ((0, -45), (6, 45))
]
JOINED_CHAINS = Box((14, 6), (-6, -6, 0), (12, 6, 0))


def _sign(block: str, props: Props) -> list[Face]:
    wood = block.removesuffix("_sign").removesuffix("_wall")
    place = _move(8, 8, 8) @ _spin("y", -_yaw(props))
    boxes = [SIGN_BOARD, SIGN_POST]
    if block.endswith("_wall_sign"):
        place, boxes = place @ _move(0, -5, -7), [SIGN_BOARD]
    return _built(boxes, f"entity/signs/{wood}", (64, 32), place @ _scale(2 / 3, -2 / 3, -2 / 3))


def _hanging_sign(block: str, props: Props) -> list[Face]:
    wood = block.removesuffix("_hanging_sign").removesuffix("_wall")
    if block.endswith("_wall_hanging_sign"):
        boxes = [HANGING_BOARD, HANGING_PLANK, *STRAIGHT_CHAINS]
    elif props["attached"] == "true":
        boxes = [HANGING_BOARD, JOINED_CHAINS]
    else:
        boxes = [HANGING_BOARD, *STRAIGHT_CHAINS]
    place = _move(8, 15, 8) @ _spin("y", -_yaw(props)) @ _move(0, -5, 0) @ _scale(1, -1, -1)
    return _built(boxes, f"entity/signs/hanging/{wood}", (64, 32), place)


# banners


def _banner(block: str, props: Props) -> list[Face]:
    wall = block.endswith("_wall_banner")
    top, back = (-20.5, 9.5) if wall else (-44, -1)
    place = _move(8, 0, 8) @ _spin("y", -_yaw(props)) @ _scale(2 / 3, -2 / 3, -2 / 3)
    wood = [Box((0, 42), (-10, top, back), (20, 2, 2))]
    if not wall:
        wood.append(Box((44, 0), (-1, -42, -1), (2, 42, 2)))
    cloth = Box((0, 0), (-10, 0, -2), (20, 40, 1), ALL, _move(0, top, back + 1) @ _spin("x", -2.25))
    return [
        *_built(wood, "entity/banner/banner_base", (64, 64), place),
        *_box_faces(cloth, "entity/banner/base", (64, 64), place, tint=0),
    ]


# shulker boxes

UPRIGHT = {
    "up": np.eye(4),
    "down": _spin("x", 180),
    "south": _spin("x", 90),
    "north": _spin("x", 90) @ _spin("z", 180),
    "west": _spin("x", 90) @ _spin("z", 90),
    "east": _spin("x", 90) @ _spin("z", -90),
}
# The lid's open bottom and the base's top are inside and never seen.
SHULKER = [
    Box((0, 0), (-8, 8, -8), (16, 12, 16), ALL - {UP}),
    Box((0, 28), (-8, 16, -8), (16, 8, 16), ALL - {DOWN}),
]


def _shulker_box(block: str, props: Props) -> list[Face]:
    colour = block.removesuffix("shulker_box").rstrip("_")
    texture = "entity/shulker/shulker" + (f"_{colour}" if colour else "")
    place = _move(8, 8, 8) @ UPRIGHT[props["facing"]] @ _scale(1, -1, -1) @ _move(0, -16, 0)
    return _built(SHULKER, texture, (64, 64), place)


# heads

HEAD = Box((0, 0), (-4, -8, -4), (8, 8, 8))
PIGLIN_HEAD = [
    Box((0, 0), (-5, -8, -4), (10, 8, 8)),
    Box((31, 1), (-2, -4, -5), (4, 4, 1)),
    Box((2, 4), (2, -2, -5), (1, 2, 1)),
    Box((2, 0), (-3, -2, -5), (1, 2, 1)),
    Box((51, 6), (0, 0, -2), (1, 5, 4), ALL, _move(4.5, -6, 0) @ _spin("z", -30)),
    Box((39, 6), (-1, 0, -2), (1, 5, 4), ALL, _move(-4.5, -6, 0) @ _spin("z", 30)),
]
_DRAGON = _move(0, -7.986666, 0) @ _scale(0.75, 0.75, 0.75)
DRAGON_HEAD = [
    Box((176, 44), (-6, -1, -24), (12, 5, 16), ALL, _DRAGON),
    Box((112, 30), (-8, -8, -10), (16, 16, 16), ALL, _DRAGON),
    Box((0, 0), (-5, -12, -4), (2, 4, 6), ALL, _DRAGON, mirror=True),
    Box((112, 0), (-5, -3, -22), (2, 2, 4), ALL, _DRAGON, mirror=True),
    Box((0, 0), (3, -12, -4), (2, 4, 6), ALL, _DRAGON),
    Box((112, 0), (3, -3, -22), (2, 2, 4), ALL, _DRAGON),
    Box((176, 65), (-6, 0, -16), (12, 4, 16), ALL, _DRAGON @ _move(0, 4, -8)),
]
HEADS: dict[str, tuple[list[Box], str, tuple[int, int]]] = {
    "skeleton_skull": ([HEAD], "skeleton/skeleton", (64, 32)),
    "wither_skeleton_skull": ([HEAD], "skeleton/wither_skeleton", (64, 32)),
    "creeper_head": ([HEAD], "creeper/creeper", (64, 32)),
    "zombie_head": ([HEAD, Box((32, 0), *HEAD[1:3], grow=0.25)], "zombie/zombie", (64, 64)),
    "player_head": ([HEAD, Box((32, 0), *HEAD[1:3], grow=0.25)], "player/wide/steve", (64, 64)),
    "piglin_head": (PIGLIN_HEAD, "piglin/piglin", (64, 64)),
    "dragon_head": (DRAGON_HEAD, "enderdragon/dragon", (256, 256)),
}


def _head(block: str, props: Props) -> list[Face]:
    boxes, texture, sheet = HEADS[block.replace("_wall", "")]
    if "facing" in props:
        dx, dz = STEP[props["facing"]]
        place = _move(8 - 4 * dx, 4, 8 - 4 * dz) @ _spin("y", 180 - _yaw(props))
    else:
        place = _move(8, 0, 8) @ _spin("y", -_yaw(props))
    return _built(boxes, f"entity/{texture}", sheet, place @ _scale(-1, -1, 1))


# the rest

GOLEM = [
    Box((0, 15), (-4, -11, -3), (8, 6, 6)),
    Box((0, 0), (-4, -16, -5), (8, 5, 10)),
    Box((56, 0), (-1, -13, -6), (2, 3, 2)),
    Box((37, 8), (-1, -20, -1), (2, 4, 2)),
    Box((37, 0), (-2, -24, -2), (4, 4, 4)),
    Box((36, 16), (-7, -12, -2), (3, 10, 4)),
    Box((50, 16), (4, -12, -2), (3, 10, 4)),
    Box((0, 27), (-4, -5, -2), (4, 5, 4)),
    Box((16, 27), (0, -5, -2), (4, 5, 4)),
]


def _golem_statue(block: str, props: Props) -> list[Face]:
    """Always the standing pose."""
    age = next((f"_{a}" for a in ("exposed", "weathered", "oxidized") if a in block), "")
    place = _move(8, 0, 8) @ _spin("y", 180 - _yaw(props)) @ _spin("z", 180)
    return _built(GOLEM, f"entity/copper_golem/copper_golem{age}", (64, 64), place)


def _decorated_pot(block: str, props: Props) -> list[Face]:
    neck = _move(0, 37, 16) @ _spin("x", 180)
    boxes = [
        Box((0, 0), (4, 17, 4), (8, 3, 8), ALL, neck, grow=-0.1),
        Box((0, 5), (5, 20, 5), (6, 1, 6), ALL, neck, grow=0.2),
        Box((-14, 13), (1, 16, 1), (14, 0, 14), frozenset({UP})),
        Box((-14, 13), (1, 0, 1), (14, 0, 14), frozenset({DOWN})),
    ]
    place = _about(8, 8, 8, _spin("y", 180 - _yaw(props)))
    around = []
    for quarter in range(4):
        corners = np.array([(15, 16, 1), (15, 0, 1), (1, 0, 1), (1, 16, 1)], float)
        turned = (corners - 8) @ _spin("y", 90 * quarter)[:3, :3].T + 8
        uv = np.array([(1, 0), (1, 16), (15, 16), (15, 0)], float)
        around.append(Face(turned, uv, "entity/decorated_pot/decorated_pot_side"))
    return [*_built(boxes, "entity/decorated_pot/decorated_pot_base", (32, 32), place), *around]


def _conduit(block: str, props: Props) -> list[Face]:
    return _built([Box((0, 0), (-3, -3, -3), (6, 6, 6))], "entity/conduit/base", (32, 16), _move(8, 8, 8))


def _bell(block: str, props: Props) -> list[Face]:
    """Only the bell itself: its frame is an ordinary model."""
    boxes = [Box((0, 0), (5, 6, 5), (6, 7, 6)), Box((0, 13), (4, 4, 4), (8, 2, 8))]
    return _built(boxes, "entity/bell/bell_body", (32, 32), np.eye(4))


def _slab(low: float, high: float, texture: str, uv_scale: float = 1, tint: int = -1) -> list[Face]:
    """A block-wide layer between two heights, textured like a full block."""
    out = []
    for side in range(6):
        uv = np.array([(0, 0), (0, SIZE), (SIZE, SIZE), (SIZE, 0)], float)
        corners = on_side(side, uv)
        corners[:, 1] = np.clip(corners[:, 1], low, high)
        out.append(Face(corners, face_uv(side, corners) * uv_scale, texture, tint=tint))
    return out


def _end_portal(block: str, props: Props) -> list[Face]:
    return _slab(6, 12, "entity/end_portal/end_portal", 1 / SIZE)


def _end_gateway(block: str, props: Props) -> list[Face]:
    return _slab(0, SIZE, "entity/end_portal/end_portal", 1 / SIZE)


def _icon(block: str, props: Props) -> list[Face]:
    """Blocks that are invisible in the game: their item picture, standing crosswise, so nothing is hidden."""
    texture = f"item/light_{int(props['level']):02}" if block == "light" else f"item/{block}"
    uv = np.array([(0, 0), (0, SIZE), (SIZE, SIZE), (SIZE, 0)], float)
    flat = on_side(SOUTH, uv) - (8, 8, 16)
    return [
        Face(flat / 2 @ _spin("y", turn)[:3, :3].T + 8, uv, texture, shade=False)
        for turn in (45, 135, 225, 315)
    ]


def fluid(block: str, height: float) -> list[Face]:
    """Water or lava standing `height` sixteenths high."""
    kind = "lava" if block == "lava" else "water"
    # The flowing picture is twice as wide as a block, so a block shows half of it.
    return [
        face._replace(texture=f"block/{kind}_still")
        if side in (DOWN, UP)
        else face._replace(uv=face.uv / 2, texture=f"block/{kind}_flow")
        for side, face in enumerate(_slab(0, height, "", tint=0))
    ]


def surface_height(props: Props) -> float:
    """How high a fluid stands with air above it: 8/9 of a block when still or falling, less as it flows."""
    level = int(props.get("level", 0))
    return SIZE * (8 if level >= 8 else 8 - level) / 9


BY_NAME: dict[str, Callable[[str, Props], list[Face]]] = {
    **dict.fromkeys(HEADS, _head),
    **dict.fromkeys((f"{mob}_wall_{part}" for mob, part in (h.rsplit("_", 1) for h in HEADS)), _head),
    "decorated_pot": _decorated_pot,
    "conduit": _conduit,
    "bell": _bell,
    "end_portal": _end_portal,
    "end_gateway": _end_gateway,
    "barrier": _icon,
    "light": _icon,
    "structure_void": _icon,
}
BY_SUFFIX: tuple[tuple[str, Callable[[str, Props], list[Face]]], ...] = (
    ("chest", _chest),
    ("_bed", _bed),
    ("_hanging_sign", _hanging_sign),
    ("_sign", _sign),
    ("_banner", _banner),
    ("shulker_box", _shulker_box),
    ("_golem_statue", _golem_statue),
)


UNSEEN = frozenset(("waterlogged", "powered", "occupied", "cracked", "attachment", "copper_golem_pose"))
"""Properties that change nothing here."""


def _drawing(block: str) -> Callable[[str, Props], list[Face]] | None:
    return BY_NAME.get(block) or next((draw for suffix, draw in BY_SUFFIX if block.endswith(suffix)), None)


def draws(block: str) -> bool:
    """Whether the game's code adds to this block, or makes all of it."""
    return _drawing(block) is not None


def faces(block: str, props: Props) -> list[Face]:
    """What the game's code adds to a block."""
    draw = _drawing(block)
    return draw(block, props) if draw else []

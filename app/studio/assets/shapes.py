"""From loose textured faces to a baked model: whole cubes, faces that hide a neighbour, see-through or not."""

from __future__ import annotations

import math
from collections.abc import Callable, Iterable, Sequence
from functools import cache
from typing import NamedTuple

import numpy as np

from .textures import CUTOUT, OPAQUE, SIZE, TRANSLUCENT, Textures, opacity, tinted

DOWN, UP, NORTH, SOUTH, WEST, EAST = range(6)
FACES = {"down": DOWN, "up": UP, "north": NORTH, "south": SOUTH, "west": WEST, "east": EAST}
WHITE = 0xFFFFFF

# Per face: its axis, and whether it lies at the high end of that axis.
AXIS = ((1, 0), (1, 1), (2, 0), (2, 1), (0, 0), (0, 1))
# How u and v of a face run in the block: (axis, True when they run the other way).
UV_AXES = (
    ((0, False), (2, True)),
    ((0, False), (2, False)),
    ((0, True), (1, True)),
    ((0, False), (1, True)),
    ((2, False), (1, True)),
    ((2, True), (1, True)),
)


class Face(NamedTuple):
    """A flat textured patch. Corners run counter-clockwise seen from its front."""

    corners: np.ndarray
    """float[4, 3], in 1/16 block"""
    uv: np.ndarray
    """float[4, 2], in 1/16 of the texture's width and height"""
    texture: str
    cull: int = -1
    shade: bool = True
    tint: int = -1
    """Which of the block's tints, or -1"""


def face_uv(face: int, points: np.ndarray) -> np.ndarray:
    """Where points of a block land on the texture of one of its sides when nothing is turned."""
    (u, flip_u), (v, flip_v) = UV_AXES[face]
    return np.stack(
        [
            SIZE - points[:, u] if flip_u else points[:, u],
            SIZE - points[:, v] if flip_v else points[:, v],
        ],
        axis=1,
    )


def on_side(face: int, uv: np.ndarray) -> np.ndarray:
    """The opposite of `face_uv`: points on that side of the block."""
    _, high = AXIS[face]
    points = np.full((len(uv), 3), SIZE * high, float)
    for column, (along, flipped) in enumerate(UV_AXES[face]):
        points[:, along] = SIZE - uv[:, column] if flipped else uv[:, column]
    return points


def direction(corners: np.ndarray) -> int:
    """The side a face looks towards most."""
    a, b = corners[1] - corners[0], corners[2] - corners[0]
    normal = (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])
    axis = max(range(3), key=lambda i: round(abs(normal[i]), 4))
    return (WEST, DOWN, NORTH)[axis] + int(normal[axis] > 0)


def _on_boundary(side: int, corners: np.ndarray) -> bool:
    """Whether a face lies in that side of the block, without sticking out of it."""
    axis, high = AXIS[side]
    flat = (np.abs(corners[:, axis] - SIZE * high) < 1e-3).all()
    return bool(flat and corners.min() > -1e-3 and corners.max() < SIZE + 1e-3)


def _from_uv(uv: np.ndarray, corners: np.ndarray) -> Callable[[np.ndarray], np.ndarray] | None:
    """The map from texture to `corners` positions, or None for a face whose texture has no area."""
    u, v = uv[1] - uv[0], uv[3] - uv[0]
    det = u[0] * v[1] - u[1] * v[0]
    if abs(det) < 1e-9:
        return None
    inverse = np.array([[v[1], -v[0]], [-u[1], u[0]]]) / det
    span = np.stack([corners[1] - corners[0], corners[3] - corners[0]])
    return lambda points: corners[0] + (points - uv[0]) @ inverse.T @ span


def _tiles(face: Face, textures: Textures) -> list[tuple[np.ndarray, np.ndarray, np.ndarray]]:
    """Corners, uv and picture. A picture that is not 16x16 is cut to what the face shows, in pieces that fit
    in a layer; uv is in pixels of the piece."""
    image = textures.image(face.texture)
    if image.shape[:2] == (SIZE, SIZE):
        return [(face.corners, face.uv, image)]
    texels = face.uv * (image.shape[1] / SIZE, image.shape[0] / SIZE)
    place = _from_uv(texels, face.corners)
    if place is None:
        return []
    (u0, v0), (u1, v1) = texels.min(axis=0).tolist(), texels.max(axis=0).tolist()
    out = []
    for top in range(math.floor(v0), math.ceil(v1), SIZE):
        for left in range(math.floor(u0), math.ceil(u1), SIZE):
            low = np.array([max(left, u0), max(top, v0)])
            high = np.array([min(left + SIZE, u1), min(top + SIZE, v1)])
            uv = np.where(texels == (u0, v0), low, high)
            cut = image[top : math.ceil(high[1]), left : math.ceil(high[0])]
            out.append((place(uv), uv - (left, top), cut))
    return out


def _shown(pixels: np.ndarray, uv: np.ndarray) -> np.ndarray:
    """The part of a picture a face shows, at least one pixel."""
    (u0, v0), (u1, v1) = uv.min(axis=0).tolist(), uv.max(axis=0).tolist()
    left, top = min(max(int(u0 + 1e-3), 0), SIZE - 1), min(max(int(v0 + 1e-3), 0), SIZE - 1)
    return pixels[top : max(math.ceil(v1 - 1e-3), top + 1), left : max(math.ceil(u1 - 1e-3), left + 1)]


_CENTRES = np.stack(np.meshgrid(np.arange(SIZE) + 0.5, np.arange(SIZE) + 0.5), axis=-1).reshape(-1, 2)


def _side_picture(side: int, corners: np.ndarray, uv: np.ndarray, pixels: np.ndarray) -> np.ndarray:
    """What a face lying in a side of the block adds to that side, as a 16x16 picture."""
    picture = np.zeros((SIZE * SIZE, 4), np.uint8)
    here = face_uv(side, corners)
    low, high = here.min(axis=0), here.max(axis=0)
    texture_at = _from_uv(here, np.c_[uv, np.zeros(4)])
    upright = np.minimum(np.abs(here - low), np.abs(here - high)).max() < 1e-3
    if texture_at is not None and upright:
        inside = ((low < _CENTRES) & (high > _CENTRES)).all(axis=1)
        at = texture_at(_CENTRES[inside])[:, :2].astype(int)
        height, width = pixels.shape[:2]
        picture[inside] = pixels[at[:, 1].clip(0, height - 1), at[:, 0].clip(0, width - 1)]
    return picture.reshape(SIZE, SIZE, 4)


def _over(top: np.ndarray, below: np.ndarray) -> np.ndarray:
    """`top` laid over `below`."""
    new, old = top.astype(np.uint16), below.astype(np.uint16)
    alpha = new[..., 3:]
    mixed = (new * alpha + old * (255 - alpha)) // 255
    mixed[..., 3] = np.maximum(new[..., 3], old[..., 3])
    return np.where(old[..., 3:] == 0, new, mixed).astype(np.uint8)


def _exact(corners: np.ndarray, uv: np.ndarray) -> bool:
    """One texture pixel per 1/16 block, on whole pixels: only then can a face be copied without loss."""
    edges = np.abs(corners[[1, 3]] - corners[0]).max(axis=1)
    texels = np.abs(uv[[1, 3]] - uv[0]).max(axis=1)
    numbers = np.c_[corners, uv]
    return bool(np.abs(numbers - np.round(numbers)).max() < 1e-3 and np.abs(edges - texels).max() < 1e-3)


def _numbers(array: np.ndarray) -> list[float]:
    return [int(n) if n.is_integer() else n for n in np.round(array, 3).ravel().tolist()]


class Piece(NamedTuple):
    """Part of a model, ready to be put together with others."""

    quads: Callable[[], list[list[float]]]
    """Its quads as the browser takes them. Asking for them gives their pictures a place in the layers"""
    kinds: frozenset[int]
    """The opacities found on it"""
    sides: dict[int, np.ndarray]
    """What it shows on the sides of the block"""
    flat: bool
    """Nothing but pictures on the sides of the block"""
    upright: bool
    """And none of them turned"""


def piece(faces: Sequence[Face], textures: Textures, tints: Sequence[int] = ()) -> Piece:
    drawn: list[tuple] = []
    kinds: set[int] = set()
    sides: dict[int, np.ndarray] = {}
    flat = upright = True
    for face in faces:
        tint = tints[face.tint] if 0 <= face.tint < len(tints) else WHITE
        side = direction(face.corners)
        on_boundary = _on_boundary(side, face.corners)
        rest = (side if on_boundary else face.cull, side if face.shade else UP, tint)
        for corners, uv, picture in _tiles(face, textures):
            shown = _shown(picture, uv)
            if not shown[..., 3].any():
                continue
            kinds.add(opacity(shown))
            drawn.append((corners, uv, picture, rest))
            if on_boundary:
                shown = _side_picture(side, corners, uv, tinted(picture, tint))
                sides[side] = _over(shown, sides[side]) if side in sides else shown
                flat = flat and _exact(corners, uv)
                upright = upright and bool(np.abs(face_uv(side, corners) - uv).max() < 1e-3)
            else:
                flat = False

    @cache
    def quads() -> list[list[float]]:
        out = []
        for corners, uv, picture, rest in drawn:
            layer, x, y = textures.place(picture)
            out.append([*_numbers(corners), *_numbers(np.add(uv, (x, y))), layer, *rest])
        return out

    return Piece(quads, frozenset(kinds), sides, flat, flat and upright)


def _layer(kinds: Iterable[int]) -> int:
    """A model is drawn in one go. Solid parts must not be blended, so a mix with them is drawn as cutout."""
    kinds = set(kinds)
    if TRANSLUCENT in kinds:
        return CUTOUT if OPAQUE in kinds else TRANSLUCENT
    return CUTOUT if CUTOUT in kinds else OPAQUE


def model(pieces: Sequence[Piece], textures: Textures, group: int = 0, turned_cube: bool = False) -> dict:
    """The model the browser draws, in the shape of docs/build-v0.1.md.

    A full block with turned pictures becomes a `cube` only if `turned_cube`: its pictures need new layers,
    and a browser takes no more than 2048."""
    sides: dict[int, np.ndarray] = {}
    for part in pieces:
        for side, picture in part.sides.items():
            sides[side] = _over(picture, sides[side]) if side in sides else picture
    solid = sum(1 << side for side, picture in sides.items() if (picture[..., 3] == 255).all())
    if len(sides) == 6 and all(part.flat if turned_cube else part.upright for part in pieces):
        cube = [textures.layer(sides[side]) for side in range(6)]
        layer = _layer(opacity(picture) for picture in sides.values())
        return {"cube": cube, "solid": solid, "layer": layer, "quads": [], "group": group}
    layer = _layer(kind for part in pieces for kind in part.kinds)
    loose = [quad for part in pieces for quad in part.quads()]
    return {"cube": None, "solid": solid, "layer": layer, "quads": loose, "group": group}

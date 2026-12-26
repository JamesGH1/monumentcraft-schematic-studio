"""Mojang's blockstate and model JSON, resolved to textured faces."""

from __future__ import annotations

import json
import math
import zipfile
from functools import cache
from typing import Any, NamedTuple

import numpy as np

from .shapes import AXIS, FACES, SIZE, Face, direction, face_uv, on_side

ROOT = "assets/minecraft/"


class Variant(NamedTuple):
    """One model placed in the block, turned by quarters about x, then y."""

    model: str
    x: int
    y: int
    uvlock: bool


def _turn(axis: int, degrees: float) -> np.ndarray:
    """Rotation about x, y or z; use as `rows @ matrix.T`."""
    c, s = math.cos(math.radians(degrees)), math.sin(math.radians(degrees))
    a, b = (axis + 1) % 3, (axis + 2) % 3
    out = np.eye(3)
    out[a, a], out[a, b], out[b, a], out[b, b] = c, -s, s, c
    return out


def _name(path: str) -> str:
    return path.removeprefix("minecraft:")


def _first(choice: Any) -> Variant:
    """The game picks one of several by chance; we always take the first."""
    pick = choice[0] if isinstance(choice, list) else choice
    return Variant(_name(pick["model"]), pick.get("x", 0), pick.get("y", 0), pick.get("uvlock", False))


def _holds(when: dict, props: dict[str, str]) -> bool:
    if "OR" in when:
        return any(_holds(part, props) for part in when["OR"])
    if "AND" in when:
        return all(_holds(part, props) for part in when["AND"])
    return all(props.get(name) in str(allowed).split("|") for name, allowed in when.items())


class BlockModels:
    """Looks up and resolves the model files of the client jar."""

    def __init__(self, jar: zipfile.ZipFile):
        self._jar = jar
        self._json = cache(self._read)
        self._variants = cache(self._read_variants)
        self.faces = cache(self._faces)

    def _read(self, path: str) -> dict:
        return json.loads(self._jar.read(f"{ROOT}{path}.json"))

    def _read_variants(self, block: str) -> tuple[list[tuple[dict, Variant]], bool]:
        """(condition, model) pairs, and whether all that hold apply or only the first."""
        file = self._json(f"blockstates/{block}")
        if "multipart" in file:
            return [(part.get("when", {}), _first(part["apply"])) for part in file["multipart"]], True
        return [
            (dict(pair.split("=") for pair in key.split(",") if pair), _first(choice))
            for key, choice in file["variants"].items()
        ], False

    def variants(self, block: str, props: dict[str, str]) -> tuple[Variant, ...]:
        """The models that make up a block state."""
        pairs, every = self._variants(block)
        found = tuple(variant for when, variant in pairs if _holds(when, props))
        return found if every else found[:1]

    def _resolve(self, name: str) -> tuple[list[dict], dict[str, str]]:
        """Elements and texture names of a model, with what it inherits from its parents."""
        elements: list[dict] | None = None
        textures: dict[str, str] = {}
        parent: str | None = name
        while parent:
            file = self._json(f"models/{_name(parent)}")
            for key, value in file.get("textures", {}).items():
                textures.setdefault(key, value["sprite"] if isinstance(value, dict) else value)
            elements = file.get("elements") if elements is None else elements
            parent = file.get("parent")
        return elements or [], textures

    def _faces(self, variant: Variant) -> list[Face]:
        elements, textures = self._resolve(variant.model)
        turned = _turn(1, -variant.y) @ _turn(0, -variant.x)
        return [
            _face(element, name, face, _texture(face["texture"], textures), variant, turned)
            for element in elements
            for name, face in element["faces"].items()
        ]


def _texture(name: str, textures: dict[str, str]) -> str:
    """The picture a face uses. It names an entry of `textures`; the "#" is usual, but heavy_core has none."""
    reference = f"#{name.removeprefix('#')}"
    while reference.startswith("#"):
        reference = textures.get(reference[1:], "missing")
    return _name(reference)


def _face(element: dict, name: str, face: dict, texture: str, variant: Variant, turned: np.ndarray) -> Face:
    side = FACES[name]
    corners = _corners(side, element["from"], element["to"])
    rect = face.get("uv")
    if rect is None:
        uv = face_uv(side, corners)
    else:
        u0, v0, u1, v1 = rect
        uv = np.array([(u0, v0), (u0, v1), (u1, v1), (u1, v0)], float)
    uv = np.roll(uv, -(face.get("rotation", 0) // 90), axis=0)
    middle = SIZE / 2
    if variant.uvlock:
        new_side = direction((corners - middle) @ turned.T)
        uv = face_uv(new_side, (on_side(side, uv) - middle) @ turned.T + middle)
    if "rotation" in element:
        corners = _tilted(corners, element["rotation"])
    cull = face.get("cullface")
    if cull is not None:
        cull = _side_after(FACES[cull], turned)
    return Face(
        (corners - middle) @ turned.T + middle,
        uv,
        texture,
        -1 if cull is None else cull,
        element.get("shade", True),
        face.get("tintindex", -1),
    )


def _corners(side: int, low: list[float], high: list[float]) -> np.ndarray:
    """A box side's corners, starting at the top left of its texture and going counter-clockwise."""
    ends = face_uv(side, np.array([low, high], float))
    (u0, v0), (u1, v1) = ends.min(axis=0), ends.max(axis=0)
    corners = on_side(side, np.array([(u0, v0), (u0, v1), (u1, v1), (u1, v0)]))
    axis, far = AXIS[side]
    corners[:, axis] = (high if far else low)[axis]
    return corners


def _tilted(corners: np.ndarray, rotation: dict) -> np.ndarray:
    """An element turned about its own origin; `rescale` stretches it back to the full block."""
    axis = "xyz".index(rotation["axis"])
    matrix = _turn(axis, rotation["angle"])
    if rotation.get("rescale"):
        matrix = matrix / np.abs(matrix).max(axis=0)
    return (corners - rotation["origin"]) @ matrix.T + rotation["origin"]


def _side_after(side: int, turned: np.ndarray) -> int:
    axis, high = AXIS[side]
    where = turned[:, axis] * (1 if high else -1)
    new = int(np.abs(where).argmax())
    return next(s for s, pair in enumerate(AXIS) if pair == (new, int(where[new] > 0)))

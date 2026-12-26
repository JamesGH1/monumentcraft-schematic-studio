"""Mojang's texture files as one stack of 16x16 layers, made on demand while models are baked."""

from __future__ import annotations

import io
import json
import zipfile

import numpy as np
from PIL import Image

SIZE = 16
ROOT = "assets/minecraft/textures/"

OPAQUE, CUTOUT, TRANSLUCENT = 0, 1, 2


def _checker() -> np.ndarray:
    dark = np.add.outer(np.arange(SIZE) // 8, np.arange(SIZE) // 8) % 2 == 0
    return np.where(dark[..., None], (20, 0, 20, 255), (255, 0, 220, 255)).astype(np.uint8)


def tinted(pixels: np.ndarray, tint: int) -> np.ndarray:
    """The picture multiplied by a colour 0xRRGGBB, as the game does with grass, leaves and water."""
    factor = np.array([tint >> 16, (tint >> 8) & 255, tint & 255, 255], np.uint16)
    return ((pixels * factor + 127) // 255).astype(np.uint8)


def opacity(pixels: np.ndarray) -> int:
    """OPAQUE, CUTOUT (holes) or TRANSLUCENT (see-through colour), from the alpha channel."""
    alpha = pixels[..., 3]
    if (alpha == 255).all():
        return OPAQUE
    return CUTOUT if np.isin(alpha, (0, 255)).all() else TRANSLUCENT


class _Shared:
    """A layer that small pictures share: one number per row, a bit per taken pixel."""

    def __init__(self, layer: int):
        self.layer = layer
        self._rows = [0] * SIZE

    def room(self, width: int, height: int) -> tuple[int, int] | None:
        """Take a free rectangle and return its top left corner."""
        for y in range(SIZE - height + 1):
            taken = 0
            for row in self._rows[y : y + height]:
                taken |= row
            for x in range(SIZE - width + 1):
                wanted = ((1 << width) - 1) << x
                if not taken & wanted:
                    self._rows[y : y + height] = [row | wanted for row in self._rows[y : y + height]]
                    return x, y
        return None


class Textures:
    """Pictures by name (`block/stone`), and the layers handed to the browser. Layer 0 means "missing"."""

    OPEN = 8
    """How many shared layers are searched for room; older ones are as good as full."""

    def __init__(self, jar: zipfile.ZipFile):
        self._jar = jar
        self._files = set(jar.namelist())
        self._images: dict[str, np.ndarray] = {}
        self._places: dict[tuple[int, bytes], tuple[int, int, int]] = {}
        self._shared: list[_Shared] = []
        self.layers: list[np.ndarray] = []
        self.missing = self.layer(_checker())

    def image(self, name: str) -> np.ndarray:
        """uint8[H, W, 4]: the file, or the first frame shown of an animated one."""
        found = self._images.get(name)
        if found is None:
            found = self._images[name] = self._read(name)
        return found

    def _read(self, name: str) -> np.ndarray:
        path = f"{ROOT}{name}.png"
        if path not in self._files:
            return self.layers[self.missing]
        with Image.open(io.BytesIO(self._jar.read(path))) as file:
            pixels = np.asarray(file.convert("RGBA"))
        meta = json.loads(self._jar.read(f"{path}.mcmeta")) if f"{path}.mcmeta" in self._files else {}
        if "animation" not in meta:
            return pixels
        width = pixels.shape[1]
        first = meta["animation"].get("frames", [0])[0]
        top = (first["index"] if isinstance(first, dict) else first) * width
        return pixels[top : top + width]

    def layer(self, picture: np.ndarray) -> int:
        """The layer holding exactly this 16x16 picture."""
        return self.place(picture)[0]

    def place(self, picture: np.ndarray) -> tuple[int, int, int]:
        """Where a picture of at most 16x16 is: layer, x, y. Equal pictures share one place, small ones a layer."""
        height, width = picture.shape[:2]
        key = (width, picture.tobytes())
        found = self._places.get(key)
        if found is None:
            found = self._places[key] = self._new_place(picture, width, height)
        return found

    def _new_place(self, picture: np.ndarray, width: int, height: int) -> tuple[int, int, int]:
        if (width, height) == (SIZE, SIZE):
            self.layers.append(picture)
            return len(self.layers) - 1, 0, 0
        for shared in self._shared[-self.OPEN :]:
            if corner := shared.room(width, height):
                break
        else:
            shared = _Shared(len(self.layers))
            self._shared.append(shared)
            self.layers.append(np.zeros((SIZE, SIZE, 4), np.uint8))
            corner = shared.room(width, height) or (0, 0)
        x, y = corner
        self.layers[shared.layer][y : y + height, x : x + width] = picture
        return shared.layer, x, y

    def packed(self) -> bytes:
        return np.stack(self.layers).tobytes()

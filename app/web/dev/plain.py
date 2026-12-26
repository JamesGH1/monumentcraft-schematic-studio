"""The blocks in plain colours of our own, for pictures of the page that anybody may see: Mojang's textures may not
be passed on. Only the average colour of each is kept; boards, bricks, bars and leaves are drawn here, simply.
Made for big builds seen from outside: plants and other thin things become flat sheets.
"""

import numpy as np

from studio import assets
from studio.assets.textures import Textures

ROWS, COLUMNS = np.mgrid[0:16, 0:16]
EDGE = (ROWS == 15) | (COLUMNS == 15)
FRAME = EDGE | (ROWS == 0) | (COLUMNS == 0)
LEAVES = np.random.default_rng(1).random((16, 16)) < 0.72


def _seams(name: str) -> np.ndarray:
    """Where a tile is a little darker."""
    if "planks" in name:
        return ROWS % 4 == 3
    if "bricks" in name or "tiles" in name:
        return (ROWS % 8 == 7) | ((COLUMNS + ROWS // 8 * 8) % 16 == 15)
    return EDGE


def plain(name: str, picture: np.ndarray) -> np.ndarray:
    seen = picture[..., 3] > 0
    colour = picture[seen][:, :3].mean(0) if seen.any() else np.zeros(3)
    tile = np.empty_like(picture)
    tile[..., :3], tile[..., 3] = colour.round(), 255
    if picture.shape != (16, 16, 4) or not seen.any():
        return tile
    tile[_seams(name), :3] = (colour * 0.9).round()
    if name.endswith("glass"):
        tile[~FRAME, 3] = 96 if "stained" in name or "tinted" in name else 0
    elif name.endswith("leaves"):
        tile[~LEAVES, 3] = 0
    elif name.endswith("bars"):
        tile[(COLUMNS % 4 != 1) & (ROWS % 15 != 0), 3] = 0
    elif name.endswith("rail"):
        tile[~np.isin(COLUMNS, (2, 3, 12, 13)) & (ROWS % 4 > 1), 3] = 0
    return tile


class PlainTextures(Textures):
    def _read(self, name: str) -> np.ndarray:
        return plain(name, super()._read(name))


def bake() -> None:
    """Fill the studio's cache with them. Only for a throwaway cache: call it before anything loads the assets."""
    assets.Textures = PlainTextures
    assets.bake()

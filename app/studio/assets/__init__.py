"""How every block looks: 16x16 textures and one baked model per state, made from Mojang's client jar.

Everything is baked once, for all states, into the cache folder; after that the jar is not opened again.
`python -m studio.assets` does that baking: about ten seconds of pure Python that would stall a server.
"""

from __future__ import annotations

import fcntl
import hashlib
import json
import shutil
import subprocess
import sys
import zipfile
import zlib
from collections.abc import Iterator
from functools import cache
from itertools import product
from pathlib import Path
from threading import Lock

import numpy as np

from .. import config
from ..states import DATA, Registry, fmt, split
from . import special
from .blockstates import BlockModels, Variant
from .colours import tints
from .shapes import Piece, model, piece
from .textures import SIZE, Textures

JAR_SHA1 = "4e618f09a0c649dde3fdf829df443ce0b8831e65"
"""Of the 26.1.2 client, as Mojang's version manifest lists it."""

PLACEHOLDERS = 64
INVISIBLE = ("air", "cave_air", "void_air")
# Touching blocks of one kind show no faces between them. `*` stands for one block kind per id.
SEE_THROUGH = ("glass", "glass_pane", "_bars", "_leaves", "copper_grate", "ice", "slime_block", "honey_block")
NOT_SEE_THROUGH = ("packed_ice", "blue_ice")


_loading = Lock()


class AssetsError(RuntimeError):
    """The client jar is missing or is not the one we know, or baking it failed."""


class Assets:
    """Get it with `Assets.load()`."""

    def __init__(self, folder: Path):
        index = json.loads((folder / "index.json").read_text())
        self._states: dict[str, int] = index["states"]
        self._names: dict[str, str] = index["names"]
        self._first_placeholder: int = index["first_placeholder"]
        self._models = (folder / "models.jsonl").read_bytes().splitlines()
        self._textures = (folder / "textures.bin").read_bytes()
        self.model = cache(self._model)

    @staticmethod
    def load() -> Assets:
        """From the cache, which the first call ever fills. Callers in other threads wait for that one."""
        with _loading:
            return _loaded()

    def textures(self) -> tuple[int, bytes]:
        """How many layers, and their pixels: RGBA, 16x16, one after the other. Layer 0 means "missing"."""
        return len(self._textures) // (SIZE * SIZE * 4), self._textures

    def _model(self, state: str) -> dict:
        """The baked model of an exact state (docs/build-v0.1.md); shared, so don't change it.

        A block the game doesn't have becomes a cube in a colour of its own."""
        row = self._states.get(state)
        if row is not None:
            return json.loads(self._models[row])
        block = split(state)[0]
        layer = self._first_placeholder + zlib.crc32(block.encode()) % PLACEHOLDERS
        return {"cube": [layer] * 6, "solid": 63, "layer": 0, "quads": [], "group": 0}

    def placeable(self) -> list[dict[str, str]]:
        """The game's creative menu, in its order: `{"id", "state", "group", "name"}`."""
        return [{**block, "name": self._names[block["id"]]} for block in Registry.load().placeable()]


@cache
def _loaded() -> Assets:
    folder = _folder()
    if not folder.is_dir():
        _open_jar().close()  # so that a wrong jar is told apart from a failed bake
        baked = subprocess.run([sys.executable, "-I", "-m", "studio.assets"], capture_output=True, text=True)
        if baked.returncode:
            raise AssetsError(f"the block models could not be made: {baked.stderr.strip()[-500:]}")
    return Assets(folder)


def _folder() -> Path:
    return config.CACHE / f"look-{_fingerprint()}"


def _fingerprint() -> str:
    """Changes with the jar, the block list and the code that bakes: an old cache is never used by new code."""
    digest = hashlib.sha1(JAR_SHA1.encode())
    digest.update((DATA / f"blocks_{config.MINECRAFT}.json").read_bytes())
    for source in sorted(Path(__file__).parent.glob("*.py")):
        digest.update(source.read_bytes())
    return digest.hexdigest()[:12]


def _open_jar() -> zipfile.ZipFile:
    if not config.JAR.is_file():
        raise AssetsError(
            f"the Minecraft {config.MINECRAFT} client jar is not at {config.JAR}; "
            "download it from Mojang or set STUDIO_JAR"
        )
    with config.JAR.open("rb") as file:
        found = hashlib.file_digest(file, "sha1").hexdigest()
    if found != JAR_SHA1:
        raise AssetsError(
            f"{config.JAR} is not Mojang's {config.MINECRAFT} client: SHA-1 {found}, not {JAR_SHA1}"
        )
    return zipfile.ZipFile(config.JAR)


def bake() -> None:
    """Fill the cache, unless another process just did: one at a time, and nothing half made is ever used."""
    folder = _folder()
    folder.parent.mkdir(parents=True, exist_ok=True)
    with (folder.parent / "baking.lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if folder.is_dir():
            return
        work = folder.parent / "baking"
        shutil.rmtree(work, ignore_errors=True)
        work.mkdir()
        with _open_jar() as jar:
            _bake(jar, work)
        for old in folder.parent.glob("look-*"):
            shutil.rmtree(old, ignore_errors=True)
        work.rename(folder)


def _bake(jar: zipfile.ZipFile, folder: Path) -> None:
    textures = Textures(jar)
    baker = _Baker(jar, textures)
    rows: dict[str, int] = {}
    states = {
        state: rows.setdefault(baker.model(block, props), len(rows))
        for state, block, props in _all_states(jar)
    }
    first = len(textures.layers)
    textures.layers += [_placeholder(i) for i in range(PLACEHOLDERS)]
    lang = json.loads(jar.read("assets/minecraft/lang/en_us.json"))
    names = {
        f"minecraft:{key.removeprefix('block.minecraft.')}": text
        for key, text in lang.items()
        if key.startswith("block.minecraft.")
    }
    (folder / "textures.bin").write_bytes(textures.packed())
    (folder / "models.jsonl").write_text("\n".join(rows))
    index = {"states": states, "names": names, "first_placeholder": first}
    (folder / "index.json").write_text(json.dumps(index, separators=(",", ":")))


def _all_states(jar: zipfile.ZipFile) -> Iterator[tuple[str, str, dict[str, str]]]:
    """Every state of the game as (text, block name, properties)."""
    registry = Registry.load()
    for file in zipfile.Path(jar, "assets/minecraft/blockstates/").iterdir():
        block = f"minecraft:{file.stem}"
        if not registry.known(block):  # item frames have a file but are not blocks
            continue
        allowed = registry.props(block)
        for values in product(*allowed.values()):
            props = dict(zip(allowed, values, strict=True))
            yield fmt(block, props), file.stem, props


def _placeholder(i: int) -> np.ndarray:
    """A framed tile; neighbouring numbers get very different colours."""
    hue = i * 0.618034 % 1 * 6
    value = 230 if i % 2 else 170
    channel = [min(max(abs((hue + shift) % 6 - 3) - 1, 0), 1) for shift in (0, 4, 2)]
    tile = np.empty((SIZE, SIZE, 4), np.uint8)
    tile[...] = (*(int(value * (0.35 + 0.65 * c)) for c in channel), 255)
    tile[[0, -1], :, :3] = tile[:, [0, -1], :3] = 40
    return tile


class _Baker:
    """Bakes states to JSON text. Whatever states share (a model file, a fence arm) is worked out once."""

    def __init__(self, jar: zipfile.ZipFile, textures: Textures):
        self._files = BlockModels(jar)
        self._textures = textures
        self._groups: dict[str, int] = {}
        self._piece = cache(self._make_piece)
        self._special = cache(self._make_special)
        self._text = cache(self._make_text)

    def model(self, block: str, props: dict[str, str]) -> str:
        """The model of a state; equal text for states that look the same."""
        colours, group = tints(block, props), self._group(block)
        if block in INVISIBLE:
            return self._text((), None, (), 0, False)
        if block == "moving_piston":  # only ever exists for the instant a piston moves
            block, props = "piston", {"facing": props["facing"], "extended": "false"}
        if block in ("water", "bubble_column", "lava"):
            return self._fluid(block, special.surface_height(props), colours, group)
        drawn_by_code = None
        if special.draws(block):
            drawn_by_code = (block, frozenset(p for p in props.items() if p[0] not in special.UNSEEN))
        return self._text(self._files.variants(block, props), drawn_by_code, colours, group, "axis" in props)

    def _make_piece(self, variant: Variant, colours: tuple[int, ...]) -> Piece:
        return piece(self._files.faces(variant), self._textures, colours)

    def _make_special(self, block: str, props: frozenset[tuple[str, str]], colours: tuple[int, ...]) -> Piece:
        return piece(special.faces(block, dict(props)), self._textures, colours)

    def _make_text(
        self,
        variants: tuple[Variant, ...],
        drawn_by_code: tuple[str, frozenset[tuple[str, str]]] | None,
        colours: tuple[int, ...],
        group: int,
        turned_cube: bool,
    ) -> str:
        pieces = [self._piece(variant, colours) for variant in variants]
        if drawn_by_code:
            pieces.append(self._special(*drawn_by_code, colours))
        return _json(model(pieces, self._textures, group, turned_cube))

    def _fluid(self, block: str, height: float, colours: tuple[int, ...], group: int) -> str:
        full = model([piece(special.fluid(block, SIZE), self._textures, colours)], self._textures, group)
        top = piece(special.fluid(block, height), self._textures, colours)
        # The game never lets a fluid hide the block beside it.
        return _json({**full, "solid": 0, "surface": top.quads()})

    def _group(self, block: str) -> int:
        if block == "bubble_column":
            block = "water"
        fluid = block in ("water", "lava")
        if fluid or (block.endswith(SEE_THROUGH) and block not in NOT_SEE_THROUGH):
            return self._groups.setdefault(block, len(self._groups) + 1)
        return 0


def _json(baked: dict) -> str:
    return json.dumps(baked, separators=(",", ":"))

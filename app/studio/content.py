"""What a generator or an imported file gives, kept on disk so that it is worked out once; and the library
of generators and palettes that comes with the studio."""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
import zipfile
from contextlib import suppress
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path

import numpy as np

from . import litematic
from .design import Palette
from .grid import CELLS, SectionMap
from .states import DATA

HERE = Path(__file__).parent
LIBRARY = HERE / "library"
CACHE_BYTES = 1_000_000_000


@dataclass(frozen=True)
class Content:
    """What a generator or an imported file gives, in its own coordinates. Cells are ids into `names`."""

    cells: SectionMap
    names: list[str]
    marks: dict[str, list[int]] = field(default_factory=dict)
    log: str = ""


@cache
def library() -> dict[str, str]:
    """The ready-made generators that come with the studio: name -> code."""
    return {path.stem: path.read_text() for path in sorted(LIBRARY.glob("[a-z]*.py"))}


@cache
def library_palettes() -> dict[str, Palette]:
    """The palettes that come with the studio, made for its generators: name -> roles."""
    return {path.stem: json.loads(path.read_text()) for path in sorted((LIBRARY / "palettes").glob("*.json"))}


# imported files


def from_file(path: Path) -> Content:
    """A `.litematic` as content. Its log says what could not be taken over as it was; a design is made of
    blocks alone, so that includes everything the file holds besides them."""
    loaded = litematic.read(path)
    besides = [
        f"{len(found):,} {one if len(found) == 1 else many} ({like})"
        for found, one, many, like in (
            (loaded.block_entities, "block entity", "block entities", "chest contents, sign texts"),
            (loaded.entities, "entity", "entities", "item frames, armour stands"),
        )
        if found
    ]
    warnings = [*loaded.warnings, *([f"left out: {' and '.join(besides)}"] if besides else [])]
    return Content(loaded.blocks, loaded.states.names, log="\n".join(warnings))


@cache
def reader_hash() -> str:
    """Changes whenever the reader does, so that a file is read again after a repair."""
    digest = hashlib.sha256()
    code = [HERE / f"{name}.py" for name in ("content", "litematic", "nbt", "states")]
    for path in (*code, *sorted(DATA.glob("blocks_*"))):
        digest.update(path.name.encode() + b"\0" + path.read_bytes() + b"\0")
    return digest.hexdigest()


# the cache


def save(path: Path, content: Content) -> None:
    about = {"names": content.names, "marks": content.marks, "log": content.log}
    with tempfile.NamedTemporaryFile(dir=path.parent, suffix=".new", delete=False) as f:
        np.savez(
            f,
            keys=np.array(list(content.cells.sections), np.int32).reshape(-1, 3),
            blocks=np.array(list(content.cells.sections.values()), np.uint16).reshape(-1, CELLS),
            about=np.frombuffer(json.dumps(about).encode(), np.uint8),
        )
    os.replace(f.name, path)
    _make_room(path.parent, path)


def _make_room(folder: Path, newest: Path) -> None:
    """Forget the entries that were not used for longest when the cache is over its size."""
    entries = []
    for path in folder.glob("*.npz"):
        with suppress(FileNotFoundError):  # another thread may be doing the same
            entries.append((path.stat().st_mtime, path.stat().st_size, path))
    total = 0
    for _, size, path in sorted(entries, reverse=True):
        total += size
        if total > CACHE_BYTES and path != newest:
            path.unlink(missing_ok=True)


def load(path: Path) -> Content | None:
    """A cache entry, or None when it is missing or damaged (the file format has its own checksums)."""
    try:
        with np.load(path, allow_pickle=False) as data:
            keys, blocks = data["keys"], data["blocks"]
            about = json.loads(data["about"].tobytes())
        if blocks.dtype != np.uint16 or blocks.shape != (len(keys), CELLS) or keys.shape != (len(keys), 3):
            return None
        if blocks.size and int(blocks.max()) >= len(about["names"]):
            return None
        os.utime(path)
        blocks.flags.writeable = False
        cells = SectionMap({(x, y, z): b for (x, y, z), b in zip(keys.tolist(), blocks, strict=True)})
        return Content(cells, about["names"], about["marks"], about["log"])
    except OSError, EOFError, ValueError, KeyError, TypeError, zipfile.BadZipFile:
        return None

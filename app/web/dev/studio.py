"""The real studio on a throwaway folder with sample designs, for developing and measuring the page.

    uv run --no-sync python web/dev/studio.py <folder> [ship.npz …]

Everything it writes stays in that folder (its socket is beside the real one, under its own name). It prints the one-time link that opens it.
PLAIN=1 draws the blocks in plain colours of our own (plain.py), PROPOSE=1 lets an AI suggest something for the cottage.
"""

# The settings must be in the environment before the studio is imported.
# ruff: noqa: E402

import asyncio
import os
import sys
from functools import partial
from pathlib import Path

import numpy as np

folder = Path(sys.argv[1]).resolve()
for name in ("designs", "config", "cache"):
    os.environ[f"STUDIO_{name.upper()}"] = str(folder / name)
PORT = int(os.environ.setdefault("STUDIO_PORT", "3890"))
os.environ["STUDIO_SOCKET"] = f"/run/user/{os.getuid()}/studio-dev-{PORT}.sock"
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import plain
import uvicorn

from studio import auth, config, litematic
from studio.grid import SectionMap, Table
from studio.hub import Hub
from studio.server import make_app
from studio.session import Session
from studio.states import Registry
from studio.store import create

AI = "ai:claude-code-0001"


def cottage_ops() -> list[dict]:
    """A small house with a garden: a bit of everything that is not a plain cube."""

    def fill(box: list[int], value: str, where: str = "all") -> dict:
        return {"op": "fill", "box": box, "value": value, "where": where}

    roof = []
    for step in range(5):
        y, low, high = 6 + step, 3 + step, 13 - step
        roof += [
            fill([2, y, low, 16, y, low], "~oak_stairs[facing=south]"),
            fill([2, y, high, 16, y, high], "~oak_stairs[facing=north]"),
        ]
        if high - low > 1:
            roof += [fill([x, y, low + 1, x, y, high - 1], "white_terracotta") for x in (3, 15)]
    return [
        fill([-6, 0, -6, 24, 0, 24], "grass_block"),
        fill([-6, -2, -6, 24, -1, 24], "dirt"),
        fill([3, 1, 4, 15, 5, 12], "white_terracotta", "walls"),
        fill([3, 0, 4, 15, 0, 12], "spruce_planks"),
        *(fill([x, 1, z, x, 5, z], "oak_log[axis=y]") for x in (3, 9, 15) for z in (4, 12)),
        *roof,
        fill([2, 11, 8, 16, 11, 8], "oak_slab[type=bottom]"),
        fill([5, 2, 12, 7, 3, 12], "~glass_pane"),
        fill([11, 2, 12, 13, 3, 12], "glass"),
        fill([5, 2, 4, 7, 3, 4], "~glass_pane"),
        {
            "op": "set",
            "cells": [
                [9, 1, 12, "oak_door[facing=north,half=lower]"],
                [9, 2, 12, "oak_door[facing=north,half=upper]"],
                [8, 3, 13, "wall_torch[facing=south]"],
                [10, 3, 13, "wall_torch[facing=south]"],
                [9, 0, 13, "stone_bricks"],
                [9, 0, 14, "dirt_path"],
                [9, 0, 15, "dirt_path"],
                [9, 0, 16, "dirt_path"],
                [7, 1, 14, "poppy"],
                [6, 1, 14, "dandelion"],
                [5, 1, 14, "fern"],
                [11, 1, 14, "lantern"],
                [12, 1, 14, "barrel[facing=up]"],
                [13, 1, 14, "crafting_table"],
            ],
        },
        fill([-4, 1, 18, 7, 1, 18], "~oak_fence"),
        fill([11, 1, 18, 22, 1, 18], "~oak_fence"),
        fill([-4, 1, -4, -4, 1, 18], "~cobblestone_wall"),
        fill([18, -1, 5, 22, 0, 12], "water"),
        fill([-1, 1, 6, -1, 6, 6], "oak_log[axis=y]"),
        fill([-3, 5, 4, 1, 7, 8], "oak_leaves[persistent=true]", "air"),
        fill([-2, 8, 5, 0, 8, 7], "oak_leaves[persistent=true]"),
    ]


COTTAGE_PROPOSAL = [
    {
        "op": "replace",
        "box": None,
        "from": ["minecraft:white_terracotta"],
        "to": "minecraft:smooth_sandstone",
    },
    {"op": "fill", "box": [12, 9, 5, 13, 13, 6], "value": "bricks", "where": "all"},
    {"op": "fill", "box": [5, 1, 14, 7, 1, 14], "value": "air", "where": "all"},
]


def make_design(slug: str, name: str, volume: Path | None) -> None:
    session = Session.open(create(slug, name))
    try:
        if volume is None:
            limit = {"op": "settings", "ai_limit": 100}  # so that the proposal below has to wait
            session.submit("james", "Cottage", [*cottage_ops(), limit])
            return
        stored = np.load(volume)
        states = Table()
        ids = states.ids(Registry.load().canonical(str(state)) for state in stored["states"])
        blocks = SectionMap.from_dense(ids[stored["blocks"]], (0, 0, 0))
        file = folder / f"{slug}.litematic"
        litematic.write(file, blocks, states, name=name, author="dev")
        source = session.check_import(slug, file.read_bytes()).source
        session.submit("james", "Import", [{"op": "part_put", "id": "hull", "import": source}])
    finally:
        session.close()


async def main() -> None:
    (folder / "designs").mkdir(parents=True, exist_ok=True)
    if os.environ.get("PLAIN"):
        plain.bake()
    samples = {"cottage": ("Cottage", None)} | {
        Path(a).stem: (Path(a).stem.replace("-", " ").title(), Path(a)) for a in sys.argv[2:]
    }
    for slug, (name, volume) in samples.items():
        if not (config.DESIGNS / slug).exists():
            make_design(slug, name, volume)
    hub, guard = Hub(), auth.Auth(config.CONFIG)
    server = uvicorn.Server(
        uvicorn.Config(
            make_app(hub, guard, auth.Hosts(auth.tailnet_name), config.SOCKET),
            port=PORT,
            log_level="warning",
            ws_per_message_deflate=False,
        )
    )
    if os.environ.get("PROPOSE"):  # on a fresh cottage: what an AI did by itself, and a suggestion that waits
        for label, ops in (
            ("Lantern at the gate", [{"op": "set", "cells": [[8, 1, 19, "lantern"]]}]),
            ("Brick chimney, warmer walls", COTTAGE_PROPOSAL),
        ):
            await hub.room("cottage").run(partial(Session.submit, actor=AI, label=label, ops=ops))
    print(f"http://127.0.0.1:{PORT}/link?code={guard.new_code()}", flush=True)
    await server.serve()


asyncio.run(main())

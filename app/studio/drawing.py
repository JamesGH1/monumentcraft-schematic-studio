"""Draws one view at a time: with the GPU, in a process of its own (render_worker.py), or as flat colours."""

from __future__ import annotations

import math
import subprocess
import sys
import threading
import time
import zlib
from collections.abc import Sequence
from dataclasses import dataclass
from functools import cache

import numpy as np
from PIL import Image

from . import config
from .assets import Assets
from .grid import SIZE, Box, SectionMap
from .render_worker import IDLE_SECONDS, receive, send
from .states import Registry, split
from .views import FIELD_OF_VIEW, Cut, Tile, extent

MEMORY = "2000M"
SECONDS = 60
BACKGROUND = (214, 222, 232)


@dataclass(frozen=True)
class Scene:
    """The blocks worth drawing: those not buried under others."""

    positions: np.ndarray
    ids: np.ndarray
    covered: np.ndarray
    """Per block, bit `face` is set where a solid neighbour hides that face"""

    @property
    def faces(self) -> int:
        return int(np.bitwise_count(~self.covered & 63).sum())


def scene_of(blocks: SectionMap, solid: np.ndarray) -> Scene:
    """`solid[id]` says whether a block hides all of a neighbour's side."""
    if not blocks.sections:
        return Scene(np.zeros((0, 3), np.int32), np.zeros(0, np.uint16), np.zeros(0, np.uint8))
    keys = list(blocks.sections)
    row = {key: i for i, key in enumerate(keys)}
    stack = np.stack([blocks.sections[key] for key in keys]).reshape(-1, SIZE, SIZE, SIZE)
    full = np.concatenate([solid[stack], np.zeros((1, SIZE, SIZE, SIZE), bool)])
    covered = np.zeros(stack.shape, np.uint8)
    for face, (x, y, z) in enumerate([(0, -1, 0), (0, 1, 0), (0, 0, -1), (0, 0, 1), (-1, 0, 0), (1, 0, 0)]):
        beside = full[[row.get((kx + x, ky + y, kz + z), len(keys)) for kx, ky, kz in keys]]
        axis, step = (1, y) if y else (2, z) if z else (3, x)
        edge = np.take(beside, [0 if step > 0 else SIZE - 1], axis=axis)
        inner = np.take(full[:-1], range(1, SIZE) if step > 0 else range(SIZE - 1), axis=axis)
        shifted = np.concatenate([inner, edge] if step > 0 else [edge, inner], axis=axis)
        covered |= shifted.astype(np.uint8) << face
    which, y, z, x = np.nonzero((stack > 0) & (covered != 63))
    base = np.array(keys, np.int32)[which] * SIZE
    positions = base + np.stack([x, y, z], axis=1).astype(np.int32)
    return Scene(positions, stack[which, y, z, x], covered[which, y, z, x])


class Gpu:
    """Talks to the drawing process, which is started when needed and ends by itself."""

    def __init__(self) -> None:
        self._process: subprocess.Popen[bytes] | None = None
        self._lock = threading.Lock()
        self._last_used = 0.0

    def ask(self, header: dict, blobs: list[bytes]) -> list[bytes]:
        """Raises OSError when there is no answer, or an error instead of one."""
        with self._lock:
            process = self._running()
            timer = threading.Timer(SECONDS, process.kill)
            timer.start()
            try:
                send(process.stdin, header, blobs)  # type: ignore[arg-type]
                answer, pictures = receive(process.stdout)  # type: ignore[arg-type]
            except (EOFError, OSError) as error:
                self._stop()
                raise OSError("the drawing process stopped") from error
            finally:
                timer.cancel()
                self._last_used = time.monotonic()
        if "error" in answer:
            raise OSError(answer["error"])
        return pictures

    def _running(self) -> subprocess.Popen[bytes]:
        # One that is about to end by itself is not asked any more.
        idle = time.monotonic() - self._last_used > IDLE_SECONDS - 10
        if self._process is None or idle or self._process.poll() is not None:
            self._stop()
            limits = ["-p", f"MemoryMax={MEMORY}", "-p", "MemorySwapMax=0"]
            worker = [sys.executable, "-m", "studio.render_worker", str(config.JAR)]
            self._process = subprocess.Popen(
                ["systemd-run", "--user", "--scope", "-q", *limits, *worker],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
            )
        return self._process

    def _stop(self) -> None:
        if self._process is not None:
            self._process.kill()
            self._process.wait()
            for pipe in (self._process.stdin, self._process.stdout):
                pipe.close()  # type: ignore[union-attr]
            self._process = None


GPU = Gpu()

COPPER = {"exposed": "exposed_copper", "weathered": "weathered_copper", "oxidized": "oxidized_copper"}
UNKNOWN = ("orange", "magenta", "light_blue", "yellow", "lime", "pink", "cyan", "purple", "blue", "green")


def stand_in(state: str) -> str | None:
    """A plain block for what the renderer (Nucleation 0.17.0) leaves out or draws wrongly: found by drawing
    every block of the game once. Barriers and lights stay invisible, as in the game."""
    block = split(state)[0]
    name = block.removeprefix("minecraft:")
    if not Registry.load().known(block):
        plain = f"{UNKNOWN[zlib.crc32(block.encode()) % len(UNKNOWN)]}_concrete"
    elif name.endswith("_banner"):
        plain = name.removesuffix("_banner").removesuffix("_wall") + "_wool"
    elif name.endswith(("copper_chest", "copper_golem_statue")):
        plain = next((plain for age, plain in COPPER.items() if age in name), "copper_block")
    elif name in ("end_portal", "end_gateway"):
        plain = "black_concrete"
    elif name == "bubble_column":
        plain = "water[level=0]"
    else:
        return None
    return f"minecraft:{plain}"


def gpu_pictures(tiles: Sequence[Tile], scenes: dict[Cut, Scene], states: Sequence[str]) -> list[np.ndarray]:
    """Its camera looks at the middle of all blocks plus half a block, and steps back until their bounding sphere
    fits with a tenth to spare. Both are undone here: invisible blocks at the corners of a frame decide where that
    middle is, and `zoom` brings the camera to where it belongs."""
    names = ["minecraft:barrier", *(stand_in(state) or state for state in states)]
    detail = 2 if tiles[0].scale < 12 or any(tile.view.eye for tile in tiles) else 1
    worlds: dict[tuple[Cut, Box], int] = {}
    shots, offsets = [], []
    for tile in tiles:
        view, frame = tile.view, _frame(tile)
        across = float(np.linalg.norm(np.array(frame[3:]) - frame[:3] + 1))
        if view.eye and view.target:
            away = math.dist(view.eye, view.target)
            zoom = 1.1 * across / 2 / math.sin(math.radians(FIELD_OF_VIEW / 2)) / away
            width, height, shift = tile.width * detail, tile.height * detail, np.zeros(2)
        else:
            right, up, _ = view.axes
            scale = tile.scale * detail
            shift = np.array([-right.sum(), up.sum()]) * scale / 2
            width, height = (
                2 * math.ceil(n * detail / 2 + abs(s))
                for n, s in zip((tile.width, tile.height), shift, strict=True)
            )
            zoom = scale * 1.1 * across / min(width, height)
        shots.append(
            {"scene": worlds.setdefault((view.cut, frame), len(worlds)), "width": width, "height": height}
            | {"yaw": view.yaw, "pitch": view.pitch, "zoom": zoom, "background": BACKGROUND}
            | {"field_of_view": FIELD_OF_VIEW if view.eye else 0}
        )
        middle = np.array([width, height]) / 2 + shift - np.array([tile.width, tile.height]) * detail / 2
        offsets.append(middle.round().astype(int))
    blobs = []
    for cut, frame in worlds:
        scene = scenes[cut]
        corners = np.array(np.meshgrid(*zip(frame[:3], frame[3:], strict=True)), np.int32).reshape(3, -1).T
        positions = np.concatenate([corners, scene.positions])
        ids = np.concatenate([np.zeros(len(corners), np.uint32), scene.ids.astype(np.uint32) + 1])
        blobs += [positions.tobytes(), ids.tobytes()]
    answer = GPU.ask({"scenes": [names] * len(worlds), "shots": shots}, blobs)
    out = []
    for tile, shot, (x, y), pixels in zip(tiles, shots, offsets, answer, strict=True):
        picture = np.frombuffer(pixels, np.uint8).reshape(shot["height"], shot["width"], 4)[..., :3]
        cut = Image.fromarray(picture[y : y + tile.height * detail, x : x + tile.width * detail])
        out.append(np.asarray(cut.resize((tile.width, tile.height), Image.Resampling.BOX)))
    return out


def _frame(tile: Tile) -> Box:
    """The box whose middle the camera must look at. For an eye view that is the block looked at, and the box is
    big enough to hold the whole build."""
    box, target = tile.box, tile.view.target
    if target is None:
        return box
    reach = [max(t - box[a], box[a + 3] - t + 1, 1) for a, t in enumerate(target)]
    low = [t - r for t, r in zip(target, reach, strict=True)]
    high = [t + r - 1 for t, r in zip(target, reach, strict=True)]
    return (*low, *high)  # type: ignore[return-value]


@cache
def _colours(state: str) -> tuple[tuple[int, ...], ...]:
    """The average colour of each side of a block."""
    assets = Assets.load()
    layers = np.frombuffer(assets.textures()[1], np.uint8).reshape(-1, SIZE, SIZE, 4)
    model = assets.model(state)
    sides: list[list[np.ndarray]] = [[] for _ in range(6)]
    for side, layer in enumerate(model["cube"] or ()):
        sides[side].append(layers[layer].reshape(-1, 4).astype(float))
    for quad in model["quads"]:
        u, v = quad[12:20:2], quad[13:20:2]
        shown = layers[quad[20], int(min(v)) : math.ceil(max(v)), int(min(u)) : math.ceil(max(u))]
        tint = (quad[23] >> 16, quad[23] >> 8 & 255, quad[23] & 255, 255)
        sides[quad[22]].append(shown.reshape(-1, 4) * np.array(tint) / 255)
    anywhere = [part for side in sides for part in side]
    if not anywhere:
        return ((128, 128, 128),) * 6
    out = []
    for side in sides:
        pixels = np.concatenate(side or anywhere)
        weight = pixels[:, 3:]
        out.append(tuple(((pixels[:, :3] * weight).sum(axis=0) / max(weight.sum(), 1)).astype(int).tolist()))
    return tuple(out)


def flat_picture(tile: Tile, scene: Scene, states: Sequence[str], context: int = 0) -> np.ndarray:
    """Every block as a dot in the colour of the side that is most in view. Blocks with the id `context` are only
    there for orientation: they never hide another block, and get darker with the distance."""
    view = tile.view
    towards = view.axes[2]
    # Sides that face the viewer, brightest first: up, then z, then x, as the game shades them.
    sides = [(1, 1.0, towards[1]), (3 if towards[2] > 0 else 2, 0.8, abs(towards[2]))]
    sides.append((5 if towards[0] > 0 else 4, 0.65, abs(towards[0])))
    seen = [(face, light) for face, light, amount in sides if amount > 0.01]
    used, which = np.unique(scene.ids, return_inverse=True)
    palette = np.array([_colours(states[i]) for i in used])
    colours = palette[which, seen[-1][0]] * seen[-1][1]
    for face, light in reversed(seen[:-1]):
        open_side = scene.covered >> face & 1 == 0
        colours[open_side] = palette[which[open_side], face] * light
    dot = max(1, min(4, round(tile.scale)))
    small = Tile(view, tile.box, 0, 0, *(math.ceil(n * dot) for n in extent(view, tile.box)), dot)
    centre = small.at(scene.positions + 0.5)
    depth = ((scene.positions - tile.box[:3]) @ towards * 8).astype(np.int32)
    depth -= depth.min(initial=0) - 1
    if context:
        around, furthest = scene.ids == context, depth.max(initial=1)
        colours[around] *= (0.55 + 0.45 * depth[around] / furthest)[:, None]
        depth[~around] += furthest
    canvas = np.empty((small.height, small.width, 3), np.uint8)
    canvas[:] = BACKGROUND
    # Seen from a corner a block is wider than its side; without that, gaps show.
    reach = math.ceil(dot * max(np.abs(view.axes[0]).sum(), 1) - 0.01)
    nearest = np.zeros(small.height * small.width, np.int32)
    corner = np.floor(centre - dot / 2 + 1e-6).astype(np.int64)
    dots = [
        np.clip(corner[:, 1] + dy, 0, small.height - 1) * small.width
        + np.clip(corner[:, 0] + dx, 0, small.width - 1)
        for dy in range(reach)
        for dx in range(reach)
    ]
    for pixels in dots:
        np.maximum.at(nearest, pixels, depth)
    for pixels in dots:
        front = nearest[pixels] == depth
        canvas.reshape(-1, 3)[pixels[front]] = colours[front]
    return np.asarray(Image.fromarray(canvas).resize((tile.width, tile.height), Image.Resampling.BOX))

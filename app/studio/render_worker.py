"""The process that draws with the GPU: `python -m studio.render_worker <client jar>`.

It reads scenes and shots on stdin and answers with pixels on stdout, and ends when nobody asks for a while.
It is kept apart from the server because the renderer is a native library that may crash or eat memory.
"""

from __future__ import annotations

import base64
import json
import os
import select
import struct
import sys
from pathlib import Path
from typing import BinaryIO

IDLE_SECONDS = 90


def send(stream: BinaryIO, header: dict, blobs: list[bytes]) -> None:
    text = json.dumps({**header, "blobs": [len(blob) for blob in blobs]}).encode()
    stream.write(struct.pack("<I", len(text)) + text)
    for blob in blobs:
        stream.write(blob)
    stream.flush()


def receive(stream: BinaryIO) -> tuple[dict, list[bytes]]:
    """The next message. Raises EOFError when the other side is gone."""
    (length,) = struct.unpack("<I", _exactly(stream, 4))
    header = json.loads(_exactly(stream, length))
    return header, [_exactly(stream, size) for size in header.pop("blobs")]


def _exactly(stream: BinaryIO, size: int) -> bytes:
    data = bytearray()
    while len(data) < size:  # a pipe gives what it has, not what was asked for
        part = stream.read(size - len(data))
        if not part:
            raise EOFError("the other side closed the connection")
        data += part
    return bytes(data)


def main() -> None:
    import numpy as np
    from nucleation import RenderConfig, Renderer, ResourcePack, Schematic

    # Whatever the library prints must not end up between the pixels.
    answers = os.fdopen(os.dup(sys.stdout.fileno()), "wb")
    os.dup2(sys.stderr.fileno(), sys.stdout.fileno())
    requests = open(sys.stdin.fileno(), "rb", buffering=0, closefd=False)  # noqa: SIM115
    pack = ResourcePack.from_bytes(Path(sys.argv[1]).read_bytes())

    def draw(shot: dict, scenes: list[Schematic]) -> bytes:
        look = RenderConfig.create(shot["width"], shot["height"])
        look.set_orthographic(not shot["field_of_view"])
        look.set_fov(shot["field_of_view"] or 45)
        look.set_sphere_fit(True)
        look.set_yaw(shot["yaw"])
        look.set_pitch(shot["pitch"])
        look.set_zoom(shot["zoom"])
        look.set_background(*((c / 255) ** 2.2 for c in shot["background"]), 1.0)  # it takes linear light
        return base64.b64decode(Renderer.render_pixels_b64_with_pack(scenes[shot["scene"]], pack, look))

    while select.select([requests], [], [], IDLE_SECONDS)[0]:
        try:
            request, blobs = receive(requests)
        except EOFError:
            return
        try:
            scenes = []
            for i, states in enumerate(request["scenes"]):
                scene = Schematic.create("scene")
                positions, ids = (
                    np.frombuffer(blobs[2 * i], np.int32),
                    np.frombuffer(blobs[2 * i + 1], np.uint32),
                )
                scene.set_blocks_indexed(positions, ids, json.dumps(states))
                scenes.append(scene)
            send(answers, {}, [draw(shot, scenes) for shot in request["shots"]])
        except Exception as error:
            detail = Renderer.last_error_detail()
            send(answers, {"error": f"{type(error).__name__}: {error} {detail}".strip()}, [])


if __name__ == "__main__":
    main()

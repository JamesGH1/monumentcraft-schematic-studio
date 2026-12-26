"""The `studio` command: run the server, let a browser in, and the everyday jobs from a terminal."""

from __future__ import annotations

import argparse
import hashlib
import shutil
import sys
from pathlib import Path

from . import auth, bridge, config

ADMIN_COMMAND = f"sudo tailscale serve --bg --https=8448 http://127.0.0.1:{config.PORT}"
ACTOR = "ai:cli-0000"
"""Through the bridge everybody is an AI, so a big import from here waits for James in the studio too. Always the
same name, so that a second import joins the first one's proposal."""


def serve(_args: argparse.Namespace) -> None:
    from .server import AlreadyRunning
    from .server import serve as run

    try:
        run()
    except AlreadyRunning as error:
        sys.exit(str(error))


def link(_args: argparse.Namespace) -> None:
    code = auth.Auth(config.CONFIG).new_code()
    for address in filter(None, (auth.tailnet_url(config.PORT), f"http://127.0.0.1:{config.PORT}")):
        print(f"{address}/link?code={code}")
    print("Works once, for ten minutes; the first address that opens is enough.", file=sys.stderr)


def new(args: argparse.Namespace) -> None:
    _tool("design_create", {"name": args.name})


DEMO = {
    "RMS Olympic": ("liner", "RMS Olympic at one block per metre"),
    "Railway terminal": ("terminal", "Railway terminal: head house and train shed"),
    "Void base": ("void_platform", "Void base, 201 x 201, with four reactors"),
    "Town hall": ("hall", "Town hall with a clock tower"),
}
"""The library's own builds: name, generator (its palette has the same name), and what the suggestion says."""


def demo(_args: argparse.Namespace) -> None:
    """Too big for an AI to land by itself, and whoever comes through the bridge is one: so they wait."""
    for name, (generator, label) in DEMO.items():
        slug = name.lower().replace(" ", "-")
        if (config.DESIGNS / slug).exists():
            print(f"{name}: there already")
            continue
        _tool("design_create", {"name": name}, quiet=True)
        part = {
            "id": generator.replace("_", "-"),
            "generator": generator,
            "palette": generator,
            "label": label,
        }
        _tool("part_put", part, slug, quiet=True)
        print(f"{name}: waits for your Accept")


def show(_args: argparse.Namespace) -> None:
    _tool("designs_list", {})


def export(args: argparse.Namespace) -> None:
    text = _tool("export_litematic", {}, args.design, quiet=args.path is not None)
    if args.path:
        written = config.DESIGNS / args.design / ".studio" / "exports" / f"{args.design}.litematic"
        target = args.path / written.name if args.path.is_dir() else args.path
        shutil.copyfile(written, target)
        print(text.replace(str(written), str(target.resolve())))


def bring_in(args: argparse.Namespace) -> None:
    path = str(args.file.resolve())
    _tool("import_litematic", {"path": path, "label": f"Import {args.file.name}"}, args.design)


def render(args: argparse.Namespace) -> None:
    _tool("render", {}, args.design)


def _tool(name: str, args: dict, design: str | None = None, quiet: bool = False) -> str:
    try:
        reply = bridge.call(name, args, actor=ACTOR, design=design)
    except bridge.BridgeError as error:
        sys.exit(str(error))
    if "error" in reply:
        sys.exit(reply["error"])
    if not quiet:
        print(reply["text"])
    return reply["text"]


def check(_args: argparse.Namespace) -> None:
    """Look at everything the studio needs. Changes nothing."""
    problems = 0
    does_without = ("Pictures (GPU)", "Address on the private network")
    for name, found in (
        ("Minecraft's client jar", _jar),
        ("Sandbox for generators", _sandbox),
        ("Pictures (GPU)", _render),
        ("Web page", _web),
        ("Server", _server),
        ("Address on the private network", _tailnet),
    ):
        try:
            print(f"OK    {name}: {found()}")
        except Exception as error:  # whatever is wrong with one part, the others still get checked
            problems += name not in does_without
            print(f"{'--' if name in does_without else 'FIX':5} {name}: {error}")
    sys.exit(1 if problems else 0)


def _jar() -> str:
    from .assets import JAR_SHA1

    if not config.JAR.is_file():
        raise RuntimeError(
            f"missing; start Minecraft {config.MINECRAFT} once, or put its client jar at {config.JAR}"
        )
    with config.JAR.open("rb") as file:
        if hashlib.file_digest(file, "sha1").hexdigest() != JAR_SHA1:
            raise RuntimeError(f"{config.JAR} is not Mojang's {config.MINECRAFT} client (its SHA-1 differs)")
    return f"{config.MINECRAFT}, SHA-1 matches Mojang's"


def _sandbox() -> str:
    """A real run: it only works when bubblewrap, systemd scopes and the memory cap all do."""
    from . import sandbox

    code = "from studio_gen import Build\nPARAMS = {}\ndef build(p, b: Build): b.box((0, 0, 0), (1, 1, 1), '@A')\n"
    try:
        result = sandbox.run(code, {})
    except sandbox.GeneratorError as error:
        if error.kind == "sandbox" and "bwrap: " in error.log:
            raise RuntimeError(f"{error.log}. Ubuntu holds bubblewrap back: app/README.md, Ubuntu") from None
        raise
    greedy = "PARAMS = {}\ndef build(p, b): x = bytearray(400 << 20)\n"
    try:
        sandbox.run(greedy, {}, sandbox.Limits(memory=300 << 20))
    except sandbox.GeneratorError as error:
        if error.kind == "memory":
            return f"runs in {result.seconds:.1f} s, and its memory cap holds"
        raise
    raise RuntimeError("a generator got more memory than allowed; is the memory controller delegated to you?")


def _render() -> str:
    import numpy as np

    from .drawing import GPU

    shot = {"scene": 0, "width": 64, "height": 64, "zoom": 1, "yaw": 45, "pitch": 35, "background": (0, 0, 0)}
    shot["field_of_view"] = 0
    stone = [np.zeros((1, 3), np.int32).tobytes(), np.zeros(1, np.uint32).tobytes()]
    try:
        GPU.ask({"scenes": [["minecraft:stone"]], "shots": [shot]}, stone)
    except OSError as error:
        raise RuntimeError(
            f"the graphics card doesn't draw ({error}); pictures come in flat colours"
        ) from None
    return "draws with the game's textures"


def _web() -> str:
    from .server import WEB

    if not (WEB / "index.html").is_file():
        raise RuntimeError("not built; run `npm ci && npm run build` in app/web")
    return f"built ({WEB})"


def _server() -> str:
    how = "as a service" if bridge.unit_installed() else "by hand (app/deploy/README.md makes it a service)"
    if bridge.running():
        return f"running on port {config.PORT}, {how}"
    import socket

    with socket.socket() as probe:
        if probe.connect_ex(("127.0.0.1", config.PORT)) == 0:
            raise RuntimeError(f"another program holds port {config.PORT}")
    return f"not running, and port {config.PORT} is free; it starts by itself when a tool needs it, {how}"


def _tailnet() -> str:
    address = auth.tailnet_url(config.PORT)
    if address is None:
        raise RuntimeError(f"none, and only other machines need one. With Tailscale: {ADMIN_COMMAND}")
    return address


def main() -> None:
    parser = argparse.ArgumentParser(prog="studio", description="MonumentCraft Schematic Studio")
    commands = parser.add_subparsers(required=True, metavar="command")

    def command(name: str, run, help: str) -> argparse.ArgumentParser:
        added = commands.add_parser(name, help=help, description=help)
        added.set_defaults(run=run)
        return added

    command("serve", serve, "run the studio until stopped")
    command("link", link, "print a one-time link that lets a browser in")
    command("new", new, "make an empty design").add_argument("name")
    command("demo", demo, "make four designs with the big builds that come with the studio")
    command("list", show, "list the designs")
    exporting = command("export", export, "write a design as a .litematic")
    exporting.add_argument("design")
    exporting.add_argument("path", type=Path, nargs="?", help="file or folder (default: inside the design)")
    importing = command("import", bring_in, "bring a .litematic into a design")
    importing.add_argument("design")
    importing.add_argument("file", type=Path)
    command("render", render, "make pictures of a design").add_argument("design")
    command("check", check, "is everything the studio needs in place?")
    args = parser.parse_args()
    args.run(args)


if __name__ == "__main__":
    main()

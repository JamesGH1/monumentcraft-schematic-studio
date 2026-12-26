"""Where things live. Everything can be moved with an environment variable; nothing else reads the environment."""

from __future__ import annotations

import os
import pwd
import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
MINECRAFT = "26.1.2"
DATA_VERSION = 4790


def _path(variable: str, default: Path) -> Path:
    return Path(os.environ.get(variable) or default).expanduser()


def _person() -> str:
    """Whoever runs the studio, by the name of the account: `anna.lee` is Anna."""
    if given := re.sub(r"[^\w .'-]", "", os.environ.get("STUDIO_NAME", "")).strip()[:40]:
        return given
    letters = re.match(r"[^\W\d_]+", pwd.getpwuid(os.getuid()).pw_name)
    return letters[0].capitalize() if letters else "Builder"


def _jar() -> Path:
    """A copy put here, else the one a launcher keeps once this version was started: Minecraft's own, or Prism."""
    ours = REPO / ".local" / f"client-{MINECRAFT}.jar"
    prism = Path(
        "PrismLauncher/libraries/com/mojang/minecraft", MINECRAFT, f"minecraft-{MINECRAFT}-client.jar"
    )
    kept = (
        Path(".minecraft/versions", MINECRAFT, f"{MINECRAFT}.jar"),
        Path(".local/share") / prism,
        Path(".var/app/org.prismlauncher.PrismLauncher/data") / prism,
    )
    return next((jar for jar in (ours, *(Path.home() / path for path in kept)) if jar.is_file()), ours)


JAR = _path("STUDIO_JAR", _jar())
"""Mojang's own client jar: textures and block models. Never copied into a design, never committed."""

DESIGNS = _path("STUDIO_DESIGNS", Path("~/schematics"))
"""Each folder in here is one design with its own private Git history."""

CACHE = _path("STUDIO_CACHE", Path("~/.cache/schematic-studio"))
"""Rebuildable files made from the jar (textures and models)."""

CONFIG = _path("STUDIO_CONFIG", Path("~/.config/schematic-studio"))
"""The secret that signs the page's cookies, and one-time links that haven't been used yet."""

SOCKET = _path(
    "STUDIO_SOCKET",
    Path(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}") / "schematic-studio.sock",
)
"""Where the MCP server and the command line reach the studio. Only this user can open it."""

PORT = int(os.environ.get("STUDIO_PORT") or 3790)
"""The web server listens on 127.0.0.1 only; Tailscale can put it on a private network."""

PERSON = _person()
"""What the AIs, the exports and the history call the one person who edits by hand and decides (`actors.HUMAN`)."""

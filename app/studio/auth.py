"""Who may use the web page: one-time links, the cookie they set, and which addresses are ours.

Another account on this machine can reach 127.0.0.1 too, so neither the address nor Tailscale's headers
prove anything: only the cookie does, and only someone who can read James's files can make a link.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import math
import os
import re
import secrets
import subprocess
import time
from collections.abc import Callable
from pathlib import Path

COOKIE = "schematic_studio"
COOKIE_SECONDS = 365 * 24 * 3600
LINK_SECONDS = 600
LOCAL_HOSTS = frozenset({"127.0.0.1", "localhost"})
LOOK_SECONDS = 5
"""How often at most Tailscale is asked for this machine's name."""
_COOKIE_FORM = re.compile(r"(\d{1,12})\.([\w-]{16,64})\.([0-9a-f]{64})", re.ASCII)


class Auth:
    """The secret and the unused links live in `folder`, readable by its owner only."""

    def __init__(self, folder: Path):
        self._links = folder / "links"
        self._links.mkdir(parents=True, exist_ok=True, mode=0o700)
        folder.chmod(0o700)
        self._secret = _load_secret(folder / "secret")

    def new_code(self) -> str:
        """A code that opens the studio once, within ten minutes."""
        for old in self._links.iterdir():
            if _age(old) > LINK_SECONDS:
                old.unlink(missing_ok=True)
        code = secrets.token_urlsafe(24)
        self._link(code).touch(mode=0o600, exist_ok=False)
        return code

    def redeem(self, code: str) -> str | None:
        """The cookie for a fresh code, or None. Removing the file is what makes a code work only once."""
        link = self._link(code)
        try:
            age = _age(link)
            link.unlink()
        except FileNotFoundError:
            return None
        if age > LINK_SECONDS:
            return None
        body = f"{int(time.time())}.{secrets.token_urlsafe(16)}"
        return f"{body}.{self._sign(body)}"

    def valid(self, cookie: str | None) -> bool:
        found = _COOKIE_FORM.fullmatch(cookie or "")
        if not found:
            return False
        issued, nonce, signature = found.groups()
        fresh = 0 <= time.time() - int(issued) <= COOKIE_SECONDS
        return hmac.compare_digest(signature, self._sign(f"{issued}.{nonce}")) and fresh

    def _link(self, code: str) -> Path:
        return self._links / hashlib.sha256(code.encode()).hexdigest()

    def _sign(self, body: str) -> str:
        return hmac.new(self._secret, body.encode(), hashlib.sha256).hexdigest()


class Hosts:
    """The addresses the page may be opened at. Any other is refused: it may be a stranger's domain name that was
    pointed at this machine (DNS rebinding).

    After a reboot the studio can be up before Tailscale is, so the name is looked up when somebody comes for it."""

    def __init__(self, look_up: Callable[[], str | None]):
        self.private: str | None = None
        """This machine's name on the private network, once known."""
        self._look_up = look_up
        self._asked = -math.inf
        self._asking = asyncio.Lock()

    async def ok(self, host: str | None) -> bool:
        name = hostname(host)
        if name in LOCAL_HOSTS:
            return True
        if name != self.private:
            async with self._asking:
                if time.monotonic() - self._asked > LOOK_SECONDS:
                    self.private = await asyncio.to_thread(self._look_up) or self.private
                    self._asked = time.monotonic()
        return name == self.private


def hostname(host: str | None) -> str:
    return (host or "").partition(":")[0].lower()


def _age(path: Path) -> float:
    return time.time() - path.stat().st_mtime


def _load_secret(path: Path) -> bytes:
    try:
        with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as file:
            file.write(secrets.token_bytes(32))
    except FileExistsError:
        path.chmod(0o600)
    secret = path.read_bytes()
    if len(secret) != 32:
        raise RuntimeError(f"{path} is damaged; delete it, then make a new link with `studio link`")
    return secret


def _tailscale(*args: str) -> dict:
    try:
        done = subprocess.run(["tailscale", *args, "--json"], capture_output=True, timeout=3, check=True)
        return json.loads(done.stdout)
    except OSError, subprocess.SubprocessError, ValueError:
        return {}


def tailnet_name() -> str | None:
    """This machine's name on the private network."""
    return (_tailscale("status").get("Self") or {}).get("DNSName", "").rstrip(".").lower() or None


def tailnet_url(port: int) -> str | None:
    """The https address Tailscale forwards to our port, or None when that isn't set up."""
    for host, site in (_tailscale("serve", "status").get("Web") or {}).items():
        target = ((site.get("Handlers") or {}).get("/") or {}).get("Proxy")
        if target in (f"http://127.0.0.1:{port}", f"http://localhost:{port}"):
            return f"https://{host}"
    return None

import asyncio
import os
import time

import httpx
import pytest
from live import TAILNET, running
from websockets.exceptions import InvalidStatus
from websockets.sync.client import connect

from studio import auth
from studio.auth import Auth, Hosts


def test_a_link_works_once_and_not_after_ten_minutes(tmp_path):
    guard = Auth(tmp_path)
    code = guard.new_code()
    cookie = guard.redeem(code)
    assert guard.valid(cookie) and guard.redeem(code) is None
    late = guard.new_code()
    link = next((tmp_path / "links").iterdir())
    os.utime(link, (time.time() - auth.LINK_SECONDS - 1,) * 2)
    assert guard.redeem(late) is None and guard.redeem("../secret") is None


def test_a_link_made_by_the_command_line_works_in_the_server(tmp_path):
    server, command = Auth(tmp_path), Auth(tmp_path)
    assert server.valid(server.redeem(command.new_code()))


def test_cookies_cannot_be_made_up_or_outlive_their_year(tmp_path, monkeypatch):
    guard = Auth(tmp_path / "a")
    cookie = guard.redeem(guard.new_code())
    issued, nonce, signature = cookie.split(".")
    assert not guard.valid(f"{int(issued) + 1}.{nonce}.{signature}")
    assert not Auth(tmp_path / "b").valid(cookie)
    assert not any(guard.valid(c) for c in (None, "", "x", "1.2.3", cookie + "0", "é" * 20))
    monkeypatch.setattr(auth.time, "time", lambda: int(issued) + auth.COOKIE_SECONDS + 1)
    assert not guard.valid(cookie)


def test_only_the_owner_can_read_the_secret(tmp_path):
    guard = Auth(tmp_path / "config")
    guard.new_code()
    files = [tmp_path / "config", *(tmp_path / "config").rglob("*")]
    assert len(files) == 4 and all(f.stat().st_mode & 0o077 == 0 for f in files)


def test_the_private_name_is_found_when_the_network_comes_up_later(monkeypatch):
    asked = []

    def look_up():
        asked.append(1)
        return "server.ts.net" if len(asked) > 1 else None

    async def story():
        hosts = Hosts(look_up)
        assert await hosts.ok("127.0.0.1:3790") and not asked
        assert not await hosts.ok("server.ts.net:8448")
        assert (
            not any(await asyncio.gather(*(hosts.ok("server.ts.net") for _ in range(50)))) and len(asked) == 1
        )
        monkeypatch.setattr(auth, "LOOK_SECONDS", 0)
        assert (
            await hosts.ok("server.ts.net:8448")
            and not await hosts.ok("evil.example")
            and not await hosts.ok(None)
        )

    asyncio.run(story())


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    with running(tmp_path_factory.mktemp("auth"), 3851) as found:
        found.new()
        yield found


def test_without_the_cookie_there_is_no_data(server):
    stranger = httpx.Client(base_url=server.address, headers={"Origin": server.address})
    for path in ("/api/designs", "/api/designs/void-base", "/api/designs/void-base/blocks", "/api/textures"):
        assert stranger.get(path).status_code == 401
    assert stranger.post("/api/designs", json={"name": "mine"}).status_code == 401
    assert stranger.get("/link", params={"code": "guess"}).status_code == 403
    with pytest.raises(InvalidStatus):
        connect(f"ws://127.0.0.1:{server.port}/ws/void-base", origin=server.address)


def test_strange_hosts_and_origins_are_refused(server):
    assert server.http.get("/api/designs", headers={"Host": f"evil.example:{server.port}"}).status_code == 421
    assert server.http.get("/", headers={"Host": "evil.example"}).status_code == 421
    for origin in ("https://evil.example", "null", f"http://127.0.0.1:{server.port + 1}", ""):
        assert (
            server.http.post("/api/designs", json={"name": "x"}, headers={"Origin": origin}).status_code
            == 403
        )
        with pytest.raises(InvalidStatus):
            connect(
                f"ws://127.0.0.1:{server.port}/ws/void-base",
                origin=origin or None,
                additional_headers={"Cookie": server.cookie},
            )
    assert [d["slug"] for d in server.http.get("/api/designs").json()] == ["void-base"]


def test_the_cookie_is_strict_and_secure_on_the_private_network(server):
    def cookie(host: str) -> str:
        code = server.auth.new_code()
        return httpx.get(f"{server.address}/link", params={"code": code}, headers={"Host": host}).headers[
            "set-cookie"
        ]

    away, here = cookie(f"{TAILNET}:8448"), cookie(f"localhost:{server.port}")
    assert all(word in away for word in ("HttpOnly", "SameSite=strict", "Secure"))
    assert "HttpOnly" in here and "Secure" not in here


def test_looking_at_a_link_does_not_use_it_up(server):
    link = f"{server.address}/link?code={server.auth.new_code()}"
    assert "set-cookie" not in httpx.head(link).headers and "set-cookie" in httpx.get(link).headers


def test_every_answer_carries_the_strict_headers(server):
    for answer in (
        server.http.get("/"),
        server.http.get("/api/designs"),
        httpx.get(f"{server.address}/api/x"),
    ):
        assert "default-src 'self'" in answer.headers["content-security-policy"]
        assert "frame-ancestors 'self'" in answer.headers["content-security-policy"]
        assert answer.headers["x-content-type-options"] == "nosniff"
        assert answer.headers["referrer-policy"] == "no-referrer"


def test_the_socket_belongs_to_james_alone(server):
    assert server.socket.stat().st_mode & 0o777 == 0o600

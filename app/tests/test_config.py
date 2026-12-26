import os
import pwd
from types import SimpleNamespace

import pytest

from studio import config
from studio.cli import DEMO
from studio.content import library, library_palettes
from studio.design import check_name


@pytest.mark.parametrize(
    ("account", "given", "name"),
    [
        ("anna", "", "Anna"),
        ("anna.lee", "", "Anna"),
        ("łukasz2", "", "Łukasz"),
        ("7", "", "Builder"),
        ("anna", "Anna Lee", "Anna Lee"),
        ("anna", "Anna <a@b>\nLee", "Anna abLee"),  # it goes into Git's author line
        ("anna", " <> ", "Anna"),
    ],
)
def test_whoever_runs_it_is_called_by_their_own_name(account, given, name, monkeypatch):
    monkeypatch.setattr(pwd, "getpwuid", lambda uid: SimpleNamespace(pw_name=account))
    monkeypatch.setitem(os.environ, "STUDIO_NAME", given)
    assert config._person() == name


def test_a_launcher_has_the_jar_unless_one_was_put_here(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "REPO", tmp_path / "repo")
    monkeypatch.setenv("HOME", str(tmp_path))
    ours = tmp_path / "repo/.local/client-26.1.2.jar"
    prisms = (
        tmp_path
        / ".local/share/PrismLauncher/libraries/com/mojang/minecraft/26.1.2/minecraft-26.1.2-client.jar"
    )
    mojangs = tmp_path / ".minecraft/versions/26.1.2/26.1.2.jar"
    assert config._jar() == ours
    for jar in (prisms, mojangs, ours):
        jar.parent.mkdir(parents=True)
        jar.touch()
        assert config._jar() == jar


def test_every_build_of_the_demo_is_in_the_library():
    for name, (generator, _) in DEMO.items():
        assert generator in library() and generator in library_palettes()
        assert check_name(name.lower().replace(" ", "-"), "design")

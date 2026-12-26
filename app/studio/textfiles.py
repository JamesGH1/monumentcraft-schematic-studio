"""A design as text files, and back. The same design always gives the same bytes, and one changed block
changes one line."""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Mapping
from typing import Any, Literal

import numpy as np

from . import config
from .design import (
    NOTHING,
    Cells,
    Design,
    DesignDiff,
    DesignError,
    Hand,
    Settings,
    check_box,
    check_name,
    part_from_json,
    part_to_json,
)
from .grid import CELLS, Key, Table

FORMAT = 1
ENDINGS = {
    "generators": ".py",
    "hand": ".txt",
    "imports": ".litematic",
    "palettes": ".json",
    "parts": ".json",
}

Files = dict[str, bytes | Literal[True] | None]
"""Path inside the design folder -> content; None for "no such file"; True for an import that is waiting."""


def to_json(value: Any) -> bytes:
    return (json.dumps(value, indent=2, sort_keys=True, ensure_ascii=False, allow_nan=False) + "\n").encode()


def _parse_json(path: str, data: bytes) -> Any:
    try:
        return json.loads(data)
    except json.JSONDecodeError as e:
        raise DesignError(f"{path}, line {e.lineno}: {e.msg}") from None
    except UnicodeDecodeError:
        raise DesignError(f"{path}: this is not text") from None


def settings_to_json(settings: Settings) -> dict[str, Any]:
    fields = {
        "format": FORMAT,
        "name": settings.name,
        "minecraft": settings.minecraft,
        "palette": settings.palette,
        "ai_limit": settings.ai_limit,
        "parts": list(settings.order),
    }
    return fields if settings.area is None else fields | {"area": list(settings.area)}


def _settings_from_json(fields: Any) -> Settings:
    if not isinstance(fields, dict) or fields.get("format") != FORMAT:
        raise DesignError(f'this must be a JSON object with "format": {FORMAT}')
    known = {"format", "name", "minecraft", "palette", "ai_limit", "parts", "area"}
    if unknown := fields.keys() - known:
        raise DesignError(f"unknown field {sorted(unknown)[0]!r}; known are {', '.join(sorted(known))}")
    if missing := {"name", "minecraft", "palette", "parts"} - fields.keys():
        raise DesignError(f"{sorted(missing)[0]!r} is missing")
    if fields["minecraft"] != config.MINECRAFT:
        raise DesignError(
            f"it is for Minecraft {fields['minecraft']!r}; this studio works with {config.MINECRAFT}"
        )
    if not isinstance(fields["parts"], list):
        raise DesignError("parts must be a list of part ids, bottom to top")
    order = tuple(check_name(p, "part") for p in fields["parts"])
    if len(set(order)) < len(order):
        raise DesignError("parts lists the same part twice")
    area = fields.get("area")
    return Settings(
        name=check_title(fields["name"]),
        minecraft=fields["minecraft"],
        palette=check_name(fields["palette"], "palette"),
        ai_limit=check_limit(fields.get("ai_limit", Settings.ai_limit)),
        area=None if area is None else check_box(area, "area"),
        order=order,
    )


def check_title(name: Any) -> str:
    if not isinstance(name, str) or not 1 <= len(name) <= 200 or not name.isprintable() or not name.strip():
        raise DesignError("a design's name must be one line of 1 to 200 characters")
    return name


def check_limit(value: Any) -> int:
    if type(value) is not int or value < 0:
        raise DesignError(f"ai_limit must be a whole number, 0 or more, not {value!r}")
    return value


def hand_path(key: Key) -> str:
    return f"hand/{key[0]}_{key[1]}_{key[2]}.txt"


AI_MARK = " | ai"


def hand_text(key: Key, cells: Cells, source: Table) -> str:
    """One line per run of equal cells along x: `x[..x2] y z value | expect`, sorted by y, z, x. The edits of
    an AI end in ` | ai`."""
    values, expect, by_ai = cells
    index = np.flatnonzero(values)
    if not len(index):
        return ""
    v, e, m = values[index], expect[index], by_ai[index]
    new_run = (np.diff(index) != 1) | (index[1:] & 15 == 0)
    for column in (v, e, m):
        new_run |= column[1:] != column[:-1]
    first = np.flatnonzero(np.r_[True, new_run])
    last = np.r_[first[1:], len(index)] - 1
    start, end = index[first], index[last]
    x, x2 = key[0] * 16 + (start & 15), key[0] * 16 + (end & 15)
    y, z = key[1] * 16 + (start >> 8), key[2] * 16 + (start >> 4 & 15)
    names = source.names
    return "".join(
        f"{a}{f'..{b}' if b != a else ''} {cy} {cz} {names[cv]} | {names[ce]}{AI_MARK * cm}\n"
        for a, b, cy, cz, cv, ce, cm in zip(
            *(c.tolist() for c in (x, x2, y, z, v[first], e[first], m[first])),
            strict=True,
        )
    )


def parse_hand(key: Key, text: str, path: str, value_id: Callable[[str], int]) -> Cells:
    """The section's hand edits. `value_id` turns a value's text into its id or raises."""
    starts, lengths, values, expects, by_ai = [], [], [], [], []
    ox, oy, oz = (k * 16 for k in key)
    lines = text.splitlines()
    for number, line in enumerate(lines, 1):
        try:
            xs, y_text, z_text, value, bar, expect = line.removesuffix(AI_MARK).split(" ")
            a, dots, b = xs.partition("..")
            x, y, z = int(a) - ox, int(y_text) - oy, int(z_text) - oz
            length = int(b) - ox - x + 1 if dots else 1
            if bar != "|" or length < 1:
                raise ValueError
        except ValueError:
            raise DesignError(
                f"{path}, line {number}: expected `x[..x2] y z value | value underneath`, and ` | ai` "
                f"for an AI's, found {line[:120]!r}"
            ) from None
        if not (x >= 0 and x + length <= 16 and 0 <= y < 16 and 0 <= z < 16):
            raise DesignError(f"{path}, line {number}: this cell belongs in another file")
        try:
            if value == NOTHING:
                raise DesignError("a hand edit needs a value; use minecraft:air to carve")
            values.append(value_id(value))
            expects.append(0 if expect == NOTHING else value_id(expect))
        except ValueError as e:
            raise DesignError(f"{path}, line {number}: {e}") from None
        starts.append(y * 256 + z * 16 + x)
        lengths.append(length)
        by_ai.append(line.endswith(AI_MARK))

    if not lines:
        raise DesignError(
            f"{path}: this file is empty, and the studio never writes it so; delete it or bring it back"
        )
    out = np.zeros(CELLS, np.uint16), np.zeros(CELLS, np.uint16), np.zeros(CELLS, bool)
    runs = np.array(lengths)
    line_of = np.repeat(np.arange(len(runs)), runs)
    index = np.array(starts)[line_of] + np.arange(len(line_of)) - np.repeat(np.cumsum(runs) - runs, runs)
    for section, column in zip(out, (values, expects, by_ai), strict=True):
        section[index] = np.array(column)[line_of]
    if len(np.unique(index)) < len(index):
        order = np.argsort(index, kind="stable")
        twice = line_of[order[1:][np.diff(index[order]) == 0]].min() + 1
        raise DesignError(f"{path}, line {twice}: this cell is already set by an earlier line")
    return out


def design_from_files(files: Mapping[str, bytes], value_id: Callable[[str], int]) -> Design:
    """Read a whole design. Every complaint names the file, and the line where there is one."""
    if "design.json" not in files:
        raise DesignError("there is no design.json here, so this is not a design folder")
    groups: dict[str, dict[str, Any]] = {"parts": {}, "palettes": {}, "generators": {}}
    hand = Hand()
    sections: dict[Key, Cells] = {}
    settings = in_file(
        "design.json", lambda: _settings_from_json(_parse_json("design.json", files["design.json"]))
    )
    for path, data in files.items():
        group, _, rest = path.partition("/")
        if group not in ENDINGS or not rest.endswith(ENDINGS[group]):
            continue
        name = rest.removesuffix(ENDINGS[group])
        if group == "hand":
            key = _hand_key(path, name)
            sections[key] = parse_hand(key, _text(path, data), path, value_id)
        elif group == "generators":
            groups[group][name] = _text(path, data)
        elif group == "palettes":
            groups[group][name] = in_file(path, lambda p=path, d=data: check_palette(_parse_json(p, d)))
        elif group == "parts" and name in settings.order:
            groups[group][name] = in_file(path, lambda p=path, d=data: part_from_json(_parse_json(p, d)))
    for part in settings.order:
        if part not in groups["parts"]:
            raise DesignError(f"design.json lists part {part!r}, but parts/{part}.json is missing")
    return Design(settings=settings, hand=hand.with_sections(sections), **groups)


def check_palette(roles: Any) -> dict[str, dict[str, str]]:
    """The shape of a palette; whether its blocks exist is the registry's business."""
    if not isinstance(roles, dict):
        raise DesignError('a palette must look like {"ROLE": {"block": "minecraft:…"}}')
    for role, kinds in roles.items():
        if not re.fullmatch(r"[A-Z][A-Z0-9_]{0,63}", role):
            raise DesignError(f"{role!r} is not a role name: use capitals, digits and _, like ROOF_EDGE")
        if not isinstance(kinds, dict) or not kinds or not all(isinstance(b, str) for b in kinds.values()):
            raise DesignError(
                f'role {role} must look like {{"block": "minecraft:…", "stairs": "minecraft:…"}}'
            )
    return roles


def in_file[T](path: str, read: Callable[[], T]) -> T:
    try:
        return read()
    except DesignError as e:
        message = str(e)
        raise DesignError(message if message.startswith(path) else f"{path}: {message}") from None


def _text(path: str, data: bytes) -> str:
    try:
        return data.decode()
    except UnicodeDecodeError:
        raise DesignError(f"{path}: this is not text") from None


def _hand_key(path: str, name: str) -> Key:
    try:
        x, y, z = map(int, name.split("_"))
    except ValueError:
        x = y = z = 0
    if hand_path((x, y, z)) != path:
        raise DesignError(f"{path}: hand files are named <x>_<y>_<z>.txt after their 16x16x16 section")
    return x, y, z


def files_of(design: Design, change: DesignDiff, source: Table) -> Files:
    """The files that must be written because `change` led to `design`."""
    files: Files = {}
    if change.order[0] != change.order[1] or any(group == "settings" for group, _ in change.entries):
        files["design.json"] = to_json(settings_to_json(design.settings))
    for group, name in change.entries:
        if group == "settings":
            continue
        value = design.entry(group, name)
        path = f"{group}/{name}{ENDINGS[group]}"
        if value is None:
            files[path] = None
        elif group == "generators":
            files[path] = value.encode()
        else:
            files[path] = to_json(part_to_json(value) if group == "parts" else value)
    for key in change.hand:
        files[hand_path(key)] = hand_text(key, design.hand.section(key), source).encode() or None
    return files

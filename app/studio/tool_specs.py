"""The tools as an AI model sees them: names, descriptions, parameters. What they do is in ai_look.py and
ai_change.py.

Every model pays for this text in every thread, so it stays under 4,000 tokens. Schemas are flat and use
only what every provider accepts: no unions, no references, no nulls.
"""

from __future__ import annotations

import json
from typing import Any, NamedTuple

from .config import PERSON

INSTRUCTIONS = f"""\
MonumentCraft Schematic Studio: {PERSON} and you edit one Minecraft design together. {PERSON} watches in \
a 3D page.

A design is parts (a generator plus parameters) with {PERSON}'s hand edits on top, and palettes that turn \
roles into blocks. Coordinates are x y z, Y up, +X east, +Z south; boxes are inclusive.

How to work:
1. design_info, then changes_since: see what is there and what {PERSON} did. Never undo that.
2. Numbers first: settle sizes and proportions with {PERSON} before building.
3. Build with generators and parts, not single blocks. Read generator_guide before writing one. To change a \
part, part_put only the parameters that differ. blocks_edit is for small touches.
4. Use roles (@HULL, @ROOF:stairs), not materials; palette_put chooses the blocks.
5. After each change, measure and render, and look at the picture before judging it.
6. Every write says whether it was applied or waits for {PERSON}: big changes and those to {PERSON}'s edits \
always wait. While yours does, all you write is added to it, and render, measure and blocks_query show it. When \
it is whole, give {PERSON} the link, say in two lines what will change, then call proposal_wait. When rejected, \
read the note and change the plan.
7. Only {PERSON} accepts: never run `studio link`, open the page or press Accept yourself.

Block states are exact (minecraft:oak_stairs[facing=north]), auto (~minecraft:oak_fence: connections worked \
out from the neighbours) or roles (@FLOOR). A wrong block is refused with the names that are right.
"""

VIEWS = (
    "iso, iso ne, iso nw, iso sw, north, south, east, west, top, slice y=12, slice x=3, slice z=-4, "
    "eye 10 2 40 to 0 8 0"
)


class Spec(NamedTuple):
    name: str
    description: str
    params: dict[str, dict[str, Any]]
    required: tuple[str, ...] = ()
    reads: bool = False
    destroys: bool = False
    one_design: bool = True

    def schema(self) -> dict[str, Any]:
        params = {"design": DESIGN, **self.params} if self.one_design else self.params
        return {"type": "object", "properties": params, "required": list(self.required)}


def _text(description: str, *choices: str) -> dict[str, Any]:
    return {"type": "string", "description": description, **({"enum": list(choices)} if choices else {})}


def _list(description: str, items: dict[str, Any]) -> dict[str, Any]:
    return {"type": "array", "description": description, "items": items}


_INT = {"type": "integer"}
DESIGN = _text("Design slug; leave out when only one was set up for this thread")
_BOX = _list("x1,y1,z1,x2,y2,z2 (inclusive)", _INT)
_LABEL = _text(f"What and why, one short line; {PERSON} sees it")
_SHOW = _text("The waiting proposal (default for yours), or the design without it", "current", "proposal")
_PART = _list("Only these parts, as if nothing else were there", {"type": "string"})

SPECS = (
    # looking
    Spec(
        "designs_list", "All designs: slug, name, when each last changed.", {}, reads=True, one_design=False
    ),
    Spec(
        "design_info",
        "Start here. Parts with their generator and full parameters, palettes, size, most used blocks, "
        f"where {PERSON}'s hand edits are, what waits for {PERSON}, the version, and the link to open.",
        {},
        reads=True,
    ),
    Spec(
        "changes_since",
        f"What others ({PERSON}, other AIs) changed or took back after a version you saw, and what became of your "
        "proposal. Call it before writing after any pause.",
        {"version": {"type": "integer", "description": "The version from your last result"}},
        ("version",),
        reads=True,
    ),
    Spec(
        "blocks_query",
        "Exact blocks: in a box as text layers with a legend (up to 64x64, a few layers) or as counts; or at points.",
        {
            "box": _BOX,
            "form": _text("layers (default) or counts", "layers", "counts"),
            "points": _list("Up to 100 [x,y,z]", {"type": "array", "items": _INT}),
            "show": _SHOW,
        },
        reads=True,
    ),
    Spec(
        "measure",
        "Numbers a picture can't give. summary: size, counts, mirror symmetry and where it breaks, pieces floating "
        "free. levels: blocks per y. profile: the outline slice by slice along an axis. find: where a block is.",
        {
            "what": _text("Default summary", "summary", "levels", "profile", "find"),
            "axis": _text("For profile", "x", "y", "z"),
            "block": _text("For find: lantern, or oak_stairs[facing=north]"),
            "box": _BOX,
            "part": _PART,
            "show": _SHOW,
        },
        reads=True,
    ),
    Spec(
        "render",
        "One sheet of labelled views with real textures, all but eye views at the same scale. Look at it before "
        "judging your work; pass a box to see detail.",
        {
            "views": _list(
                f"Any of: {VIEWS}. An eye view is what a player sees from one block looking at another",
                {"type": "string"},
            ),
            "show": _text(
                "Default: your waiting proposal, else current. diff: only what a waiting proposal changes, in colours",
                "current",
                "proposal",
                "diff",
            ),
            "box": _BOX,
            "part": _PART,
            "size": {"type": "integer", "description": "Pixels, 384 to 1024 (default 1024)"},
        },
        reads=True,
    ),
    Spec(
        "generator_guide",
        "How to write a generator: the library, the rules, examples.",
        {},
        reads=True,
        one_design=False,
    ),
    Spec(
        "generator_read",
        "A generator's code and parameters. Without a name: the list.",
        {"name": _text("Generator name")},
        reads=True,
    ),
    Spec(
        "proposal_wait",
        f"Wait up to 45 s for {PERSON} to decide about the pending proposal. Returns the decision and the note. "
        "Still waiting? Call it again, or end your turn and say it is waiting.",
        {"seconds": {"type": "integer", "description": "1 to 45 (default 45)"}},
        reads=True,
    ),
    # changing
    Spec(
        "design_create",
        "Make a new, empty design.",
        {"name": _text("Its title, like Void base")},
        ("name",),
        one_design=False,
    ),
    Spec(
        "generator_write",
        "Test-run a generator, then save it. The design's blocks change only where a part already uses it. "
        "An error leaves everything as it was and says what to fix.",
        {
            "name": _text("Lower case, like hull"),
            "code": _text("The whole Python file"),
            "params": {"type": "object", "description": "Parameters for the test run (default: its own)"},
            "label": _LABEL,
        },
        ("name", "code", "label"),
        destroys=True,
    ),
    Spec(
        "part_put",
        "Add a part, or change one: fields and parameters you leave out keep their current values.",
        {
            "id": _text("Part id, like tower_nw"),
            "generator": _text("Its generator (needed for a new part)"),
            "params": {"type": "object", "description": "Only the parameters to set or change"},
            "at": _list("x,y,z where the part's 0 0 0 goes", _INT),
            "rotate": {"type": "integer", "enum": [0, 90, 180, 270], "description": "Clockwise from above"},
            "mirror": _text("x flips east/west, z north/south", "none", "x", "z"),
            "palette": _text(
                "Asked for roles before the design's palette; the library's names work too. none: no own"
            ),
            "below": _text("Put it right under this other part; where two overlap, the upper one shows"),
            "label": _LABEL,
        },
        ("id", "label"),
        destroys=True,
    ),
    Spec(
        "part_remove",
        "Take a part out of the design.",
        {"id": _text("Part id"), "label": _LABEL},
        ("id", "label"),
        destroys=True,
    ),
    Spec(
        "palette_put",
        "Choose blocks for roles. What you leave out stays; null takes a kind or a role out.",
        {
            "name": _text("main is every design's first one; a library palette's name starts from that one"),
            "roles": {
                "type": "object",
                "description": 'Like {"ROOF": {"block": "minecraft:deepslate_tiles", "stairs": '
                '"minecraft:deepslate_tile_stairs"}}',
            },
            "use": {"type": "boolean", "description": "Also make it the design's palette"},
            "label": _LABEL,
        },
        ("name", "label"),
        destroys=True,
    ),
    Spec(
        "blocks_edit",
        "Small hand edits on top of the parts, all or nothing. For shapes write a generator instead.",
        {
            "ops": _list(
                'In order: {"op":"set","cells":[[x,y,z,value]]}, '
                '{"op":"fill","box":[6],"value":v,"where":"all|air|solid|walls|shell"}, '
                '{"op":"replace","box":[6],"from":[state or id],"to":v}, '
                '{"op":"copy","box":[6],"to":[x,y,z],"rotate":0,"mirror":null,"air":false}, '
                '{"op":"clear_edits","box":[6]} (shows the part again), {"op":"keep_edits","box":[6]} (edits are fine '
                "though what was under them changed). minecraft:air carves.",
                {"type": "object"},
            ),
            "label": _LABEL,
        },
        ("ops", "label"),
        destroys=True,
    ),
    Spec("proposal_withdraw", "Take back your waiting proposal, all of it.", {}, destroys=True),
    Spec(
        "undo",
        f"Undo your own last change; a big one, or one {PERSON} accepted, waits for {PERSON}. Later edits by hand stay.",
        {},
        destroys=True,
    ),
    Spec(
        "import_litematic",
        "Bring a .litematic from this machine into the design as a part.",
        {
            "path": _text("Absolute path of the file"),
            "id": _text("Part id (default: from the file name)"),
            "at": _list("x,y,z for its lowest corner (default: beside the build, to its east)", _INT),
            "label": _LABEL,
        },
        ("path", "label"),
    ),
    Spec(
        "export_litematic",
        "Write the design as a .litematic for the game, read back and compared. Returns the path.",
        {},
    ),
)
BY_NAME = {spec.name: spec for spec in SPECS}

_TYPES = {"string": str, "integer": int, "boolean": bool, "array": list, "object": dict}


class ArgumentError(ValueError):
    """A tool was called with arguments its schema doesn't allow."""


def check_arguments(spec: Spec, args: dict[str, Any]) -> dict[str, Any]:
    """The arguments, checked against the schema. Some models send lists and objects as JSON text, or one word for a list of one; read those."""
    schema = spec.schema()
    known = schema["properties"]
    if unknown := args.keys() - known.keys():
        raise ArgumentError(
            f"{spec.name} has no parameter {min(unknown)[:60]!r}; it has: {', '.join(known) or 'none'}"
        )
    if missing := [name for name in spec.required if args.get(name) is None]:
        raise ArgumentError(f"{spec.name} also needs: {', '.join(missing)}")
    return {name: _checked(value, known[name], name) for name, value in args.items() if value is not None}


def _checked(value: Any, schema: dict[str, Any], name: str) -> Any:
    kind = _TYPES[schema["type"]]
    if kind is list and schema["items"] == {"type": "string"} and isinstance(value, str) and value[:1] != "[":
        return [value]
    if kind in (list, dict) and isinstance(value, str):
        try:
            value = json.loads(value)
        except json.JSONDecodeError as error:
            raise ArgumentError(f"{name} must be JSON ({schema['description']}): {error}") from None
    if not isinstance(value, kind) or (kind is int and isinstance(value, bool)):
        raise ArgumentError(f"{name} must be of type {schema['type']}: {schema.get('description', '')}")
    if "enum" in schema and value not in schema["enum"]:
        raise ArgumentError(
            f"{name} must be one of {', '.join(map(str, schema['enum']))}, not {str(value)[:60]!r}"
        )
    if kind is list:
        return [_checked(item, schema["items"], f"each item of {name}") for item in value]
    return value

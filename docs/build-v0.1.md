# Version 0.1: what we build, and the contracts between its parts

Written 2026-12-22, before the code. This is the page version 0.1 was built from. A longer
specification for later stages is not in this repo.

## The bar

1. **Silky smooth on big builds.** Measured, not felt: section "Speed budget".
2. **Trustworthy.** A block the game doesn't have never gets in; a file we write is read back and
   compared; James's hand edits are never silently lost; everything can be undone.
3. **Small.** One owner per fact, no speculative options, no dead code. A module does one thing and can
   be read in one sitting. If a feature isn't listed under "In", it isn't built.

## In and out

**In:** designs made of *parts* (generator + parameters) with a *hand layer* on top; roles and palettes;
AI-written generators in a sandbox; proposals with a ghost preview and Accept / Reject; undo per actor;
Git history; the 3D page (orbit, slice, inspect, place, erase, paint, box select, fill, replace, copy with
rotate and mirror); `.litematic` import and export for 26.1.2; renders and probes for the AI; an MCP server.

**Next, not now:** the review card inside T3 chats, `.schem`, gizmos and brushes of the full editor.
**Later:** branches and merging, overrides anchored to instances, promote, 1.12.2, mod blocks (ids stay
namespaced strings and unknown blocks draw as labelled placeholders, so nothing blocks them).

## Simplifications decided here (2026-12-22, by the builder)

| Instead of | v0.1 does | Why |
| --- | --- | --- |
| a project-wide symbol table (`symbols.tsv`) | hand edits are text lines holding the full block state | the symbol table caused the one silent corruption the prototypes found (merging); without it that bug cannot exist |
| imported builds as hand cells | an import is a *part* backed by a `.litematic` in the design folder | the hand layer stays small and its diffs readable |
| Nucleation writing exports | our own NBT and litematic writer, checked by our reader **and** by Nucleation | it wrote wrong files silently; as a second reader it is a real cross-check |
| Nucleation's mesher in the browser | our own mesher and block models | hidden faces, neighbour updates, true cuts and one-frame edits need control of the mesh |
| confirmation tokens | the server itself refuses AI changes above the limit until James accepts in the studio | a token the model can read is no human check |
| operations that rebase | a proposal is recomputed on the current design when accepted; cells James changed meanwhile are kept | same promise, far less machinery |

## Layout

```
app/
  pyproject.toml  uv.lock  README.md
  studio/                 the Python package (server, engine, tools)
    …                     the module map is in app/README.md, the one place that lists them
  web/                    TypeScript + Vite: the 3D page
  tests/                  pytest; browser tests in web/
  deploy/                 systemd unit, instructions
```

Python 3.14, numpy; server Starlette + uvicorn; MCP SDK pinned 2.3.0. Web: TypeScript, Vite, Three.js
(camera, scene, helpers; our own geometry and shaders). No UI framework. All versions pinned exactly.

## Contracts

Coordinates are integers `x y z` in the design, Y up, +X east, +Z south, like the game. Boxes are inclusive.

### Values (text)

- **exact** `minecraft:oak_stairs[facing=north,half=bottom,shape=straight,waterlogged=false]`: namespaced, all
  properties present, sorted by name. Taken literally.
- **auto** `~minecraft:oak_fence[waterlogged=false]`: derived properties are left out and computed from the
  neighbours. Derived: fence, pane, bars and wall sides; wall `up`; stairs `shape`; gate `in_wall`.
- **role** `@FLOOR` or `@ROOF:stairs[facing=south,half=bottom]`: a material chosen by the palette. Kinds:
  `block slab stairs wall fence fence_gate pane door trapdoor pillar button pressure_plate carpet`; no kind
  means `block`. Properties given are kept, missing ones get the block's defaults. A role that lands on a
  connectable block is always auto.
- `minecraft:air` is a real value that carves. "Nothing here" is not a value.

`states.py`: `Registry.load(version)`; `.canonical(text) -> str` (accepts short forms like `stone`, raises
`StateError(message, suggestions)`); `.props(id)`, `.defaults(id)`; `parse(text) -> (id, dict)`, `fmt(id, props)`.
`.normal_value(text)` does the same for all three kinds above. `.unknown_ok` ids (other namespaces) are kept.

### Grid

`SectionMap`: `dict[(sx,sy,sz)] -> uint16[4096]`, index `y*256 + z*16 + x` (local), arrays read-only once stored.
Id 0 is always "empty". Methods: `get`, `set_many(pos: int32[N,3], ids) `, `cells() -> (pos, ids)`, `box()`,
`dense(lo, hi) -> uint16[Y,Z,X]`, `from_dense(array, lo)`, `count()`.
`Table`: append-only list of strings <-> ids, id 0 reserved.

### A design on disk (`~/schematics/<slug>/`, its own private Git repo)

```
design.json            {"format":1,"name","minecraft":"26.1.2","palette":"main","ai_limit":512,"parts":[ids, bottom to top]}
parts/<id>.json        {"generator":"void_platform","params":{…},"at":[x,y,z],"rotate":0|90|180|270,"mirror":null|"x"|"z","palette":null}
                       or {"import":"imports/<file>.litematic","at":…}
generators/<name>.py   generators written for this design (library ones are referred to by name)
palettes/<name>.json   {"ROLE": {"block":"minecraft:…","stairs":"minecraft:…",…}}
hand/<sx>_<sy>_<sz>.txt   one line per run:  `x[..x2] y z <value> | <source value underneath when it was made>`
                          and ` | ai` at the end when an AI made it (no mark: James)
.studio/               git-ignored: generator cache, renders, exports, the journal, what waits, incoming imports
```

Names: `[a-z0-9][a-z0-9_-]{0,63}`. JSON: 2-space indent, sorted keys, newline at the end. Same design, same
bytes. Files are written atomically. `| -` means nothing was underneath.

### Generators

```python
from studio_gen import Build, param      # numpy and math allowed; nothing else is reachable
PARAMS = {"radius": param(100, 5, 400, "half the width, blocks")}
def build(p, b: Build): b.box((0,0,0),(9,0,9), "@FLOOR")
```

`Build` collects values at positions (last write wins) with vectorised shapes. The sandbox returns a framed
binary: JSON header (`values`, `marks`, counts, log), then `int32[N,3]` positions and `uint16[N]` value
indexes. Output is treated as hostile: sizes, ranges and every value are checked by the caller.
`sandbox.run(code: str, params: dict, limits) -> GenResult(pos, idx, values, marks, log, seconds)`; raises
`GeneratorError(kind, message, line)`. `sandbox.describe(code)` returns its parameters.
Limits: no network, no files, 1.5 GB, 40 s, 8 million cells.

### Composition

Parts bottom to top (rotate/mirror, then `at`), then the hand layer. Then roles through the palette, then
auto values from the final neighbours. The result is a `SectionMap` of ids into the session's `Table` of
final exact states (id 0 = air). Recomposing touches only sections that can have changed, plus their neighbours.

### Session (the only writer)

`Session.open(path)`; `.version` goes up by one per change; `.blocks` (SectionMap), `.states` (Table).

- `submit(actor, label, ops) -> Change | Proposal`: all or nothing. `actor` is `"james"` or `"ai:<client>-<4 hex>"`.
  It lands, or, for an AI's change that needs James, becomes a proposal. One proposal at a time; while it waits,
  everything its author submits is added to it. A proposal has `id`, `revision`, `actor`, `labels`, `entries`, counts,
  `hand` (how many of James's hand edits it replaces or removes), `after` (the full model it would give) and
  `problem` (why it can't be built any more, or null). It survives a restart.
- Generators never run in the design's thread. Work that needs a result that isn't cached raises `Missing` before it
  changes anything; `Room.run` makes it in the generators' pool and starts the work again.
- `seen_by(actor)`: the model an actor works on: its waiting proposal's, else the design's.
- `refresh() -> bool`: computes the pending proposal again on the current design; a different result is a new
  `revision`. The server calls it soon after every change that lands, never on the way of James's edit.
- `accept(id, revision, by)`: lands exactly what that revision showed, or is refused because it changed. Hand cells
  James changed after the proposal began, and that still differ, are kept and listed.
- `reject(id, by, note)`. Its author hears of it before its next write counts.
- `undo(by, version=None)`, `redo(by)`: one ordered list of changes. James takes back the latest he made or accepted,
  or any named one; an AI only its own, and one that James accepted only as a proposal. Puts back only what still holds what that change wrote, and says what stayed.
- `restore(commit)`: an old version as a new change, keeping today's `ai_limit` and `area`.
- `changes_since(version, not_by)`, `save_point(message)`, listeners for the server.

Operations (JSON; the browser and the AI use the same):

| op | fields |
| --- | --- |
| `set` | `cells: [[x,y,z,value],…]` |
| `fill` | `box, value, where: all\|air\|solid\|walls\|shell` |
| `replace` | `box` (or null), `from: [state or id,…]`, `to` (keeps shared properties when `to` is a bare id) |
| `copy` | `box, to:[x,y,z], rotate, mirror, air: bool` |
| `clear_edits` | `box`: removes hand edits, showing the part again |
| `keep_edits` | `box` (or null): hand edits whose underneath changed are fine as they are |
| `part_put` | `id` + the part file's fields, `below` (another part); `part_remove` `id`; `part_order` `ids` |
| `palette_put` | `name, roles`; `use_palette` `name` |
| `generator_put` | `name, code` |

An AI change must be accepted by James in the studio when it changes more than `ai_limit` blocks or replaces or
removes any of his hand edits. Git: one commit per
accepted AI change; James's edits are on disk at once and committed at a save point, before an AI change
lands, and when the server stops.

### Browser protocol

- `GET /api/designs/<slug>/blocks` (gzip): `u32 magic "SSB1", u32 version, u32 n`, then per section
  `i32 sx, sy, sz` + `u16[4096]`, little-endian. State names come with `GET /api/designs/<slug>`:
  `{version, name, states:[…], parts, palettes, proposal, history, box}`.
- `GET /api/models?v=<version>` baked models for given states (POST a list), `GET /api/textures` raw RGBA
  16x16 layers (gzip), `GET /api/palette-blocks` all placeable blocks with default state and group.
- WebSocket `/ws/<slug>`: client sends `{"id","type":"apply"|"undo"|"redo"|"accept"|"reject"|"save","ops"…}`
  (`accept` with `proposal` and `revision`; `undo` with `version` when it is a given change's button);
  server answers `{"re":id,"ok",…}` and broadcasts binary `delta` frames (`"SSD1", version, n`, then
  sections as above; an all-zero section means empty) preceded by JSON `{"type":"change",version,actor,label,states_added}`,
  plus `proposal`, `closed`, `parts`, `history`. The page draws its own edit at once and settles on the server's answer.

A proposal on the wire: `{id, revision, actor, who, labels, entries, added, removed, changed, box, hand, hand_cells, stale, problem}`
(its frame holds every touched section the first time, later only those that changed, with `gone` in the proposal listing those it no longer touches);
a change: `{version, actor, who, by, label, added, removed, changed, box, hand, kept}` (`who` is the readable name). A design
carries `problems` (parts that can't be built), each part's `box`, and `undoable` (`{version, who, label}`: the latest change an
AI landed by itself), and `unsaved`. An import answers `{part, version, warnings}`. Each block of
`palette-blocks` has `derived`: the properties the neighbours decide. `POST …/restore {commit}`.

### Baked model (per state)

`{"cube":[layer x6]|null, "solid":mask6, "layer":0 opaque|1 cutout|2 translucent, "quads":[…]}`. Face order
`down up north south west east`. A quad: `[12 position numbers in 1/16 block, 8 uv numbers 0..16, texture layer,
cull face or -1, shade face, tint 0xRRGGBB]`. `cube` states need no quads. `solid` says which faces hide a neighbour.
Two more fields: `"group"` (0 or a number: two touching blocks of the same non-zero group hide the faces between
them: glass, panes, leaves, ice, water) and, on water and lava only, `"surface"` (quads to draw instead of `cube` when
the block above is not of the same group: the lowered top), with every quad one flat list of 24 numbers, corners
counter-clockwise from outside, and cube textures lying as in the game (u, v = x, z on top; x, 16-z below; 16-x, 16-y
north; x, 16-y south; z, 16-y west; 16-z, 16-y east).

## Speed budget

Measured on a small PC without a graphics card of its own (Iris Xe, Firefox, 1280x800) with the 1.4-million-block Olympic at 2:1, and again on the
11-million one as a stress test:

| What | Budget |
| --- | --- |
| Orbit, pan, zoom | 60 fps; 95th-percentile frame ≤ 17 ms; no frame over 50 ms |
| Click to redrawn | ≤ 16 ms p95 for one block, before the server answers |
| Open the design to first full picture | ≤ 2 s |
| Move the slice plane | ≥ 30 fps with true cuts |
| Server: one-block edit | ≤ 10 ms; 300,000-block replace ≤ 1 s, its undo ≤ 1 s |
| Export with read-back | ≤ 2 s |
| Server memory | ≤ 500 MB idle with it open |

## Done when

Every module's tests pass; the speed budget is met or the miss is written down with its number; six hostile
generators fail cleanly; a file round trip is exact by our reader and by Nucleation; hand edits survive a
regeneration in the real app; independent reviewers have attacked it and their real findings are fixed; James
has clicked around and loaded an export in game (the last one still open on 2026-12-26).

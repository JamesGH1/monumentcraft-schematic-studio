# The studio itself

One person and AI models edit a Minecraft 26.1.2 build together: the person in a 3D page in the browser, the AIs with
tools (MCP). A design is a stack of *parts* (a generator with parameters, or an imported file) with the person's hand
edits on top. Each design is a folder with its own private Git history in `~/schematics/`. What is built and why:
`../docs/build-v0.1.md`. Code and notes call the person James, for whom it was made; on the screen, and to the AIs,
it is whoever runs it (`STUDIO_NAME`, or the name of the account).

## Run

`./start` does all of this in one go. By hand:

```sh
uv sync                                  # Python 3.14 and the pinned packages
(cd web && npm ci && npm run build)      # the page
.venv/bin/studio check                   # is everything in place? each line says OK or what to do
.venv/bin/studio serve                   # http://127.0.0.1:3790
.venv/bin/studio link                    # in another terminal: a one-time address that lets a browser in
```

As a service, from other computers, and for an AI: `deploy/README.md`.

### Ubuntu

Ubuntu 24.04 and newer keep bubblewrap from making the sandbox for generators; `studio check` then says `bwrap: … Operation not
permitted`. Ubuntu has a profile that allows it, but doesn't switch it on. Once, as an administrator:

```sh
sudo apt install bubblewrap apparmor-profiles
sudo cp /usr/share/apparmor/extra-profiles/bwrap-userns-restrict /etc/apparmor.d/
sudo apparmor_parser -r /etc/apparmor.d/bwrap-userns-restrict
```

Tried on a fresh Ubuntu 24.04.5 on 2026-12-26: `./start` fails before it and works after it.

`studio new "Void base"`, `studio list`, `studio export <design> [path]`, `studio import <design> <file>` and
`studio render <design>` do the everyday jobs from a terminal; `studio demo` makes the four sample builds.

Everything can be moved with environment variables: `STUDIO_DESIGNS`, `STUDIO_CACHE`, `STUDIO_JAR`,
`STUDIO_CONFIG`, `STUDIO_SOCKET`, `STUDIO_PORT`. Set them all when trying things, so real designs stay out of it.

## Test and develop

```sh
uv run pytest                            # everyday; `-m ""` runs the slow ones too
uv run pytest -m "not slow and not jar and not sandbox"   # without the game's file, bubblewrap or systemd, as GitHub does
uv run ruff check && uv run ruff format --check
(cd web && npm run check && npm test)
```

`web/dev/check.ts` clicks through the page in a real Firefox, `web/dev/bench.ts` measures it, `web/dev/pictures.ts` takes
the README's pictures (how: their first lines).
`tests/live.py` starts a real server on a temporary folder; `tests/engine.py` an open design without one.

## How it fits together

One process owns every design. The page talks to it over HTTP and a WebSocket; the MCP server and the command
line over a Unix socket that only James's account can open. Whoever comes through that socket is an AI: a change
above the design's limit, or to one of James's hand edits, becomes a proposal, and only the page can accept it.

| `studio/` | |
| --- | --- |
| `config.py` | where things live |
| `grid.py` `states.py` `transform.py` `connect.py` | blocks as numbers; block states; turning them; fences, walls, stairs |
| `nbt.py` `litematic.py` | the game's file formats, read and written |
| `design.py` `textfiles.py` | a design as plain data; the same as text files |
| `store.py` `history.py` | its folder, safe against crashes; its Git history |
| `ops.py` `compose.py` `content.py` | the edit operations; from parts and edits to final blocks; what parts give, kept on disk |
| `compare.py` `hand_edits.py` | what differs between two states of a design; hand edits as lists |
| `actors.py` | James and the AIs, and the names people read |
| `session.py` `changes.py` `steps.py` | an open design, the only way to change one; what a change did; what can be taken back |
| `proposal.py` `decisions.py` | what waits for James; what became of it, until its author has heard |
| `sandbox.py` `worker.py` | runs a generator where it can do no harm |
| `gen/` `library/` | what generators import; the ready-made ones |
| `assets/` | textures and block models from Mojang's jar |
| `probe.py` | measurements for the AI |
| `render.py` `views.py` `drawing.py` `render_worker.py` | its pictures: the sheet; where one can look from; drawing a view; the process with the GPU |
| `hub.py` `room.py` `wire.py` | all designs; an open one, with its thread and the browsers watching it; what those get sent |
| `server.py` `gate.py` `auth.py` | the web server; the door in front of it; links, cookies and addresses |
| `tool_specs.py` | the AI's tools as a model reads them |
| `ai_tools.py` `ai_look.py` `ai_change.py` | the calls coming in; the tools that look; those that change something |
| `ai_call.py` `ai_texts.py` | which design, seen by whom; how the tools put things |
| `mcp_server.py` `bridge.py` `cli.py` | what the AI's program starts; the way to the running studio; the `studio` command |

`web/` is the page (TypeScript, Three.js). `deploy/` is the systemd unit.

## Rules worth knowing

- Only the session writes a design. Edits made to its files meanwhile are noticed: the files win, and the
  design opens again.
- Everything that touches a session runs in its room's own thread (`Room.run`). Models never change once made,
  so reading them (pictures, exports, measurements) needs no lock. Generators never run there: work that needs one
  stops before it changed anything (`Missing`), the generator runs in a pool of two, and the work starts again.
- What James sees is what lands: he accepts one revision of a proposal, and it is computed again after every change.
- What waits, for James or for an AI to hear his decision, is in the design's `.studio/waiting.json` and survives a
  restart. What can be undone doesn't: it is there for as long as the design is open.
- Any new way for an AI to write goes through `Session.submit`: it decides what may land, and what must wait.
- A tool may never accept a proposal, change `ai_limit`, or act as James.
- Nothing rendered with Mojang's textures goes into Git: the README's pictures use plain colours (`web/dev/plain.py`).

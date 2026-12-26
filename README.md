<img src="assets/icon.svg" width="64" height="64" alt="">

# MonumentCraft Schematic Studio

A 3D workshop for big Minecraft builds that you and an AI make together. In your browser you turn the build around, cut it open and place blocks; the AI builds
with tools of its own, and asks before it does anything big. One button gives you a `.litematic` file, which the [Litematica](https://modrinth.com/mod/litematica) mod shows in your world.

Version 0.1, for Linux and Minecraft: Java Edition 26.1.2. For the AI's part you need a program such as Claude Code. No file it made has been loaded in the game yet.

<img src="assets/page.png" width="870" alt="The studio in a browser: an ocean liner with four funnels, 269 blocks long, seen from the bow. A card above it says: Claude Code suggests: Lower the funnels to 50 m above the keel, 145 blocks added, 425 removed, 240 changed, with the buttons Before, After, Difference, Reject and Accept. On the right, a list of blocks.">

*A sample that comes with it, RMS Olympic at one block per metre, with an AI's suggestion waiting for an answer. In these pictures the blocks have plain colours, because
Minecraft's textures may not be passed on. On your machine they come from your own copy of the game.*

**Not an official Minecraft product. Not approved by or associated with Mojang or Microsoft.**

## What it is good for

- **Builds too big to place by hand:** ships, stations, void bases. For each part the AI writes a small program with sizes you can name, so "lower the funnels to 50 m" changes one number
  and not thousands of blocks.
- **You have the last word.** An AI may make small changes by itself. Any single change over 512 blocks, or to blocks you placed by hand, waits for you: look at Before, After and
  Difference, then accept it, or say no and why. The AI reads your answer before it goes on.
- **Your own blocks stay** where you put them when the part under them is built again.
- **Everything can be taken back.** Each design keeps its own history, and any saved version can return.
- **It stays smooth.** Turning and zooming ran at 60 frames a second with a build of 11 million blocks, on a small PC without a graphics card of its own.

| A railway terminal | A base in the void |
| --- | --- |
| <img src="assets/terminal.png" width="420" alt="A station with two green spires, an arched glass front, a long glass train shed and a row of trees."> | <img src="assets/void-base.png" width="420" alt="An eight-sided platform, 201 blocks wide, with four reactor towers of dark stone, green copper and blue glass."> |

## Start it

You need:

- Linux with systemd, [bubblewrap](https://github.com/containers/bubblewrap) 0.8 or newer, Git, [uv](https://docs.astral.sh/uv/), and [Node](https://nodejs.org) 24 or newer.
  Ubuntu 24.04 and newer need [one more step](app/README.md#ubuntu).
- Minecraft: Java Edition **26.1.2**, started once in its own launcher or in Prism, so that its files are on your computer. (Another launcher? Copy its 26.1.2 client jar to
  `.local/client-26.1.2.jar` in this folder.)

```sh
git clone https://github.com/JamesGH1/monumentcraft-schematic-studio.git
cd monumentcraft-schematic-studio
app/start
```

It fetches the Python and web packages, checks everything, makes four sample builds, and prints a link that lets your browser in. Each link works once; for a new one, or after a
restart of the computer, run `app/start` again.


```
OK    Minecraft's client jar: 26.1.2, SHA-1 matches Mojang's
OK    Sandbox for generators: runs in 1.2 s, and its memory cap holds
OK    Pictures (GPU): draws with the game's textures
…
RMS Olympic: waits for your Accept
Railway terminal: waits for your Accept
Void base: waits for your Accept
Town hall: waits for your Accept
http://127.0.0.1:3790/link?code=…
```

**Then connect your AI.** Any program that speaks [MCP](https://modelcontextprotocol.io) can use the studio's 19 tools. For Claude Code, in the same folder:

```sh
claude mcp add --scope user studio -- "$PWD/app/.venv/bin/python" -I -m studio.mcp_server
```

Accept the sample builds you like, and then say, for instance: *"Make the Olympic in the studio twice as big."* Other programs, and running it as a service: [app/deploy/README.md](app/deploy/README.md).

## How we know it works

- **Every export is read back** and compared with the design, block by block, before you get it. In the tests [Nucleation](https://github.com/Schem-at/Nucleation), an independent program, reads our files too and
  has to find the same.
- **The game itself is the measure for blocks.** All 29,873 block states come from the game's own data. How fences, walls, panes and stairs join is compared with eight small random
  builds that Minecraft itself had joined up.
- **About 660 automatic tests** for the engine and 101 for the page; GitHub runs those that need neither the game nor a sandbox (529 and 101) on every change. Another 31 checks click through the page in a real Firefox.
- **Two rounds of review** by fresh sessions of the same AI model, which had not seen the builders' reasoning and were told to break it. They found 78 things; all were repaired. The worst: an AI could change the program behind a
  suggestion while it waited, and what landed was not what you had seen (1,000 blocks of stone became 27,000 of TNT). Now you accept exactly the picture in front of you, or nothing happens.

<img src="assets/difference.png" width="870" alt="The same suggestion shown as Difference: the ship is grey, the tops of the funnels that would go are red, what would come is green, what would change is violet.">

## Choices

| Question | Chosen | Instead of | Why, and what would change it |
| --- | --- | --- | --- |
| How does the AI build? | It writes a small program per part, with sizes as numbers | Placing blocks one by one | A ship is 80,000 blocks but a few dozen numbers. For small touches it may still place single blocks. |
| Who guards your work? | The studio refuses a big change until you press Accept in your browser | A confirmation code that the AI passes on | A code the AI can read is no check by a person. |
| Who writes the game's files? | Code of our own, checked by that second program | Leaving it to a library | Nucleation, which we tried first, wrote some files wrong and said nothing. We still use it to read our files as a check, and to draw the AI's pictures. If it became reliable, we would drop our own. |
| Who draws the blocks? | A drawing engine of our own on top of [Three.js](https://threejs.org) | The library's ready-made models | Hiding what nobody sees and redrawing after one click needs control over every surface. With small builds only, the library would do. |
| What is saved? | Text files in Git, one folder per design | A database | You can read them, compare them, and go back without this program. |

## What it doesn't do, and what isn't proven

- **Nobody has loaded an export in the game yet.** Two programs agree on what is in the files, but the game has the last word.
- **The guard stops mistakes, not a hostile program.** An AI program that runs under your account could change a design's files, or let itself in, without asking. Many small changes
  in a row also land without a question.
- Minecraft Java 26.1.2 and `.litematic` files only. `.schem`, older versions and blocks from mods are planned.
- It has been used on one Linux machine, in Firefox, and started once on a fresh Ubuntu 24.04. Chrome, Safari and trackpads are untried.
- It is for one person and their AIs. Whoever opens your link can do all that you can.
- What chests hold, the text on signs, and entities are left out when you bring in a file. The studio tells you so.
- Brushes and symmetry for building by hand are next.

## Where things come from

- **Blocks:** the names and properties of the game's blocks, from [mcmeta](https://github.com/misode/mcmeta) (13 December 2026), and answers the game gave to
  [a small program of ours](app/studio/data/BlockFacts.java). No textures, model files or code of the game are in this repo; the sizes of chests, beds, signs and heads follow the game's own.
- **RMS Olympic:** her measurements come from the British inquiry of 1912 and later sources, each with how far we trust it: [docs/olympic-reference.md](docs/olympic-reference.md).
- **The icon** is `box` from [Lucide](https://lucide.dev), under [its own licence](assets/lucide-licence.txt).

How it is built: [app/README.md](app/README.md), and [docs/build-v0.1.md](docs/build-v0.1.md) for the contracts between its parts.

AI agents planned, wrote and reviewed all of this, directed by James, who decides what it should be. Notes in the code speak of him because it was made for him. This is
a cleaned copy of a private repo, so changes arrive in batches. [MIT licence](LICENSE).

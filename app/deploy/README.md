# Running the studio as a service, and connecting an AI

The studio is one program on 127.0.0.1:3790. The first AI tool or `studio` command that needs it starts it, and it
then runs until the machine restarts. As a service, systemd starts it with the machine and keeps it running; no
administrator is needed.

## Install

```sh
cd ~/monumentcraft-schematic-studio/app
uv sync
(cd web && npm ci && npm run build)
mkdir -p ~/schematics ~/.config/systemd/user
systemctl --user stop schematic-studio-3790 2>/dev/null   # one that started by itself
ln -sf "$PWD/deploy/schematic-studio.service" ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now schematic-studio
.venv/bin/studio check
```

The service file names that folder; if yours is another, change its `ExecStart` line first. The studio starts with the
machine as long as your account lingers (`loginctl show-user "$USER" -p Linger` says `yes`).

## From your other computers

Only with [Tailscale](https://tailscale.com), and only for the machines in your own private network. An administrator
types this once:

```sh
sudo tailscale serve --bg --https=8448 http://127.0.0.1:3790
```

Then let each browser in once: `.venv/bin/studio link` prints an address that works one time, for ten minutes.

Two things to know about that. Whoever opens the link can do all that you can, accepting suggestions included, so an AI
never runs `studio link` for itself; the tools tell it so, but nothing can stop a program that runs under your
account. And a browser sends the studio's cookie to every web app at the same host name, whatever the port: put
nothing there that you don't trust.

## The AI's tools

Any program that speaks MCP can start them. For Claude Code, in this repo's `app` folder:

```sh
claude mcp add --scope user studio -- "$PWD/.venv/bin/python" -I -m studio.mcp_server
```

For others, as most of them write it:

```json
{"mcpServers": {"studio": {
  "command": "/path/to/monumentcraft-schematic-studio/app/.venv/bin/python",
  "args": ["-I", "-m", "studio.mcp_server"]
}}}
```

`"--design", "<slug>"` at the end of `args` makes one design the default. In [T3 Code](https://t3.codes), where the studio
grew up, add the server in the settings, or let an agent do it with `t3_mcp_server_update`: one entry serves every
model there, and the page works in its preview pane.

## Every day

| | |
| --- | --- |
| After changing code | `systemctl --user restart schematic-studio` |
| What it says | `journalctl --user -u schematic-studio -e` |
| Is everything in place? | `.venv/bin/studio check` |
| Send every browser away | delete `~/.config/schematic-studio/secret`, restart, make a new link |

A restart saves every open design first, and a suggestion that waits for you goes on waiting. What could be undone
before it can't be any more; the history can bring any version back.

## Remove

```sh
systemctl --user disable --now schematic-studio
rm ~/.config/systemd/user/schematic-studio.service
systemctl --user daemon-reload
rm -r ~/.config/schematic-studio ~/.cache/schematic-studio
```

With Tailscale, an administrator: `sudo tailscale serve --https=8448 off`. The designs in `~/schematics` stay.

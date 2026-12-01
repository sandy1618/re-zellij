# claude-zellij

**Reboot without losing your place.** `claude-zellij` backs up every [Zellij](https://zellij.dev) session together
with the [Claude Code](https://claude.com/claude-code) conversation running in each pane, and rebuilds all of it with
one command: same sessions, same tabs, each pane back on its own conversation.

```console
$ claude-zellij snapshot          # before the reboot
$ claude-zellij restore           # after it
$ zellij attach work
```

## The problem

If you keep many Claude Code conversations open, one per Zellij tab, a reboot is expensive. Zellij can resurrect a
session, but all it knows about a pane is that it ran `claude`. Which of your conversations was in which tab is gone,
and you are left picking through `claude --resume` for every pane.

`claude-zellij` records that missing link. For every pane it finds the Claude process running there and the
conversation that process holds, and saves it next to the Zellij layout.

## What a snapshot looks like

```console
$ claude-zellij snapshot
snapshot taken 2026-03-02 18:41:07

work
  [1] api                    claude --resume 3f9c1b6e-…-a41d0c77e2b9      Rate limiter for the public API     ~/code/shop
  [2] frontend               claude --resume 8d2a70c4-…-5be391f0a6d3      Checkout form validation            ~/code/shop/web
                             shell                                        Pane #2                             ~/code/shop/web
  [3] migrations             claude attach 5c0e9a12                       Backfill order totals               ~/code/shop
  [4] logs                   tail -f app.log  (waits for ENTER)           tail -f app.log                     ~/code/shop

blog
  [1] drafts                 claude --resume b71e44d9-…-0c9f2e6a1d58      Post about terminal multiplexers    ~/writing

saved -> ~/.local/state/claude-zellij/snapshot.json
```

Each line is one pane: its tab, the command that will bring it back, the conversation title, and the folder.

## Install

Needs [uv](https://docs.astral.sh/uv/) (or any Python 3.10+), Zellij and Claude Code. There are no other dependencies.

```bash
uv tool install git+https://github.com/sandy1618/claude-zellij
```

Or from a clone:

```bash
git clone https://github.com/sandy1618/claude-zellij
uv tool install ./claude-zellij
```

Without uv: `pipx install git+https://github.com/sandy1618/claude-zellij`.

## Use

| Command | What it does |
|---|---|
| `claude-zellij snapshot` | Save every Zellij session and the conversation in each pane. |
| `claude-zellij list` | Show the saved snapshot. |
| `claude-zellij restore --dry-run` | Print what a restore would open, and change nothing. |
| `claude-zellij restore` | Rebuild the sessions in the background. |

Options for `restore`:

| Option | Effect |
|---|---|
| `--only NAME` | Restore only this Zellij session. Repeat it for several. |
| `--lazy` | Each Claude pane waits for Enter before it starts, so nothing loads until you look at it. |
| `--pause SECONDS` | Time between two Claude starts (default 3). Many starts at once compete for CPU and network. |
| `--include-exited` | Also rebuild sessions that had already exited when the snapshot was taken. |
| `--name-prefix PREFIX` | Create the sessions as `PREFIX<name>`, next to the live ones. See [Try it safely](#try-it-safely). |

`snapshot` takes `--quiet` (for scheduled runs) and `--force` (overwrite the snapshot even when no Zellij session is
running, which it otherwise refuses, so a snapshot taken right after a reboot cannot wipe the good one).

After a restore the sessions run in the background. Attach from any terminal with `zellij attach <name>`.

## What comes back

| Pane at snapshot time | After restore |
|---|---|
| Claude with a conversation | `claude --resume <id>` in the same folder, with the same flags (`--model`, `--permission-mode`, …). A prompt given on the original command line is never replayed. |
| Claude showing a background job | `claude attach <job>`. If the job has been removed since, the job's conversation is resumed instead. |
| Agent view (`claude agents`) | `claude agents`. |
| Claude that was opened but never used | A new, empty `claude`. |
| Plain shell | A shell in the same folder. |
| Any other program (`vim`, `tail -f`, `ssh`, …) | The same command, suspended: it runs when you press Enter in the pane. |

Also restored: tab names and order, the focused tab, splits (rebuilt from pane positions), floating panes, the tab
and status bars, and swap layouts. Claude panes go through your interactive shell, so they get the same environment as
when you type `claude` yourself, and they drop back to a shell when Claude exits.

Not restored: scrollback, the size of your terminal, and Claude sessions outside Zellij (IDE terminals, the desktop
app). Those are listed in the snapshot with their resume command so you can reopen them by hand.

Restore is safe to run twice. A Zellij session that is already running is left alone, except that conversations not
open anywhere are added to it, one tab each.

## How it works

<!-- diagram: diagrams/README-1-bf81635e04.svg -->
![Snapshot: Zellij pane to claude process to conversation id, saved in snapshot.json. Restore: a generated Zellij layout starts each pane on its conversation.](diagrams/README-1-bf81635e04.svg)

<details><summary>Mermaid source</summary>

```mermaid
flowchart LR
    subgraph S["snapshot"]
        direction TB
        P["Zellij pane"] --> C["claude process in that pane"]
        C --> R["its PID.json record"]
        R --> I["conversation id, or background job"]
        L["Zellij tabs and panes"]
    end
    F[("snapshot.json")]
    subgraph T["restore"]
        direction TB
        K["Zellij layout, generated"] --> Z["new Zellij session"]
        Z --> A["claude --resume ID"]
        Z --> B["claude attach JOB"]
    end
    I --> F
    L --> F
    F --> K
```

</details>

**Snapshot.** Zellij puts `ZELLIJ_SESSION_NAME` and `ZELLIJ_PANE_ID` in the environment of everything it starts, so
each `claude` process says which pane it lives in. Claude Code keeps a small record per running process in
`~/.claude/sessions/<pid>.json` with the id of the conversation it holds. Joining the two gives pane → conversation.
Tabs, pane positions and commands come from `zellij action list-tabs`, `list-panes` and `dump-layout`.

Two details matter in practice:

- A conversation can be handed to a **background job**. The process in the pane then only displays the job
  (`parkedJobId` in its record), so the snapshot follows it to the job rather than saving the stale id.
- Process ids are reused. A record is only trusted when its start time matches the process that has the pid now.

**Restore.** For each session a Zellij layout is generated from the snapshot and the session is created with
`zellij attach --create-background`. If Zellij still holds an exited copy of the session, that copy is deleted first
(its layout is kept inside the snapshot). Claude panes start a few seconds apart.

Zellij is started with a cleaned environment. If you run the restore from inside a Claude Code session, that session's
own variables would otherwise leak into every pane, and a Claude started with them considers itself a child session.

## Keep the snapshot fresh

A snapshot describes one moment. Take one before a planned reboot, or schedule it so an unplanned one is covered too.
`snapshot --quiet` prints nothing, and the last 40 snapshots are kept.

cron, every 10 minutes:

```cron
*/10 * * * * $HOME/.local/bin/claude-zellij snapshot --quiet
```

macOS launchd, saved as `~/Library/LaunchAgents/claude-zellij.snapshot.plist` and loaded with
`launchctl load ~/Library/LaunchAgents/claude-zellij.snapshot.plist` (replace `YOU` with your user name):

```xml
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key><string>claude-zellij.snapshot</string>
    <key>ProgramArguments</key>
    <array>
        <string>/Users/YOU/.local/bin/claude-zellij</string>
        <string>snapshot</string>
        <string>--quiet</string>
    </array>
    <key>StartInterval</key><integer>600</integer>
    <key>EnvironmentVariables</key>
    <dict>
        <key>PATH</key><string>/Users/YOU/.local/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin</string>
    </dict>
</dict>
</plist>
```

## Try it safely

You can rehearse a restore without touching your live sessions and without opening any conversation twice:

```bash
claude-zellij restore --lazy --name-prefix trial_     # builds trial_work, trial_blog, … with every pane waiting
zellij attach trial_work                              # look around; nothing starts until you press Enter in a pane
zellij delete-session --force trial_work              # clean up
```

## Where things are stored

| Path | Content |
|---|---|
| `~/.local/state/claude-zellij/snapshot.json` | The current snapshot. `$XDG_STATE_HOME` is honoured. |
| `~/.local/state/claude-zellij/snapshot.<time>.json` | Earlier snapshots, the newest 40. |
| `~/.local/state/claude-zellij/layouts/` | The Zellij layouts written by the last restore. |

A snapshot contains folder paths, tab names and conversation titles. It never contains the conversations themselves,
and nothing leaves your machine. Treat it as private all the same, and do not commit it anywhere.

`CLAUDE_CONFIG_DIR` is honoured if your Claude Code data is not in `~/.claude`.

## Limits

- It reads files Claude Code does not document (`sessions/<pid>.json`, `jobs/<id>/state.json`). A Claude Code update
  can change them. Developed against Claude Code 2.1 and Zellij 0.45; it needs a Zellij whose `list-panes` and
  `list-tabs` actions support `--json`.
- Developed and used on macOS. Linux is supported in the code (process environments are read from `/proc`) but has
  seen little testing. Reports are welcome.
- Background-job panes come back through `claude attach`, which depends on Claude Code reopening a job that is no
  longer running.
- Zellij session names containing spaces are not matched on macOS.
- Stacked panes are restored one under the other.
- A session that had exited before any snapshot saw it running can only be restored with Zellij's own layout, which
  does not know the conversations.

## Development

```bash
git clone https://github.com/sandy1618/claude-zellij && cd claude-zellij
uv sync
uv run pytest
uv run claude-zellij list
```

The tests cover parsing, the pane → conversation lookup and layout generation. They need neither Zellij nor Claude
Code.

## License

[MIT](LICENSE). This is an independent project, not affiliated with Anthropic or the Zellij contributors.

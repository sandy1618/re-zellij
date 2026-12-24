# Re:Zellij guide

[Back to the quick start](../README.md#quick-start)

## How it works

<!-- diagram: ../diagrams/README-1-bf81635e04.svg -->
![Snapshot: Zellij pane to claude process to conversation id, saved in snapshot.json. Restore: a generated Zellij layout starts each pane on its conversation.](../diagrams/README-1-bf81635e04.svg)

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
`$HOME/.claude/sessions/<pid>.json` with the id of the conversation it holds. Joining the two gives pane → conversation.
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
*/10 * * * * $HOME/.local/bin/re-zellij snapshot --quiet
```

macOS launchd, saved as `$HOME/Library/LaunchAgents/re-zellij.snapshot.plist` and loaded with
`launchctl load $HOME/Library/LaunchAgents/re-zellij.snapshot.plist` (replace `YOU` with your user name):

```xml
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key><string>re-zellij.snapshot</string>
    <key>ProgramArguments</key>
    <array>
        <string>/Users/YOU/.local/bin/re-zellij</string>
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

Choose an unused prefix and replace `work` with a saved session name. This creates a real session.
Detach after inspecting it, then run the cleanup command from another terminal. Check the trial name before deleting it.
If you schedule snapshots, finish the rehearsal before the next run to keep the trial out of your backup.

```bash
re-zellij restore --only work --lazy --name-prefix trial_
zellij attach trial_work                              # Claude waits for Enter
zellij delete-session --force trial_work              # clean up
```

## Where things are stored

| Path | Content |
|---|---|
| `$HOME/.local/state/re-zellij/snapshot.json` | The current snapshot. `$XDG_STATE_HOME` is honoured. |
| `$HOME/.local/state/re-zellij/snapshot.<time>.json` | Earlier snapshots, the newest 40. |
| `$HOME/.local/state/re-zellij/layouts/` | The Zellij layouts written by the last restore. |

Snapshots and generated layouts can expose working directories, commands, arguments, tab names and conversation titles.
Keep them private. A snapshot references Claude Code history by ID. It does not copy the transcript.
If the new snapshot is absent, Re:Zellij checks the legacy `claude-zellij` state directory and keeps using it when a snapshot exists there.

`CLAUDE_CONFIG_DIR` is honoured if your Claude Code data is not in `$HOME/.claude`.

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

<p align="center">
  <img src="assets/banner.svg" width="100%" alt="Re:Zellij — Return by Reboot.">
</p>

<h1 align="center">Re:Zellij</h1>

<p align="center">
  Restore each Claude Code conversation to its original Zellij pane after a reboot.
</p>

<p align="center">
  <a href="#quick-start">Quick start</a> ·
  <a href="#what-comes-back">What comes back</a> ·
  <a href="docs/guide.md#keep-the-snapshot-fresh">Automatic snapshots</a> ·
  <a href="docs/guide.md#how-it-works">How it works</a> ·
  <a href="LICENSE">MIT license</a>
</p>

You had three tabs open. In one, Claude was debugging the API. In another, it was writing tests.
The third was following a log. After a restart, how do you know which conversation belongs in which tab?

Re:Zellij saves the conversation ID alongside each pane’s working directory and layout.
When you restore, it runs `claude --resume` in the right place for each conversation.

## Quick start

You’ll need [Zellij](https://zellij.dev/), [Claude Code](https://claude.com/claude-code) and
[uv](https://docs.astral.sh/uv/). Re:Zellij uses Python 3.10+ with no third-party runtime dependencies.
Developed on macOS with Zellij 0.45 and Claude Code 2.1. Linux support has had limited testing.

```bash
uv tool install git+https://github.com/sandy1618/re-zellij
```

<details>
<summary>Install with pipx, from a clone, or upgrade from claude-zellij</summary>

```bash
pipx install git+https://github.com/sandy1618/re-zellij
```

From the root of a local clone, run `uv tool install --editable .`.

If you installed the old package with uv, run `uv tool uninstall claude-zellij` before installing
Re:Zellij. Update scheduled commands to use `re-zellij`. Your existing snapshot stays in place.

</details>

**Before restarting**, save your work in each application. With your Zellij sessions running, take a snapshot and check the saved pane assignments.

```bash
re-zellij snapshot
re-zellij list
```

Here’s an abbreviated example for a session named `work`.

```text
work
  [1] api      claude --resume 3f9c1b6e-…    Debug the API timeout    shop/api
  [2] tests    claude --resume 8d2a70c4-…    Test retry behavior      shop/tests
  [3] logs     tail -f app.log  (waits for ENTER)                     shop
```

Check for a resume ID or an attachment command next to each conversation you care about.
A pane marked `new: no saved conversation` will open a fresh Claude session.

**After restarting**, preview the plan, restore in the background, then attach. Replace `work` with a name from your snapshot.

```bash
re-zellij restore --dry-run
re-zellij restore
zellij attach work
```

> [!TIP]
> Short on RAM? Use `re-zellij restore --lazy` in place of the regular restore.
> Your tabs come back immediately and each Claude pane waits for Enter before launching.

## What comes back

| Before the reboot | After restore |
| --- | --- |
| Claude Code conversation | Resumes by ID in its working directory. The original prompt is never replayed. |
| Background job | Reattaches with `claude attach`. If the job is gone, Re:Zellij tries the saved conversation ID. |
| Agent view | Reopens `claude agents`. |
| Unused Claude pane | Opens a fresh Claude session. |
| Shell | Opens in the saved directory. |
| Editor, SSH session or other command | Shows the command and waits for Enter to run it again. |

Re:Zellij rebuilds tab order, names, focus, splits, floating panes and bars. Stacked panes become vertical splits.
If a session is already running, restore adds missing conversations in new tabs and skips conversations already open.

> [!IMPORTANT]
> A snapshot saves the layout and references to local Claude history. It cannot recover deleted transcripts,
> unsaved editor buffers, shell state, scrollback or running processes. Claude sessions outside Zellij require manual recovery.
> Keep snapshots and generated layouts private. Commands and arguments can contain sensitive information.

## Choose what to restore

```bash
# Restore two sessions and stagger Claude launches by five seconds
re-zellij restore --only work --only blog --pause 5

# Preview sessions that had already exited as well as those that were running
re-zellij restore --include-exited --dry-run

# Preview a separate copy without starting anything
re-zellij restore --only work --name-prefix trial_ --lazy --dry-run
```

The default delay is three seconds. A restore can replace an exited Zellij session of the same name.
Use the [trial restore guide](docs/guide.md#try-it-safely) to inspect a separate copy before rebooting.

## Keep a recent snapshot

Run `re-zellij snapshot --quiet` on a schedule with [cron or macOS launchd](docs/guide.md#keep-the-snapshot-fresh).
Re:Zellij keeps up to 40 earlier snapshots. If no session is running, it protects your last snapshot
unless you explicitly pass `--force`.

**Missing a conversation?** Check `re-zellij list` first. If the ID is there, verify that Claude Code can
resume it in the original directory with the same Claude configuration. If the ID is missing, check
the [storage locations](docs/guide.md#where-things-are-stored) and [known limits](docs/guide.md#limits).

## Uninstall

For uv tool and pipx installations, run `re-zellij uninstall` and confirm when prompted.
Use `re-zellij uninstall --dry-run` to preview the command or `--yes` to skip confirmation.

This removes the CLI and leaves your snapshots, layouts, Claude history and running Zellij sessions alone.
Remove any cron or launchd jobs you configured separately. If you have an older version, use
`uv tool uninstall re-zellij` or `pipx uninstall re-zellij` directly.

## Contributing

From a clone, run the tests with `uv run python -m pytest`. The suite covers process matching, conversation lookup
and layout generation without launching Zellij or Claude Code.

[Open an issue](https://github.com/sandy1618/re-zellij/issues) with your OS, Zellij version, Claude Code version
and a minimal reproduction. Please redact paths, prompts, identifiers and command arguments.

## License

[MIT](LICENSE). Re:Zellij is an independent project with no affiliation to Anthropic or the Zellij contributors.

<p align="center">
  <img src="assets/icon.svg" width="68" alt="Re:Zellij terminal icon">
</p>

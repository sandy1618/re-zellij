<p align="center">
  <img src="assets/banner.svg" width="100%" alt="Re:Zellij — Return by Reboot.">
</p>

<h1 align="center">Re:Zellij</h1>

<p align="center">
  <strong>Re:store your Zellij sessions.<br>Re:incarnate your Claude Code conversations.</strong>
</p>

<p align="center">
  <a href="https://sandy1618.github.io/re-zellij/">Website</a> ·
  <a href="#demo">Demo</a> ·
  <a href="#quick-start">Quick start</a> ·
  <a href="#zellij-vs-re-zellij">Comparison</a> ·
  <a href="#what-comes-back">What comes back</a> ·
  <a href="docs/guide.md#keep-the-snapshot-fresh">Automatic snapshots</a> ·
  <a href="docs/guide.md#how-it-works">How it works</a> ·
  <a href="LICENSE">MIT license</a>
</p>

Every conversation has a home. The API fix belongs in the left pane, the test rewrite in the right.
After a reboot, Re:Zellij brings each one back where you left it.

Take a snapshot before you restart. Then run `re-zellij restore` to rebuild your tabs and splits
and resume each saved conversation in its original pane and working directory.

## Demo

<p align="center">
  <a href="https://raw.githubusercontent.com/sandy1618/re-zellij/main/assets/demo.mp4">
    <img src="assets/demo.gif" width="500" alt="Re:Zellij demo showing snapshot, restore, and reattaching to two Claude Code panes after a reboot">
  </a>
  <br>
  <a href="https://raw.githubusercontent.com/sandy1618/re-zellij/main/assets/demo.mp4">▶ Watch with sound (22 seconds, MP4)</a>
</p>

## Quick start

**macOS and Linux** · Run this in Bash or Zsh to install Re:Zellij for your user account.

```bash
bash <(curl -fsSL https://raw.githubusercontent.com/sandy1618/re-zellij/main/install.sh)
```

The [installer](install.sh) uses the Zellij on your PATH. If it’s missing, the installer downloads
[Zellij 0.46.2](https://github.com/zellij-org/zellij/releases/tag/v0.46.2) for Apple Silicon, Intel Mac,
Linux x86-64 or Linux ARM64 and verifies its SHA-256 checksum. It installs [uv](https://docs.astral.sh/uv/)
if needed. Follow any PATH instructions it prints.

Install [Claude Code](https://claude.com/claude-code) separately to resume conversations.
New to Zellij? Run `zellij` to start a session, then run `claude` inside a pane.

<details>
<summary>Install with Homebrew</summary>

```bash
brew tap sandy1618/re-zellij https://github.com/sandy1618/re-zellij.git
brew install sandy1618/re-zellij/re-zellij
```

Homebrew manages Zellij and Python. If Homebrew asks for trust, review the
[formula](Formula/re-zellij.rb) first. To trust only this formula, run
`brew trust --formula sandy1618/re-zellij/re-zellij` and retry the install.

</details>

<details>
<summary>Install from a clone, with uv, or with pipx</summary>

From the root of a clone, run `bash install.sh --local` to include Zellij if needed.

If you already have [Zellij](https://zellij.dev/documentation/installation), choose one of these Python installation methods.
Direct uv and pipx installs only install Re:Zellij. Python 3.10+ is required.

```bash
uv tool install git+https://github.com/sandy1618/re-zellij
# or
pipx install git+https://github.com/sandy1618/re-zellij
```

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

## Zellij vs Re:Zellij

Imagine two panes in the same folder, both launched with `claude`. One conversation is about an API timeout,
the other about retry tests. **Re:Zellij records which conversation belongs in each pane** while both are running.

[Zellij’s built-in session resurrection](https://zellij.dev/documentation/session-resurrection) can already
resume a specific chat when a program supplies its ID through
[`set-resurrect-command`](https://github.com/zellij-org/zellij/pull/5769).
Re:Zellij discovers those IDs from local Claude Code records and generates the resume commands at restore time.

| Task | Zellij 0.46.2 | Re:Zellij |
| --- | --- | --- |
| Restore the workspace | Restores cached tabs, panes and commands | Rebuilds tabs, panes and working directories from a snapshot |
| Resume a Claude conversation | Can replay `claude --resume <id>` if detected or registered | Matches each pane to its conversation ID automatically when available |
| Reconnect to a Claude background job | Can replay a known attach command | Follows the job record and tries the saved conversation if the job is gone |
| Restore into a running session | Attaches to the existing session | Adds missing chats in new tabs and skips chats already open |
| Control startup | Waits for Enter by default | Staggers Claude launches with `--pause` or waits for Enter with `--lazy` |
| Keep earlier snapshots | Caches session state for resurrection | Keeps up to 40 previous snapshots |
| Recover terminal scrollback | Optional through configuration | Does not save scrollback |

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

For Homebrew, run `brew uninstall re-zellij`. For the install script, uv or pipx, run `re-zellij uninstall` and confirm when prompted.
Use `re-zellij uninstall --dry-run` to preview the command or `--yes` to skip confirmation.

The script’s uninstall command keeps Zellij and uv installed. Uninstalling Re:Zellij leaves your snapshots, layouts, Claude history and running Zellij sessions alone.
Remove any cron or launchd jobs you configured separately.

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

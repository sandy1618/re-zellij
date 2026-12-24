"""Back up Zellij sessions together with the Claude Code conversation in each pane, and rebuild them after a reboot.

    re-zellij snapshot            # before the reboot: save every zellij session, its tabs and the conversation per pane
    re-zellij uninstall          # remove the CLI and keep snapshots
    re-zellij list                # show the saved snapshot
    re-zellij restore --dry-run   # after the reboot: print what would be opened
    re-zellij restore             # rebuild every zellij session in the background, each pane on its conversation
    re-zellij restore --only work # just one zellij session (repeatable)
    re-zellij restore --lazy      # panes wait for ENTER before they start claude

Snapshot ($XDG_STATE_HOME or ~/.local/state, then re-zellij/snapshot.json; older ones kept as
snapshot.<time>.json):
  - every running zellij session: tabs in order with their names, panes with folder, command, position and focus,
    zellij's own layout dump and swap layouts;
  - for each pane, the Claude conversation it shows. The pane's claude process is found through ZELLIJ_SESSION_NAME /
    ZELLIJ_PANE_ID in its environment and its conversation through ~/.claude/sessions/<pid>.json. A conversation that
    was handed to a background job (parkedJobId there) is followed to the job, and `claude attach <job>` /
    `claude agents` panes are kept as they are;
  - zellij sessions that have exited: zellij's saved layout, plus the conversations they held in the last snapshot
    that saw them running;
  - claude processes outside zellij (IDE terminals, the desktop app) are listed for reference only.

Restore: a zellij session that is not running is created in the background from a layout built out of the snapshot
(same tab names and order; a stale "EXITED" copy kept by zellij is deleted first, its layout is in the snapshot).
Each Claude pane runs `claude --resume <id>` (or `claude attach <job>`) in its folder, started a few seconds apart,
and drops to a shell when claude exits. In a zellij session that is already running, only the conversations that are
not open anywhere are added, one tab each, so restore can be run twice safely. Attach with `zellij attach <name>`.
"""

import argparse
import calendar
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import time
from pathlib import Path

from . import __version__

HOME = Path.home()
CLAUDE_DIR = Path(os.environ.get("CLAUDE_CONFIG_DIR") or HOME / ".claude")
SESSIONS = CLAUDE_DIR / "sessions"  # one <pid>.json per running claude: its conversation id, folder, kind
PROJECTS = CLAUDE_DIR / "projects"  # the transcripts, <project>/<conversation id>.jsonl
JOBS = CLAUDE_DIR / "jobs"  # background jobs, <job id>/state.json
# where zellij keeps the layout of each session for resurrection (macOS, then Linux)
ZELLIJ_CACHES = [HOME / "Library" / "Caches" / "org.Zellij-Contributors.Zellij",
                 Path(os.environ.get("XDG_CACHE_HOME") or HOME / ".cache") / "zellij"]
STATE_HOME = Path(os.environ.get("XDG_STATE_HOME") or HOME / ".local" / "state")
STATE = STATE_HOME / "re-zellij"
legacy_state = STATE_HOME / "claude-zellij"
if not (STATE / "snapshot.json").exists() and (legacy_state / "snapshot.json").is_file():
    STATE = legacy_state
SNAPSHOT = STATE / "snapshot.json"
LAYOUTS = STATE / "layouts"
KEEP_SNAPSHOTS = 40
ZELLIJ = shutil.which("zellij") or "zellij"
SHELLS = {"zsh", "bash", "fish", "sh", "nu"}
BAR_PLUGINS = {"zellij:tab-bar", "zellij:status-bar", "zellij:compact-bar"}
DEFAULT_BARS = [{"location": "zellij:tab-bar", "rows": 1, "where": "top"},
                {"location": "zellij:status-bar", "rows": 1, "where": "bottom"}]
# flags that pick the conversation: replaced by --resume <id>
RESUME_FLAGS = {"--resume", "-r", "--continue", "-c", "--session-id", "--fork-session"}
# flags that take a value; a bare word that follows no such flag is a prompt and is never replayed
VALUE_FLAGS = {"--resume", "-r", "--session-id", "--model", "--effort", "--permission-mode", "--add-dir", "--agent",
               "--settings", "--mcp-config", "--plugin-dir", "--append-system-prompt", "--system-prompt",
               "--allowedTools", "--allowed-tools", "--disallowedTools", "--disallowed-tools", "--setting-sources"}
UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")


def sh(*cmd: str, timeout: float = 30) -> str:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout).stdout
    except (subprocess.TimeoutExpired, OSError):
        return ""


# ---------------------------------------------------------------- zellij

def zellij_sessions() -> dict[str, bool]:
    """name -> True when the session has exited (zellij keeps it to resurrect)."""
    out = {}
    for line in sh(ZELLIJ, "list-sessions", "--no-formatting").splitlines():
        if " [Created" not in line:
            continue
        out[line.split(" [Created", 1)[0].strip()] = "EXITED" in line
    return out


def zj_json(session: str, *action: str):
    raw = sh(ZELLIJ, "--session", session, "action", *action, "--all", "--json", timeout=20)
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return None


def saved_layout(session: str) -> str | None:
    """The layout zellij itself keeps for resurrecting the session."""
    for cache in ZELLIJ_CACHES:
        for f in cache.glob(f"*/session_info/{session}/session-layout.kdl"):
            return f.read_text(errors="replace")
    return None


def swap_layouts(dump: str) -> str:
    """The swap_*_layout blocks of a `dump-layout`, verbatim."""
    lines = dump.splitlines()
    start = next((i for i, l in enumerate(lines) if re.match(r"^ {4}swap_(tiled|floating)_layout\b", l)), None)
    if start is None:
        return ""
    end = max(i for i, l in enumerate(lines) if l.strip())  # the closing brace of `layout {`
    return "\n".join(lines[start:end])


# ---------------------------------------------------------------- claude processes and transcripts

def claude_procs() -> list[dict]:
    out = []
    for line in sh("ps", "-Ao", "pid=,lstart=,args=").splitlines():
        parts = line.split(None, 6)
        if len(parts) < 7 or not re.search(r"(?:^|/)claude(?:\s|$)", parts[6]):
            continue  # also matches the desktop app's claude, whose path has spaces
        try:
            started = time.mktime(time.strptime(" ".join(parts[1:6]), "%a %b %d %H:%M:%S %Y"))
        except ValueError:
            started = 0.0
        try:
            args = shlex.split(parts[6])
        except ValueError:
            args = parts[6].split()
        out.append({"pid": int(parts[0]), "started": started, "args": args})
    return out


def env_of(pid: int) -> dict[str, str]:
    """ZELLIJ_SESSION_NAME and ZELLIJ_PANE_ID from the environment of one of the user's own processes."""
    keys = ("ZELLIJ_SESSION_NAME", "ZELLIJ_PANE_ID")
    environ = Path(f"/proc/{pid}/environ")
    if environ.exists():  # Linux
        try:
            items = environ.read_bytes().decode(errors="replace").split("\0")
        except OSError:
            return {}
        return {k: v for k, _, v in (item.partition("=") for item in items) if k in keys}
    raw = sh("ps", "eww", "-o", "command=", "-p", str(pid))  # macOS: the environment follows the command line
    return {k: m.group(1) for k in keys if (m := re.search(rf"(?:^|\s){k}=(\S+)", raw))}


def registry(proc: dict) -> dict:
    """~/.claude/sessions/<pid>.json, ignored when it belongs to an earlier process with the same pid."""
    path = SESSIONS / f"{proc['pid']}.json"
    try:
        info = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError):
        return {}
    if info.get("procStart") and proc["started"]:
        try:
            utc = calendar.timegm(time.strptime(info["procStart"], "%a %b %d %H:%M:%S %Y"))
            if abs(utc - proc["started"]) > 120:
                return {}
        except ValueError:
            pass
    return info


def own_flags(args: list[str]) -> list[str]:
    """The process's own flags, without the ones that choose the conversation and without any prompt text."""
    out, i = [], 1
    while i < len(args):
        a = args[i]
        name = a.split("=", 1)[0]
        takes_value = name in VALUE_FLAGS and "=" not in a
        value = args[i + 1] if takes_value and i + 1 < len(args) and not args[i + 1].startswith("-") else None
        if a.startswith("-") and name not in RESUME_FLAGS:
            out.append(a)
            if value is not None:
                out.append(value)
        i += 2 if value is not None else 1
    return out


def transcript(session_id: str | None) -> Path | None:
    if not session_id:
        return None
    return next(iter(PROJECTS.glob(f"*/{session_id}.jsonl")), None)


_scans: dict[Path, dict] = {}


def scan(path: Path) -> dict:
    """One pass over a transcript: has it a conversation, and its titles."""
    if path in _scans:
        return _scans[path]
    res = {"has_user": False, "titles": []}
    titles = {}
    try:
        with path.open("rb") as f:
            for line in f:
                if not res["has_user"] and b'"type":"user"' in line[:400]:
                    res["has_user"] = True
                if len(line) > 2000:
                    continue
                for kind, key in ((b'"type":"ai-title"', "aiTitle"), (b'"type":"custom-title"', "customTitle"),
                                  (b'"type":"agent-name"', "agentName")):
                    if kind in line:
                        try:
                            val = json.loads(line).get(key)
                        except json.JSONDecodeError:
                            val = None
                        if val:
                            titles[key] = val
    except OSError:
        pass
    res["titles"] = list(dict.fromkeys(titles.values()))
    _scans[path] = res
    return res


def clean_title(title: str | None) -> str:
    """A pane title without the status glyph claude puts in front ("✳ Foo" -> "Foo")."""
    return re.sub(r"^[\W_]+", "", title or "").strip()


def jobs() -> dict[str, dict]:
    out = {}
    for f in JOBS.glob("*/state.json"):
        try:
            st = json.loads(f.read_text())
        except (OSError, json.JSONDecodeError):
            continue
        out[f.parent.name] = {"name": st.get("name"), "session_id": st.get("resumeSessionId") or st.get("sessionId"),
                              "cwd": st.get("cwd"), "state": st.get("state")}
    return out


def job_by_title(title: str, all_jobs: dict[str, dict]) -> str | None:
    hits = [j for j, st in all_jobs.items() if title and clean_title(st["name"]) == title]
    return hits[0] if len(hits) == 1 else None


def resolve(info: dict, pane_title: str, all_jobs: dict[str, dict]) -> dict:
    """The conversation a claude pane shows now.

    Normally the id in the registry. When the process has handed its conversation to a background job (parkedJobId)
    the pane shows that job: the one its title names, else the parked one. A "continued-in" record in the transcript
    is not followed: it stays there after the conversation is resumed in the foreground again.
    """
    sid, how, note = info.get("sessionId"), "registry", None
    parked = info.get("parkedJobId")
    if parked:
        job = job_by_title(pane_title, all_jobs) or (parked if parked in all_jobs else None)
        if job:
            sid, how = all_jobs[job]["session_id"], "pane title" if job != parked else "parked job"
        else:
            note = f"its background job {parked} no longer exists: resumes the conversation it started from"
    path = transcript(sid)
    info_scan = scan(path) if path else {"has_user": False, "titles": []}
    job = sid[:8] if sid and sid[:8] in all_jobs else None
    return {"session_id": sid, "job": job, "registry_session_id": info.get("sessionId"), "resolved_by": how,
            "name": info.get("name"), "titles": info_scan["titles"], "has_conversation": info_scan["has_user"],
            "transcript": str(path) if path else None, **({"note": note} if note else {})}


# ---------------------------------------------------------------- snapshot

def collect() -> dict:
    all_jobs = jobs()
    by_pane: dict[tuple[str, int], dict] = {}
    views: dict[tuple[str, int], list[str]] = {}  # panes running `claude agents` / `claude attach <job>`
    outside = []
    for proc in claude_procs():
        info = registry(proc)
        if len(proc["args"]) > 1 and proc["args"][1] in ("agents", "attach"):
            env = env_of(proc["pid"])
            if env.get("ZELLIJ_SESSION_NAME") and env.get("ZELLIJ_PANE_ID", "").isdigit():
                views[(env["ZELLIJ_SESSION_NAME"], int(env["ZELLIJ_PANE_ID"]))] = proc["args"]
            continue
        if info.get("kind") != "interactive":
            continue  # daemon and background workers
        env = env_of(proc["pid"])
        zs, pane = env.get("ZELLIJ_SESSION_NAME"), env.get("ZELLIJ_PANE_ID")
        if zs and pane and pane.isdigit():
            key = (zs, int(pane))
            if key not in by_pane or by_pane[key]["proc"]["started"] < proc["started"]:
                by_pane[key] = {"proc": proc, "info": info}
        else:
            outside.append({"pid": proc["pid"], "entrypoint": info.get("entrypoint"), "cwd": info.get("cwd"),
                            "session_id": info.get("sessionId"), "name": info.get("name")})

    sessions = []
    for name, exited in zellij_sessions().items():
        entry = {"name": name, "state": "exited" if exited else "running", "saved_layout_kdl": saved_layout(name)}
        if exited:
            sessions.append(entry)
            continue
        panes, tabs_info = zj_json(name, "list-panes"), zj_json(name, "list-tabs")
        if panes is None:
            entry["state"], entry["note"] = "unreachable", "zellij did not answer list-panes"
            sessions.append(entry)
            continue
        dump = sh(ZELLIJ, "--session", name, "action", "dump-layout", timeout=20)
        bars = []
        first_tab = min((p["tab_position"] for p in panes), default=0)
        terms = [p for p in panes if not p["is_plugin"] and not p["is_floating"] and p["tab_position"] == first_tab]
        top = min((p["pane_y"] for p in terms), default=0)
        for p in sorted(panes, key=lambda p: p["pane_y"]):
            if (p["is_plugin"] and p["tab_position"] == first_tab and p.get("plugin_url") in BAR_PLUGINS
                    and not p["is_suppressed"] and not p["is_floating"]):
                bars.append({"location": p["plugin_url"], "rows": p["pane_rows"],
                             "where": "top" if p["pane_y"] < top else "bottom"})
        tabs: dict[int, dict] = {}
        for t in tabs_info or []:
            tabs[t["position"]] = {"position": t["position"], "name": t["name"], "active": t.get("active", False),
                                   "floating_visible": t.get("are_floating_panes_visible", False), "panes": []}
        for p in panes:
            if p["is_plugin"]:
                continue
            tab = tabs.setdefault(p["tab_position"], {"position": p["tab_position"], "name": p["tab_name"],
                                                      "active": False, "floating_visible": False, "panes": []})
            cmdline = p.get("pane_command") or p.get("terminal_command") or ""
            try:
                argv = shlex.split(cmdline)
            except ValueError:
                argv = cmdline.split()
            title = clean_title(p.get("title"))
            pane = {"id": p["id"], "title": title, "cwd": p.get("pane_cwd"), "argv": argv,
                    "floating": p["is_floating"], "focused": p["is_focused"], "suppressed": p["is_suppressed"],
                    "geom": {"x": p["pane_x"], "y": p["pane_y"], "cols": p["pane_columns"], "rows": p["pane_rows"]}}
            if (name, p["id"]) in views and not (argv and os.path.basename(argv[0]) == "claude"):
                argv = pane["argv"] = views[(name, p["id"])]
            is_claude = bool(argv) and os.path.basename(argv[0]) == "claude"
            sub = argv[1] if len(argv) > 1 else ""
            found = by_pane.get((name, p["id"]))
            if is_claude and sub in ("agents", "attach"):
                job = None
                if sub == "attach" and len(argv) > 2:
                    job = argv[2] if argv[2] in all_jobs else next((j for j in all_jobs if j.startswith(argv[2])), None)
                job = job or job_by_title(title, all_jobs)  # an agent view that has one job open shows its name
                pane["kind"] = "attach" if job else "agents"
                pane["claude"] = {"job": job, "session_id": all_jobs[job]["session_id"] if job else None,
                                  "name": all_jobs[job]["name"] if job else None, "flags": []}
                pane["cwd"] = pane["cwd"] or (all_jobs[job]["cwd"] if job else None)
            elif found:
                pane["kind"] = "claude"
                pane["claude"] = {**resolve(found["info"], title, all_jobs), "pid": found["proc"]["pid"],
                                  "flags": own_flags(found["proc"]["args"])}
                pane["cwd"] = found["info"].get("cwd") or pane["cwd"]
            elif p.get("is_held"):
                pane["kind"] = "held"  # a command pane waiting for ENTER (or exited): kept suspended
            elif not argv or os.path.basename(argv[0]).lstrip("-") in SHELLS:
                pane["kind"] = "shell"
            else:
                pane["kind"] = "command"  # some other program: restored suspended, runs on ENTER
            tab["panes"].append(pane)
        entry.update({"bars": bars or DEFAULT_BARS, "tabs": [tabs[k] for k in sorted(tabs)],
                      "swap_layouts_kdl": swap_layouts(dump), "dump_layout_kdl": dump})
        sessions.append(entry)
    return {"version": 2, "taken": time.strftime("%Y-%m-%d %H:%M:%S"), "zellij_sessions": sessions,
            "outside_zellij": outside}


def carry_forward(snap: dict, prev: dict | None) -> None:
    """For a zellij session that has exited, keep the conversations from the last snapshot that saw it running."""
    if not prev:
        return
    for s in snap["zellij_sessions"]:
        if s["state"] == "running":
            continue
        if prev.get("version") == 2:
            old = next((o for o in prev["zellij_sessions"] if o["name"] == s["name"]), None)
            if old and old["state"] == "running":
                s["last_running"] = {"seen": prev["taken"], "bars": old.get("bars"), "tabs": old["tabs"]}
            elif old and old.get("last_running"):
                s["last_running"] = old["last_running"]
        else:  # the first format: a flat list of conversations
            rows = [e for e in prev.get("restore", []) if e.get("zellij_session") == s["name"]]
            if rows:
                s["last_running"] = {"seen": prev.get("taken"), "bars": None, "tabs": [
                    {"position": i, "name": e.get("name") or e["session_id"][:8], "active": i == 0,
                     "floating_visible": False,
                     "panes": [{"id": e.get("pane"), "title": "", "cwd": e.get("cwd"), "argv": ["claude"],
                                "floating": False, "focused": True, "suppressed": False, "geom": None, "kind": "claude",
                                "claude": {"session_id": e["session_id"], "job": None, "name": e.get("name"),
                                           "flags": e.get("flags", []), "resolved_by": "first-format snapshot"}}]}
                    for i, e in enumerate(rows)]}


def snapshot(args) -> None:
    snap = collect()
    running = [s for s in snap["zellij_sessions"] if s["state"] == "running"]
    if not running and not args.force:
        sys.exit("no running zellij session: the existing snapshot is kept (use --force to overwrite it)")
    prev = None
    if SNAPSHOT.exists():
        try:
            prev = json.loads(SNAPSHOT.read_text())
        except json.JSONDecodeError:
            prev = None
    carry_forward(snap, prev)
    STATE.mkdir(parents=True, exist_ok=True)
    if SNAPSHOT.exists():
        shutil.copy2(SNAPSHOT, STATE / f"snapshot.{time.strftime('%Y%m%d-%H%M%S')}.json")
        for old in sorted(STATE.glob("snapshot.*.json"))[:-KEEP_SNAPSHOTS]:
            old.unlink()
    tmp = SNAPSHOT.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(snap, indent=1, ensure_ascii=False))
    tmp.replace(SNAPSHOT)
    if not args.quiet:
        show(snap)
        print(f"\nsaved -> {SNAPSHOT}")


# ---------------------------------------------------------------- list

def run_for(pane: dict) -> list[str] | None:
    """The command a restored pane runs, decided against what exists now; None for a plain shell."""
    kind, c = pane["kind"], pane.get("claude") or {}
    if kind in ("claude", "attach", "agents"):
        if c.get("job") and (JOBS / c["job"] / "state.json").exists():
            return ["claude", "attach", c["job"]]
        path = transcript(c.get("session_id"))
        if path and scan(path)["has_user"]:
            return ["claude", "--resume", c["session_id"], *c.get("flags", [])]
        if kind == "agents":
            return pane["argv"]
        return ["claude", *c.get("flags", [])]  # opened but never used: nothing to resume
    if kind in ("held", "command"):
        return pane["argv"] or None
    return None


def describe(pane: dict) -> str:
    run = run_for(pane)
    c = pane.get("claude") or {}
    label = pane.get("title") or ""
    if not label or label.startswith(("claude", "Pane #")) or label == "Claude Code":
        label = (c.get("titles") or [None])[-1] or c.get("name") or label
    if pane["kind"] in ("held", "command"):
        what = f"{shlex.join(run or [])}  (waits for ENTER)"
    elif run is None:
        what = "shell"
    else:
        what = shlex.join(run)
        if pane["kind"] == "claude" and run[:2] != ["claude", "--resume"] and run[:2] != ["claude", "attach"]:
            what += "  (new: no saved conversation)"
    note = f"  !! {c['note']}" if c.get("note") else ""
    floating = " (floating)" if pane.get("floating") else ""
    return f"{what:62} {label[:44]:44} {pane.get('cwd') or ''}{floating}{note}"


def show(snap: dict) -> None:
    print(f"snapshot taken {snap['taken']}")
    for s in snap["zellij_sessions"]:
        if s["state"] != "running":
            continue
        print(f"\n{s['name']}")
        for t in s["tabs"]:
            for i, p in enumerate(t["panes"]):
                tab = f"[{t['position'] + 1}] {t['name']}" if i == 0 else ""
                print(f"  {tab[:30]:30} {describe(p)}")
    rest = [s for s in snap["zellij_sessions"] if s["state"] != "running"]
    if rest:
        print("\nnot running at snapshot time (zellij's own layout is saved; restore them with --include-exited):")
    for s in rest:
        last = s.get("last_running")
        print(f"  {s['name']}  ({s['state']})" + (f"  conversations last seen {last['seen']}:" if last else ""))
        for t in (last or {}).get("tabs", []):
            for p in t["panes"]:
                if p["kind"] != "shell":
                    print(f"    {t['name'][:24]:24} {describe(p)}")
    cli = [o for o in snap["outside_zellij"] if o.get("entrypoint") == "cli"]
    other = len(snap["outside_zellij"]) - len(cli)
    if snap["outside_zellij"]:
        print(f"\noutside zellij, not restored ({other} more in the desktop app):")
    for o in cli:
        print(f"  claude --resume {o['session_id']}   {o.get('name') or ''}  ({o.get('cwd')})")


def load() -> dict:
    if not SNAPSHOT.exists():
        sys.exit(f"no snapshot at {SNAPSHOT}: run `re-zellij snapshot` first")
    snap = json.loads(SNAPSHOT.read_text())
    if snap.get("version") != 2:
        sys.exit(f"{SNAPSHOT} is in the old format: run `re-zellij snapshot` again (the old file is kept)")
    return snap


def list_(_args) -> None:
    show(load())


# ---------------------------------------------------------------- restore

def kdl(s: str) -> str:
    return json.dumps(s, ensure_ascii=False)  # a JSON string without \u escapes is a valid KDL string


class Stagger:
    """Start times for the claude panes: many starts at once compete for CPU and the network."""

    def __init__(self, pause: float):
        self.pause, self.n = pause, 0

    def next(self) -> str:
        delay = self.n * self.pause
        self.n += 1
        return f"sleep {delay:g}; " if delay else ""


def pane_kdl(pane: dict, pad: str, stagger: Stagger, lazy: bool, size: str | None = None) -> list[str]:
    """One `pane` node. Multi-line: zellij rejects the one-line form."""
    shell = os.environ.get("SHELL", "/bin/zsh")
    run = run_for(pane)
    attrs = (f" size={kdl(size)}" if size else "") + (" focus=true" if pane.get("focused") else "")
    if pane.get("cwd"):
        attrs += f" cwd={kdl(pane['cwd'])}"
    body = []
    if pane["kind"] in ("claude", "attach", "agents") and run:
        # through an interactive shell so claude gets the same environment as when typed; back to a shell on exit
        delay = "" if lazy else stagger.next()
        attrs += f" command={kdl(shell)}"
        body.append(f'args "-ic" {kdl(delay + shlex.join(run) + "; exec " + shell)}')
        if lazy:
            body.append("start_suspended true")
    elif run:
        attrs += f" command={kdl(run[0])}"
        if run[1:]:
            body.append("args " + " ".join(kdl(a) for a in run[1:]))
        body.append("start_suspended true")
    if pane.get("floating") and pane.get("geom"):
        g = pane["geom"]
        body += [f"x {g['x']}", f"y {g['y']}", f"width {g['cols']}", f"height {g['rows']}"]
    if not body:
        return [f"{pad}pane{attrs}"]
    return [f"{pad}pane{attrs} {{", *(f"{pad}    {b}" for b in body), f"{pad}}}"]


def tiled_kdl(panes: list[dict], pad: str, stagger: Stagger, lazy: bool, size: str | None = None) -> list[str]:
    """The tiled panes of a tab as nested splits, rebuilt from their positions."""
    if len(panes) == 1:
        return pane_kdl(panes[0], pad, stagger, lazy, size)
    if all(p.get("geom") for p in panes):
        for pos, ext, direction in (("x", "cols", "vertical"), ("y", "rows", "horizontal")):
            ordered = sorted(panes, key=lambda p: p["geom"][pos])
            groups, end = [[ordered[0]]], ordered[0]["geom"][pos] + ordered[0]["geom"][ext]
            for p in ordered[1:]:
                if p["geom"][pos] >= end:
                    groups.append([p])
                else:
                    groups[-1].append(p)
                end = max(end, p["geom"][pos] + p["geom"][ext])
            if len(groups) > 1:
                spans = [max(p["geom"][pos] + p["geom"][ext] for p in g) - min(p["geom"][pos] for p in g) for g in groups]
                out = [f"{pad}pane split_direction={kdl(direction)}" + (f" size={kdl(size)}" if size else "") + " {"]
                for i, g in enumerate(groups):
                    share = f"{round(100 * spans[i] / sum(spans))}%" if i < len(groups) - 1 else None
                    out += tiled_kdl(g, pad + "    ", stagger, lazy, share)
                return out + [f"{pad}}}"]
    out = []  # overlapping (stacked) panes or no positions: one under the other
    for p in panes:
        out += pane_kdl(p, pad, stagger, lazy)
    return out


def layout_kdl(tabs: list[dict], bars: list[dict] | None, swap: str, stagger: Stagger, lazy: bool) -> str:
    out = ["layout {", "    default_tab_template {"]
    bars = bars or DEFAULT_BARS
    for where in ("top", "children", "bottom"):
        if where == "children":
            out.append("        children")
            continue
        for b in (b for b in bars if b["where"] == where):
            out += [f"        pane size={b['rows']} borderless=true {{", f"            plugin location={kdl(b['location'])}",
                    "        }"]
    out.append("    }")
    # with several clients attached, several tabs are active; a layout may focus one
    focused_tab = next((t["position"] for t in tabs if t.get("active")), None)
    for t in tabs:
        panes = [p for p in t["panes"] if not p.get("suppressed")]
        tiled = [p for p in panes if not p.get("floating")]
        floating = [p for p in panes if p.get("floating")]
        attrs = f" name={kdl(t['name'])}" + (" focus=true" if t["position"] == focused_tab else "")
        if floating and not t.get("floating_visible"):
            attrs += " hide_floating_panes=true"
        out.append(f"    tab{attrs} {{")
        out += tiled_kdl(tiled, "        ", stagger, lazy) if tiled else ["        pane"]
        if floating:
            out.append("        floating_panes {")
            for p in floating:
                out += pane_kdl(p, "            ", stagger, lazy)
            out.append("        }")
        out.append("    }")
    if swap:
        out.append(swap)
    return "\n".join(out + ["}"]) + "\n"


def server_env() -> dict[str, str]:
    """The environment for a new zellij server, which every pane inherits.

    When restore is run by a Claude Code session (or through `uv run`), that session's own variables must not leak:
    a claude started with them takes itself for a child session and is not registered in ~/.claude/sessions, so the
    next snapshot could not see it. Settings exported in the shell profile come back through the interactive shell.
    """
    drop = {"CLAUDECODE", "CLAUDE_PID", "CLAUDE_EFFORT", "CLAUDE_PLUGIN_DATA", "AI_AGENT", "UV"}
    if "CLAUDECODE" in os.environ:
        drop |= {"GIT_EDITOR", "COREPACK_ENABLE_AUTO_PIN", "NoDefaultCurrentDirectoryInExePath"}
    prefixes = ("CLAUDE_CODE_", "CODEX_COMPANION_", "ZELLIJ", "UV_RUN_")
    env = {k: v for k, v in os.environ.items() if k not in drop and not k.startswith(prefixes)}
    # Keep restores in the same socket namespace as the session lookup.
    if "ZELLIJ_SOCKET_DIR" in os.environ:
        env["ZELLIJ_SOCKET_DIR"] = os.environ["ZELLIJ_SOCKET_DIR"]
    # `uv run` puts its own python first on PATH (and may set VIRTUAL_ENV): not part of the user's shell
    own = {os.path.dirname(sys.executable), os.path.join(sys.prefix, "bin"), os.path.join(sys.base_prefix, "bin")}
    env["PATH"] = os.pathsep.join(d for d in env.get("PATH", "").split(os.pathsep) if d and d not in own)
    if env.get("VIRTUAL_ENV") in (sys.prefix, sys.base_prefix):
        del env["VIRTUAL_ENV"]
    return env


def open_now() -> set[str]:
    """Conversations and jobs that some terminal already shows."""
    ids = set()
    for s in collect()["zellij_sessions"]:
        for t in s.get("tabs", []):
            for p in t["panes"]:
                c = p.get("claude") or {}
                ids.update(x for x in (c.get("session_id"), c.get("job")) if x)
    for proc in claude_procs():
        info = registry(proc)
        if info.get("kind") == "interactive" and info.get("sessionId"):
            ids.add(info["sessionId"])
    return ids


def restore(args) -> None:
    snap = load()
    now = zellij_sessions()
    stagger = Stagger(args.pause)
    todo = []
    for s in snap["zellij_sessions"]:
        if args.only and s["name"] not in args.only:
            continue
        if s["state"] == "running":
            todo.append((s, s["tabs"], s.get("bars"), s.get("swap_layouts_kdl", "")))
        elif args.include_exited:
            last = s.get("last_running")
            todo.append((s, last["tabs"] if last else None, (last or {}).get("bars"), ""))
    if not todo:
        sys.exit("nothing to restore" + (f" for {', '.join(args.only)}" if args.only else ""))
    already = None
    created = []
    for s, tabs, bars, swap in todo:
        name = args.name_prefix + s["name"]
        if name in now and not now[name]:
            # the zellij session is running: add only the conversations nobody has open
            already = open_now() if already is None else already
            print(f"{name}: running, adding what is missing")
            for t in tabs or []:
                for p in t["panes"]:
                    c, run = p.get("claude") or {}, run_for(p)
                    if p["kind"] not in ("claude", "attach") or not run or run[:1] != ["claude"] or len(run) < 3:
                        continue
                    if c.get("session_id") in already or c.get("job") in already:
                        print(f"  skip {t['name']}: already open")
                        continue
                    print(f"  tab {t['name']}: {shlex.join(run)}")
                    if not args.dry_run:
                        one = "layout {\n" + "\n".join(pane_kdl({**p, "floating": False, "focused": True}, "    ",
                                                                Stagger(0), args.lazy)) + "\n}\n"
                        subprocess.run([ZELLIJ, "--session", name, "action", "new-tab", "--name", t["name"],
                                        "--layout-string", one], check=False)
                        time.sleep(args.pause)
            continue
        if tabs is None:
            # exited before any snapshot saw it running: only zellij's own layout is known
            if name in now:
                print(f"{name}: kept by zellij, `zellij attach {name}` resurrects it (its conversations are not known)")
                continue
            if not s.get("saved_layout_kdl"):
                print(f"{name}: nothing saved, skipped")
                continue
            text = s["saved_layout_kdl"]
        else:
            text = layout_kdl(tabs, bars, swap, stagger, args.lazy)
        print(f"{name}: create in the background" + (" (replacing the exited copy zellij kept)" if name in now else ""))
        for t in tabs or []:
            for i, p in enumerate(t["panes"]):
                tab = f"[{t['position'] + 1}] {t['name']}" if i == 0 else ""
                print(f"  {tab[:30]:30} {describe(p)}")
        if args.dry_run:
            continue
        LAYOUTS.mkdir(parents=True, exist_ok=True)
        path = LAYOUTS / f"{name}.kdl"
        path.write_text(text)
        if name in now:
            subprocess.run([ZELLIJ, "delete-session", name], check=False)
        res = subprocess.run([ZELLIJ, "attach", "--create-background", name, "options", "--default-layout", str(path)],
                             capture_output=True, text=True, env=server_env())
        if res.returncode != 0:
            print(f"  !! zellij could not create {name}: {(res.stderr or res.stdout).strip()[:300]}  (layout: {path})")
            continue
        created.append(name)
        time.sleep(1.0)
    if args.dry_run:
        print("\ndry run: nothing was changed")
        return
    if created and stagger.n and not args.lazy:
        print(f"\n{stagger.n} claude panes start {args.pause:g}s apart: the last one in about {stagger.n * args.pause:.0f}s")
    print("attach with:  " + "   ".join(f"zellij attach {n}" for n in created) if created else "no zellij session was created")


def uninstall(args: argparse.Namespace) -> None:
    """Only ask a package manager to remove the environment running this command."""
    prefix = Path(sys.prefix).resolve()
    if (prefix / "uv-receipt.toml").is_file():
        query = ["uv", "tool", "dir"]
        command = ["uv", "tool", "uninstall", "re-zellij"]
    elif (prefix / "pipx_metadata.json").is_file():
        query = ["pipx", "environment", "--value", "PIPX_LOCAL_VENVS"]
        command = ["pipx", "uninstall", "re-zellij"]
    else:
        sys.exit("No uv tool or pipx installation detected. Use the original installer to remove re-zellij.")

    try:
        root = subprocess.check_output(query, text=True).strip()
        if not root or (Path(root) / "re-zellij").resolve() != prefix:
            sys.exit("The package manager points to a different installation. Nothing was removed.")
        print(f"Run {' '.join(command)} and keep snapshots and layouts.")
        if args.dry_run:
            return
        if not args.yes:
            if not sys.stdin.isatty():
                sys.exit("Use --yes to uninstall without a prompt.")
            if input("Uninstall Re:Zellij? [y/N] ").strip().lower() not in ("y", "yes"):
                print("Cancelled.")
                return
        subprocess.run(command, check=True)
    except (OSError, subprocess.CalledProcessError) as exc:
        sys.exit(f"Unable to uninstall Re:Zellij: {exc}")


def main() -> None:
    ap = argparse.ArgumentParser(prog="re-zellij", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--version", action="version", version=f"re-zellij {__version__}")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("snapshot", help="save every zellij session and the conversation in each pane")
    s.add_argument("--quiet", action="store_true", help="print nothing (for a scheduled run)")
    s.add_argument("--force", action="store_true", help="overwrite the snapshot even when no zellij session is running")
    s.set_defaults(fn=snapshot)
    sub.add_parser("list", help="show the saved snapshot").set_defaults(fn=list_)
    r = sub.add_parser("restore", help="rebuild the zellij sessions from the snapshot")
    r.add_argument("--dry-run", action="store_true")
    r.add_argument("--only", action="append", help="restore only this zellij session (repeatable)")
    r.add_argument("--pause", type=float, default=3.0, help="seconds between two claude starts")
    r.add_argument("--lazy", action="store_true", help="each claude pane waits for ENTER before it starts")
    r.add_argument("--include-exited", action="store_true",
                   help="also rebuild zellij sessions that had already exited when the snapshot was taken")
    r.add_argument("--name-prefix", default="", metavar="PREFIX",
                   help="create the sessions as PREFIX<name>: a trial restore next to the live sessions (use with --lazy)")
    r.set_defaults(fn=restore)
    u = sub.add_parser("uninstall", help="remove the CLI and keep snapshots and layouts")
    u.add_argument("--dry-run", action="store_true", help="show the uninstall command without running it")
    u.add_argument("-y", "--yes", action="store_true", help="skip confirmation")
    u.set_defaults(fn=uninstall)
    a = ap.parse_args()
    if a.cmd in ("snapshot", "restore") and not shutil.which("zellij"):
        ap.error("Zellij is missing from PATH. Run the Re:Zellij installer or install Zellij from https://zellij.dev/documentation/installation")
    a.fn(a)


if __name__ == "__main__":
    main()

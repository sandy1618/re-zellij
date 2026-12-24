"""Tests for the parts that need neither zellij nor claude: parsing, conversation lookup and layout generation."""

import json

import pytest

from re_zellij import cli

SID = "11111111-2222-3333-4444-555555555555"
JOB_SID = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"


@pytest.fixture
def claude_home(tmp_path, monkeypatch):
    """An empty ~/.claude with the three folders the tool reads."""
    for name in ("sessions", "projects", "jobs"):
        (tmp_path / name).mkdir()
    monkeypatch.setattr(cli, "SESSIONS", tmp_path / "sessions")
    monkeypatch.setattr(cli, "PROJECTS", tmp_path / "projects")
    monkeypatch.setattr(cli, "JOBS", tmp_path / "jobs")
    monkeypatch.setattr(cli, "_scans", {})
    return tmp_path


def write_transcript(home, session_id, *records):
    folder = home / "projects" / "-some-project"
    folder.mkdir(exist_ok=True)
    path = folder / f"{session_id}.jsonl"
    path.write_text("".join(json.dumps(r, separators=(",", ":")) + "\n" for r in records))
    return path


def write_job(home, job, session_id, name):
    (home / "jobs" / job).mkdir()
    (home / "jobs" / job / "state.json").write_text(json.dumps({"name": name, "sessionId": session_id, "cwd": "/work"}))


USER = {"parentUuid": None, "isSidechain": False, "type": "user", "message": {"role": "user", "content": "hi"}}


def claude_pane(session_id=SID, **extra):
    return {"id": 0, "kind": "claude", "cwd": "/work/api", "argv": ["claude"], "floating": False, "focused": True,
            "geom": None, "claude": {"session_id": session_id, "job": None, "flags": []}, **extra}


def shell_pane(**extra):
    return {"id": 1, "kind": "shell", "cwd": "/work", "argv": ["/bin/zsh"], "floating": False, "focused": False,
            "geom": None, **extra}


# ---------------------------------------------------------------- parsing

@pytest.mark.parametrize("args, expected", [
    (["claude"], []),
    (["claude", "--resume", SID], []),
    (["claude", "--resume"], []),
    (["claude", "-c", "--dangerously-skip-permissions"], ["--dangerously-skip-permissions"]),
    (["claude", "--resume", SID, "--model", "opus", "--effort=high"], ["--model", "opus", "--effort=high"]),
    (["claude", "fix the failing test"], []),  # a prompt is never replayed
    (["claude", "--model", "opus", "fix the failing test"], ["--model", "opus"]),
    (["claude", f"--resume={SID}", "--chrome"], ["--chrome"]),
])
def test_own_flags(args, expected):
    assert cli.own_flags(args) == expected


@pytest.mark.parametrize("title, expected", [
    ("✳ Refactor the parser", "Refactor the parser"),
    ("⠐ Refactor the parser", "Refactor the parser"),
    ("Refactor the parser", "Refactor the parser"),
    ("✳ 日本語のタイトル", "日本語のタイトル"),
    ("", ""),
    (None, ""),
])
def test_clean_title(title, expected):
    assert cli.clean_title(title) == expected


def test_zellij_sessions(monkeypatch):
    listing = ("work [Created 2days 3h ago] \n"
               "old notes [Created 1month ago] (EXITED - attach to resurrect)\n"
               "blog [Created 5m ago] (current)\n")
    monkeypatch.setattr(cli, "sh", lambda *a, **k: listing)
    assert cli.zellij_sessions() == {"work": False, "old notes": True, "blog": False}


def test_zellij_sessions_none(monkeypatch):
    monkeypatch.setattr(cli, "sh", lambda *a, **k: "No active zellij sessions found.\n")
    assert cli.zellij_sessions() == {}


def test_swap_layouts():
    dump = "\n".join(["layout {", "    tab name=\"a\" {", "        pane", "    }", "    swap_tiled_layout name=\"vertical\" {",
                      "        tab max_panes=5 {", "            pane", "        }", "    }", "}", ""])
    swap = cli.swap_layouts(dump)
    assert swap.splitlines()[0] == '    swap_tiled_layout name="vertical" {'
    assert swap.splitlines()[-1] == "    }"
    assert cli.swap_layouts("layout {\n    tab {\n        pane\n    }\n}\n") == ""


# ---------------------------------------------------------------- which conversation a pane shows

def test_resolve_uses_registry_id(claude_home):
    write_transcript(claude_home, SID, {"type": "ai-title", "aiTitle": "Refactor the parser", "sessionId": SID}, USER)
    got = cli.resolve({"sessionId": SID, "name": "api-1a"}, "Refactor the parser", cli.jobs())
    assert got["session_id"] == SID and got["job"] is None and got["resolved_by"] == "registry"
    assert got["has_conversation"] and got["titles"] == ["Refactor the parser"]


def test_resolve_does_not_follow_an_old_continued_in(claude_home):
    """The record stays in the transcript after the conversation is resumed in the foreground again."""
    write_transcript(claude_home, SID, USER, {"type": "continued-in", "sessionId": SID, "continuedInSessionId": JOB_SID},
                     USER)
    write_transcript(claude_home, JOB_SID, USER)
    assert cli.resolve({"sessionId": SID}, "", cli.jobs())["session_id"] == SID


def test_resolve_follows_a_parked_job(claude_home):
    write_transcript(claude_home, SID, USER)
    write_transcript(claude_home, JOB_SID, USER)
    write_job(claude_home, "aaaaaaaa", JOB_SID, "Refactor the parser")
    got = cli.resolve({"sessionId": SID, "parkedJobId": "aaaaaaaa"}, "Refactor the parser", cli.jobs())
    assert got["session_id"] == JOB_SID and got["job"] == "aaaaaaaa" and got["resolved_by"] == "parked job"


def test_resolve_parked_job_gone_uses_the_pane_title(claude_home):
    write_transcript(claude_home, JOB_SID, USER)
    write_job(claude_home, "aaaaaaaa", JOB_SID, "Refactor the parser")
    got = cli.resolve({"sessionId": SID, "parkedJobId": "99999999"}, "Refactor the parser", cli.jobs())
    assert got["job"] == "aaaaaaaa" and got["resolved_by"] == "pane title"


def test_resolve_parked_job_gone_and_unknown(claude_home):
    write_transcript(claude_home, SID, USER)
    got = cli.resolve({"sessionId": SID, "parkedJobId": "99999999"}, "Something else", cli.jobs())
    assert got["session_id"] == SID and "note" in got


def test_registry_ignores_a_reused_pid(claude_home):
    (claude_home / "sessions" / "4242.json").write_text(json.dumps(
        {"pid": 4242, "sessionId": SID, "kind": "interactive", "procStart": "Thu Jan  1 00:00:00 2026"}))
    started = cli.calendar.timegm(cli.time.strptime("Thu Jan  1 00:00:00 2026", "%a %b %d %H:%M:%S %Y"))
    assert cli.registry({"pid": 4242, "started": started})["sessionId"] == SID
    assert cli.registry({"pid": 4242, "started": started + 86400}) == {}
    assert cli.registry({"pid": 1, "started": started}) == {}


# ---------------------------------------------------------------- what a restored pane runs

def test_run_for_resumes_a_saved_conversation(claude_home):
    write_transcript(claude_home, SID, USER)
    pane = claude_pane()
    pane["claude"]["flags"] = ["--model", "opus"]
    assert cli.run_for(pane) == ["claude", "--resume", SID, "--model", "opus"]


def test_run_for_starts_fresh_without_a_conversation(claude_home):
    assert cli.run_for(claude_pane()) == ["claude"]  # no transcript at all
    write_transcript(claude_home, SID, {"type": "mode", "mode": "normal", "sessionId": SID})
    assert cli.run_for(claude_pane()) == ["claude"]  # opened, never used


def test_run_for_attaches_to_a_job_while_it_exists(claude_home):
    write_transcript(claude_home, JOB_SID, USER)
    pane = claude_pane(JOB_SID, kind="attach")
    pane["claude"]["job"] = "aaaaaaaa"
    assert cli.run_for(pane) == ["claude", "--resume", JOB_SID]  # the job was removed: resume its conversation
    write_job(claude_home, "aaaaaaaa", JOB_SID, "Refactor the parser")
    assert cli.run_for(pane) == ["claude", "attach", "aaaaaaaa"]


def test_run_for_other_panes(claude_home):
    assert cli.run_for(shell_pane()) is None
    assert cli.run_for(shell_pane(kind="command", argv=["htop"])) == ["htop"]
    assert cli.run_for({"kind": "agents", "argv": ["claude", "agents"], "claude": {"job": None, "session_id": None}}) \
        == ["claude", "agents"]


# ---------------------------------------------------------------- layout

def layout(tabs, lazy=False, pause=3.0, swap=""):
    return cli.layout_kdl(tabs, None, swap, cli.Stagger(pause), lazy)


def test_layout_one_tab_per_conversation(claude_home, monkeypatch):
    monkeypatch.setenv("SHELL", "/bin/zsh")
    write_transcript(claude_home, SID, USER)
    text = layout([{"position": 0, "name": "api", "active": True, "panes": [claude_pane()]},
                   {"position": 1, "name": "メモ", "active": False, "panes": [shell_pane(focused=True)]}])
    assert 'plugin location="zellij:tab-bar"' in text and "        children" in text
    assert 'tab name="api" focus=true {' in text
    assert 'tab name="メモ" {' in text  # not \\u-escaped: KDL has no such escape
    assert 'pane focus=true cwd="/work/api" command="/bin/zsh" {' in text
    assert f'args "-ic" "claude --resume {SID}; exec /bin/zsh"' in text
    assert "start_suspended" not in text
    assert text.count("{") == text.count("}")


def test_layout_starts_claude_panes_apart(claude_home, monkeypatch):
    monkeypatch.setenv("SHELL", "/bin/zsh")
    write_transcript(claude_home, SID, USER)
    tabs = [{"position": i, "name": f"t{i}", "active": False, "panes": [claude_pane()]} for i in range(3)]
    text = layout(tabs, pause=2.5)
    assert f'"claude --resume {SID}; exec' in text
    assert f'"sleep 2.5; claude --resume {SID}; exec' in text
    assert f'"sleep 5; claude --resume {SID}; exec' in text


def test_layout_lazy_waits_for_enter(claude_home, monkeypatch):
    monkeypatch.setenv("SHELL", "/bin/zsh")
    write_transcript(claude_home, SID, USER)
    tabs = [{"position": i, "name": f"t{i}", "active": False, "panes": [claude_pane()]} for i in range(2)]
    text = layout(tabs, lazy=True)
    assert text.count("start_suspended true") == 2 and "sleep" not in text


def test_layout_focuses_only_one_tab(claude_home):
    """With several clients attached zellij reports several active tabs; a layout may focus one."""
    tabs = [{"position": i, "name": f"t{i}", "active": i > 0, "panes": [shell_pane()]} for i in range(3)]
    text = layout(tabs)
    assert text.count("tab name=") == 3 and 'tab name="t1" focus=true {' in text
    assert sum("tab name=" in line and "focus=true" in line for line in text.splitlines()) == 1


def test_layout_rebuilds_splits_from_positions(claude_home):
    left = shell_pane(id=1, cwd="/a", geom={"x": 0, "y": 1, "cols": 60, "rows": 40})
    top_right = shell_pane(id=2, cwd="/b", geom={"x": 60, "y": 1, "cols": 40, "rows": 10})
    bottom_right = shell_pane(id=3, cwd="/c", geom={"x": 60, "y": 11, "cols": 40, "rows": 30})
    lines = [l.strip() for l in layout([{"position": 0, "name": "t", "active": True,
                                         "panes": [bottom_right, left, top_right]}]).splitlines()]
    start = lines.index('pane split_direction="vertical" {')
    assert lines[start + 1:start + 6] == ['pane size="60%" cwd="/a"', 'pane split_direction="horizontal" {',
                                          'pane size="25%" cwd="/b"', 'pane cwd="/c"', "}"]


def test_layout_floating_and_suspended_command_panes(claude_home):
    floating = shell_pane(id=2, floating=True, geom={"x": 10, "y": 5, "cols": 80, "rows": 20})
    command = shell_pane(id=3, kind="command", argv=["tail", "-f", "app.log"])
    text = layout([{"position": 0, "name": "t", "active": True, "floating_visible": False,
                    "panes": [command, floating, shell_pane(id=4, suppressed=True, cwd="/hidden")]}])
    assert 'tab name="t" focus=true hide_floating_panes=true {' in text
    assert "floating_panes {" in text and "width 80" in text and "height 20" in text
    assert 'command="tail"' in text and 'args "-f" "app.log"' in text and "start_suspended true" in text
    assert "/hidden" not in text


def test_layout_keeps_swap_layouts(claude_home):
    swap = '    swap_tiled_layout name="vertical" {\n        tab max_panes=5 {\n            pane\n        }\n    }'
    text = layout([{"position": 0, "name": "t", "active": True, "panes": [shell_pane()]}], swap=swap)
    assert text.endswith(swap + "\n}\n")


# ---------------------------------------------------------------- snapshot bookkeeping

def test_carry_forward_keeps_conversations_of_an_exited_session():
    tabs = [{"position": 0, "name": "api", "panes": [claude_pane()]}]
    first = {"version": 2, "taken": "2026-01-01 10:00:00",
             "zellij_sessions": [{"name": "work", "state": "running", "bars": None, "tabs": tabs}]}
    second = {"version": 2, "taken": "2026-01-02 10:00:00", "zellij_sessions": [{"name": "work", "state": "exited"}]}
    cli.carry_forward(second, first)
    assert second["zellij_sessions"][0]["last_running"] == {"seen": "2026-01-01 10:00:00", "bars": None, "tabs": tabs}
    third = {"version": 2, "taken": "2026-01-03 10:00:00", "zellij_sessions": [{"name": "work", "state": "exited"}]}
    cli.carry_forward(third, second)
    assert third["zellij_sessions"][0]["last_running"]["seen"] == "2026-01-01 10:00:00"


def test_server_env_drops_what_a_claude_session_adds(monkeypatch):
    for key in list(cli.os.environ):
        if key.startswith(("CLAUDE", "ZELLIJ", "UV")):
            monkeypatch.delenv(key)
    monkeypatch.setenv("CLAUDECODE", "1")
    monkeypatch.setenv("CLAUDE_CODE_ENTRYPOINT", "cli")
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", "/somewhere")  # the user's own setting stays
    monkeypatch.setenv("ZELLIJ_SESSION_NAME", "work")
    monkeypatch.setenv("ZELLIJ_SOCKET_DIR", "/test/sockets")
    monkeypatch.setenv("GIT_EDITOR", "true")
    monkeypatch.setenv("EDITOR", "vim")
    env = cli.server_env()
    assert "CLAUDECODE" not in env and "CLAUDE_CODE_ENTRYPOINT" not in env and "ZELLIJ_SESSION_NAME" not in env
    assert env["ZELLIJ_SOCKET_DIR"] == "/test/sockets"
    assert "GIT_EDITOR" not in env
    assert env["CLAUDE_CONFIG_DIR"] == "/somewhere" and env["EDITOR"] == "vim"
    assert cli.os.path.dirname(cli.sys.executable) not in env["PATH"].split(cli.os.pathsep)


@pytest.mark.parametrize("receipt,command", [
    ("uv-receipt.toml", ["uv", "tool", "uninstall", "re-zellij"]),
    ("pipx_metadata.json", ["pipx", "uninstall", "re-zellij"]),
])
def test_uninstall(tmp_path, monkeypatch, receipt, command):
    prefix = tmp_path / "re-zellij"
    prefix.mkdir()
    (prefix / receipt).touch()
    monkeypatch.setattr(cli.sys, "prefix", str(prefix))
    monkeypatch.setattr(cli.subprocess, "check_output", lambda *a, **kw: str(tmp_path))
    calls = []
    monkeypatch.setattr(cli.subprocess, "run", lambda cmd, check: calls.append(cmd))
    monkeypatch.setattr(cli.sys, "argv", ["re-zellij", "uninstall", "--dry-run"])
    cli.main()
    assert not calls
    monkeypatch.setattr(cli.sys, "argv", ["re-zellij", "uninstall"])
    monkeypatch.setattr(cli.sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr("builtins.input", lambda _: "")
    cli.main()
    assert not calls
    monkeypatch.setattr(cli.sys, "argv", ["re-zellij", "uninstall", "--yes"])
    cli.main()
    assert calls == [command]


def test_uninstall_refuses_other_environment(tmp_path, monkeypatch):
    monkeypatch.setattr(cli.sys, "prefix", str(tmp_path))
    monkeypatch.setattr(cli.subprocess, "run", lambda *a, **kw: pytest.fail("unexpected uninstall"))
    monkeypatch.setattr(cli.sys, "argv", ["re-zellij", "uninstall", "--yes"])
    with pytest.raises(SystemExit, match="original installer"):
        cli.main()
    (tmp_path / "uv-receipt.toml").touch()
    monkeypatch.setattr(cli.subprocess, "check_output", lambda *a, **kw: str(tmp_path))
    with pytest.raises(SystemExit, match="different installation"):
        cli.main()


@pytest.mark.parametrize("command", ["snapshot", "restore"])
def test_missing_zellij_stops_before_session_changes(command, monkeypatch, capsys):
    monkeypatch.setattr(cli.shutil, "which", lambda name: None)
    monkeypatch.setattr(cli.sys, "argv", ["re-zellij", command])
    with pytest.raises(SystemExit) as exc:
        cli.main()
    assert exc.value.code == 2
    assert "Zellij is missing from PATH" in capsys.readouterr().err

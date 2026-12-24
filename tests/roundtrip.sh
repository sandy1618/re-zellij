#!/usr/bin/env bash
# Run with an installed CLI. Use real Zellij and synthetic Claude records.
set -euo pipefail
root=$(mktemp -d /tmp/rz.XXXXXXXX)
cd "$root"
export HOME="$root" SHELL=/bin/bash TERM=xterm-256color
export ZELLIJ_SOCKET_DIR="$root/socket" XDG_STATE_HOME="$root/state"
export XDG_CACHE_HOME="$root/cache" XDG_CONFIG_HOME="$root/config"
export CLAUDE_CONFIG_DIR="$root/.claude"
export PATH="$root/bin:$PATH"
export STUB_PYTHON="$(command -v python3)"
unset ZELLIJ ZELLIJ_SESSION_NAME ZELLIJ_PANE_ID
name="rz-test-$$"
trap 'zellij delete-session --force "$name" >/dev/null 2>&1 || true' EXIT
mkdir -p bin .claude/{sessions,projects/test} api tests
echo "#!$STUB_PYTHON" > bin/claude
cat >> bin/claude <<'STUB'
import json, os, sys, time
from pathlib import Path
sid = "11111111-2222-4333-8444-555555555555"
home = Path.home()
info = {"kind": "interactive", "sessionId": sid, "cwd": os.getcwd()}
(home / f".claude/sessions/{os.getpid()}.json").write_text(json.dumps(info))
(home / f".claude/projects/test/{sid}.jsonl").write_text('{"type":"user"}')
with (home / "calls").open("a") as calls:
    print(os.getcwd(), *sys.argv[1:], file=calls)
time.sleep(120)
STUB
chmod +x bin/claude
cat > initial.kdl <<KDL
layout {
    tab name="Backend" {
        pane cwd="$root/api" command="$root/bin/claude"
    }
    tab name="Tests" {
        pane cwd="$root/tests"
    }
}
KDL
zellij attach --create-background "$name" options --default-layout "$root/initial.kdl"
for i in {1..30}; do [[ -s calls ]] && break; sleep .3; done
test -s calls
re-zellij snapshot --quiet
re-zellij list | grep -F 'claude --resume 11111111-2222-4333-8444-555555555555'
zellij kill-session "$name"
sleep 1
re-zellij restore --only "$name" --dry-run
test "$(wc -l < calls)" -eq 1
re-zellij restore --only "$name" --pause 0
for i in {1..30}; do grep -q -- '--resume' calls && break; sleep .3; done
grep -F 'api --resume 11111111-2222-4333-8444-555555555555' calls
zellij --session "$name" action list-tabs --all --json > tabs.json
grep -q Backend tabs.json
grep -q Tests tabs.json
re-zellij restore --only "$name" --pause 0
sleep 1
zellij --session "$name" action list-tabs --all --json > again.json
cmp tabs.json again.json
test "$(wc -l < calls)" -eq 2
echo 'Round trip passed'

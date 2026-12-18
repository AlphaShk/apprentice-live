#!/bin/bash
# make deploy: bring the VM laptop to what was pushed, and prove it. Run on the VM laptop only,
# by the person there or by the one agent that works the issues marked needs-vm.
#
#   make deploy                 pull, test, restart the service, and run the checks the change needs
#   make deploy ISSUE=12        the same, then a short summary as a comment on issue 12
#   make deploy CHECK=full      run selftest and research even if nothing under guest/ or the
#                               replay path changed;  CHECK=none  skips them
#
# It refuses while the screen is in use, and while the working tree has uncommitted changes
# to tracked files (a role's skills/ changes are committed first, in that role's row).
# The service it starts runs in the background: log var/serve.log, process id var/serve.pid.
# A `make serve` running in a terminal is not stopped by this script: stop it there once.
# What was last deployed with success is kept in var/deployed; the next deploy compares with
# that commit, so a deploy that failed half-way is completed by the next one.
set -uo pipefail

cd "$(dirname "$0")/.."
PORT="${APPRENTICE_PORT:-8765}"
BASE="http://127.0.0.1:${PORT}"
CHECK="${CHECK:-auto}"
ISSUE="${ISSUE:-}"
mkdir -p var
LOG="var/deploy.log"
STEPS=()
OLD=""; NEW=""

# One deploy at a time. Taken before the log is touched, so a refused second deploy leaves
# the running one's log alone.
if ! mkdir var/deploy.lock 2>/dev/null; then
    echo "deploy: another deploy is running (var/deploy.lock). If none is, remove that folder." >&2
    exit 1
fi
trap 'rmdir var/deploy.lock 2>/dev/null' EXIT
[ "${1:-}" = "--restart" ] && LOG="var/restart.log"     # keep the last deploy's log for its issue
: > "$LOG"

say()  { printf '%s\n' "$*" | tee -a "$LOG"; }
step() { STEPS+=("$1"); say "deploy: $1"; }
fail() {
    STEPS+=("FAILED: $1")
    say "deploy: FAILED: $1"
    report 1
}

state() { curl -s -m 5 "${BASE}/api/state"; }
service_up() { curl -s -m 3 -o /dev/null "${BASE}/api/state"; }
worker_connected() {
    state | python3 -c 'import json,sys; sys.exit(0 if json.load(sys.stdin)["guest"]["connected"] else 1)' 2>/dev/null
}

# Names that must never reach a public issue: the Windows account and computer (from the
# worker's ping), this Mac's account, and every IPv4 address (AGENTS.md, "Secrets").
GUEST_NAMES=""
remember_guest_names() {
    local names
    names="$(state | python3 -c '
import json, sys
try:
    g = json.load(sys.stdin).get("guest") or {}
except Exception:
    sys.exit(0)
print("\n".join(str(g[k]) for k in ("user", "computer") if g.get(k)))' 2>/dev/null)"
    [ -n "$names" ] && GUEST_NAMES="$(printf '%s\n%s' "$GUEST_NAMES" "$names" | sort -u)"
}
scrub() {
    local args=(-E -e 's/[0-9]{1,3}(\.[0-9]{1,3}){3}/<address>/g' -e 's/[A-Za-z]:\\+Users\\+[^\\ ]+/<windows-user-folder>/g')
    local name
    for name in "${USER:-}" $GUEST_NAMES; do
        [ ${#name} -ge 3 ] && args+=(-e "s/$(printf '%s' "$name" | sed 's/[][\.*^$/]/\\&/g')/<name>/Ig")
    done
    sed "${args[@]}"
}

# Only verdict lines go to the issue, never free log text: selftest and guest status print the
# worker's details. The whole comment is scrubbed once more on top.
report() {
    local code="$1"
    if [ -n "$ISSUE" ] && command -v gh >/dev/null; then
        remember_guest_names
        {
            echo "**make deploy** on the VM laptop: $([ "$code" = 0 ] && echo passed || echo failed)"
            echo
            echo "Commits: \`${OLD:-?}\` -> \`${NEW:-?}\`"
            echo
            for s in "${STEPS[@]}"; do echo "- $s"; done
            echo
            echo '```'
            grep -v '^deploy:' "$LOG" | grep -E '^[0-9]+ (passed|failed)|SELFTEST (PASSED|FAILED)|^ *FAIL ' | cut -d: -f1 | tail -20
            echo '```'
            echo
            echo "The full output stays in var/deploy.log on the VM laptop."
        } | scrub > var/deploy-comment.md
        gh issue comment "$ISSUE" --body-file var/deploy-comment.md >/dev/null \
            && say "deploy: summary posted on issue ${ISSUE}" \
            || say "deploy: could not comment on issue ${ISSUE}; the summary is in var/deploy-comment.md"
    fi
    exit "$code"
}

# What has the screen, as a sentence; empty when it is free. With "strict", records that wait
# for a person count too: the selftest clears the record list.
screen_user() {
    state | python3 -c '
import json, sys
strict = len(sys.argv) > 1 and sys.argv[1] == "strict"
try:
    s = json.load(sys.stdin)
except Exception:
    sys.exit(0)
r = s.get("research") or {}
c = s.get("counts") or {}
if s.get("teach"):
    print("a demonstration is being recorded (%s)" % s["teach"].get("name"))
elif r.get("running"):
    print("the researcher is running experiments on %s" % r.get("skill"))
elif s.get("current"):
    print("a record is being entered (%s)" % s["current"])
elif c.get("queued"):
    print("%s records are waiting in the queue" % c["queued"])
elif s.get("paused"):
    print("the queue is paused: %s" % s["paused"].split(" ", 1)[-1])
elif strict and c.get("needs_review"):
    print("%s records wait for a person at the review queue, and the selftest would delete them "
          "(answer or dismiss them first, or deploy with CHECK=none)" % c["needs_review"])
' "${1:-}"
}
refuse_if_busy() {
    service_up || return 0
    local busy; busy="$(screen_user "${1:-}")"
    [ -z "$busy" ] && return 0
    if [ -n "$NEW" ]; then
        fail "the screen is in use: ${busy}. The code is pulled and tested; deploy again when the screen is idle"
    fi
    say "deploy: the screen is in use: ${busy}. Try again when it is idle."
    exit 1
}

restart_service() {
    if service_up; then
        refuse_if_busy
        local pid holder
        pid="$(cat var/serve.pid 2>/dev/null || true)"
        holder="$(lsof -nP -t -iTCP:"$PORT" -sTCP:LISTEN 2>/dev/null | head -1)"
        if [ -z "$pid" ] || [ "$pid" != "$holder" ]; then
            fail "the service on port ${PORT} was not started by make deploy. Stop it where it runs (Ctrl+C in its terminal) and run this again"
        fi
        kill "$pid"; for _ in $(seq 1 20); do service_up || break; sleep 0.5; done
    fi
    # nohup: the service outlives the terminal or agent session that started it.
    nohup uv run apprentice serve >var/serve.log 2>&1 &
    for _ in $(seq 1 40); do service_up && break; sleep 0.5; done
    service_up || fail "the service did not start (see var/serve.log)"
    # uv starts Python as a child: remember the process that holds the port, not uv.
    lsof -nP -t -iTCP:"$PORT" -sTCP:LISTEN 2>/dev/null | head -1 > var/serve.pid
    step "service restarted (log var/serve.log)"
}
wait_for_worker() {
    for _ in $(seq 1 60); do worker_connected && break; sleep 1; done
    worker_connected || fail "the Windows worker did not connect within a minute: wake Windows, or double-click C:\\apprentice\\start-worker.cmd"
    step "worker connected"
}

# make restart: only restart the service (after a change to .env), nothing else.
if [ "${1:-}" = "--restart" ]; then
    restart_service
    wait_for_worker
    exit 0
fi

# 1. Refuse what would hurt someone else's work.
dirty="$(git status --porcelain --untracked-files=no)"
if [ -n "$dirty" ]; then
    say "deploy: these tracked files have changes that are not committed. Commit them (a role's"
    say "        skills/ changes in that role's row) or discard them, then deploy again:"
    say "$dirty"
    exit 1
fi
refuse_if_busy
remember_guest_names

# 2. Pull. The change set is everything since the last successful deploy.
BASELINE="$(cat var/deployed 2>/dev/null || true)"
git cat-file -e "${BASELINE:-none}^{commit}" 2>/dev/null || BASELINE=""
OLD="$(git rev-parse --short HEAD)"
git pull --ff-only >>"$LOG" 2>&1 || fail "git pull --ff-only (see var/deploy.log); nothing was changed"
NEW="$(git rev-parse --short HEAD)"
if [ -n "$BASELINE" ]; then
    changed="$(git diff --name-only "$BASELINE" HEAD)"
else
    changed="$(git ls-files)"    # nothing known about what runs: treat everything as changed
    step "no earlier deploy recorded: everything counts as changed"
fi
if [ "$OLD" = "$NEW" ]; then step "already at ${NEW}, nothing pulled"; else step "pulled ${OLD}..${NEW}"; fi
has() { echo "$changed" | grep -Eq "$1"; }

# 3. Test before anything restarts.
if has '^(pyproject\.toml|uv\.lock)$'; then
    uv sync >>"$LOG" 2>&1 || fail "uv sync"
    step "uv sync"
fi
uv run pytest -q >>"$LOG" 2>&1 || fail "make test (see var/deploy.log)"
step "make test: $(grep -Eo '^[0-9]+ passed' "$LOG" | tail -1)"

# 4. Restart the service when its code changed or it is not running.
if has '^(src/|pyproject\.toml|uv\.lock)' || ! service_up; then
    restart_service
fi
wait_for_worker
remember_guest_names

# 5. The Windows side, and the checks on the real screen (AGENTS.md, "Commands").
if has '^guest/'; then
    uv run apprentice build >>"$LOG" 2>&1 || fail "make build"
    step "make build"
    refuse_if_busy
    uv run apprentice guest update >>"$LOG" 2>&1 || fail "make guest-update"
    step "make guest-update"
fi
full=no
case "$CHECK" in
    full) full=yes ;;
    none) full=no ;;
    *) has '^(guest/|src/apprentice/(service|compiler|guestlink|api|selftest|research)\.py)' && full=yes ;;
esac
if [ "$full" = yes ]; then
    refuse_if_busy strict
    uv run apprentice selftest >>"$LOG" 2>&1 || fail "make selftest (see var/deploy.log)"
    step "make selftest: SELFTEST PASSED"
    uv run apprentice lab research book_invoice >>"$LOG" 2>&1 || fail "make research (see var/deploy.log)"
    step "make research: done"
    if [ -n "$(git status --porcelain skills/)" ]; then
        step "skills/ changed (new evidence ids): commit skills/book_invoice"
    fi
fi
uv run apprentice mcp --list >>"$LOG" 2>&1 || fail "make mcp-check"
step "make mcp-check: the tools are listed"
git rev-parse HEAD > var/deployed
say "deploy: done at ${NEW}"
report 0

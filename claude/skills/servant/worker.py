#!/usr/bin/env python3
"""Create, adopt, list and type into the tmux windows (workers) of the servant session.

A pane is a worker only when it carries @servant-id: `new` marks the pane it creates,
`adopt` marks a pane the user made, `release` removes the mark. Every other pane
belongs to the user, and no other command here changes it.

The ledger (~/.local/state/servant/servant.db) keeps what tmux and Claude Code do
not know: purpose, URL, next step, history. The current state is read from tmux, ps and
Claude Code's session files on every call; the ledger has only what `watch` last saw.

Exit status: 0 done, 1 failed, 2 bad arguments, 3 no such worker or
window, 4 name in use or ambiguous. `send` only: 5 nothing typed, the worker is not
ready; 6 nothing typed, the user has typed there; 7 typed, but look at the screen.
"""
import argparse
import contextlib
import fcntl
import json
import os
import re
import sqlite3
import subprocess
import sys
import time
import unicodedata
from datetime import datetime
from pathlib import Path

STATE = Path(os.environ.get("SERVANT_STATE_DIR") or Path.home() / ".local/state/servant")
DB = STATE / "servant.db"
SESSIONS = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude") / "sessions"
TMUX_SESSION = os.environ.get("SERVANT_TMUX_SESSION") or "0"
NAME_WIDTH = 12
SEP = "\x1f"
NOT_READY, USER_TYPED, UNSURE = 5, 6, 7
SENT = "sent to zsh"
NO_SESSION = "claude without a session"  # starting, exiting, or in a startup dialog
STARTUP_SECONDS = 20
AT_PROMPT = ("idle", "shell")  # shell: idle, while a background command of its own still runs
COMMAND_LIMIT = 500  # characters of a command that _servant_preexec in zsh/async.zsh keeps

SCHEMA = """
CREATE TABLE IF NOT EXISTS workers (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL,
  dir TEXT NOT NULL,
  origin TEXT NOT NULL CHECK (origin IN ('servant', 'user')),
  purpose TEXT NOT NULL,
  url TEXT NOT NULL DEFAULT '',
  next TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  finished_at TEXT,
  claude_session TEXT,  -- the last claude seen here, for claude --resume
  claude_dir TEXT,
  seen TEXT,     -- the state `watch` last saw, or SENT; NULL: take the next one as it is
  seen_at TEXT
);
CREATE TABLE IF NOT EXISTS events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  worker_id INTEGER NOT NULL REFERENCES workers(id),
  at TEXT NOT NULL,
  kind TEXT NOT NULL,
  body TEXT NOT NULL DEFAULT ''
);
"""


def die(msg, code=1):
    print(f"worker: {msg}", file=sys.stderr)
    sys.exit(code)


def now():
    return datetime.now().astimezone().isoformat(timespec="seconds")


def tmux(*args, stdin=None):
    try:
        p = subprocess.run(["tmux", *args], input=stdin, capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired) as e:
        die(f"tmux {args[0]}: {e}")
    if p.returncode != 0:
        die(f"tmux {args[0]}: {p.stderr.strip()}")
    return p.stdout.rstrip("\n")


@contextlib.contextmanager
def ledger():
    """One write transaction: committed on success, rolled back on any exit by error."""
    STATE.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DB, timeout=30, isolation_level=None)
    con.row_factory = sqlite3.Row
    try:
        con.executescript(SCHEMA)
        con.execute("BEGIN IMMEDIATE")
        yield con
        con.execute("COMMIT")
    except BaseException:
        if con.in_transaction:
            con.execute("ROLLBACK")
        raise
    finally:
        con.close()


def log(con, wid, kind, body=""):
    con.execute("INSERT INTO events (worker_id, at, kind, body) VALUES (?, ?, ?, ?)",
                (wid, now(), kind, body))


def width(s):
    return sum(2 if unicodedata.east_asian_width(c) in "WFA" else 1 for c in s)


def check_name(name):
    if not name or name != name.strip():
        die("name is empty or has surrounding spaces", 2)
    # '#' starts a tmux format, ';' separates tmux commands, and "w12" reads as an ID.
    if name.startswith("-") or "#" in name or ";" in name or not name.isprintable() or re.fullmatch(r"w\d+", name):
        die(f"name not allowed: {name!r}", 2)
    if width(name) > NAME_WIDTH:
        die(f"name is {width(name)} columns wide, the limit is {NAME_WIDTH}: {name}", 2)


def all_panes():
    fields = ("@servant-id", "pane_id", "session_name", "window_id", "window_index",
              "window_name", "pane_current_command", "pane_current_path", "pane_pid", "pane_tty",
              "@servant-last")
    out = tmux("list-panes", "-a", "-F", SEP.join("#{%s}" % f for f in fields))
    return [dict(zip(fields, line.split(SEP))) for line in out.splitlines()]


def worker_panes():
    """{worker id: pane} for the marked panes."""
    return {int(p["@servant-id"][1:]): p for p in all_panes() if re.fullmatch(r"w\d+", p["@servant-id"])}


def processes():
    """{pid: (parent pid, tty when it is in the foreground there, command line)}"""
    try:
        out = subprocess.run(["ps", "-axo", "pid=,ppid=,pgid=,tpgid=,tty=,command="],
                             capture_output=True, text=True, timeout=10).stdout
    except (OSError, subprocess.TimeoutExpired) as e:
        die(f"ps: {e}")
    procs = {}
    for line in out.splitlines():
        pid, ppid, pgid, tpgid, tty, command = (line.split(None, 5) + [""])[:6]
        procs[pid] = (ppid, tty if pgid == tpgid else None, command)
    return procs


def foreground(pane, procs):
    """What reads the keys typed into the pane: (kind, claude session or None, aws-vault command or None).

    kind is "claude", "zsh" or the names of whatever else runs. The session files alone
    are not enough: pane IDs repeat across tmux servers, and claude may be suspended.
    """
    front = [pid for pid, (_, tty, _) in procs.items() if tty == pane["pane_tty"].removeprefix("/dev/")]
    if not front:
        return "nothing", None, None
    session, leaf = None, front[0]
    for pid in front:
        try:
            session = json.loads((SESSIONS / f"{pid}.json").read_text())
            leaf = pid
            break
        except (OSError, ValueError):
            continue
    names = [(procs[pid][2].split() or ["?"])[0].rpartition("/")[2].lstrip("-") for pid in front]
    kind = ("claude" if session else NO_SESSION if "claude" in names
            else "zsh" if names == ["zsh"] else ", ".join(names))
    vault = None
    while leaf in procs:
        if re.match(r"(\S*/)?aws-vault exec\s", procs[leaf][2]):
            vault = procs[leaf][2]
            break
        if leaf == pane["pane_pid"]:
            break
        leaf = procs[leaf][0]
    return kind, session, vault


def state_of(pane, procs):
    """One of "claude busy", "claude idle", "claude shell", "claude waiting: ...",
    "zsh" (at its prompt or in a builtin), "running make" or "no window"."""
    if not pane:
        return "no window"
    kind, session, _ = foreground(pane, procs)
    if session:
        return f"claude {session.get('status') or '?'}" + (f": {w}" if (w := session.get("waitingFor")) else "")
    return kind if kind == "zsh" else f"running {kind}"


def note_session(con, wid, pane, procs):
    """Remember the claude running in the worker: its session file is gone once it exits."""
    _, session, _ = foreground(pane, procs)
    if session:
        con.execute("UPDATE workers SET claude_session = ?, claude_dir = ? WHERE id = ?",
                    (session["sessionId"], session.get("cwd"), wid))


def last_command(pane):
    """(start time, text without whitespace, exit status) of the last command zsh finished, or None.

    Written by _servant_precmd in zsh/async.zsh; a zsh older than that function has none.
    """
    parts = pane["@servant-last"].split(" ")
    return (int(parts[0]), parts[1], parts[2]) if len(parts) == 3 else None


def find(con, key):
    """An open worker by ID (w12) or by name."""
    m = re.fullmatch(r"w(\d+)", key)
    if m:
        rows = con.execute("SELECT * FROM workers WHERE id = ?", (int(m.group(1)),)).fetchall()
    else:
        rows = con.execute("SELECT * FROM workers WHERE name = ? AND finished_at IS NULL", (key,)).fetchall()
    if not rows:
        die(f"no such worker: {key}", 3)
    if len(rows) > 1:
        die(f"several workers are named {key}: " + ", ".join(f"w{r['id']}" for r in rows), 3)
    return rows[0]


def sync_names(con, panes):
    """The user may rename a worker's window; the ledger follows."""
    for r in con.execute("SELECT id, name FROM workers WHERE finished_at IS NULL").fetchall():
        pane = panes.get(r["id"])
        if pane and pane["window_name"] != r["name"]:
            con.execute("UPDATE workers SET name = ? WHERE id = ?", (pane["window_name"], r["id"]))
            log(con, r["id"], "renamed-by-user", f"{r['name']} -> {pane['window_name']}")


def refuse_taken(name):
    for line in tmux("list-windows", "-a", "-F", SEP.join(("#{window_index}", "#{window_name}"))).splitlines():
        index, _, other = line.partition(SEP)
        if other == name:
            die(f"window {index} is already named {name}", 4)


def mark(pane, wid):
    # @servant-window is for the status line only. The mark that decides ownership is a
    # pane option: a window option would also match panes the user splits off.
    tmux("set-option", "-p", "-t", pane, "@servant-id", f"w{wid}", ";",
         "set-option", "-w", "-t", pane, "@servant-window", "1", ";",
         "set-option", "-w", "-t", pane, "@manual-rename", "1")


def insert(con, a, name, directory, origin):
    wid = con.execute(
        "INSERT INTO workers (name, dir, origin, purpose, url, next, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (name, directory, origin, a.purpose, a.url, a.next, now())).lastrowid
    log(con, wid, "created" if origin == "servant" else "adopted", a.purpose)
    return wid


def squash(s):
    """Text without whitespace: the screen wraps and indents what was pasted."""
    return "".join(s.split())


def screen(pane):
    """The visible lines, each a list of (character, dim, bold)."""
    lines, line, dim, bold = [], [], False, False
    out = re.sub(r"\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|[\x0e\x0f]", "", tmux("capture-pane", "-e", "-p", "-t", pane))
    for token in re.findall(r"\x1b\[[0-9;:]*m|[^\x1b]|\x1b", out):
        if token == "\n":
            lines.append(line)
            line = []
        elif len(token) == 1:
            line.append((token, dim, bold))
        else:
            codes = token[2:-1].split(";")
            while codes:
                c = codes.pop(0)
                if c in ("38", "48", "58"):  # a colour: its arguments are not attributes
                    del codes[:2 if codes[:1] == ["5"] else 4]
                elif c in ("", "0", "22"):
                    dim = bold = False
                elif c == "1":
                    bold = True
                elif c == "2":
                    dim = True
    return lines + [line]


def claude_input(pane):
    """The text in claude's input box, or None when the box is not on the screen.

    The box is the last pair of horizontal rules with a prompt sign after the first.
    Dim text is a suggestion, not input.
    """
    lines = screen(pane)
    rules = [i for i, line in enumerate(lines) if "".join(c for c, _, _ in line).startswith("──")]
    if len(rules) < 2:
        return None
    box = [cell for line in lines[rules[-2] + 1:rules[-1]] for cell in line]
    if not box or box[0][0] != "❯":
        return None
    return squash("".join(c for c, dim, _ in box[1:] if not dim))


def zsh_input(pane):
    """The text after the prompt of zsh, or None when zsh shows no prompt.

    The prompt (PROMPT in zsh/sync.zsh) ends with the only bold "$" or "#" on its line.
    """
    lines = screen(pane)
    for i in range(len(lines) - 1, -1, -1):
        for j, (c, _, bold) in enumerate(lines[i]):
            if bold and c in "$#" and lines[i][0][0] == "[":
                rest = lines[i][j + 1:] + [cell for line in lines[i + 1:] for cell in line]
                return squash("".join(c for c, _, _ in rest))
    return None


def human_inputs(session_id):
    """[(time, text)] of what was typed into a claude session, by the user or by `send`.

    Claude Code records both alike; only the text tells them apart.
    """
    found = []
    for path in SESSIONS.parent.glob(f"projects/*/{session_id}.jsonl"):
        for line in path.read_text(errors="replace").splitlines():
            try:
                r = json.loads(line)
                if r.get("isSidechain") or not r.get("timestamp"):
                    continue
                at = datetime.fromisoformat(r["timestamp"].replace("Z", "+00:00"))
                queued = r.get("attachment") or {}
                if r.get("type") == "user":
                    text, origin = r["message"]["content"], r.get("origin")
                elif queued.get("type") == "queued_command":  # typed while claude was busy
                    text, origin = queued["prompt"], queued.get("origin")
                elif r.get("subtype") == "local_command":  # /model, /context and the like
                    text, origin = r["content"], None
                else:
                    continue
            except (ValueError, KeyError, TypeError, AttributeError):
                continue
            if isinstance(text, list):
                text = "\n".join(b.get("text", "") for b in text if isinstance(b, dict))
            # A paste of more than a few lines is recorded inside these marks.
            text = re.sub(r'</?pasted_content id="[^"]*">', "", str(text))
            command = re.search(r"<command-name>(.*?)</command-name>", text, re.S)
            shell = re.match(r"<bash-input>(.*?)</bash-input>", text, re.S)
            if command:
                args = re.search(r"<command-args>(.*?)</command-args>", text, re.S)
                text = f"{command[1]} {args[1] if args else ''}".strip()
            elif shell:
                text = "!" + shell[1]
            elif (origin or {}).get("kind") != "human":
                continue
            found.append((at, text))
    return found


def user_input(con, wid, pane, session):
    """What the user typed into the worker since our last send: they may have changed the plan.

    For zsh only the last command is known, which is enough: ours would be the last.
    """
    last = con.execute("SELECT at, kind, body FROM events WHERE worker_id = ? AND kind IN "
                       "('created', 'adopted', 'sent-claude', 'sent-zsh') ORDER BY id DESC LIMIT 1", (wid,)).fetchone()
    since = datetime.fromisoformat(last["at"])
    if session:
        ours = squash(last["body"]) if last["kind"] == "sent-claude" else None
        return [t for at, t in human_inputs(session["sessionId"]) if at >= since and squash(t) != ours]
    ours = squash(last["body"])[:COMMAND_LIMIT] if last["kind"] == "sent-zsh" else None
    command = last_command(pane)
    return [command[1]] if command and command[0] >= since.timestamp() and command[1] != ours else []


def see(con, wid, state):
    con.execute("UPDATE workers SET seen = ?, seen_at = ? WHERE id = ?", (state, now(), wid))


def cursor(pane):
    return tmux("display-message", "-p", "-t", pane, "#{history_size} #{cursor_y} #{cursor_x} #{alternate_on}")


def wait_for(check, seconds):
    end = time.monotonic() + seconds
    while not (ok := check()) and time.monotonic() < end:
        time.sleep(0.1)
    return ok


def cmd_send(a):
    text = "" if sys.stdin.isatty() else sys.stdin.read().strip("\n")
    if not text.strip():
        die("give the text on standard input", 2)
    if any(not c.isprintable() and c not in "\n\t" for c in text):
        die("the text has control characters", 2)
    if a.to == "claude" and text.startswith("!"):
        die("a leading ! switches claude to its shell mode; send commands to zsh", 2)
    read = claude_input if a.to == "claude" else zsh_input

    # One transaction from the checks to Enter, so that two sends never interleave.
    with ledger() as con:
        panes = worker_panes()
        sync_names(con, panes)
        r = find(con, a.worker)
        wid = r["id"]
        if r["finished_at"] or wid not in panes:
            die(f"w{wid} has no window", 3)
        window = panes[wid]
        pane = window["pane_id"]

        def refuse(why):
            die(f"w{wid}: nothing typed, {why}", NOT_READY)

        # Keys sent to a pane in copy mode go to copy mode; synchronized panes all get them.
        if tmux("display-message", "-p", "-t", pane, "#{pane_in_mode}#{pane_synchronized}") != "00":
            refuse("the pane is in copy mode or synchronized with others")
        front = foreground(window, processes())
        if front[0] != a.to:  # a new zsh runs mise and others for a moment
            time.sleep(2)
            front = foreground(window, processes())
        kind, session, vault = front
        if kind != a.to:
            refuse(f"{kind} is running there, not {a.to}")
        if a.to == "zsh" and (vault or a.profile):
            words = vault.split(" -- ")[0].split() if vault else []
            if not a.profile or a.profile not in words:
                refuse(f"--profile is {a.profile or 'not given'}, but zsh runs in: {vault or 'no aws-vault'}")
        if session:
            note_session(con, wid, window, processes())
        if session and session.get("status") not in AT_PROMPT:
            refuse(f"claude is {session.get('status')}")
        draft = read(pane)
        if draft is None:
            refuse(f"the input line of {a.to} is not on the screen")
        if draft:
            refuse(f"there is unsent text in the input line: {draft[:80]}")
        if not a.after_user_input and (typed := user_input(con, wid, window, session)):
            die(f"w{wid}: nothing typed, the user has typed here since the last send:\n"
                + "\n".join("  " + " ".join(t.split())[:100] for t in typed[-5:]), USER_TYPED)

        buffer = f"servant-w{wid}"
        tmux("load-buffer", "-b", buffer, "-", stdin=text)
        tmux("paste-buffer", "-p", "-d", "-b", buffer, "-t", pane)

        def arrived():
            shown = read(pane)
            # claude folds a long paste into a label.
            return shown == squash(text) or (a.to == "claude" and shown and
                                             re.fullmatch(r"\[Pastedtext#\d+(\+\d+lines)?\]", shown))
        if not wait_for(arrived, 5):
            die(f"w{wid}: typed but not submitted, the input line differs from the text: {(read(pane) or '')[:80]}", UNSURE)
        log(con, wid, f"sent-{a.to}", text)
        see(con, wid, SENT if a.to == "zsh" else "claude busy")
        sent = datetime.fromisoformat(now())
        before = cursor(pane)
        tmux("send-keys", "-t", pane, "Enter")

    leaving = a.to == "claude" and text.strip() == "/exit"

    def taken():
        if a.to == "zsh":
            return cursor(pane) != before
        kind, current, _ = foreground(window, processes())
        if leaving:
            gone = kind == "zsh"  # not before: the SessionEnd hooks outlive claude
        else:
            gone = not current or current["sessionId"] != session["sessionId"]  # /clear
        if gone:
            with ledger() as con:
                see(con, wid, None)
        if gone or leaving:
            return gone
        return any(at >= sent and squash(t) == squash(text) for at, t in human_inputs(session["sessionId"]))
    if not wait_for(taken, 30 if leaving else 10):
        with ledger() as con:
            log(con, wid, "send-unconfirmed")
        die(f"w{wid}: submitted, but {a.to} shows no sign of having taken it", UNSURE)
    print(f"w{wid} {r['name']}: sent to {a.to}" + (f" in {vault.split(' -- ')[0]}" if vault else ""))


def look(con, a, pending):
    """One round of `watch`: the lines to report. pending holds the changes seen only once."""
    reports = []
    panes, procs = worker_panes(), processes()
    sync_names(con, panes)
    for r in con.execute("SELECT * FROM workers WHERE finished_at IS NULL ORDER BY id").fetchall():
        wid, seen, pane = r["id"], r["seen"], panes.get(r["id"])
        state = state_of(pane, procs)
        if pane:
            note_session(con, wid, pane, procs)
        since = datetime.fromisoformat(r["seen_at"]).timestamp() if r["seen_at"] else 0
        command = last_command(pane) if pane else None
        what = state
        if state == seen:
            pending.pop(wid, None)
            if state != "claude busy" or time.time() - since < a.busy_after:
                continue
            what = f"claude has been busy for {a.busy_after // 60} minutes"
        elif state == f"running {NO_SESSION}":
            if seen != SENT or time.time() - since < STARTUP_SECONDS:
                continue
            what = "claude has not finished starting"
        elif state == "claude busy" or (seen is None and not state.startswith("claude waiting")):
            see(con, wid, state)
            continue
        elif state.startswith("running"):
            # After claude, these are its SessionEnd hooks: "claude ended" comes with zsh.
            if seen != SENT and not (seen or "").startswith("claude"):
                see(con, wid, state)
            continue
        elif seen == SENT and state == "zsh" and command and command[0] < since:
            continue  # a builtin or function of ours still runs inside zsh
        elif pending.get(wid) != state:  # claude is idle for a moment between two turns
            pending[wid] = state
            continue
        else:
            _, session, _ = foreground(pane, procs) if pane else (None, None, None)
            if pane and user_input(con, wid, pane, session):
                see(con, wid, state)  # the user is working there and knows
                continue
            if state == "claude shell":
                what = "claude is idle, and a background command of its own still runs"
            elif state == "zsh":
                what = "claude ended" if seen and seen.startswith("claude") else "the command ended"
                if command and command[0] >= since and seen == SENT:
                    what += f" with status {command[2]}"
        see(con, wid, state)
        log(con, wid, "noticed", what)
        reports.append(f"w{wid} {r['name']}: {what}")
    return reports


def cmd_watch(a):
    STATE.mkdir(parents=True, exist_ok=True)
    with open(STATE / "watch.lock", "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            die("another watch is running", 1)
        servant, pending = os.environ.get("CLAUDE_PID"), {}
        while True:
            if servant and servant not in processes():
                die("the servant session is gone", 1)
            with ledger() as con:
                reports = look(con, a, pending)
            if reports:
                print("\n".join(reports))
                return
            time.sleep(a.interval)


def cmd_new(a):
    check_name(a.name)
    directory = Path(a.dir).expanduser()
    if not directory.is_dir():
        die(f"no such directory: {directory}", 2)
    directory = str(directory.resolve())
    with ledger() as con:
        sync_names(con, worker_panes())
        refuse_taken(a.name)
        wid = insert(con, a, a.name, directory, "servant")
        # -d: never take the user's focus.
        pane = tmux("new-window", "-d", "-P", "-F", "#{pane_id}", "-t", f"={TMUX_SESSION}:",
                    "-c", directory, "-n", a.name)
        try:
            mark(pane, wid)
            # In case the new shell renamed the window before @manual-rename was set.
            tmux("rename-window", "-t", pane, "--", a.name)
        except SystemExit:
            # Created a moment ago by this call, and nothing has run in it.
            subprocess.run(["tmux", "kill-pane", "-t", pane], capture_output=True, timeout=10)
            raise
    wait_for(lambda: zsh_input(pane) == "", 5)  # so that a send right after this finds the prompt
    print(f"w{wid}\t{a.name}\t{pane}\t{directory}")


def resolve_window(key):
    """The one pane meant by a window name, :<window index> or %<pane number>."""
    panes = all_panes()
    if key.startswith("%"):
        hits = [p for p in panes if p["pane_id"] == key]
    elif re.fullmatch(r":\d+", key):
        hits = [p for p in panes if p["session_name"] == TMUX_SESSION and p["window_index"] == key[1:]]
    else:
        hits = [p for p in panes if p["window_name"] == key]
    if not hits:
        die(f"no such window: {key}", 3)
    if len(hits) > 1:
        lines = [f"  {p['pane_id']}  window {p['window_index']}  {p['window_name']}  "
                 f"{p['pane_current_command']}  {p['pane_current_path']}" for p in hits]
        die(f"{key} matches several panes, name one by its pane ID:\n" + "\n".join(lines), 4)
    return hits[0]


def cmd_adopt(a):
    with ledger() as con:
        sync_names(con, worker_panes())
        pane = resolve_window(a.window)
        if pane["pane_id"] == os.environ.get("TMUX_PANE"):
            die("this is the servant's own pane", 2)
        if pane["@servant-id"]:
            die(f"already managed as {pane['@servant-id']}", 1)
        # The user's window keeps its name; `set --name` renames it on request.
        wid = insert(con, a, pane["window_name"], pane["pane_current_path"], "user")
        mark(pane["pane_id"], wid)
    print(f"w{wid}\t{pane['window_name']}\t{pane['pane_id']}\t{pane['pane_current_path']}")


def cmd_release(a):
    with ledger() as con:
        panes = worker_panes()
        sync_names(con, panes)
        r = find(con, a.worker)
        pane = panes.get(r["id"])
        if not pane:
            die(f"w{r['id']} has no window; use finish", 1)
        con.execute("UPDATE workers SET finished_at = ? WHERE id = ?", (now(), r["id"]))
        log(con, r["id"], "released")
        args = ["set-option", "-pu", "-t", pane["pane_id"], "@servant-id"]
        if not any(p["window_id"] == pane["window_id"] for i, p in panes.items() if i != r["id"]):
            args += [";", "set-option", "-wu", "-t", pane["pane_id"], "@servant-window"]
        tmux(*args)
    print(f"w{r['id']} released: {pane['window_name']} is the user's window")


def snapshot(con, include_finished):
    panes, procs = worker_panes(), processes()
    sync_names(con, panes)
    where = "" if include_finished else "WHERE finished_at IS NULL"
    for wid, pane in panes.items():
        note_session(con, wid, pane, procs)
    out = []
    for r in con.execute(f"SELECT * FROM workers {where} ORDER BY id").fetchall():
        w = dict(r, id=f"w{r['id']}")
        pane = panes.get(r["id"])
        w["pane"] = pane["pane_id"] if pane else None
        w["window"] = f"{pane['session_name']}:{pane['window_index']}" if pane else None
        w["cwd"] = pane["pane_current_path"] if pane else None
        w["state"] = "finished" if r["finished_at"] else state_of(pane, procs)
        out.append(w)
    return out


def cmd_list(a):
    with ledger() as con:
        workers = snapshot(con, a.all)
    if a.json:
        print(json.dumps(workers, ensure_ascii=False, indent=1))
        return
    if not workers:
        print("no workers")
        return
    rows = [("ID", "NAME", "WINDOW", "ORIGIN", "STATE", "PURPOSE", "NEXT")]
    rows += [(w["id"], w["name"], w["window"] or "-", w["origin"], w["state"], w["purpose"], w["next"] or "-") for w in workers]
    widths = [max(width(r[i]) for r in rows) for i in range(len(rows[0]))]
    for r in rows:
        print("  ".join(c + " " * (n - width(c)) for c, n in zip(r, widths)).rstrip())


def cmd_show(a):
    with ledger() as con:
        sync_names(con, worker_panes())
        wid = find(con, a.worker)["id"]
        w = next(x for x in snapshot(con, True) if x["id"] == f"w{wid}")
        events = con.execute("SELECT at, kind, body FROM events WHERE worker_id = ? ORDER BY id DESC LIMIT 20",
                             (wid,)).fetchall()
    for k in ("id", "name", "state", "window", "pane", "origin", "dir", "cwd", "purpose", "url", "next", "claude_session", "claude_dir",
              "created_at", "finished_at"):
        print(f"{k}: {w[k] or '-'}")
    for e in reversed(events):
        print(f"  {e['at']}  {e['kind']}  {' '.join(e['body'].split())[:200]}".rstrip())


def cmd_set(a):
    changes = {k: v for k in ("purpose", "url", "next", "name") if (v := getattr(a, k)) is not None}
    if not changes:
        die("nothing to set", 2)
    with ledger() as con:
        panes = worker_panes()
        sync_names(con, panes)
        r = find(con, a.worker)
        if r["finished_at"]:
            die(f"w{r['id']} is finished", 1)
        if changes.get("name") == r["name"]:
            del changes["name"]
        if "name" in changes:
            check_name(changes["name"])
            refuse_taken(changes["name"])
        for k, v in changes.items():
            con.execute(f"UPDATE workers SET {k} = ? WHERE id = ?", (v, r["id"]))
            log(con, r["id"], f"set-{k}", v)
        if "name" in changes and r["id"] in panes:
            tmux("rename-window", "-t", panes[r["id"]]["pane_id"], "--", changes["name"])
    print(f"w{r['id']} updated")


def cmd_finish(a):
    with ledger() as con:
        r = find(con, a.worker)
        if r["id"] in worker_panes():
            die(f"w{r['id']} still has a window; the user closes it first", 1)
        if not r["finished_at"]:
            con.execute("UPDATE workers SET finished_at = ? WHERE id = ?", (now(), r["id"]))
            log(con, r["id"], "finished")
    print(f"w{r['id']} finished")


def main():
    p = argparse.ArgumentParser(prog="worker.py")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("new", help="create a window and record it")
    s.add_argument("name")
    s.add_argument("--dir", required=True)
    s.add_argument("--purpose", required=True)
    s.add_argument("--url", default="")
    s.add_argument("--next", default="")
    s.set_defaults(f=cmd_new)
    s = sub.add_parser("adopt", help="manage a window the user made")
    s.add_argument("window", help="window name, :<window index> or %%<pane number>")
    s.add_argument("--purpose", required=True)
    s.add_argument("--url", default="")
    s.add_argument("--next", default="")
    s.set_defaults(f=cmd_adopt)
    s = sub.add_parser("release", help="hand a worker's window to the user, leaving it open")
    s.add_argument("worker")
    s.set_defaults(f=cmd_release)
    s = sub.add_parser("send", help="type the text on standard input into a worker and submit it")
    s.add_argument("worker")
    s.add_argument("--to", required=True, choices=("claude", "zsh"), help="the program that must be reading the keys")
    s.add_argument("--profile", help="the aws-vault profile zsh must be running in")
    s.add_argument("--after-user-input", action="store_true",
                   help="send although the user has typed into this worker since the last send")
    s.set_defaults(f=cmd_send)
    s = sub.add_parser("watch", help="wait until a worker needs attention, print why, and exit")
    s.add_argument("--interval", type=float, default=5, help="seconds between two looks")
    s.add_argument("--busy-after", type=int, default=900, help="report a claude busy for this many seconds")
    s.set_defaults(f=cmd_watch)
    s = sub.add_parser("list", help="every open worker with its current state")
    s.add_argument("--all", action="store_true", help="include finished workers")
    s.add_argument("--json", action="store_true")
    s.set_defaults(f=cmd_list)
    s = sub.add_parser("show", help="one worker with its last 20 events")
    s.add_argument("worker")
    s.set_defaults(f=cmd_show)
    s = sub.add_parser("set", help="change the record, and the window name with --name")
    s.add_argument("worker")
    for k in ("purpose", "url", "next", "name"):
        s.add_argument(f"--{k}")
    s.set_defaults(f=cmd_set)
    s = sub.add_parser("finish", help="close the record of a worker whose window is gone")
    s.add_argument("worker")
    s.set_defaults(f=cmd_finish)
    a = p.parse_args()
    a.f(a)


if __name__ == "__main__":
    main()

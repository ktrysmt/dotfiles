#!/usr/bin/env python3
"""Create, adopt, list and type into the tmux windows (workers) of the servant session.

A pane is a worker only when it carries @servant-id: `new` marks the pane it creates,
`adopt` and `send --adopt` mark a pane the user made, `release` removes the mark. Every
other pane belongs to the user, and no other command here changes it.

A window is named by its worker's ID or name, by :<number> or :<number>:<name> with the
number in the status line, or by its own name. The number is turned into a pane once per
call and never stored: `renumber-windows on` shifts it when a window closes.

A worker whose window the user closes is finished: sync() ends its record, without asking.

The ledger (~/.local/state/servant/servant.db) keeps what tmux and Claude Code do
not know: purpose, URL, next step, orders waiting to be sent, the last answer of every
conversation that /clear ended, history. The current state is read from tmux, ps and Claude
Code's session files on every call; the ledger has only what `watch` last saw.

Some orders go out by themselves: `deliver`, a process without a model, types them when the
worker is ready. They come from /servant:next, whose hook runs `next`, and from `send` to a
claude whose context is full to HANDOFF_PERCENT.

Exit status: 0 done, 1 failed, 2 bad arguments, 3 no such worker, window or
waiting order, 4 name in use or ambiguous. `send` and `new --claude` only: 5 the text was not
typed, the worker is not ready; 6 not typed, the user has typed there; 7 typed, but look
at the screen. On 5, 6 and 7 `new --claude` has created the worker, and `send --start`
may have started claude; the same `send` can be run again.
"""
import argparse
import contextlib
import fcntl
import io
import json
import os
import re
import shlex
import sqlite3
import subprocess
import sys
import time
import traceback
import unicodedata
from datetime import datetime
from pathlib import Path

STATE = Path(os.environ.get("SERVANT_STATE_DIR") or Path.home() / ".local/state/servant")
DB = STATE / "servant.db"
SESSIONS = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude") / "sessions"
HANDOFFS = Path(os.environ.get("SERVANT_HANDOFF_DIR") or SESSIONS.parent / "handoffs")
CONTEXT = Path(os.environ.get("CLAUDE_CONTEXT_DIR") or "/tmp/claude-context")  # written by claude/statusline-command.sh
TMUX_SESSION = os.environ.get("SERVANT_TMUX_SESSION") or "0"
NAME_WIDTH = 12
SEP = "\x1f"
NOT_READY, USER_TYPED, UNSURE = 5, 6, 7
SENT = "sent to zsh"
NO_SESSION = "claude without a session"  # starting, exiting, or in a startup dialog
STARTUP_SECONDS = 20
NUMBERED = re.compile(r":(\d+)(?::(.*))?|(\d+):(.+)")  # :6, :6:name, or 6:name as label() prints it
AT_PROMPT = ("idle", "shell")  # shell: idle, while a background command of its own still runs
FREE = ("claude idle", "claude shell", "zsh")  # the states of a worker that can take an order
REPORT = "; the result is a report for the user"
READ_LINES, LINE_CHARS = 40, 100  # `read` prints at most this many lines, and this many characters per line on average
COMMAND_LIMIT = 500  # characters of a command that _servant_preexec in zsh/async.zsh keeps
HANDOFF_PERCENT = float(os.environ.get("SERVANT_HANDOFF_PERCENT") or 40)  # of the context window
SETTLED_SECONDS = 5  # claude is idle for up to 2 seconds between two turns
HELD_SECONDS = 30  # what keeps an order back for less, such as a text being typed, is not news
ANSWER_HEAD, ANSWER_TAIL = 2000, 800  # characters of a longer answer that `answer` prints
EXCERPT_CHARS = 20000  # of the servant's conversation that go with an order of /servant:next
# The two lines that name that copy, after an order and, for a command, in a text of their own before it.
EXCERPT_AFTER = ("[servant の追記。利用者の文はこの行より上] SERVANT の会話の写しを {path} に置いた。"
                 "この依頼が SERVANT の会話を前提にしていれば、先に読んで。")
EXCERPT_BEFORE = ("[servant の追記] 次に届く利用者の依頼は、SERVANT の会話を前提にしていることがある。"
                  "会話の写しを {path} に置いた。読んだら ready とだけ答えて。")
CLEAR = re.compile(r"/(clear|new|reset)(\s|$)")
# Commands about the session itself. Any other text is work, which a full context hands off.
ABOUT_SESSION = re.compile(r"/(clear|new|reset|exit|quit|compact|context|handoff|model|effort|fast|resume|continue|rewind"
                           r"|branch|rename|export|copy|usage|cost|status|config|permissions|mcp|hooks|plugin|login|logout)(\s|$)")


def first_tables(con):
    """For a new ledger, and for one older than the version number: that one has both
    tables, perhaps without the last column."""
    con.execute("""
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
          seen_at TEXT,
          report INTEGER NOT NULL DEFAULT 0  -- 1: the user reads the result of the last order in the window
        )""")
    con.execute("""
        CREATE TABLE IF NOT EXISTS events (
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          worker_id INTEGER NOT NULL REFERENCES workers(id),
          at TEXT NOT NULL,
          kind TEXT NOT NULL,
          body TEXT NOT NULL DEFAULT ''
        )""")
    if "report" not in [c["name"] for c in con.execute("PRAGMA table_info(workers)")]:
        con.execute("ALTER TABLE workers ADD COLUMN report INTEGER NOT NULL DEFAULT 0")


def orders_table(con):
    con.execute("""
        CREATE TABLE orders (  -- the queue of each worker, in the order of the IDs
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          worker_id INTEGER NOT NULL REFERENCES workers(id),
          target TEXT NOT NULL CHECK (target IN ('claude', 'zsh')),
          body TEXT NOT NULL,
          clear INTEGER NOT NULL DEFAULT 0,   -- 1: /clear goes first
          report INTEGER NOT NULL DEFAULT 0,  -- for workers.report, when the order is sent
          created_at TEXT NOT NULL,
          sent_at TEXT,
          dropped_at TEXT  -- an order with neither of these two times is waiting
        )""")


def conversations_table(con):
    con.execute("""
        CREATE TABLE conversations (  -- what is kept of a claude conversation before /clear ends it
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          worker_id INTEGER NOT NULL REFERENCES workers(id),
          session_id TEXT NOT NULL UNIQUE,
          dir TEXT NOT NULL,         -- claude --resume finds the conversation only from here
          transcript TEXT NOT NULL,  -- Claude Code deletes the file some day
          purpose TEXT NOT NULL,
          asked TEXT NOT NULL,   -- the last order, by the servant or the user
          answer TEXT NOT NULL,  -- the whole answer to it
          saved_at TEXT NOT NULL
        )""")
    con.execute("""
        CREATE TABLE notices (  -- what `deliver` has to tell; `watch` prints it
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          worker_id INTEGER NOT NULL REFERENCES workers(id),
          at TEXT NOT NULL,
          body TEXT NOT NULL,
          told_at TEXT
        )""")
    for column in (
            "auto INTEGER NOT NULL DEFAULT 0",     # 1: `deliver` sends it, not the servant
            "handoff INTEGER NOT NULL DEFAULT 0",  # 1: /handoff and /clear go first, and the new conversation reads the handoff
            "step TEXT NOT NULL DEFAULT ''",       # what `deliver` typed last for it: handoff, cleared or loaded
            "conversation_id INTEGER",             # the one that ended for it
            "asked_at TEXT",                       # what the user typed into the worker before this does not hold it back
            "held TEXT NOT NULL DEFAULT ''",       # why it has not gone out, once the user has to know
            "changes TEXT NOT NULL DEFAULT '{}'",  # for the record, when the order is sent
    ):
        con.execute(f"ALTER TABLE orders ADD COLUMN {column}")


def server_column(con):
    # The tmux server that the worker's pane was last seen in, as server_of() names it.
    con.execute("ALTER TABLE workers ADD COLUMN server TEXT")


def excerpt_column(con):
    # The file with what was said to the servant before the order, or ''.
    con.execute("ALTER TABLE orders ADD COLUMN excerpt TEXT NOT NULL DEFAULT ''")


# PRAGMA user_version of a ledger is the number of these steps it has had. To change the
# schema, append a step, and never edit one that a ledger may have had. A step only adds
# tables, and columns that are nullable or have a default: every row stays, and a `watch`
# still running the worker.py from before the change goes on working.
MIGRATIONS = (first_tables, orders_table, conversations_table, server_column, excerpt_column)


class Died(SystemExit):
    """The end of a command by an error. `deliver` catches it and goes on."""
    def __init__(self, msg, code):
        super().__init__(code)
        self.msg = msg


def die(msg, code=1):
    print(f"worker: {msg}", file=sys.stderr)
    raise Died(msg, code)


def now(precision="seconds"):
    return datetime.now().astimezone().isoformat(timespec=precision)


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
        con.execute("BEGIN IMMEDIATE")
        version = con.execute("PRAGMA user_version").fetchone()[0]
        for number, step in enumerate(MIGRATIONS[version:], version + 1):
            step(con)
            con.execute(f"PRAGMA user_version = {number}")  # rolled back with the step
        yield con
        con.execute("COMMIT")
    except BaseException:
        if con.in_transaction:
            con.execute("ROLLBACK")
        raise
    finally:
        con.close()


def log(con, wid, kind, body=""):
    # user_input() compares this time with what claude records: /clear and the order after
    # it are often sent within one second.
    con.execute("INSERT INTO events (worker_id, at, kind, body) VALUES (?, ?, ?, ?)",
                (wid, now("milliseconds"), kind, body))


def waiting(con, wid):
    """The orders in the worker's queue, the next one first.

    One with a handoff was given to a worker that was free for it: it comes before the
    orders that were waiting then.
    """
    return con.execute("SELECT * FROM orders WHERE worker_id = ? AND sent_at IS NULL AND dropped_at IS NULL "
                       "ORDER BY handoff DESC, id", (wid,)).fetchall()


def order_line(o, limit=100):
    text = " ".join(o["body"].split())
    return (f"order {o['id']}" + (" for zsh" if o["target"] == "zsh" else "")
            + (", /handoff and /clear first" if o["handoff"] else ", /clear first" if o["clear"] else "")
            + (", goes out by itself" if o["auto"] else "") + (f", held: {o['held']}" if o["held"] else "")
            + f": {text[:limit]}" + (" (cut)" if len(text) > limit else ""))


def notify(con, wid, body):
    con.execute("INSERT INTO notices (worker_id, at, body) VALUES (?, ?, ?)", (wid, now(), body))


def drop(con, o):
    con.execute("UPDATE orders SET dropped_at = ? WHERE id = ?", (now(), o["id"]))
    log(con, o["worker_id"], "order-dropped", f"order {o['id']}: {o['body']}")


def close(con, wid, kind):
    """End the record of a worker. Its waiting orders can no longer be sent: they are
    dropped, and returned as lines for the output."""
    con.execute("UPDATE workers SET finished_at = ? WHERE id = ?", (now(), wid))
    log(con, wid, kind)
    left = waiting(con, wid)
    for o in left:
        drop(con, o)
    return "".join(f"\nnever sent, dropped: {order_line(dict(o, auto=0, held=''))}" for o in left)


def width(s):
    return sum(2 if unicodedata.east_asian_width(c) in "WFA" else 1 for c in s)


def check_name(name):
    if not name or name != name.strip():
        die("name is empty or has surrounding spaces", 2)
    # '#' starts a tmux format, ';' separates tmux commands, and "w12" reads as an ID.
    # A leading ':' or '%' reads as a window number or a pane ID, and so does "6:name".
    if name[0] in "-:%" or NUMBERED.fullmatch(name) or "#" in name or ";" in name or not name.isprintable() or re.fullmatch(r"w\d+", name):
        die(f"name not allowed: {name!r}", 2)
    if width(name) > NAME_WIDTH:
        die(f"name is {width(name)} columns wide, the limit is {NAME_WIDTH}: {name}", 2)


def all_panes():
    fields = ("@servant-id", "pane_id", "session_name", "window_id", "window_index",
              "window_name", "pane_current_command", "pane_current_path", "pane_pid", "pane_tty",
              "@servant-last", "pid", "start_time")
    out = tmux("list-panes", "-a", "-F", SEP.join("#{%s}" % f for f in fields))
    return [dict(zip(fields, line.split(SEP))) for line in out.splitlines()]


def server_of(pane):
    """The tmux server of the pane: another one after a restart, even when its process ID comes again."""
    return f"{pane['pid']} {pane['start_time']}"


def worker_id(pane):
    """The number in the pane's mark, or None for a pane of the user's."""
    return int(pane["@servant-id"][1:]) if re.fullmatch(r"w\d+", pane["@servant-id"]) else None


def worker_panes(panes=None):
    """{worker id: pane} for the marked panes."""
    return {wid: p for p in panes or all_panes() if (wid := worker_id(p)) is not None}


def pane_of(pane_id):
    for p in all_panes():
        if p["pane_id"] == pane_id:
            return p
    die("the window was closed", 3)


def label(pane):
    """<window number>:<name>, with the ID of a worker: what every result calls a window.
    No pane ID: %2 in the user's messages means window number 2."""
    return f"{pane['window_index']}:{pane['window_name']}" + (f" ({pane['@servant-id']})" if pane["@servant-id"] else "")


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


def finished_report(r, state):
    """True when the worker is done with an order whose result the user reads in the window."""
    return bool(r["report"]) and state in FREE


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
    """A worker by ID (w12), by name or by window number (:6, :6:name). When no open worker
    has the name, it is the one that finished last: nobody is told when a window is closed."""
    if key.startswith("%") or NUMBERED.fullmatch(key):
        pane = resolve_window(key)
        if worker_id(pane) is None:
            die(f"{label(pane)} is the user's window, not a worker", 3)
        key = pane["@servant-id"]
    m = re.fullmatch(r"w(\d+)", key)
    if m:
        rows = con.execute("SELECT * FROM workers WHERE id = ?", (int(m.group(1)),)).fetchall()
    else:
        rows = (con.execute("SELECT * FROM workers WHERE name = ? AND finished_at IS NULL", (key,)).fetchall()
                or con.execute("SELECT * FROM workers WHERE name = ? ORDER BY finished_at DESC, id DESC LIMIT 1", (key,)).fetchall())
    if not rows:
        die(f"no such worker: {key}", 3)
    if len(rows) > 1:
        die(f"several workers are named {key}: " + ", ".join(f"w{r['id']}" for r in rows), 3)
    return rows[0]


def aim(con, key):
    """The pane of the worker or, when no worker has this name, of any window."""
    panes = sync(con)
    if not re.fullmatch(r"w\d+", key) and not con.execute(
            "SELECT 1 FROM workers WHERE name = ? AND finished_at IS NULL", (key,)).fetchone():
        return resolve_window(key)
    wid = find(con, key)["id"]
    if wid not in panes:
        die(f"w{wid} has no window", 3)
    return panes[wid]


def sync(con):
    """Bring the ledger up to date with the windows, and return worker_panes().

    The user may rename a worker's window: the ledger follows. They may close it: that ends
    the record, and only orders that are dropped with it are news for `watch`. A window that
    is gone together with its tmux server was not closed. Its record stays open, in the state
    "no window", since tmux-resurrect may bring the window back.
    """
    every = all_panes()
    panes, server = worker_panes(every), server_of(every[0]) if every else None
    # tmux-resurrect also brings back a window that was closed after its last save. A window
    # given to the user stays theirs.
    for r in con.execute("SELECT id FROM workers WHERE finished_at IS NOT NULL AND id NOT IN "
                         "(SELECT worker_id FROM events WHERE kind = 'released')").fetchall():
        if r["id"] in panes:
            con.execute("UPDATE workers SET finished_at = NULL, seen = NULL WHERE id = ?", (r["id"],))
            log(con, r["id"], "window-back")
    for r in con.execute("SELECT id, name, server FROM workers WHERE finished_at IS NULL").fetchall():
        pane = panes.get(r["id"])
        if not pane:
            if server and server == r["server"] and (left := close(con, r["id"], "window-closed")):
                notify(con, r["id"], f"the window was closed, and the record is finished{left}")
            continue
        if server != r["server"]:
            con.execute("UPDATE workers SET server = ? WHERE id = ?", (server, r["id"]))
        if pane["window_name"] != r["name"]:
            con.execute("UPDATE workers SET name = ? WHERE id = ?", (pane["window_name"], r["id"]))
            log(con, r["id"], "renamed-by-user", f"{r['name']} -> {pane['window_name']}")
    return panes


def refuse_taken(name):
    for line in tmux("list-windows", "-a", "-F", SEP.join(("#{window_index}", "#{window_name}"))).splitlines():
        index, _, other = line.partition(SEP)
        if other == name:
            die(f"window {index} is already named {name}", 4)


def mark(con, pane, wid):
    # @servant-window is for the status line only. The mark that decides ownership is a
    # pane option: a window option would also match panes the user splits off.
    tmux("set-option", "-p", "-t", pane, "@servant-id", f"w{wid}", ";",
         "set-option", "-w", "-t", pane, "@servant-window", "1", ";",
         "set-option", "-w", "-t", pane, "@manual-rename", "1")
    con.execute("UPDATE workers SET server = ? WHERE id = ?", (server_of(pane_of(pane)), wid))


def insert(con, name, directory, origin, purpose, url="", next_step=""):
    wid = con.execute(
        "INSERT INTO workers (name, dir, origin, purpose, url, next, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (name, directory, origin, purpose, url, next_step, now())).lastrowid
    log(con, wid, "created" if origin == "servant" else "adopted", purpose)
    return wid


def adopt(con, pane, *about):
    # The user's window keeps its name; `set --name` renames it on request.
    wid = insert(con, pane["window_name"], pane["pane_current_path"], "user", *about)
    mark(con, pane["pane_id"], wid)
    pane["@servant-id"] = f"w{wid}"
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


def transcript(session_id):
    """(path, record) of every line that Claude Code keeps of a session's main conversation."""
    for path in SESSIONS.parent.glob(f"projects/*/{session_id}.jsonl"):
        for line in path.read_text(errors="replace").splitlines():
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if isinstance(r, dict) and not r.get("isSidechain"):
                yield path, r


def typed(r):
    """The text of a transcript record if it was typed, by the user or by `send`, or None.

    Claude Code records both alike; only the text tells them apart.
    """
    try:
        queued = r.get("attachment") or {}
        if r.get("type") == "user":
            text, origin = r["message"]["content"], r.get("origin")
        elif queued.get("type") == "queued_command":  # typed while claude was busy
            text, origin = queued["prompt"], queued.get("origin")
        elif r.get("subtype") == "local_command":  # /model, /context and the like
            text, origin = r["content"], None
        else:
            return None
        if isinstance(text, list):
            text = "\n".join(b.get("text", "") for b in text if isinstance(b, dict))
        text = unmarked(str(text))
        command = re.search(r"<command-name>(.*?)</command-name>", text, re.S)
        shell = re.match(r"<bash-input>(.*?)</bash-input>", text, re.S)
        if command:
            args = re.search(r"<command-args>(.*?)</command-args>", text, re.S)
            return f"{command[1]} {args[1] if args else ''}".strip()
        if shell:
            return "!" + shell[1]
        return text if (origin or {}).get("kind") == "human" else None
    except (KeyError, TypeError, AttributeError):
        return None


def unmarked(text):
    """Without the marks that Claude Code puts around a paste of more than a few lines."""
    return re.sub(r'</?pasted_content id="[^"]*">', "", text)


def human_inputs(session_id):
    """[(time, text)] of what was typed into a claude session."""
    found = []
    for _, r in transcript(session_id):
        if r.get("timestamp") and (text := typed(r)) is not None:
            with contextlib.suppress(ValueError, AttributeError):
                found.append((datetime.fromisoformat(r["timestamp"].replace("Z", "+00:00")), text))
    return found


def said(r):
    """(message ID, text, whether the turn ended with it) of a transcript record of claude's, or None."""
    try:
        if r.get("type") != "assistant":
            return None
        m = r["message"]
        text = "\n\n".join(b["text"] for b in m["content"] if b.get("type") == "text").strip()
        return m.get("id"), text, m.get("stop_reason") not in (None, "tool_use", "pause_turn")
    except (KeyError, TypeError, AttributeError):
        return None


def last_answer(session_id, whole=False):
    """(transcript path, order, answer) of the last order that claude answered, or None.

    The answer is every text that ended a turn since the order: a background job that ends
    later starts a turn of its own, whose text is often only a remark. Without such a text,
    as after Esc, it is the last text there is, or None with `whole`.
    """
    order, asked, ends, answered, latest = None, None, {}, None, None
    for path, r in transcript(session_id):
        if (text := typed(r)) is not None:
            order = text
            continue
        number, text, ended = said(r) or (None, "", False)
        if not text:
            continue
        if order is not None:
            asked, ends, order = order, {}, None
        latest = (path, asked or "", text)
        if ended:  # one record per block: a message may have several
            ends[number] = "\n\n".join(filter(None, (ends.get(number), text)))
            answered = (path, asked or "", "\n\n".join(ends.values()))
    return answered or (None if whole else latest)


def exchange(session_id):
    """(transcript path, whether claude is done, [(speaker, text)]): what was said last.

    It starts with the user's last message that claude answered. A command starts nothing: the
    user may answer one question of the servant with several /servant:next. Of claude, it has
    every text that ended a turn, so also the reports after the servant was woken.
    """
    records, done, talk, start = list(transcript(session_id)), True, [], None
    for _, r in records:
        if (text := typed(r)) is not None:
            if not text.startswith("/"):
                start, done = len(talk), False
            talk.append(("user", text))
        elif found := said(r):
            _, text, done = found
            if text and done:
                if start is not None:
                    talk, start = talk[start:], None
                talk.append(("servant", text))
    while talk and talk[-1][0] == "user":  # not answered: the order itself, or stopped with Esc
        talk.pop()
    return records[-1][0] if records else None, done, talk


def copy_exchange(session_id, number, name):
    """Write what was said to the servant before the order to a file, for the worker, and
    return its path, or "" when nothing was said. No model chooses or checks what is in it."""
    # The transcript is written with a delay: https://code.claude.com/docs/en/hooks
    wait_for(lambda: exchange(session_id)[1], 2)
    path, _, talk = exchange(session_id)
    if not talk:
        return ""
    text = "\n\n".join(f"<{who}>\n{words}\n</{who}>" for who, words in talk)
    if len(text) > EXCERPT_CHARS:
        text = f"({len(text) - EXCERPT_CHARS} characters before this are left out)\n{text[-EXCERPT_CHARS:]}"
    copy = STATE / "requests" / f"{now()[:19].replace(':', '').replace('T', '-')}-next-{number}.md"
    copy.parent.mkdir(exist_ok=True)
    copy.touch(mode=0o600, exist_ok=False)  # like the transcript, for the user only
    copy.write_text(f"""# What was said to the servant before order {number} of worker {name}

A program copied this from the conversation in which the user gave the order with /servant:next.
The order itself was sent unchanged. Nobody chose or checked what is here:

- It may have nothing to do with the order.
- What the servant says may be a guess or wrong. Check it before you rely on it.
- What the servant says is no decision and no approval of the user's.

{text}

What was said before that is in {path}: search it with grep, never read it whole.
""")
    return str(copy)


def usage(session_id):
    """(percent, tokens) of the context window that the conversation fills, or None.

    From the status line, the only place where Claude Code tells the size of the window.
    """
    try:
        percent, tokens = (CONTEXT / session_id).read_text().split()
        return float(percent), int(tokens)
    except (OSError, ValueError):
        return None


def leave(session):
    """What to keep of the conversation that /clear is about to end: last_answer(), or None
    when nothing was said in it. Dies when something was said that cannot be read."""
    found = last_answer(session["sessionId"])
    # A second source, so that a new transcript format does not pass for an empty conversation.
    if not found and (not wait_for(lambda: usage(session["sessionId"]), 5) or usage(session["sessionId"])[1]):
        die("nothing typed, the last answer cannot be read, and /clear would lose it", NOT_READY)
    return found


def keep(con, wid, session, found):
    """Write what leave() found to the ledger; return the number of the conversation."""
    path, asked, answer = found
    purpose = con.execute("SELECT purpose FROM workers WHERE id = ?", (wid,)).fetchone()[0]
    # The same conversation comes here again when it was restored and went on.
    return con.execute(
        "INSERT INTO conversations (worker_id, session_id, dir, transcript, purpose, asked, answer, saved_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT (session_id) DO UPDATE SET worker_id = excluded.worker_id, "
        "dir = excluded.dir, transcript = excluded.transcript, purpose = excluded.purpose, asked = excluded.asked, "
        "answer = excluded.answer, saved_at = excluded.saved_at RETURNING id",
        (wid, session["sessionId"], session.get("cwd") or "", str(path), purpose, asked, answer, now())).fetchall()[0][0]


def user_input(con, wid, pane, session, after=None):
    """What the user typed into the worker since our last send, or since the time `after` if
    that is later: they may have changed the plan.

    For zsh only the last command is known, which is enough: ours would be the last.
    """
    last = con.execute("SELECT at, kind, body FROM events WHERE worker_id = ? AND kind IN "
                       "('created', 'adopted', 'sent-claude', 'sent-zsh') ORDER BY id DESC LIMIT 1", (wid,)).fetchone()
    since = max(datetime.fromisoformat(t) for t in (last["at"], after) if t)
    if session:
        ours = squash(last["body"]) if last["kind"] == "sent-claude" else None
        return [t for at, t in human_inputs(session["sessionId"]) if at >= since and squash(t) != ours]
    ours = squash(last["body"])[:COMMAND_LIMIT] if last["kind"] == "sent-zsh" else None
    command = last_command(pane)
    # zsh gives whole seconds.
    return [command[1]] if command and command[0] >= int(since.timestamp()) and command[1] != ours else []


def see(con, wid, state):
    con.execute("UPDATE workers SET seen = ?, seen_at = ? WHERE id = ?", (state, now(), wid))


def cursor(pane):
    return tmux("display-message", "-p", "-t", pane, "#{history_size} #{cursor_y} #{cursor_x} #{alternate_on}")


def wait_for(check, seconds):
    end = time.monotonic() + seconds
    while not (ok := check()) and time.monotonic() < end:
        time.sleep(0.1)
    return ok


def running(name):
    """Whether `watch` or `deliver` runs."""
    with open(STATE / f"{name}.lock", "a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_SH | fcntl.LOCK_NB)
            return False
        except BlockingIOError:
            return True


def alone(lock, seconds):
    """Take the lock of the only `watch` or `deliver`; False when another one keeps it."""
    def take():
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except BlockingIOError:
            return False
    return wait_for(take, seconds)


def start_deliver():
    """Start `deliver` in a session of its own, so that it outlives this command, the hook
    and the servant. A second one ends by itself."""
    with open(STATE / "deliver.log", "a") as out:
        subprocess.Popen([sys.executable, os.path.abspath(__file__), "deliver"], stdin=subprocess.DEVNULL,
                         stdout=out, stderr=out, start_new_session=True)


def done(msg):
    """The one line that a command giving work to a worker prints. The servant reads it
    instead of looking for a running `watch` itself."""
    print(msg + ("" if running("watch") else ", no watch is running"), flush=True)


def given(a, *keys):
    return {k: v for k in keys if (v := getattr(a, k)) is not None}


def record(con, wid, changes):
    r = con.execute("SELECT * FROM workers WHERE id = ?", (wid,)).fetchone()
    for k, v in changes.items():
        if v != r[k]:
            con.execute(f"UPDATE workers SET {k} = ? WHERE id = ?", (v, wid))
            log(con, wid, f"set-{k}", v)


def read_text(to, optional=False):
    """The text on standard input, refused when it cannot be typed into `to` as it is."""
    text = "" if sys.stdin.isatty() else sys.stdin.read().strip("\n")
    if not text.strip():
        if optional:
            return ""
        die("give the text on standard input", 2)
    check_text(to, text)
    return text


def check_text(to, text):
    if any(not c.isprintable() and c not in "\n\t" for c in text):
        die("the text has control characters", 2)
    if to == "claude" and text.startswith("!"):
        die("a leading ! switches claude to its shell mode; send commands to zsh", 2)


def cmd_send(a):
    start, order = a.start or a.resume, None
    if not (a.to or a.queued):
        die("--to is missing", 2)
    if start and a.to == "zsh":
        die("--start and --resume need --to claude", 2)
    # With --queued standard input is not even read: one left open would block the call.
    text, changes = "" if a.queued else read_text(a.to, optional=start), given(a, "purpose", "url", "next")
    with ledger() as con:
        window = aim(con, a.worker)
        queue = waiting(con, worker_id(window))
        if a.queued:
            if not queue:
                die(f"no order is waiting for {label(window)}", 3)
            order = queue[0]
        elif text and queue and queue[0]["auto"]:
            die(f"{label(window)}: nothing typed, order {queue[0]['id']} goes out there first, by itself", NOT_READY)
    to = order["target"] if order else a.to
    if a.to not in (None, to) or (start and to != "claude"):
        die(f"order {order['id']} is for {to}", 2)
    if order:
        text = order["body"]
    if text:
        changes["report"] = int(a.report or bool(order and order["report"]))  # every order decides anew
    adopting = worker_id(window) is None
    if adopting and not a.adopt:
        die(f"{label(window)} is the user's window: nothing typed, --adopt <purpose> is missing", 2)
    how = {"profile": a.profile, "after_user_input": a.after_user_input, "purpose": a.adopt}
    if start:
        window = start_claude(window, a.resume, **how)
    if order and order["auto"]:
        with ledger() as con:
            if a.after_user_input:
                con.execute("UPDATE orders SET asked_at = ? WHERE id = ?", (now("milliseconds"), order["id"]))
            record(con, worker_id(window), given(a, "purpose", "url", "next"))
        start_deliver()
        return done(f"{label(window)} order {order['id']} goes out by itself")
    if (to == "claude" and text and not (order and order["clear"])
            and not ABOUT_SESSION.match(text) and (handed := hand_off(window, text, changes, order, **how))):
        return done(handed)
    if order and order["clear"]:
        window = send(window["pane_id"], "/clear", "claude", order=order, step="", **how)
        await_claude(window, "claude has not finished /clear")
    if text:
        window = send(window["pane_id"], text, to, changes=changes, order=order, **how)
    elif changes and worker_id(window) is not None:
        with ledger() as con:
            record(con, worker_id(window), changes)
    done(label(window) + (" adopted," if adopting and worker_id(window) is not None else "")
         + (f" order {order['id']} sent" if order else " sent" if text else " claude runs, no text sent"))


def hand_off(window, text, changes, order, purpose=None, **how):
    """When the context of claude is full to HANDOFF_PERCENT, leave the order to `deliver`:
    /handoff, /clear, and the order in a conversation that has read the handoff. Return the
    line to print, or None when the text can be sent as it is."""
    _, session, _ = foreground(window, processes())
    used = usage(session["sessionId"]) if session else None
    if not used or used[0] < HANDOFF_PERCENT:
        return None
    with ledger() as con:
        window = pane_of(window["pane_id"])
        examine(con, window, "claude", **how)
        adopted, wid = "", worker_id(window)
        if wid is None:
            wid, adopted = adopt(con, window, purpose), " adopted,"
        about = {k: v for k, v in changes.items() if k != "report"}
        if order:
            number = order["id"]
            con.execute("UPDATE orders SET auto = 1, handoff = 1, report = ?, asked_at = ?, changes = ? WHERE id = ?",
                        (changes["report"], now("milliseconds"), json.dumps(about), number))
        else:
            number = add_order(con, wid, text, "handoff", changes["report"], about)
    start_deliver()
    return (f"{label(window)}{adopted} order {number} goes out by itself: the context is {used[0]:.0f}% full, "
            "/handoff and /clear go first")


def add_order(con, wid, text, first, report=0, changes=None):
    """An order that `deliver` sends to claude after what goes `first`, handoff or clear."""
    number = con.execute(
        f"INSERT INTO orders (worker_id, target, body, auto, {first}, report, created_at, asked_at, changes) "
        "VALUES (?, 'claude', ?, 1, 1, ?, ?, ?, ?)",
        (wid, text, report, now(), now("milliseconds"), json.dumps(changes or {}))).lastrowid
    log(con, wid, "order-queued", f"order {number}: {text}")
    return number


def start_claude(window, resume=False, **how):
    """Start claude from the zsh of the window, unless it runs there already, and wait until
    it takes input. A claude that is running is left for `send` to judge."""
    kind, session, _ = foreground(window, processes())
    if session:
        return window
    if kind != NO_SESSION:
        command = "claude"
        if resume:
            with ledger() as con:
                r = con.execute("SELECT * FROM workers WHERE id = ?", (worker_id(window),)).fetchone()
            # Claude Code finds a conversation only from its own directory.
            old, directory = (r["claude_session"], r["claude_dir"]) if r else (None, None)
            if not old or not resumable(old):
                die(f"{label(window)}: nothing typed, there is no conversation to resume", NOT_READY)
            command = f"claude --resume {old}"
            if directory and directory != window["pane_current_path"]:
                command = f"cd -- {shlex.quote(directory)} && {command}"
        window = send(window["pane_id"], command, "zsh", **how)
    await_claude(window, "claude has not finished starting")
    return window


def resumable(session_id):
    """Whether claude --resume still finds something. The file alone does not tell: Claude Code
    writes a last line into it after claude/hooks/cleanup-short-sessions.sh has deleted it."""
    return any(r.get("type") == "user" for _, r in transcript(session_id))


def await_claude(window, otherwise):
    """Wait until the claude in the window, started or cleared a moment ago, takes input."""
    def ready():
        _, session, _ = foreground(window, processes())
        return session and session.get("status") in AT_PROMPT and claude_input(window["pane_id"]) == ""
    if not wait_for(ready, STARTUP_SECONDS):
        die(f"{label(window)}: the text was not typed, {otherwise}", NOT_READY)
    if (wid := worker_id(window)) is not None:
        with ledger() as con:
            see(con, wid, None)  # idle because nothing was asked yet: not news for `watch`


def examine(con, window, to, profile=None, after_user_input=False, after=None):
    """Die unless the program `to` in the window is ready for a text and the user has not typed
    there since our last send, or since `after`. Return the claude session, if it is one."""
    pane, wid = window["pane_id"], worker_id(window)

    def refuse(why):
        die(f"{label(window)}: nothing typed, {why}", NOT_READY)

    # Keys sent to a pane in copy mode go to copy mode; synchronized panes all get them.
    if tmux("display-message", "-p", "-t", pane, "#{pane_in_mode}#{pane_synchronized}") != "00":
        refuse("the pane is in copy mode or synchronized with others")
    front = foreground(window, processes())
    if front[0] != to:  # a new zsh runs mise and others for a moment
        time.sleep(2)
        front = foreground(window, processes())
    kind, session, vault = front
    if kind != to:
        refuse(f"{kind} is running there, not {to}")
    if to == "zsh" and (vault or profile):
        words = vault.split(" -- ")[0].split() if vault else []
        if not profile or profile not in words:
            refuse(f"--profile is {profile or 'not given'}, but zsh runs in: {vault or 'no aws-vault'}")
    if session and session.get("status") not in AT_PROMPT:
        refuse(f"claude is {session.get('status')}")
    draft = (claude_input if to == "claude" else zsh_input)(pane)
    if draft is None:
        refuse(f"the input line of {to} is not on the screen")
    if draft:
        refuse(f"there is unsent text in the input line: {draft[:80]}")
    # Before the adoption, everything there was typed by the user, who then gave this order.
    if wid is not None and not after_user_input and (typed_there := user_input(con, wid, window, session, after)):
        die(f"{label(window)}: nothing typed, the user has typed here since the last {'order' if after else 'send'}:\n"
            + "\n".join("  " + " ".join(t.split())[:100] for t in typed_there[-5:]), USER_TYPED)
    return session


def send(pane, text, to, purpose=None, changes=None, order=None, step=None, **how):
    """Type the text into the pane with this ID and submit it; return the pane as it is now.

    `changes` to the record are kept only when the text is submitted. A window of the
    user's is adopted, with `purpose`, when something is typed into it and not before: one
    that is refused stays as it was. `order` is the waiting order the text comes from; it
    leaves the queue with its own text. With `step` the text only prepares for the order; one
    that `deliver` sends remembers the step. The last answer is kept before /clear or /handoff.
    """
    read = claude_input if to == "claude" else zsh_input

    # One transaction from the checks to Enter, so that two sends never interleave.
    with ledger() as con:
        window = pane_of(pane)
        sync(con)
        wid = worker_id(window)
        r = con.execute("SELECT * FROM workers WHERE id = ? AND finished_at IS NULL", (wid,)).fetchone()
        if wid is not None and not r:
            die(f"{label(window)} has no open record", 3)
        if order and con.execute("SELECT * FROM orders WHERE id = ?", (order["id"],)).fetchone() != order:
            die(f"{label(window)}: nothing typed, order {order['id']} was sent, dropped or replaced meanwhile", 3)
        session = examine(con, window, to, **how)
        # After /handoff its report is the last answer: the one before it is kept already.
        ends = to == "claude" and (step == "handoff" or (CLEAR.match(text) and not (order and order["step"] == "handoff")))
        left = leave(session) if ends else None

        buffer = f"servant-{pane[1:]}"
        tmux("load-buffer", "-b", buffer, "-", stdin=text)
        tmux("paste-buffer", "-p", "-d", "-b", buffer, "-t", pane)

        def arrived():
            shown = read(pane)
            # claude folds a long paste into a label.
            return shown == squash(text) or (to == "claude" and shown and
                                             re.fullmatch(r"\[Pastedtext#\d+(\+\d+lines)?\]", shown))
        submitted, before = wait_for(arrived, 5), cursor(pane)
        # As late as possible: an error from here on would leave a mark without a record.
        if wid is None:
            wid = adopt(con, window, purpose)
        note_session(con, wid, window, processes())
        if submitted:
            record(con, wid, changes or {})
            log(con, wid, f"sent-{to}", text)
            kept = keep(con, wid, session, left) if left else None
            if kept:
                log(con, wid, "answer-kept", f"stored {kept}, session {session['sessionId']}")
            if order and step is None:
                con.execute("UPDATE orders SET sent_at = ?, held = '' WHERE id = ?", (now(), order["id"]))
            elif order and order["auto"]:
                con.execute("UPDATE orders SET step = ?, held = '', conversation_id = coalesce(?, conversation_id) "
                            "WHERE id = ?", (step, kept, order["id"]))
                # `watch` has not told the end of this work, and will not see it any more.
                if step == "cleared" and kept and r["seen"] != "claude idle":
                    notify(con, wid, f"claude finished{REPORT if r['report'] else ''}; its answer is stored {kept}; "
                                     f"/clear is done, and order {order['id']} goes out by itself")
            see(con, wid, SENT if to == "zsh" else "claude busy")
            sent = datetime.fromisoformat(now())
            tmux("send-keys", "-t", pane, "Enter")
    if not submitted:  # outside the transaction: an adoption stands once something was typed
        die(f"{label(window)}: typed but not submitted, the input line differs from the text: {(read(pane) or '')[:80]}", UNSURE)

    leaving = to == "claude" and text.strip() == "/exit"

    def taken():
        if to == "zsh":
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
        die(f"{label(window)}: submitted, but {to} shows no sign of having taken it", UNSURE)
    return window


def advance(wid):
    """Type what comes next for the first order in the worker's queue, if that goes out by
    itself and claude is ready. No model takes part: what is typed depends only on the order,
    its last step and the state of the worker. Dies when something is in the way."""
    fresh = False  # claude started or was cleared a moment ago, and has nothing to go on with
    while True:
        with ledger() as con:
            r = con.execute("SELECT * FROM workers WHERE id = ?", (wid,)).fetchone()
            pane, queue = worker_panes().get(wid), waiting(con, wid)
            if not pane or not queue or not queue[0]["auto"]:
                return
            o = queue[0]
            kept = con.execute("SELECT * FROM conversations WHERE id = ?", (o["conversation_id"],)).fetchone()
        kind, session, _ = foreground(pane, processes())
        how = {"after": o["asked_at"]}

        def type_in(text, step=None, **more):
            return send(pane["pane_id"], text, "claude", order=o, step=step, **how, **more)

        if kind == "zsh":
            if o["step"] or o["handoff"]:
                die(f"{label(pane)}: nothing typed, claude has ended there", NOT_READY)
            command = last_command(pane)
            window = start_claude(pane, **how)
            with ledger() as con:
                con.execute("UPDATE orders SET step = 'cleared' WHERE id = ?", (o["id"],))
                if (r["seen"] == SENT or (r["seen"] or "").startswith("running")) and command:
                    notify(con, wid, f"the command ended with status {command[2]}{REPORT if r['report'] else ''}; "
                                     f"after it, claude started for order {o['id']}")
            fresh = bool(window)
            continue
        if kind != "claude" or session.get("status") != "idle":
            return  # busy, waiting for the user, a background command still runs, or claude is starting
        if not fresh and time.time() - session.get("statusUpdatedAt", 0) / 1000 < SETTLED_SECONDS:
            return
        fresh = False
        if o["handoff"] and not o["step"]:
            HANDOFFS.mkdir(parents=True, exist_ok=True)
            # Without the note /handoff writes nothing when every task is done.
            type_in(f"/handoff --out {brief(o)} Write the file even when no task is open: this conversation "
                    "ends now, and the next order goes on from the file alone.", "handoff")
            return
        if o["step"] == "handoff" and not written(o):
            with ledger() as con:
                con.execute("UPDATE orders SET step = 'loaded' WHERE id = ?", (o["id"],))
                notify(con, wid, f"/handoff wrote no file: order {o['id']} went out without /clear")
            continue
        if o["step"] in ("", "handoff"):
            await_claude(type_in("/clear", "cleared"), "claude has not finished /clear")
            fresh = True
            continue
        if o["step"] == "cleared" and kept and kept["session_id"] == session["sessionId"]:
            die(f"{label(pane)}: nothing typed, /clear had no effect", UNSURE)
        if o["step"] == "cleared" and o["handoff"]:
            type_in(f"Read {brief(o)}: the handoff of the conversation before this one, whose work goes on here.\n"
                    + (f"What it lacks may be in the transcript {kept['transcript']}: search that with grep, never read it whole.\n"
                       if kept else "")
                    + "Do no work yet. Reply only with ready; the next order follows.", "loaded")
            return
        text = o["body"]
        if o["excerpt"] and text.startswith("/"):  # a line after a command would be an argument of it
            if o["step"] != "loaded":
                type_in(EXCERPT_BEFORE.replace("{path}", o["excerpt"]), "loaded")
                return
        elif o["excerpt"]:
            text += "\n\n" + EXCERPT_AFTER.replace("{path}", o["excerpt"])
        type_in(text, changes={**json.loads(o["changes"]), "report": o["report"]})
        return


def brief(o):
    """The file that /handoff writes for the order, among the user's other handoffs. The time
    is in the name because /handoff does not overwrite a file, and order IDs start again with
    a new ledger."""
    return HANDOFFS / f"{o['asked_at'][:19].replace(':', '').replace('T', '-')}-servant-order-{o['id']}.md"


def written(o):
    """Whether /handoff has written the file for this order; an older file is another one's."""
    try:
        found = brief(o).stat()
    except OSError:
        return False
    return found.st_size > 0 and found.st_mtime >= datetime.fromisoformat(o["asked_at"]).timestamp()


def due(con):
    """The workers with a window and an order that goes out by itself."""
    panes = worker_panes()
    return [r["worker_id"] for r in con.execute(
        "SELECT DISTINCT o.worker_id FROM orders o JOIN workers w ON w.id = o.worker_id WHERE o.auto = 1 "
        "AND o.sent_at IS NULL AND o.dropped_at IS NULL AND w.finished_at IS NULL") if r["worker_id"] in panes]


def cmd_deliver(a):
    """Runs while an order goes out by itself. Commands and `watch` start it; see start_deliver()."""
    STATE.mkdir(parents=True, exist_ok=True)
    with open(STATE / "deliver.lock", "w") as lock:
        # Longer than one round: the one that runs may have found no order just before this one came.
        if not alone(lock, 5):
            return
        held = {}  # {worker: (reason, since when)}
        while True:
            with ledger() as con:
                workers = due(con)
            if not workers:
                return
            for wid in workers:
                why = None
                try:
                    with contextlib.redirect_stderr(io.StringIO()):
                        advance(wid)
                except Died as e:
                    why = " ".join(e.msg.partition("nothing typed, ")[2].split()) or e.msg
                except (OSError, ValueError, LookupError, TypeError, sqlite3.Error) as e:
                    traceback.print_exc()  # to deliver.log
                    why = f"an error in worker.py: {e!r}"
                hold(wid, why, held)
            time.sleep(a.interval)


def hold(wid, why, held):
    """Tell the user once why an order does not go out, when that lasts."""
    if not why:
        held.pop(wid, None)
        return
    reason = why.partition(":")[0]  # what follows changes while the user types
    if held.get(wid, ("",))[0] != reason:
        held[wid] = (reason, time.monotonic())
    if time.monotonic() - held[wid][1] < HELD_SECONDS:
        return
    with ledger() as con:
        queue = waiting(con, wid)
        if queue and queue[0]["auto"] and queue[0]["held"] != reason:
            con.execute("UPDATE orders SET held = ? WHERE id = ?", (reason, queue[0]["id"]))
            notify(con, wid, f"order {queue[0]['id']} is held, {why[:300]}")


def look(con, a, pending):
    """One round of `watch`: the lines to report. pending holds the changes seen only once."""
    reports = []
    panes, procs = sync(con), processes()
    # Of finished workers too: the window may be closed before the notice is told.
    for n in con.execute("SELECT n.*, w.name FROM notices n JOIN workers w ON w.id = n.worker_id "
                         "WHERE n.told_at IS NULL ORDER BY n.worker_id, n.id").fetchall():
        con.execute("UPDATE notices SET told_at = ? WHERE id = ?", (now(), n["id"]))
        log(con, n["worker_id"], "noticed", n["body"])
        pane = panes.get(n["worker_id"])
        reports.append(f"{label(pane) if pane else n['name']}: {n['body']}")
    for r in con.execute("SELECT * FROM workers WHERE finished_at IS NULL ORDER BY id").fetchall():
        wid, seen, pane = r["id"], r["seen"], panes.get(r["id"])
        queue = waiting(con, wid)
        order = queue[0] if queue else None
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
        elif order and order["auto"] and not order["held"] and state == "claude idle":
            continue  # `deliver` is about to go on there, and tells what ended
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
            if what != "claude ended" and finished_report(r, state):
                what += REPORT
            if order and order["auto"]:
                what += f"; order {order['id']} goes out by itself after that"
            elif order and state in FREE:
                what += f"; order {order['id']} is waiting"
        see(con, wid, state)
        log(con, wid, "noticed", what)
        reports.append(f"{label(pane) if pane else r['name']}: {what}")
    return reports


def cmd_watch(a):
    STATE.mkdir(parents=True, exist_ok=True)
    with open(STATE / "watch.lock", "w") as lock:
        if not alone(lock, 1):  # running() holds the lock for a moment
            die("another watch is running", 1)
        servant, pending = os.environ.get("CLAUDE_PID"), {}
        while True:
            if servant and servant not in processes():
                die("the servant session is gone", 1)
            with ledger() as con:
                reports, stranded = look(con, a, pending), due(con)
            if stranded and not running("deliver"):  # it was killed, or the machine restarted
                start_deliver()
            if reports:
                print("\n".join(reports))
                return
            time.sleep(a.interval)


def cmd_new(a):
    if a.report and not a.claude:
        die("--report needs --claude: it is about the result of the text sent", 2)
    text = read_text("claude") if a.claude else None
    check_name(a.name)
    directory = Path(a.dir).expanduser()
    if not directory.is_dir():
        die(f"no such directory: {directory}", 2)
    window = create(a.name, str(directory.resolve()), a.purpose, a.url, a.next)
    done(f"{label(window)} created")
    if a.claude:
        start_claude(window)
        send(window["pane_id"], text, "claude", changes={"report": int(a.report)})


def create(name, directory, *about, resume=None):
    """A new worker window at a zsh prompt; `resume` is the claude session it is to continue."""
    with ledger() as con:
        sync(con)
        refuse_taken(name)
        wid = insert(con, name, directory, "servant", *about)
        con.execute("UPDATE workers SET claude_session = ?, claude_dir = ? WHERE id = ?", (resume, resume and directory, wid))
        # -d: never take the user's focus.
        pane = tmux("new-window", "-d", "-P", "-F", "#{pane_id}", "-t", f"={TMUX_SESSION}:",
                    "-c", directory, "-n", name)
        try:
            mark(con, pane, wid)
            # In case the new shell renamed the window before @manual-rename was set.
            tmux("rename-window", "-t", pane, "--", name)
        except SystemExit:
            # Created a moment ago by this call, and nothing has run in it.
            subprocess.run(["tmux", "kill-pane", "-t", pane], capture_output=True, timeout=10)
            raise
    wait_for(lambda: zsh_input(pane) == "", 5)  # so that a send right after this finds the prompt
    return pane_of(pane)


def stored(con, number):
    c = con.execute("SELECT * FROM conversations WHERE id = ?", (number,)).fetchone()
    if not c:
        die(f"no stored answer {number}", 3)
    return c


def cmd_restore(a):
    """Bring a conversation that /clear ended back, in a window of its own."""
    check_name(a.name)
    with ledger() as con:
        c = stored(con, a.number)
    if not Path(c["dir"]).is_dir():
        die(f"its directory is gone: {c['dir']}", 1)
    for path in SESSIONS.glob("*.json"):
        with contextlib.suppress(OSError, ValueError):
            if json.loads(path.read_text()).get("sessionId") == c["session_id"] and path.stem in processes():
                die(f"the conversation is open already, in process {path.stem}", 1)
    whole = resumable(c["session_id"])
    window = create(a.name, c["dir"], c["purpose"], resume=c["session_id"] if whole else None)
    if whole:
        start_claude(window, resume=True)
        return done(f"{label(window)} restored")
    text = STATE / "restored" / f"{c['id']}.md"
    text.parent.mkdir(exist_ok=True)
    text.write_text(f"# The last order\n\n{c['asked']}\n\n# The answer to it\n\n{c['answer']}\n")
    start_claude(window)
    send(window["pane_id"], f"Read {text}: the last order and answer of an earlier conversation in this directory; the rest is lost.\n"
         "Do no work yet. Reply only with ready; the next order follows.", "claude")
    done(f"{label(window)} restored from the stored order and answer only, the transcript is gone")


def cmd_answer(a):
    """The answer of claude to its last order, from the conversation or from the ledger."""
    rows, c = [], None
    with ledger() as con:
        if a.stored is not None:
            c = stored(con, a.stored)
        elif not a.worker:
            die("name a worker, or give --stored <n>", 2)
        else:
            panes = sync(con)
            r = find(con, a.worker)
            if pane := panes.get(r["id"]):
                note_session(con, r["id"], pane, processes())
                r = con.execute("SELECT * FROM workers WHERE id = ?", (r["id"],)).fetchone()
            rows = con.execute("SELECT * FROM conversations WHERE worker_id = ? ORDER BY saved_at DESC, id DESC",
                               (r["id"],)).fetchall()
    if a.list:
        for c in rows:
            print(f"stored {c['id']}: {c['saved_at'][:16]}, {len(c['answer'])} characters, "
                  f"transcript {'kept' if resumable(c['session_id']) else 'gone'}, {c['purpose']}: "
                  + " ".join(c["asked"].split())[:60])
        if not rows:
            print("nothing is stored")
        return
    if c:
        where, asked, answer = f"stored {c['id']}, {c['saved_at'][:16]}", c["asked"], c["answer"]
    elif r["claude_session"] and (found := last_answer(r["claude_session"], whole=bool(rows))):
        where = f"the last conversation, finished {r['finished_at'][:16]}" if r["finished_at"] else "the conversation of now"
        asked, answer = found[1:]
    elif rows:
        where, asked, answer = f"stored {rows[0]['id']}, {rows[0]['saved_at'][:16]}", rows[0]["asked"], rows[0]["answer"]
    else:
        die(f"{r['name']} has no answer", 3)
    if a.out:
        path = Path(a.out).expanduser()
        try:
            with open(path, "x") as f:
                f.write(answer + "\n")
        except OSError as e:
            die(f"nothing written: {e}")
        print(f"{len(answer)} characters written to {path.resolve()}")
        return
    print(f"answer from {where}, to: {' '.join(asked.split())[:100]}")
    if len(answer) > ANSWER_HEAD + ANSWER_TAIL and not a.full:
        cut = len(answer) - ANSWER_HEAD - ANSWER_TAIL
        answer = f"{answer[:ANSWER_HEAD]}\n--- {cut} characters left out ---\n{answer[-ANSWER_TAIL:]}"
    print("---", answer, sep="\n")


def resolve_window(key):
    """The one pane meant by :<window number>, :<window number>:<name>, a window name or, where
    neither is enough, %<pane number>."""
    panes = all_panes()

    def exact(p):
        """The key that means this pane and no other."""
        alone = sum(q["window_id"] == p["window_id"] for q in panes) == 1
        return (f":{p['window_index']}:{p['window_name']}" if alone and p["session_name"] == TMUX_SESSION
                else p["pane_id"])
    numbered = NUMBERED.fullmatch(key)
    if key.startswith("%"):
        hits = [p for p in panes if p["pane_id"] == key]
        if not hits or exact(hits[0]) != key:  # most likely the user's %2, meaning window number 2
            die(f"{key} is a pane ID here: write :{key[1:]} for window number {key[1:]}", 2)
    elif numbered:
        number, name = numbered[1] or numbered[3], numbered[2] or numbered[4]
        hits = [p for p in panes if p["session_name"] == TMUX_SESSION and p["window_index"] == number]
        # The status line shows a worker as "6:+name".
        if hits and name is not None and hits[0]["window_name"] not in (name, name.removeprefix("+")):
            there = [exact(p) for p in panes if p["window_name"] == name]
            die(f"window {number} is {hits[0]['window_name']}, not {name}"
                + (f"; that name has {', '.join(there)}" if there else ""), 3)
        # The user may have split a worker's window: its number means the worker.
        hits = [p for p in hits if worker_id(p) is not None] or hits
    else:
        hits = [p for p in panes if p["window_name"] == key]
    if not hits:
        die(f"no such window: {key}", 3)
    if len(hits) > 1:
        lines = [f"  {exact(p)}  {p['pane_current_command']}  {p['pane_current_path']}" for p in hits]
        die(f"{key} matches several panes, name one like this:\n" + "\n".join(lines), 4)
    if hits[0]["pane_id"] == os.environ.get("TMUX_PANE"):
        die(f"{label(hits[0])} is the servant's own window", 2)
    return hits[0]


def cmd_adopt(a):
    with ledger() as con:
        sync(con)
        pane = resolve_window(a.window)
        if pane["@servant-id"]:
            die(f"{label(pane)} is managed already", 1)
        adopt(con, pane, a.purpose, a.url, a.next)
    done(f"{label(pane)} adopted, in {pane['pane_current_path']}")


def cmd_read(a):
    """The state, the record and the end of the screen. For a window of the user's nothing is recorded."""
    with ledger() as con:
        pane = aim(con, a.window)
        procs, wid = processes(), worker_id(pane)
        r, queue = None, waiting(con, wid)
        if wid is not None:
            note_session(con, wid, pane, procs)
            r = con.execute("SELECT * FROM workers WHERE id = ?", (wid,)).fetchone()
    state = state_of(pane, procs)
    report = r and finished_report(r, state)
    print(f"{label(pane)}{'' if r else ', a window of the user'}: {state}{REPORT if report else ''}, in {pane['pane_current_path']}")
    for k in ("purpose", "next", "url"):
        if r and r[k]:
            print(f"{k}: {r[k]}")
    for o in queue:
        print(f"waiting: {order_line(o)}")
    if report and a.lines is None:
        print("--- screen left out: " + ("`answer` prints the result" if state.startswith("claude") else "the user reads it in the window"))
        return
    count, lines = READ_LINES if a.lines is None else max(a.lines, 0), []
    for line in tmux("capture-pane", "-p", "-J", "-S", "-1000", "-t", pane["pane_id"]).splitlines():
        line = re.sub(r"([─━═])\1{7,}", r"\1\1\1", line.rstrip())
        if line and line != (lines or [None])[-1]:
            lines.append(line)
    boxes = [i for i, line in enumerate(lines) if line.startswith("❯")]
    if boxes and claude_input(pane["pane_id"]) == "":
        lines[boxes[-1]] = "❯"  # claude suggests a text there, which the user has not typed
    text = "\n".join(lines[max(len(lines) - count, 0):])
    if len(text) > count * LINE_CHARS:
        text = "(cut) " + text[-count * LINE_CHARS:]
    print("--- screen", text, sep="\n")


def cmd_queue(a):
    if a.clear and a.to != "claude":
        die("--clear needs --to claude", 2)
    text = read_text(a.to)
    with ledger() as con:
        panes = sync(con)
        r = find(con, a.worker)
        if r["finished_at"]:
            die(f"w{r['id']} is finished", 1)
        content = (a.to, text, int(a.clear), int(a.report))
        if a.replace is None:
            number = con.execute("INSERT INTO orders (target, body, clear, report, worker_id, created_at) "
                                 "VALUES (?, ?, ?, ?, ?, ?)", (*content, r["id"], now())).lastrowid
        else:
            number = a.replace
            if number not in [o["id"] for o in waiting(con, r["id"])]:
                die(f"order {number} is not waiting for {r['name']}", 3)
            old = con.execute("SELECT * FROM orders WHERE id = ?", (number,)).fetchone()
            if old["step"]:
                die(f"order {number} is on its way already", NOT_READY)
            if old["auto"]:  # what goes before it was the user's command, or follows from the context
                content = ("claude", text, old["clear"], int(a.report))
            con.execute("UPDATE orders SET target = ?, body = ?, clear = ?, report = ? WHERE id = ?", (*content, number))
        what = "queued" if a.replace is None else "replaced"
        log(con, r["id"], f"order-{what}", f"order {number}: {text}")
    pane = panes.get(r["id"])
    # With the state: `watch` does not report a worker that is idle already.
    done(f"{label(pane) if pane else r['name']} order {number} {what}, {state_of(pane, processes())}")


def cmd_next(a):
    """The hook of /servant:next %2 <prompt>. It registers the order and keeps the command from
    the model, unless `watch` has to be started: only the model can do that, so that it is
    woken when `watch` ends. The user reads the reason, hence Japanese."""
    ok = False
    try:
        given_by = json.load(sys.stdin)
        window, number, when = order_next(unmarked(given_by["command_args"]).strip(), given_by.get("session_id"))
        ok, said = True, f"{label(window)} に依頼 {number} を登録しました。{when}"
    except Died as e:
        said = f"依頼を登録できませんでした。{e.msg}"
    except (ValueError, KeyError, TypeError, AttributeError) as e:
        said = f"依頼を登録できませんでした。hook の入力を読めません: {e!r}"
    out = {"hookEventName": "UserPromptExpansion"}
    if ok and not running("watch"):
        out["additionalContext"] = f"worker.py next: {said} no watch is running"
        print(json.dumps({"hookSpecificOutput": out}, ensure_ascii=False))
        return
    if ok:
        out["suppressOriginalPrompt"] = True  # else the user can copy the prompt from there
    print(json.dumps({"decision": "block", "reason": said, "hookSpecificOutput": out}, ensure_ascii=False))


def order_next(args, session_id):
    """Queue what the user typed after /servant:next; (window, order, when it goes out)."""
    m = re.match(r"%(\d+)(?::(\S+)(?=\s|$))?\s*(.*)", args, re.S)
    if not m or not m[3]:
        die("使い方: /servant:next %<window の番号> <依頼>", 2)
    text = m[3]
    check_text("claude", text)
    about = {"purpose": " ".join(text.split())[:60], "next": ""}
    with ledger() as con:
        sync(con)
        window = resolve_window(f":{m[1]}" + (f":{m[2]}" if m[2] else ""))
        state, wid = state_of(window, processes()), worker_id(window)
        if wid is None:
            if not state.startswith("claude") and state != "zsh":
                die(f"{label(window)} では claude も zsh も動いていません: {state}", NOT_READY)
            wid = adopt(con, window, about["purpose"])
        before = waiting(con, wid)
        number = add_order(con, wid, text, "clear", changes=about)
        try:
            copy = copy_exchange(session_id, number, window["window_name"]) if session_id else ""
        except (OSError, ValueError, LookupError, TypeError):  # the order is worth more than the copy
            copy = None
        con.execute("UPDATE orders SET excerpt = ? WHERE id = ?", (copy or "", number))
    start_deliver()
    if before:
        when = f"先に登録した依頼 {'、'.join(str(o['id']) for o in before)} が終わった後に、/clear して自動で送ります。"
    elif state == "claude idle":
        draft = claude_input(window["pane_id"])
        when = ("window の入力欄に書きかけの文があるので、待たせています。文を送るか消すと、/clear して自動で送ります。" if draft
                else "最後の回答を保存し、/clear して送ります。")
    elif state == "zsh":
        when = "claude を起動して送ります。"
    elif state.startswith("claude waiting"):
        when = "claude が質問か許可の答えを待っています。window で答えて作業が終わると、/clear して自動で送ります。"
    elif state == "claude shell":
        when = "claude が背景で動かしているコマンドが終わると、/clear して自動で送ります。"
    else:
        when = "今の作業が終わると、最後の回答を保存し、/clear して自動で送ります。"
    if copy is None:
        when += " SERVANT の会話の写しは作れなかったので、依頼だけを送ります。"
    elif copy:
        when += " SERVANT の直前の会話の写しも渡します。"
    return window, number, when


def cmd_drop(a):
    with ledger() as con:
        o = con.execute("SELECT * FROM orders WHERE id = ? AND sent_at IS NULL AND dropped_at IS NULL",
                        (a.order,)).fetchone()
        if not o:
            die(f"order {a.order} is not waiting", 3)
        drop(con, o)
    print(f"dropped {order_line(o)}")


def cmd_release(a):
    with ledger() as con:
        panes = sync(con)
        r = find(con, a.worker)
        if r["finished_at"]:
            die(f"w{r['id']} is finished", 1)
        pane = panes.get(r["id"])
        if not pane:
            die(f"w{r['id']} has no window; use finish", 1)
        left = close(con, r["id"], "released")
        args = ["set-option", "-pu", "-t", pane["pane_id"], "@servant-id"]
        if not any(p["window_id"] == pane["window_id"] for i, p in panes.items() if i != r["id"]):
            args += [";", "set-option", "-wu", "-t", pane["pane_id"], "@servant-window"]
        tmux(*args)
    print(f"w{r['id']} released: {pane['window_name']} is the user's window{left}")


def snapshot(con, include_finished):
    panes, procs = sync(con), processes()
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
        state = state_of(pane, procs)
        w["state"] = "finished" if r["finished_at"] else state + (REPORT if finished_report(r, state) else "")
        w["orders"] = [dict(o) for o in waiting(con, r["id"])]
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
    for w in workers:
        for o in w["orders"]:
            print(f"waiting for {w['name']}: {order_line(o)}")


def cmd_show(a):
    with ledger() as con:
        sync(con)
        wid = find(con, a.worker)["id"]
        w = next(x for x in snapshot(con, True) if x["id"] == f"w{wid}")
        events = con.execute("SELECT at, kind, body FROM events WHERE worker_id = ? ORDER BY id DESC LIMIT 20",
                             (wid,)).fetchall()
    for k in ("id", "name", "state", "window", "pane", "origin", "dir", "cwd", "purpose", "url", "next", "report", "claude_session", "claude_dir",
              "created_at", "finished_at"):
        print(f"{k}: {w[k] or '-'}")
    for o in w["orders"]:
        print(f"waiting: {order_line(o, sys.maxsize)}")
    for e in reversed(events):
        at = datetime.fromisoformat(e["at"]).isoformat(timespec="seconds")
        print(f"  {at}  {e['kind']}  {' '.join(e['body'].split())[:200]}".rstrip())


def cmd_set(a):
    changes = given(a, "purpose", "url", "next", "name", "report")
    if not changes:
        die("nothing to set", 2)
    with ledger() as con:
        panes = sync(con)
        r = find(con, a.worker)
        if r["finished_at"]:
            die(f"w{r['id']} is finished", 1)
        if changes.get("name") == r["name"]:
            del changes["name"]
        if "name" in changes:
            check_name(changes["name"])
            refuse_taken(changes["name"])
        record(con, r["id"], changes)
        if "name" in changes and r["id"] in panes:
            tmux("rename-window", "-t", panes[r["id"]]["pane_id"], "--", changes["name"])
    print(f"w{r['id']} updated")


def cmd_finish(a):
    with ledger() as con:
        r = find(con, a.worker)
        if r["id"] in worker_panes():
            die(f"w{r['id']} still has a window; the user closes it first", 1)
        left = "" if r["finished_at"] else close(con, r["id"], "finished")
    print(f"w{r['id']} finished{left}")


def main():
    p = argparse.ArgumentParser(prog="worker.py")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("new", help="create a window and record it")
    s.add_argument("name")
    s.add_argument("--dir", required=True)
    s.add_argument("--purpose", required=True)
    s.add_argument("--url", default="")
    s.add_argument("--next", default="")
    s.add_argument("--claude", action="store_true",
                   help="start Claude Code in it and send it the text on standard input")
    s.add_argument("--report", action="store_true", help="the user reads the result in the window")
    s.set_defaults(f=cmd_new)
    s = sub.add_parser("adopt", help="manage a window the user made")
    s.add_argument("window", help=":<window number>, :<window number>:<name> or the window's name")
    s.add_argument("--purpose", required=True)
    s.add_argument("--url", default="")
    s.add_argument("--next", default="")
    s.set_defaults(f=cmd_adopt)
    s = sub.add_parser("read", help="state, record and screen of a window, changing nothing")
    s.add_argument("window", help="a worker's ID or name, or a window as for adopt")
    s.add_argument("--lines", type=int,
                   help=f"how many of the last lines, blank ones left out; {READ_LINES}, or none of a finished report")
    s.set_defaults(f=cmd_read)
    s = sub.add_parser("release", help="hand a worker's window to the user, leaving it open")
    s.add_argument("worker")
    s.set_defaults(f=cmd_release)
    s = sub.add_parser("send", help="type the text on standard input into a worker and submit it")
    s.add_argument("worker", help="a worker's ID or name, or a window as for adopt")
    s.add_argument("--adopt", metavar="PURPOSE", help="adopt the window with this purpose if it is the user's")
    s.add_argument("--to", choices=("claude", "zsh"),
                   help="the program that must be reading the keys; required without --queued")
    s.add_argument("--queued", action="store_true",
                   help="send the next order in the worker's queue instead of standard input")
    s.add_argument("--profile", help="the aws-vault profile zsh must be running in")
    s.add_argument("--after-user-input", action="store_true",
                   help="send although the user has typed into this worker since the last send")
    g = s.add_mutually_exclusive_group()
    g.add_argument("--start", action="store_true", help="start claude first when only zsh runs there")
    g.add_argument("--resume", action="store_true", help="like --start, continuing the worker's last conversation")
    for k in ("purpose", "url", "next"):
        s.add_argument(f"--{k}", help="change the record, once the text is submitted")
    s.add_argument("--report", action="store_true", help="the user reads the result in the window")
    s.set_defaults(f=cmd_send)
    s = sub.add_parser("queue", help="keep the text on standard input as an order to send later, with send --queued")
    s.add_argument("worker", help="a worker's ID or name, or its window number as for adopt")
    s.add_argument("--to", required=True, choices=("claude", "zsh"), help="the program the order is for")
    s.add_argument("--clear", action="store_true", help="send /clear to claude before the order")
    s.add_argument("--report", action="store_true", help="the user reads the result in the window")
    s.add_argument("--replace", metavar="ORDER", type=int, help="rewrite this waiting order, which keeps its place")
    s.set_defaults(f=cmd_queue)
    s = sub.add_parser("drop", help="take a waiting order out of its queue")
    s.add_argument("order", type=int, help="the number that queue, list and read print")
    s.set_defaults(f=cmd_drop)
    s = sub.add_parser("answer", help="the last answer of a worker's claude; the middle of a long one is left out")
    s.add_argument("worker", nargs="?", help="a worker's ID or name, or its window number as for adopt")
    s.add_argument("--stored", type=int, metavar="N", help="the answer kept under this number, before a /clear")
    s.add_argument("--list", action="store_true", help="what is kept for the worker, the newest first")
    g = s.add_mutually_exclusive_group()
    g.add_argument("--full", action="store_true", help="the whole answer")
    g.add_argument("--out", metavar="FILE", help="write the whole answer to a new file")
    s.set_defaults(f=cmd_answer)
    s = sub.add_parser("restore", help="continue a conversation from before a /clear in a new window")
    s.add_argument("number", type=int, help="its number in answer --list")
    s.add_argument("name", help="the name of the new window")
    s.set_defaults(f=cmd_restore)
    s = sub.add_parser("next", help="the hook of /servant:next, not for other use")
    s.set_defaults(f=cmd_next)
    s = sub.add_parser("deliver", help="send the orders that go out by themselves; started by the other commands")
    s.add_argument("--interval", type=float, default=2, help="seconds between two looks")
    s.set_defaults(f=cmd_deliver)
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
    s.add_argument("--report", action=argparse.BooleanOptionalAction, help="the user reads the result in the window")
    s.set_defaults(f=cmd_set)
    s = sub.add_parser("finish", help="close the record of a worker whose window went with its tmux server")
    s.add_argument("worker")
    s.set_defaults(f=cmd_finish)
    a = p.parse_args()
    a.f(a)


if __name__ == "__main__":
    main()

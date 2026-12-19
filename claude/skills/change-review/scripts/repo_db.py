#!/usr/bin/env python3
"""The store of change-review: one SQLite database per repository.

It holds what the reviews of every pull request of a repository recorded: the
findings and what became of them, the decisions, open questions and notes, the
other reviewers' findings, the trials of the lookahead, and the elements of the
code they concerned. pr-mode.md (The store) describes the rows and their
vocabulary.

Usage (REPO is <owner>__<repo>; every command takes --dir DIR, by default
~/.claude/pr-context, and works on DIR/<REPO>.sqlite3):
  repo_db.py init   REPO [--existing]
  repo_db.py load   REPO PR
  repo_db.py rows   REPO [--pr PR | --exclude PR] [--kind K1,K2] [--ids ID1,ID2]
                    [--status S1,S2] [--paths-file FILE] [--untried]
  repo_db.py digest REPO [--pr PR | --exclude PR] --paths-file FILE
  repo_db.py write  REPO RUN_JSON [--units UNITS_JSON]

init    Creates the database, and imports every Markdown cache
        (DIR/<REPO>__<PR>.md with its history directory) of a PR the database
        does not know yet. Those caches are what earlier versions of the skill
        wrote; they are read once and never changed. Prints one JSON object.
        --existing creates nothing when there is neither a database nor a cache
        (exit 2).
load    What a run needs of its own PR, one JSON object per line: the PR's
        state first, then every open finding, every decision, every open
        question and other reviewer's row, and the notes that name no file.
rows    Full rows, one JSON object per line.
digest  One tab-separated line per row that names a path of FILE: PR, id, date
        of that PR's last review, status, place, and the first 120 characters of
        the text.
write   Applies one run's results in a single transaction, all or nothing, after
        copying the database to DIR/_backup/. Prints the row counts.

Kinds: finding, decision, question, note, reviewer, trial. The status of a row
that is no finding is its kind, with `(closed)` when it is closed.

A path of FILE matches a row that names it in full, by its tail
(`deploy.yml:13`), or by a directory above it written with a trailing slash.

Rows are never deleted: triggers refuse it. Every state a finding has been in is
kept in finding_version.

RUN_JSON:
  {"pr": "123", "run_id": "...",
   "meta": {<columns of table pr>},
   "new_findings":     [{"id", "location", "claim", "axes", "severity", "status",
                         "evidence", "submitted"?}],
   "changed_findings": [{"id", <any of the others>}],
   "trials":    [{"id", "finding", "verdict", "chain", "record"}],
   "entries":   [{"kind", "text", "closed"?} | {"id", "text"?, "closed"?}],
   "reviewers": [{"reviewer", "location", "claim", "relation", "outcome", "closed"?}
                 | {"id", <any of the others>}]}
Only pr and run_id are required. An entry or reviewer row with an id changes the
row of that id; one without adds a row.

Exit: 0 done; 1 RUN_JSON was refused and nothing was written, with every reason
on stderr; 2 wrong arguments or nothing to read.
"""
import argparse
import datetime
import glob
import hashlib
import itertools
import json
import os
import re
import sqlite3
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cache_rows

DEFAULT_DIR = os.path.expanduser("~/.claude/pr-context")
VERSION = 2

PR_COLUMNS = (
    "title", "state", "base", "head", "last_reviewed_head_sha", "last_reviewed_base_sha", "last_reviewed_at",
    "last_full_review_head_sha", "last_full_review_base_sha", "last_seen_review_id", "last_seen_issue_comment_id",
    "last_seen_review_comment_id", "design_docs")
FINDING_COLUMNS = ("location", "claim", "axes", "severity", "status", "evidence", "submitted")
REVIEWER_COLUMNS = ("reviewer", "location", "claim", "relation", "outcome")
TRIAL_COLUMNS = ("finding", "count", "verdict", "chain", "record")
ENTRY_KINDS = ("decision", "question", "note")
KINDS = ("finding", *ENTRY_KINDS, "reviewer", "trial")
STATUSES = ("open", "resolved", "withdrawn", "out-of-scope", "nits", "accepted-tradeoff", "superseded")
SEVERITIES = ("high", "medium", "low", "nits")
VERDICTS = ("残す", "修正案を直す", "人に返す")
SECTION_KINDS = ((cache_rows.FINDINGS, None), (cache_rows.TRIALS, None), (cache_rows.REVIEWERS, None),
                 ("確定した設計判断", "decision"), ("未解決の疑問", "question"))

KEPT = ("finding", "finding_version", "trial", "reviewer", "entry")
SCHEMA = f"""
CREATE TABLE pr (pr TEXT PRIMARY KEY, {", ".join(f"{c} TEXT" for c in PR_COLUMNS)},
                 imported_from TEXT, imported_sha256 TEXT);
CREATE TABLE run (pr TEXT NOT NULL REFERENCES pr, run_id TEXT NOT NULL, at TEXT NOT NULL, PRIMARY KEY (pr, run_id));
CREATE TABLE finding (pr TEXT NOT NULL REFERENCES pr, id TEXT NOT NULL, {", ".join(f"{c} TEXT" for c in FINDING_COLUMNS)},
                      element TEXT, source TEXT, PRIMARY KEY (pr, id));
CREATE TABLE finding_version (seq INTEGER PRIMARY KEY, at TEXT NOT NULL, pr TEXT NOT NULL, id TEXT NOT NULL,
                              {", ".join(f"{c} TEXT" for c in FINDING_COLUMNS)}, element TEXT, source TEXT);
CREATE TABLE trial (pr TEXT NOT NULL REFERENCES pr, id TEXT NOT NULL, {", ".join(f"{c} TEXT" for c in TRIAL_COLUMNS)},
                    source TEXT, PRIMARY KEY (pr, id));
CREATE TABLE reviewer (pr TEXT NOT NULL REFERENCES pr, id TEXT NOT NULL, {", ".join(f"{c} TEXT" for c in REVIEWER_COLUMNS)},
                       closed INTEGER NOT NULL DEFAULT 0, source TEXT, PRIMARY KEY (pr, id));
CREATE TABLE entry (pr TEXT NOT NULL REFERENCES pr, id TEXT NOT NULL, kind TEXT NOT NULL, section TEXT, text TEXT,
                    closed INTEGER NOT NULL DEFAULT 0, source TEXT, PRIMARY KEY (pr, id));
CREATE TABLE named_path (pr TEXT NOT NULL, id TEXT NOT NULL, path TEXT NOT NULL, PRIMARY KEY (pr, id, path));
CREATE TABLE element (path TEXT NOT NULL, name TEXT NOT NULL, hash TEXT NOT NULL, kind TEXT, parent TEXT,
                      first_run TEXT, last_run TEXT, PRIMARY KEY (path, name, hash));
CREATE TABLE relation (source_unit TEXT NOT NULL, target_unit TEXT NOT NULL, kind TEXT NOT NULL, last_run TEXT,
                       PRIMARY KEY (source_unit, target_unit, kind));
"""
VERSION_COLUMNS = ("pr", "id", *FINDING_COLUMNS, "element", "source")
TRIGGERS = [
    f"CREATE TRIGGER keep_{t} BEFORE DELETE ON {t} BEGIN SELECT RAISE(ABORT, '{t}: rows are never deleted'); END"
    for t in KEPT
] + [
    f"CREATE TRIGGER version_{event.lower()} AFTER {event} ON finding BEGIN "
    f"INSERT INTO finding_version (at, {', '.join(VERSION_COLUMNS)}) "
    f"VALUES (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'), {', '.join('NEW.' + c for c in VERSION_COLUMNS)}); END"
    for event in ("INSERT", "UPDATE")
]
PATH_TOKEN = re.compile(r"[\w.@+-]*(?:\{[\w.@+,-]+\}[\w.@+-]*|/[\w.@+-]*)*", re.UNICODE)


class Refused(Exception):
    """The input breaks a rule of the store; args[0] is the list of reasons."""


# ---- paths -------------------------------------------------------------------

def expand(token):
    """Expand a{b,c}d into abd and acd."""
    parts = re.split(r"\{([^{}]*)\}", token)
    choices = [p.split(",") if i % 2 else [p] for i, p in enumerate(parts)]
    return ["".join(c) for c in itertools.product(*choices)]


def paths_in(text, bare):
    """Paths named in text. A bare file name counts only when `bare` is true."""
    found = set()
    for raw in PATH_TOKEN.findall(text or ""):
        for token in expand(raw):
            token = token.rstrip(".").removeprefix("./")
            file_name = bare and (token.endswith("/") or re.search(r"[^\W\d]\w*\.[A-Za-z]\w*$", token))
            if "/" in token.strip("/") or file_name:
                found.add(token)
    return found


def names(named, path):
    """True when a path named in a row is the given path, its tail, or a directory above it."""
    if named.endswith("/"):
        return path.startswith(named)
    return path == named or path.endswith("/" + named)


def spelled(path):
    """Match the path as written, for names `paths_in` cannot split out: no extension, or a space."""
    return re.compile(rf"(?<![\w./-]){re.escape(path)}(?![\w/-])")


# ---- the database ------------------------------------------------------------

def db_path(cache_dir, repo):
    return os.path.join(cache_dir, repo + ".sqlite3")


def connect(path):
    db = sqlite3.connect(path, timeout=30, isolation_level=None)
    db.row_factory = sqlite3.Row
    return db


class transaction:
    def __init__(self, db):
        self.db = db

    def __enter__(self):
        self.db.execute("BEGIN IMMEDIATE")

    def __exit__(self, kind, *_):
        self.db.execute("COMMIT" if kind is None else "ROLLBACK")


def open_store(cache_dir, repo):
    """The database of a repository, imported and up to date. None when nothing is known of it."""
    path = db_path(cache_dir, repo)
    if not os.path.exists(path) and not caches(cache_dir, repo):
        return None
    db = connect(path)
    init(db, cache_dir, repo)
    return db


def init(db, cache_dir, repo):
    """Create the schema if needed, import the unknown caches; return (imported PRs, warnings)."""
    imported, warnings = [], []
    with transaction(db):
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if version > VERSION:
            raise Refused([f"the database has version {version}; this script knows {VERSION}"])
        if version == 1:
            # Version 1 was derived from the caches on every run and held nothing else.
            for table in ("named_path", "note", "finding", "pr"):
                db.execute(f"DROP TABLE IF EXISTS {table}")
        if version < VERSION:
            for statement in [s for s in SCHEMA.split(";") if s.strip()] + TRIGGERS:
                db.execute(statement)
            db.execute(f"PRAGMA user_version = {VERSION}")
        known = {r["pr"]: r["imported_sha256"] for r in db.execute("SELECT pr, imported_sha256 FROM pr")}
        for pr, cache in sorted(caches(cache_dir, repo).items()):
            digest_now = cache_digest(cache)
            if pr not in known:
                import_cache(db, pr, cache, digest_now)
                imported.append(pr)
            elif known[pr] != digest_now:
                warnings.append(f"{os.path.basename(cache)} changed after its import; the database does not hold the change")
    return imported, warnings


# ---- import of the Markdown caches -------------------------------------------

def caches(cache_dir, repo):
    """{pr: cache path} of one repository."""
    found = {}
    for path in glob.glob(os.path.join(glob.escape(cache_dir), glob.escape(repo) + "__*.md")):
        key = os.path.basename(path)[len(repo) + 2:-3]
        if re.fullmatch(r"[^_.]+(?:_[^_.]+)*", key):
            found[key] = path
    return found


def cache_digest(cache):
    h = hashlib.sha256()
    for path in [*cache_rows.history_files(cache, None), cache]:
        with open(path, "rb") as fh:
            h.update(fh.read())
    return h.hexdigest()


def front_matter(path):
    """The cache's frontmatter; design_docs as a JSON array of {url, version}."""
    with open(path, encoding="utf-8") as fh:
        lines = fh.read().splitlines()
    out, docs = {}, []
    if lines and lines[0] == "---":
        for line in itertools.takewhile(lambda s: s != "---", lines[1:]):
            m = re.match(r"(\w+):\s*(.*)", line)
            if m:
                out[m[1]] = m[2].strip()
            elif line.strip().startswith("- "):
                url, _, version = line.strip()[2:].partition(" | ")
                docs.append({"url": url.strip(), "version": version.strip() or None})
    out["design_docs"] = json.dumps(docs, ensure_ascii=False)
    return out


def entries_of(path):
    """Yield (section, kind, text) for every entry outside the finding, trial and reviewer tables."""
    section, buf, fenced = None, [], False
    with open(path, encoding="utf-8") as fh:
        lines = fh.read().splitlines()
    for line in lines + ["## "]:
        if line.startswith("```"):
            fenced = not fenced
        heading = line.startswith("## ") and not fenced
        if heading or line.startswith(("- ", "* ", "|", "### ")) or not line.strip():
            text = re.sub(r"^[-*]\s+", "", " ".join(s.strip() for s in buf).strip())
            buf.clear()
            if text and section and not re.fullmatch(r"[|:\-\s]+", text):
                kind = next((k for head, k in SECTION_KINDS if section.startswith(head)), "note")
                if kind:
                    yield section, kind, text
        if heading:
            section = line[3:].strip()
        elif line.strip():
            buf.append(line)


def import_cache(db, pr, cache, digest_now):
    meta = front_matter(cache)
    insert(db, "pr", {"pr": pr, "imported_from": os.path.basename(cache), "imported_sha256": digest_now,
                      **{c: meta.get(c) for c in PR_COLUMNS}})
    for row in cache_rows.collect(cache, None, "findings"):
        insert(db, "finding", {"pr": pr, "id": row["id"], "source": row["source"],
                               **{c: row.get(c) for c in FINDING_COLUMNS}})
        name_paths(db, pr, row["id"], row.get("location"), bare=True)
    for row in cache_rows.collect(cache, None, "trials"):
        insert(db, "trial", {"pr": pr, "id": row["trial"], "source": row["source"],
                             **{c: row.get(c) for c in TRIAL_COLUMNS}})
    # A later file wins, so an item moved from the cache to the history and back is as the cache has it.
    reviewers, entries = {}, {}
    for path in [*cache_rows.history_files(cache, None), cache]:
        source, closed = os.path.basename(path), int(path != cache)
        for section, header, rows in cache_rows.tables(path):
            if section and section.startswith(cache_rows.REVIEWERS):
                for cells in rows:
                    if any(c not in ("", "-", "—") for c in cells):
                        row = dict(zip(REVIEWER_COLUMNS, cells))
                        reviewers[row_id("R", *cells)] = {**row, "closed": closed, "source": source}
        for section, kind, text in entries_of(path):
            entries[row_id("N", kind, section, text)] = {
                "kind": kind, "section": section, "text": text, "closed": closed, "source": source}
    for i, row in reviewers.items():
        insert(db, "reviewer", {"pr": pr, "id": i, **row})
        name_paths(db, pr, i, row.get("location"), bare=True)
    for i, row in entries.items():
        insert(db, "entry", {"pr": pr, "id": i, **row})
        name_paths(db, pr, i, row["text"], bare=False)


# ---- rows --------------------------------------------------------------------

def row_id(prefix, *parts):
    return f"{prefix}-" + hashlib.sha256("\n".join(p or "" for p in parts).encode()).hexdigest()[:10]


def insert(db, table, row):
    db.execute(f"INSERT INTO {table} ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})", list(row.values()))


def update(db, table, pr, i, row):
    db.execute(f"UPDATE {table} SET {', '.join(f'{c} = ?' for c in row)} WHERE pr = ? AND id = ?",
               [*row.values(), pr, i])


def name_paths(db, pr, i, text, bare):
    db.execute("DELETE FROM named_path WHERE pr = ? AND id = ?", (pr, i))
    db.executemany("INSERT INTO named_path VALUES (?,?,?)", [(pr, i, p) for p in paths_in(text, bare)])


def select(db, pr=None, exclude=None, kinds=KINDS, ids=None, statuses=None, paths=None, untried=False):
    """Rows as dicts, each with `kind`, in the order of `kinds`, then by PR and id."""
    out = []
    for kind in kinds:
        table = "entry" if kind in ENTRY_KINDS else kind
        for r in db.execute(f"SELECT * FROM {table} ORDER BY pr, id"):
            row = {"kind": kind, **dict(r)}
            if row["kind"] != kind or (pr is not None and row["pr"] != pr) or row["pr"] == exclude:
                continue
            if (ids is None or row["id"] in ids) and (statuses is None or row.get("status") in statuses):
                out.append(row)
    if untried:
        tried = {(r["pr"], r["finding"]) for r in db.execute("SELECT pr, finding FROM trial")}
        out = [r for r in out if (r["pr"], r["id"]) not in tried]
    if paths is not None:
        hits = {(r["pr"], r["id"]) for r in db.execute("SELECT * FROM named_path") if any(names(r["path"], p) for p in paths)}
        literal = [spelled(p) for p in paths]
        out = [r for r in out if (r["pr"], r["id"]) in hits or any(x.search(r.get("location") or "") for x in literal)]
    return out


def load(db, pr):
    """The lines of `load`: the PR's state, then its live rows."""
    r = db.execute("SELECT * FROM pr WHERE pr = ?", (pr,)).fetchone()
    if r is None:
        return [{"kind": "pr", "known": False, "next_finding": "F-001", "next_trial": "T-001"}]
    state = {k: v for k, v in dict(r).items() if not k.startswith("imported_")}
    state["design_docs"] = json.loads(state["design_docs"] or "[]")
    findings = select(db, pr=pr, kinds=("finding",))
    counts = {s: sum(f["status"] == s for f in findings) for s in STATUSES}
    named = {x["id"] for x in db.execute("SELECT DISTINCT id FROM named_path WHERE pr = ?", (pr,))}
    live = [f for f in findings if f["status"] == "open"]
    live += [x for x in select(db, pr=pr, kinds=("decision", "question", "reviewer")) if not x["closed"]]
    notes = select(db, pr=pr, kinds=("note",))
    live += [x for x in notes if x["id"] not in named and not x["closed"]]
    return [{"kind": "pr", "known": True, **state, "findings": {k: v for k, v in counts.items() if v},
             "notes_by_path": sum(x["id"] in named for x in notes),
             "next_finding": next_id(db, "finding", "F", pr), "next_trial": next_id(db, "trial", "T", pr)}] + live


def next_id(db, table, prefix, pr):
    used = [int(m[1]) for r in db.execute(f"SELECT id FROM {table} WHERE pr = ?", (pr,))
            if (m := re.fullmatch(rf"{prefix}-(\d+)", r["id"]))]
    return f"{prefix}-{max(used, default=0) + 1:03d}"


def digest(rows, dates):
    for r in sorted(rows, key=lambda r: (dates.get(r["pr"]) or "", r["pr"], r["id"]), reverse=True):
        status = r.get("status") or r["kind"] + ("(closed)" if r.get("closed") else "")
        place = r.get("location") or r.get("section") or ""
        if r.get("element"):
            place += f" ({r['element'].split('#', 1)[1]})"
        text = r.get("claim") or r.get("text") or r.get("chain") or ""
        cells = [r["pr"], r["id"], (dates.get(r["pr"]) or "")[:10], status, place, text[:120]]
        yield "\t".join(re.sub(r"\s+", " ", c) for c in cells)


# ---- write -------------------------------------------------------------------

def check_finding(row, old, errors):
    """Check a finding as it will stand; `old` is its current row, or None."""
    i = row.get("id")
    new = {**(old or {}), **row}
    for c in ("location", "claim", "severity", "status", "evidence"):
        if not isinstance(new.get(c), str) or not new[c].strip():
            errors.append(f"{i}: {c} is missing")
    if new.get("status") not in STATUSES:
        errors.append(f"{i}: status {new.get('status')!r} is not one of {', '.join(STATUSES)}")
    if "severity" in row and row["severity"] not in SEVERITIES:
        errors.append(f"{i}: severity {row['severity']!r} is not one of {', '.join(SEVERITIES)}")
    if new.get("submitted") not in ("pending", "posted"):
        errors.append(f"{i}: submitted {new.get('submitted')!r} is not pending or posted")
    became = new.get("status") if not old or old["status"] != new.get("status") else None
    evidence = new.get("evidence") or ""
    if became == "nits" and not ("論拠:" in evidence and "否定の根拠:" in evidence):
        errors.append(f"{i}: a nits row needs `論拠: ... / 否定の根拠: ...` in evidence")
    if became in ("resolved", "withdrawn") and old and not row.get("evidence"):
        errors.append(f"{i}: {became} needs new evidence: what was observed, not who said so")


def keys_ok(what, row, allowed, errors):
    if not isinstance(row, dict):
        errors.append(f"{what}: not an object")
        return False
    unknown = sorted(set(row) - set(allowed))
    if unknown:
        errors.append(f"{what} {row.get('id', '')}: unknown key {', '.join(unknown)}")
    return not unknown


def apply_run(db, data, units):
    """Apply one run's results inside a transaction; raise Refused with every reason at once."""
    errors = []
    lists = ("new_findings", "changed_findings", "trials", "entries", "reviewers")
    keys_ok("the run", data, ("pr", "run_id", "meta", *lists), errors)
    for k in ("pr", "run_id"):
        if not isinstance(data.get(k), str) or not data[k]:
            errors.append(f"{k} is missing or not a string")
    for k in lists:
        if not isinstance(data.get(k, []), list):
            errors.append(f"{k} is not an array")
    if errors:
        raise Refused(errors)
    pr, run_id = data["pr"], data["run_id"]
    now = datetime.datetime.now(datetime.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")

    meta = dict(data.get("meta") or {})
    keys_ok("meta", meta, PR_COLUMNS, errors)
    if "design_docs" in meta:
        meta["design_docs"] = json.dumps(meta["design_docs"], ensure_ascii=False)
    meta = {k: None if v is None else str(v) for k, v in meta.items() if k in PR_COLUMNS}
    if db.execute("SELECT 1 FROM pr WHERE pr = ?", (pr,)).fetchone() is None:
        insert(db, "pr", {"pr": pr, **meta})
    elif meta:
        db.execute(f"UPDATE pr SET {', '.join(f'{c} = ?' for c in meta)} WHERE pr = ?", [*meta.values(), pr])
    db.execute("INSERT OR IGNORE INTO run VALUES (?,?,?)", (pr, run_id, now))

    def current(table, i):
        r = db.execute(f"SELECT * FROM {table} WHERE pr = ? AND id = ?", (pr, i)).fetchone()
        return dict(r) if r else None

    for name in ("new_findings", "changed_findings"):
        for row in data.get(name, []):
            if not keys_ok(name, row, ("id", *FINDING_COLUMNS), errors):
                continue
            row = dict(row)
            i = row.pop("id", None)
            if not isinstance(i, str) or not re.fullmatch(r"F-\d+", i):
                errors.append(f"{name}: id {i!r} is not F-<n>")
                continue
            old = current("finding", i)
            if name == "new_findings" and old:
                errors.append(f"{i}: already there ({old['claim'][:60]}); another run took the id, renumber from load's next_finding")
                continue
            if name == "changed_findings" and not old:
                errors.append(f"{i}: no such finding to change")
                continue
            if isinstance(row.get("axes"), list):
                row["axes"] = ",".join(str(a) for a in row["axes"])
            if not old:
                row.setdefault("submitted", "pending")
            before = len(errors)
            check_finding({"id": i, **row}, old, errors)
            if len(errors) > before:
                continue
            if "location" in row:
                row["element"] = element_at(units, row["location"])
            if old:
                update(db, "finding", pr, i, {**row, "source": run_id})
            else:
                insert(db, "finding", {"pr": pr, "id": i, **row, "source": run_id})
            if "location" in row:
                name_paths(db, pr, i, row["location"], bare=True)

    for row in data.get("trials", []):
        if keys_ok("trials", row, ("id", *TRIAL_COLUMNS), errors):
            i = row.get("id")
            if not re.fullmatch(r"T-\d+", str(i)) or current("trial", i):
                errors.append(f"trials: id {i!r} is taken or not T-<n>")
            elif row.get("verdict") not in VERDICTS:
                errors.append(f"{i}: verdict {row.get('verdict')!r} is not one of {', '.join(VERDICTS)}")
            elif not current("finding", row.get("finding")):
                errors.append(f"{i}: no finding {row.get('finding')!r}")
            else:
                insert(db, "trial", {"pr": pr, "count": "1", **row, "source": run_id})

    for table, name, columns, text_of, bare in (
            ("entry", "entries", ("kind", "text"), lambda r: r["text"], False),
            ("reviewer", "reviewers", REVIEWER_COLUMNS, lambda r: r["location"], True)):
        for row in data.get(name, []):
            if not keys_ok(name, row, ("id", "closed", *columns), errors):
                continue
            row = dict(row)
            i = row.pop("id", None)
            if "closed" in row:
                row["closed"] = int(bool(row["closed"]))
            old = current(table, i) if i else None
            if i and not old:
                errors.append(f"{name}: no row {i}")
                continue
            new = {**(old or {}), **row}
            if table == "entry" and new.get("kind") not in ENTRY_KINDS:
                errors.append(f"entries: kind {new.get('kind')!r} is not one of {', '.join(ENTRY_KINDS)}")
                continue
            if not isinstance(text_of({"text": None, "location": None, **new}), str):
                errors.append(f"{name}: a new row needs {'text' if table == 'entry' else 'location'}")
                continue
            if old:
                update(db, table, pr, i, {**row, "source": run_id})
            else:
                i = row_id("N" if table == "entry" else "R", *(str(new.get(c) or "") for c in columns))
                if current(table, i):
                    continue
                insert(db, table, {"pr": pr, "id": i, **row, "source": run_id})
            name_paths(db, pr, i, text_of(new), bare)

    store_units(db, units, f"{pr}/{run_id}")
    if errors:
        raise Refused(errors)


def element_at(units, location):
    """`path#name` of the innermost element at a `path:line`, when the run's structure knows the file."""
    m = re.match(r"`?(.+?):(\d+)", location or "")
    if not m or not units or m[1] not in units["files"]:
        return None
    line = int(m[2])
    inside = [u for u in units["files"][m[1]] if any(a <= line <= b for a, b in u["lines"])]
    return min(inside, key=lambda u: sum(b - a for a, b in u["lines"]))["unit"] if inside else None


def store_units(db, units, run):
    if not units:
        return
    wanted = {u["unit"] for u in units["changed"]} | {u["unit"] for u in units["related"]}
    for path, listed in units["files"].items():
        for u in listed:
            if u["unit"] in wanted and u.get("hash"):
                db.execute("INSERT INTO element VALUES (?,?,?,?,?,?,?) ON CONFLICT (path, name, hash) "
                           "DO UPDATE SET last_run = excluded.last_run",
                           (path, u["unit"].split("#", 1)[1], u["hash"], u["kind"], u.get("parent"), run, run))
    for u in units["related"]:
        for via in u["via"]:
            pair = (u["unit"], via["unit"]) if via["relation"] != "callee" else (via["unit"], u["unit"])
            kind = "mentions" if via["relation"] == "mention" else "uses"
            db.execute("INSERT INTO relation VALUES (?,?,?,?) ON CONFLICT DO UPDATE SET last_run = excluded.last_run",
                       (*pair, kind, run))


def back_up(db, cache_dir, repo):
    path = os.path.join(cache_dir, "_backup", repo + ".sqlite3")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = f"{path}.{os.getpid()}.tmp"
    copy = sqlite3.connect(tmp)
    db.backup(copy)
    copy.close()
    os.replace(tmp, path)


def counts(db):
    return {t: db.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in ("pr", *KEPT, "element", "relation")}


def mark_posted(db, pr, posted):
    """Set submitted to posted for {id: (comment URL, review id)}; return the ids set and the notes on the others."""
    done, notes = [], []
    with transaction(db):
        for i, (url, review) in posted.items():
            row = db.execute("SELECT * FROM finding WHERE pr = ? AND id = ?", (pr, i)).fetchone()
            if row is None:
                notes.append(f"{i}: no row in the database")
            elif row["submitted"] == "posted":
                done.append(i)
            elif row["submitted"] != "pending":
                notes.append(f"{i}: submitted is {row['submitted']!r}, not pending; row left as it is")
            else:
                update(db, "finding", pr, i, {
                    "submitted": "posted", "evidence": f"{row['evidence'] or ''}; 投稿 <{url}>（pending review {review}）"})
                done.append(i)
    return done, notes


# ---- commands ----------------------------------------------------------------

def csv(text):
    return None if text is None else [x for x in text.split(",") if x]


def read_paths(path):
    if path is None:
        return None
    with open(path, encoding="utf-8") as fh:
        return [ln.rstrip("\n") for ln in fh if ln.strip()]


def emit(rows):
    for r in rows:
        print(json.dumps(r, ensure_ascii=False))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="command", required=True)
    for name in ("init", "load", "rows", "digest", "write"):
        p = sub.add_parser(name)
        p.add_argument("repo")
        p.add_argument("--dir", default=DEFAULT_DIR)
        if name == "init":
            p.add_argument("--existing", action="store_true")
        elif name == "load":
            p.add_argument("pr")
        elif name in ("rows", "digest"):
            which = p.add_mutually_exclusive_group()
            which.add_argument("--pr")
            which.add_argument("--exclude")
            p.add_argument("--paths-file", required=name == "digest")
            if name == "rows":
                p.add_argument("--kind")
                p.add_argument("--ids")
                p.add_argument("--status")
                p.add_argument("--untried", action="store_true")
        else:
            p.add_argument("run_json")
            p.add_argument("--units")
    a = ap.parse_args()
    if not re.fullmatch(r"[\w.-]+?__[\w.-]+", a.repo):
        ap.error(f"REPO is <owner>__<repo>, not {a.repo!r}")
    path = db_path(a.dir, a.repo)
    creates = a.command == "write" or (a.command == "init" and not a.existing)
    if not creates and not os.path.exists(path) and not caches(a.dir, a.repo):
        print(f"nothing is known of {a.repo} in {a.dir}", file=sys.stderr)
        return 2
    os.makedirs(a.dir, exist_ok=True)
    db = connect(path)
    try:
        imported, warnings = init(db, a.dir, a.repo)
        for w in warnings:
            print(f"warning: {w}", file=sys.stderr)
        if a.command == "init":
            emit([{"db": path, "imported": imported, **counts(db)}])
        elif a.command == "load":
            emit(load(db, a.pr))
        elif a.command == "rows":
            kinds = csv(a.kind) or KINDS
            if set(kinds) - set(KINDS):
                ap.error(f"--kind takes {', '.join(KINDS)}")
            emit(select(db, a.pr, a.exclude, kinds, csv(a.ids), csv(a.status), read_paths(a.paths_file), a.untried))
        elif a.command == "digest":
            dates = {r["pr"]: r["last_reviewed_at"] for r in db.execute("SELECT pr, last_reviewed_at FROM pr")}
            kinds = [k for k in KINDS if k != "trial"]
            for line in digest(select(db, a.pr, a.exclude, kinds, paths=read_paths(a.paths_file)), dates):
                print(line)
        else:
            with open(a.run_json, encoding="utf-8") as fh:
                data = json.load(fh)
            units = None
            if a.units:
                with open(a.units, encoding="utf-8") as fh:
                    units = json.load(fh)
            before = counts(db)
            back_up(db, a.dir, a.repo)
            with transaction(db):
                apply_run(db, data, units)
            emit([{"before": before, "after": counts(db)}])
    except Refused as e:
        print("nothing was written:\n" + "\n".join(e.args[0]), file=sys.stderr)
        return 1
    except (OSError, ValueError) as e:
        print(f"unreadable: {e}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())

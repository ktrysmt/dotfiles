#!/usr/bin/env python3
"""Read the rows of a change-review PR cache without printing the cache.

The cache is an active file (<owner>__<repo>__<number>.md) plus an optional
history directory (<owner>__<repo>__<number>.history/, one Markdown file per
run). Rows are resolved by id: a row in a later history file replaces an
earlier one, and a row in the active file replaces any history row.

History files are ordered by the UTC timestamp in their names,
<number>-<YYYYMMDDTHHMMSSZ>[-migrated].md (SKILL.md Step 0), a run's
`-migrated` file before the run's own file. A file whose name carries no such
timestamp is ordered by its modification time, with a warning on stderr.

A `|` inside a cell must be written `\\|`. An unescaped one splits the cell
and shifts every later column. Such a finding row is read around its status
cell, found between known neighbours (a severity cell in v2, an axes cell in
v1); a trial row around its 連鎖 cell. A row that cannot be read that way is
read by position, with a warning on stderr.

Usage:
  cache_rows.py CACHE_MD [--history DIR] [--path TEXT]... [--paths-file FILE]
                [--status S1,S2] [--trials] [--count] [--digest]

--path may be repeated, and --paths-file reads one TEXT per line; a row is kept
when its file:line contains any of them, or when the file part of its
file:line (before the first colon), three characters or longer, is contained in
any of them: earlier runs wrote abbreviations such as `OPERATION:137` for a
long path. A --paths-file with no line keeps no row.

Output: one compact JSON object per line. --count prints one JSON object with
the number of distinct finding ids, trial ids and other-reviewer rows.
--digest prints one tab-separated line per finding row instead: id, file:line,
status and the first 80 characters of the 要旨. It is the dedup digest that
SKILL.md Step 4 hands to the agents, who look single rows up with --path.
Schema v1 caches (no severity column, no history directory) are read too.
"""
import argparse
import datetime
import glob
import json
import os
import re
import sys

FINDINGS = "既出の指摘"
TRIALS = "修正の試行"
REVIEWERS = "他レビュアの指摘"

FINDING_KEYS = {
    "id": "id",
    "file:line": "location",
    "観点": "axes",
    "severity": "severity",
    "status": "status",
    "根拠url": "evidence",
    "提出": "submitted",
}
TRIAL_KEYS = {
    "trial": "trial",
    "finding": "finding",
    "回数": "count",
    "判定": "verdict",
    "記録": "record",
}
STATUSES = {"open", "resolved", "withdrawn", "out-of-scope", "nits",
            "accepted-tradeoff", "superseded"}
SEVERITIES = {"high", "medium", "low", "nits", "?"}
AXIS = r"[0-9](?:\([0-9]\))?"
AXES = re.compile(rf"{AXIS}(?:\s*[,、・/]\s*{AXIS})*|-")
RUN_FILE = re.compile(r"\d+-(\d{8}T\d{6}Z)(-migrated)?\.md")

_warned = set()


def warn(msg):
    if msg not in _warned:
        _warned.add(msg)
        print(f"warning: {msg}", file=sys.stderr)


def split_row(line):
    cells = re.split(r"(?<!\\)\|", line.strip())
    if cells and cells[0] == "":
        cells = cells[1:]
    if cells and cells[-1] == "":
        cells = cells[:-1]
    return [c.strip().replace("\\|", "|") for c in cells]


def tables(path):
    """Yield (section heading, header cells, [row cells]) for every table in a Markdown file."""
    section = None
    header = None
    rows = []
    with open(path, encoding="utf-8") as fh:
        lines = fh.read().splitlines()
    for line in lines + [""]:
        if line.startswith("## "):
            if header is not None:
                yield section, header, rows
            section, header, rows = line[3:].strip(), None, []
            continue
        if line.startswith("|"):
            cells = split_row(line)
            if header is None:
                header = cells
            elif all(re.fullmatch(r":?-{3,}:?", c) for c in cells if c):
                continue
            else:
                rows.append(cells)
        elif header is not None and line.strip() == "":
            yield section, header, rows
            header, rows = None, []


def normalize(row, keys, claim_prefix):
    out = {}
    for k, v in row.items():
        lk = k.lower()
        if lk in keys:
            out[keys[lk]] = v
        elif k.startswith(claim_prefix):
            out["claim" if claim_prefix == "要旨" else "chain"] = v
    return out


def spread(names, cells, wide):
    """Map cells to names when the column at index `wide` absorbs the extra cells."""
    extra = len(cells) - len(names)
    if extra == 0:
        return dict(zip(names, cells))
    if extra < 0 or wide is None:
        return None
    out = {}
    for k, name in enumerate(names):
        if k < wide:
            out[name] = cells[k]
        elif k == wide:
            out[name] = "|".join(cells[k:k + extra + 1])
        else:
            out[name] = cells[k + extra]
    return out


def status_index(header, cells):
    """Index of the status cell of a finding row, or None when it cannot be told."""
    if "status" not in header:
        return None
    if len(cells) == len(header):
        return header.index("status")
    if "severity" in header:
        def follows(c):
            return c in SEVERITIES
    else:
        def follows(c):
            return bool(AXES.fullmatch(c))
    hits = [i for i in range(1, len(cells)) if cells[i] in STATUSES and follows(cells[i - 1])]
    return hits[0] if len(hits) == 1 else None


def finding_row(header, cells):
    """Return (normalized row, read_by_position)."""
    if len(cells) == len(header):
        return normalize(dict(zip(header, cells)), FINDING_KEYS, "要旨"), False
    si = status_index(header, cells)
    if si is not None:
        hs = header.index("status")
        before, after = header[:hs], header[hs + 1:]
        wide_b = next((k for k, h in enumerate(before) if h.startswith("要旨")), None)
        wide_a = next((k for k, h in enumerate(after) if h.lower().startswith("根拠")), None)
        b = spread(before, cells[:si], wide_b)
        a = spread(after, cells[si + 1:], wide_a)
        if b is not None and a is not None:
            row = {**b, "status": cells[si], **a}
            return normalize(row, FINDING_KEYS, "要旨"), False
    return normalize(dict(zip(header, cells)), FINDING_KEYS, "要旨"), True


def trial_row(header, cells):
    """Return (normalized row, read_by_position)."""
    if len(cells) == len(header):
        return normalize(dict(zip(header, cells)), TRIAL_KEYS, "連鎖"), False
    wide = next((k for k, h in enumerate(header) if h.startswith("連鎖")), None)
    row = spread(header, cells, wide)
    if row is not None:
        return normalize(row, TRIAL_KEYS, "連鎖"), False
    return normalize(dict(zip(header, cells)), TRIAL_KEYS, "連鎖"), True


def order_key(path):
    name = os.path.basename(path)
    m = RUN_FILE.fullmatch(name)
    if m:
        return (m.group(1), 0 if m.group(2) else 1, name)
    ts = datetime.datetime.fromtimestamp(os.path.getmtime(path), datetime.UTC).strftime("%Y%m%dT%H%M%SZ")
    warn(f"{name}: no UTC timestamp in the file name; ordered by its modification time {ts}")
    return (ts, 0 if name.endswith("-migrated.md") else 1, name)


def history_files(cache, history):
    hdir = history or re.sub(r"\.md$", "", cache) + ".history"
    return sorted(glob.glob(os.path.join(hdir, "*.md")), key=order_key)


def collect(cache, history, want):
    resolved = {}
    reviewers = 0
    sources = history_files(cache, history) + ([cache] if os.path.exists(cache) else [])
    for src in sources:
        for section, header, rows in tables(src):
            if section is None:
                continue
            if want == "findings" and section.startswith(FINDINGS):
                for cells in rows:
                    n, by_position = finding_row(header, cells)
                    if re.match(r"F-\d+", n.get("id", "")):
                        if by_position:
                            warn(f"{os.path.basename(src)}: row {n['id']} has {len(cells)} cells for {len(header)} columns; read by position")
                        n["source"] = os.path.basename(src)
                        resolved[n["id"]] = n
            elif want == "trials" and section.startswith(TRIALS):
                for cells in rows:
                    n, by_position = trial_row(header, cells)
                    if re.match(r"T-\d+", n.get("trial", "")):
                        if by_position:
                            warn(f"{os.path.basename(src)}: row {n['trial']} has {len(cells)} cells for {len(header)} columns; read by position")
                        n["source"] = os.path.basename(src)
                        resolved[n["trial"]] = n
            elif want == "reviewers" and section.startswith(REVIEWERS):
                reviewers += sum(1 for cells in rows if any(v.startswith("@") for v in cells))
    return reviewers if want == "reviewers" else list(resolved.values())


def names_path(location, paths):
    """True when a row's file:line names one of the paths, in full or by an abbreviation."""
    head = location.split(":", 1)[0].strip()
    return any(p in location or (len(head) >= 3 and head in p) for p in paths)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cache")
    ap.add_argument("--history")
    ap.add_argument("--path", action="append", default=[],
                    help="keep rows whose file:line contains this text; repeatable")
    ap.add_argument("--paths-file", help="a file with one --path text per line")
    ap.add_argument("--status", help="comma-separated statuses to keep")
    ap.add_argument("--trials", action="store_true")
    ap.add_argument("--count", action="store_true")
    ap.add_argument("--digest", action="store_true",
                    help="print id, file:line, status and the first 80 characters of the 要旨, tab-separated")
    a = ap.parse_args()
    if a.digest and (a.trials or a.count):
        ap.error("--digest cannot be combined with --trials or --count")
    if not os.path.exists(a.cache) and not history_files(a.cache, a.history):
        print(f"no cache: {a.cache}", file=sys.stderr)
        return 2
    if a.count:
        print(json.dumps({
            "findings": len(collect(a.cache, a.history, "findings")),
            "trials": len(collect(a.cache, a.history, "trials")),
            "reviewers": collect(a.cache, a.history, "reviewers"),
        }))
        return 0
    rows = collect(a.cache, a.history, "trials" if a.trials else "findings")
    paths = list(a.path)
    if a.paths_file:
        with open(a.paths_file, encoding="utf-8") as fh:
            paths += [ln.strip() for ln in fh if ln.strip()]
    if a.path or a.paths_file:
        rows = [r for r in rows if names_path(r.get("location", ""), paths)]
    if a.status:
        keep = set(a.status.split(","))
        rows = [r for r in rows if r.get("status") in keep]
    for r in rows:
        if a.digest:
            cells = [r.get("id", ""), r.get("location", ""), r.get("status", ""), r.get("claim", "")[:80]]
            print("\t".join(re.sub(r"\s+", " ", c) for c in cells))
        else:
            print(json.dumps(r, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""Migrate change-review PR caches from schema v1 to v2, outside a review run.

pr-mode.md Step 9 item 2 migrates a v1 cache during the next review of its PR.
That review then reads the whole v1 file, rewrites it, and runs at full depth
(pr-mode.md Step 2b, check 2). This script performs the same migration ahead
of time, for open pull requests only, so the next review reads a v2 cache.

Per v1 cache (<owner>__<repo>__<number>.md whose frontmatter lacks
`schema_version: 2`):
  1. The PR must be OPEN, and its base branch must still be the cached `base`
     (`gh pr view`). The file must not have changed in the last
     --min-age-minutes, and must have no history directory yet.
  2. last_reviewed_base_sha is the merge base of the cached base branch and
     last_reviewed_head_sha, from GitHub's compare API (`gh api`, GET only),
     the value pr-mode.md Step 2 records with `git merge-base`. When the base
     branch already contains that head (status behind or identical), today's
     merge base differs from the one at the review, and the file is skipped.
     Validated: the merge base is an ancestor of the head and of the base
     branch (compare status ahead or identical).
  3. Every v1 run was at full depth (light depth arrived with schema v2), so
     last_full_review_head_sha / _base_sha equal last_reviewed_*.
  4. Rows are split the way pr-mode.md Step 9 item 2 says. Open finding rows
     stay in the cache, with a severity column of `?`. Every other finding
     row (under the v1 header exactly as it was), every 修正の試行 section,
     and every section outside the v2 schema go verbatim to
     <history dir>/<run id>-migrated.md. Prose inside 既出の指摘 goes to both.
     Design documents get the version `unknown`, so the next review of a PR
     with design documents runs at full depth once (Step 2b, check 4).
  5. cache_rows.py counts after the migration must be >= the counts before.
     A finding row whose status cannot be read unambiguously skips the file.

Dry run by default: writes the would-be files under --out and touches nothing
in the cache directory. --apply additionally writes, per migrated file:
<cache without .md>.v1-<run id>.bak (a copy), the history file (never
overwritten), then the cache file (replaced atomically, and only if its
content is unchanged since it was read). Nothing is ever deleted.

Usage: migrate_v1.py [--dir DIR] [--out DIR] [--apply] [--min-age-minutes N] [FILE ...]
Prints one JSON line per v1 cache and a summary line.
Exit: 0 when every v1 cache was migrated or skipped with a reason; 1 when a
count check failed or a write was refused for some file.
"""
import argparse
import datetime
import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
KEEP_IN_CACHE = ["確定した設計判断", "他レビュアの指摘", "未解決の疑問"]
FINDINGS = "既出の指摘"
TRIALS = "修正の試行"


class Skip(Exception):
    pass


def load_cache_rows():
    spec = importlib.util.spec_from_file_location("cache_rows", os.path.join(HERE, "cache_rows.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def counts(cr, cache, history):
    return {
        "findings": len(cr.collect(cache, history, "findings")),
        "trials": len(cr.collect(cache, history, "trials")),
        "reviewers": cr.collect(cache, history, "reviewers"),
    }


def gh_json(args):
    p = subprocess.run(["gh"] + args, capture_output=True, text=True, check=False)
    if p.returncode != 0:
        first = (p.stderr.strip().splitlines() or ["no output"])[0]
        raise Skip(f"gh {args[0]} failed: {first[:120]}")
    return json.loads(p.stdout)


def compare(repo, base, head):
    path = f"repos/{repo}/compare/{urllib.parse.quote(base, safe='/')}...{urllib.parse.quote(head, safe='/')}"
    return gh_json(["api", path, "--jq", "{mb: .merge_base_commit.sha, status: .status}"])


def split_cells(line):
    cells = re.split(r"(?<!\\)\|", line.strip())
    if cells and cells[0] == "":
        cells = cells[1:]
    if cells and cells[-1] == "":
        cells = cells[:-1]
    return [c.strip() for c in cells]


def insert_cell(line, index, value):
    """Insert a cell before cell `index` of a table row, keeping every other character."""
    parts = re.split(r"(?<!\\)\|", line)
    parts.insert(index + 1, f" {value} ")
    return "|".join(parts)


def is_separator(cells):
    return bool(cells) and all(re.fullmatch(r":?-{3,}:?", c) for c in cells if c)


def row_status(cr, cells, header):
    """Return (status, index) of a finding row, or raise Skip when it cannot be told.

    An unescaped `|` in a cell shifts the columns; cache_rows.status_index
    finds the status cell by its neighbours, the way the skill reads the row.
    """
    i = cr.status_index(header, cells)
    if i is None:
        raise Skip(f"cannot read the status of row {cells[0]} ({len(cells)} cells for {len(header)} columns)")
    if cells[i] not in cr.STATUSES:
        raise Skip(f"unknown status {cells[i]!r} in row {cells[0]}")
    return cells[i], i


def parse(text):
    if not text.startswith("---\n"):
        raise Skip("no frontmatter")
    end = text.find("\n---\n", 4)
    if end < 0:
        raise Skip("frontmatter not closed")
    fm = text[4:end].split("\n")
    body = text[end + 5:].split("\n")
    preamble, sections, cur = [], [], None
    for line in body:
        if line.startswith("## "):
            cur = (line[3:].strip(), [])
            sections.append(cur)
        elif cur is None:
            preamble.append(line)
        else:
            cur[1].append(line)
    return fm, preamble, sections


def fm_value(fm, key):
    for line in fm:
        if line.startswith(key + ":"):
            return line[len(key) + 1:].strip()
    return None


def new_frontmatter(fm, base_sha, head_sha):
    if any(line.startswith(("last_reviewed_base_sha:", "last_full_review_")) for line in fm):
        raise Skip("frontmatter already has v2 keys without schema_version: 2")
    out, docs, in_docs = ["schema_version: 2"], 0, False
    anchors = set()
    for line in fm:
        if in_docs and re.match(r"\s+-\s", line):
            if " | " not in line:
                line = line.rstrip() + " | unknown"
            docs += 1
            out.append(line)
            continue
        in_docs = False
        out.append(line)
        if line.startswith("design_docs:"):
            in_docs = line.strip() == "design_docs:"
        if line.startswith("last_reviewed_head_sha:"):
            out.append(f"last_reviewed_base_sha: {base_sha}")
            anchors.add("head")
        if line.startswith("last_reviewed_at:"):
            out.append(f"last_full_review_head_sha: {head_sha}")
            out.append(f"last_full_review_base_sha: {base_sha}")
            anchors.add("at")
    if anchors != {"head", "at"}:
        raise Skip("frontmatter lacks last_reviewed_head_sha or last_reviewed_at")
    return out, docs


def last_rows(lines):
    """Index of the last row of each id in the findings tables of a section.

    cache_rows.py resolves a repeated id to its last row, and a cache row
    overrides every history row; only a last row may stay in the cache.
    """
    last, header, kind = {}, None, None
    for i, line in enumerate(lines):
        if not line.startswith("|"):
            header, kind = None, None
            continue
        cells = split_cells(line)
        if header is None:
            header = cells
            kind = "findings" if cells and cells[0] == "id" and "status" in cells else "other"
        elif kind == "findings" and not is_separator(cells):
            last[cells[0]] = i
    return set(last.values())


def split_findings(lines, cr):
    """Return (cache lines, history lines, open rows, closed rows)."""
    cache, hist = [], []
    header, kind, n_open, n_closed = None, None, 0, 0
    keep = last_rows(lines)
    for idx, line in enumerate(lines):
        if not line.startswith("|"):
            header, kind = None, None
            cache.append(line)
            hist.append(line)
            continue
        cells = split_cells(line)
        if header is None:
            header = cells
            kind = "findings" if cells and cells[0] == "id" and "status" in cells else "other"
            if kind == "findings":
                if "severity" in header:
                    cache.append(line)
                else:
                    cache.append(insert_cell(line, header.index("status"), "severity"))
                hist.append(line)
            else:
                cache.append(line)
            continue
        if is_separator(cells):
            if kind == "findings":
                n = len(header) + (0 if "severity" in header else 1)
                cache.append("|" + "---|" * n)
                hist.append(line)
            else:
                cache.append(line)
            continue
        if kind != "findings":
            cache.append(line)
            continue
        st, si = row_status(cr, cells, header)
        if st == "open" and idx in keep:
            cache.append(line if "severity" in header else insert_cell(line, si, "?"))
            n_open += 1
        else:
            hist.append(line)
            n_closed += 1
    return cache, hist, n_open, n_closed


def strip_blank(lines):
    while lines and lines[0].strip() == "":
        lines = lines[1:]
    while lines and lines[-1].strip() == "":
        lines = lines[:-1]
    return lines


def build(text, base_sha, head_sha, cr):
    fm, preamble, sections = parse(text)
    names = [s[0] for s in sections]
    for name in [FINDINGS] + KEEP_IN_CACHE:
        if names.count(name) > 1:
            raise Skip(f"duplicate section {name}")
    if FINDINGS not in names:
        raise Skip("no 既出の指摘 section")
    new_fm, docs = new_frontmatter(fm, base_sha, head_sha)
    cache_sections, hist_sections, moved = {}, [], []
    n_open = n_closed = n_trial_sections = 0
    for name, lines in sections:
        if name == FINDINGS:
            c, h, n_open, n_closed = split_findings(lines, cr)
            cache_sections[name] = strip_blank(c)
            if n_closed:
                hist_sections.append((name, strip_blank(h)))
        elif name in KEEP_IN_CACHE:
            cache_sections[name] = strip_blank(lines)
        else:
            if name.startswith(TRIALS):
                n_trial_sections += 1
            else:
                moved.append(name)
            hist_sections.append((name, strip_blank(lines)))
    out = ["---"] + new_fm + ["---"]
    pre = strip_blank(preamble)
    if pre:
        out += [""] + pre
    for name in [FINDINGS] + KEEP_IN_CACHE:
        out += ["", f"## {name}", ""] + cache_sections.get(name, [])
    cache_text = "\n".join(out).rstrip("\n") + "\n"
    hist_out = []
    for name, lines in hist_sections:
        hist_out += [f"## {name}", ""] + lines + [""]
    hist_text = "\n".join(hist_out).rstrip("\n") + "\n" if hist_out else ""
    info = {"open_rows": n_open, "closed_rows": n_closed, "trial_sections": n_trial_sections,
            "moved_sections": moved, "design_docs_unknown": docs}
    return cache_text, hist_text, info


def migrate(path, args, cr, run_ts, out_dir):
    name = os.path.basename(path)
    with open(path, "rb") as fh:
        raw = fh.read()
    text = raw.decode("utf-8")
    fm, _, _ = parse(text)
    if fm_value(fm, "schema_version") == "2":
        return None
    rec = {"file": name}
    try:
        age = (time.time() - os.path.getmtime(path)) / 60
        if age < args.min_age_minutes:
            raise Skip(f"modified {age:.0f} min ago; a review may be running")
        m = re.fullmatch(r"([\w.-]+/[\w.-]+)#(\d+)", fm_value(fm, "pr") or "")
        if not m:
            raise Skip("pr field is not <owner>/<repo>#<number>")
        repo, number = m.group(1), m.group(2)
        stem = path[:-3]
        hdir = stem + ".history"
        if os.path.exists(hdir):
            raise Skip("history directory already exists")
        base, head = fm_value(fm, "base"), fm_value(fm, "last_reviewed_head_sha")
        if not base or not head or not re.fullmatch(r"[0-9a-f]{40}", head):
            raise Skip("base or last_reviewed_head_sha missing")
        pr = gh_json(["pr", "view", number, "--repo", repo, "--json", "state,baseRefName"])
        if pr.get("state") != "OPEN":
            raise Skip(f"PR {pr.get('state')}")
        if pr.get("baseRefName") != base:
            raise Skip(f"base branch changed: {base} -> {pr.get('baseRefName')}")
        c = compare(repo, base, head)
        if c["status"] in ("behind", "identical") or c["mb"] == head:
            raise Skip("the base branch already contains the reviewed head")
        mb = c["mb"]
        for other in (head, base):
            v = compare(repo, mb, other)
            if v["status"] not in ("ahead", "identical"):
                raise Skip(f"merge base is not an ancestor of {other} ({v['status']})")
        cache_text, hist_text, info = build(text, mb, head, cr)
        rec.update(info)
        run_id = f"{number}-{run_ts}"
        # Write the would-be files under out_dir and count rows there.
        o_cache = os.path.join(out_dir, name)
        o_hdir = os.path.join(out_dir, os.path.basename(hdir))
        o_hist = os.path.join(o_hdir, f"{run_id}-migrated.md")
        os.makedirs(o_hdir, exist_ok=True)
        with open(o_cache, "w", encoding="utf-8") as fh:
            fh.write(cache_text)
        if hist_text:
            with open(o_hist, "w", encoding="utf-8") as fh:
                fh.write(hist_text)
        before = counts(cr, path, os.path.join(out_dir, "_no_history_"))
        after = counts(cr, o_cache, o_hdir)
        rec.update({"before": before, "after": after,
                    "bytes": [len(raw), len(cache_text.encode("utf-8"))],
                    "last_reviewed_base_sha": mb, "preview": o_cache})
        if any(after[k] < before[k] for k in before):
            rec.update({"action": "error", "reason": "row count dropped in the preview"})
            return rec
        if not args.apply:
            rec["action"] = "would-migrate"
            return rec
        # Apply: backup, history, then the cache file.
        bak = f"{stem}.v1-{run_id}.bak"
        with open(bak, "xb") as fh:
            fh.write(raw)
        os.makedirs(hdir, exist_ok=True)
        if hist_text:
            with open(os.path.join(hdir, f"{run_id}-migrated.md"), "x", encoding="utf-8") as fh:
                fh.write(hist_text)
        with open(path, "rb") as fh:
            if hashlib.sha256(fh.read()).digest() != hashlib.sha256(raw).digest():
                rec.update({"action": "error", "reason": f"cache changed while migrating; backup {os.path.basename(bak)} and history written, cache left as is"})
                return rec
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=name + ".", suffix=".migrating")
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(cache_text)
        shutil.copymode(path, tmp)
        os.replace(tmp, path)
        final = counts(cr, path, hdir)
        rec.update({"after": final, "backup": os.path.basename(bak)})
        if any(final[k] < before[k] for k in before):
            rec.update({"action": "error", "reason": f"row count dropped after writing; restore from {os.path.basename(bak)}"})
            return rec
        rec["action"] = "migrated"
        return rec
    except Skip as e:
        rec.update({"action": "skip", "reason": str(e)})
        return rec
    except FileExistsError as e:
        rec.update({"action": "error", "reason": f"refused to overwrite {e.filename}"})
        return rec


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("files", nargs="*")
    ap.add_argument("--dir", default=os.path.expanduser("~/.claude/pr-context"))
    ap.add_argument("--out", help="directory for the would-be files (default: DIR/_migrate_preview/<UTC timestamp>)")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--min-age-minutes", type=float, default=60)
    args = ap.parse_args()
    files = args.files or sorted(
        os.path.join(args.dir, f) for f in os.listdir(args.dir)
        if f.endswith(".md") and os.path.isfile(os.path.join(args.dir, f)))
    run_ts = datetime.datetime.now(datetime.UTC).strftime("%Y%m%dT%H%M%SZ")
    out_dir = args.out or os.path.join(args.dir, "_migrate_preview", run_ts)
    os.makedirs(out_dir, exist_ok=True)
    cr = load_cache_rows()
    summary, failed = {}, False
    for path in files:
        try:
            rec = migrate(path, args, cr, run_ts, out_dir)
        except Skip as e:
            rec = {"file": os.path.basename(path), "action": "skip", "reason": str(e)}
        if rec is None:
            continue
        summary[rec["action"]] = summary.get(rec["action"], 0) + 1
        failed |= rec["action"] == "error"
        print(json.dumps(rec, ensure_ascii=False))
    print(json.dumps({"summary": summary, "out": out_dir, "apply": args.apply}))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())

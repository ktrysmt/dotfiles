#!/usr/bin/env -S python3 -I
"""Put inline comments on a GitHub PR as the caller's own PENDING review.

  pending.py collect [--pr URL|NUMBER] [--session ID] [--nits] [--open]
                     [--ids F-001,F-002] [--exclude F-003] [--paths A,B]
  pending.py post COMMENTS_MD [--dry-run]

collect resolves the PR and its last change-review run, picks what is not
posted yet, checks every target line against the PR's current diff, and writes
the material for the comment bodies to a JSON file. It writes nothing to
GitHub. Without a selection flag it picks the run's new findings; when the run
raised none, the open findings of earlier runs; when there are none either, the
run's nits. --nits adds the run's nits, --open the earlier open findings, and
--ids picks exactly the named rows, posted ones included. --paths picks no row:
it only lists the commentable lines of the named files, for findings that are
not in the cache.

post reads the comment bodies from COMMENTS_MD, validates them, creates the
caller's pending review or adds to the one that exists, reads the comments back
to confirm their lines, and records them in the change-review cache. It never
submits a review: no code path here sends an `event`.

COMMENTS_MD:
  <!-- pending-comment OWNER/REPO#NUMBER head=SHA -->

  <!-- comment id=F-001 path="dir/file.md" line=42 -->
  body
  <!-- comment id=F-002 path="dir/file.md" start_line=50 line=52 -->
  body

`side=LEFT` targets a removed line. Progress and errors are one line each.
"""
import argparse
import datetime
import difflib
import glob
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.parse

HERE = os.path.dirname(os.path.realpath(__file__))
CONTEXT = os.path.expanduser("~/.claude/pr-context")
PR_URL = re.compile(r"github\.com/([^/\s]+)/([^/\s]+)/pull/(\d+)")
CACHE_REF = re.compile(r"pr-context/(?:_stats/)?([A-Za-z0-9-]+)__([A-Za-z0-9._-]+?)__(\d+)(?!\d)")
RUN_DIR = re.compile(r"(/[^\s\"'\\;$]+/scratchpad/(\d+)-\d{8}T\d{6}Z)")
REPORT = re.compile(r"^(?:新規 \d+|対象[:：])", re.MULTILINE)
LOCATION = re.compile(r"^(.+?):(\d+)(?:\s*[-〜~]\s*(\d+))?")
HUNK = re.compile(r"^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@")
FILE_HEADER = re.compile(r"^<!-- pending-comment ([^/\s]+)/([^#\s]+)#(\d+) head=([0-9a-f]{40}) -->\s*$")
COMMENT_HEADER = re.compile(r"^<!-- comment (.+?) -->\s*$")
ATTR = re.compile(r'(\w+)=(?:"([^"]*)"|(\S+))')
DISCUSSION = re.compile(r"discussion_r(\d+)")
UNPOSTED = re.compile(r"^(.*\S)\s*\|\s*pending\s*\|\s*$")


class Fail(Exception):
    pass


def load_cache_rows():
    path = os.path.join(HERE, "..", "change-review", "scripts", "cache_rows.py")
    spec = importlib.util.spec_from_file_location("cache_rows", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def gh(*args, payload=None):
    cmd = ["gh", "api", *args]
    if payload is not None:
        cmd += ["--input", "-"]
    p = subprocess.run(cmd, check=False, input=None if payload is None else json.dumps(payload),
                       capture_output=True, text=True)
    if p.returncode:
        detail = p.stdout.strip() or " ".join(
            ln for ln in p.stderr.splitlines() if ln and not ln.startswith(("hint:", " ")))
        raise Fail(f"gh api {args[0]}: {detail[:600]}")
    return p.stdout


def gh_list(path):
    return [x for page in json.loads(gh(path, "--paginate", "--slurp")) for x in page]


# ---- GitHub state -----------------------------------------------------------

def diff_lines(patch):
    """{"RIGHT"|"LEFT": {line: (hunk number, text)}} for every line a comment may target."""
    out = {"RIGHT": {}, "LEFT": {}}
    old = new = hunk = 0
    for ln in patch.split("\n"):
        m = HUNK.match(ln)
        if m:
            old, new, hunk = int(m[1]), int(m[2]), hunk + 1
            continue
        mark, text = ln[:1], ln[1:]
        if mark == "\\":
            continue
        if mark != "+":
            out["LEFT"][old] = (hunk, text)
            old += 1
        if mark != "-":
            out["RIGHT"][new] = (hunk, text)
            new += 1
    return out


def ranges(numbers):
    out = []
    for n in sorted(numbers):
        if out and n == out[-1][1] + 1:
            out[-1][1] = n
        else:
            out.append([n, n])
    return [f"{a}-{b}" for a, b in out]


class PR:
    def __init__(self, owner, repo, number):
        self.slug, self.number = f"{owner}/{repo}", int(number)
        self.api = f"repos/{owner}/{repo}/pulls/{number}"
        self.key = f"{owner}__{repo}__{number}"
        self.cache = os.path.join(CONTEXT, self.key + ".md")
        info = json.loads(gh(self.api))
        self.head, self.state = info["head"]["sha"], info["state"]
        self.title, self.url = info["title"], info["html_url"]
        self.me = json.loads(gh("user"))["login"]
        # A file too large to diff comes back without `patch`: its lines cannot be checked here.
        self.files = {f["filename"]: diff_lines(f["patch"]) if f.get("patch") else None
                      for f in gh_list(f"{self.api}/files?per_page=100")}

    def pending(self):
        mine = [r for r in gh_list(f"{self.api}/reviews?per_page=100")
                if r["state"] == "PENDING" and r["user"]["login"] == self.me]
        return mine[-1] if mine else None

    def review_comments(self, review_id):
        return gh_list(f"{self.api}/reviews/{review_id}/comments?per_page=100")

    def my_comments(self):
        """The caller's root comments on the PR, the pending review's included."""
        review = self.pending()
        listed = gh_list(f"{self.api}/comments?per_page=100")
        return [x for x in listed + (self.review_comments(review["id"]) if review else [])
                if x["user"]["login"] == self.me and not x.get("in_reply_to_id")]

    def text(self, path, ref):
        try:
            return gh(f"repos/{self.slug}/contents/{urllib.parse.quote(path)}?ref={ref}",
                      "-H", "Accept: application/vnd.github.raw").split("\n")
        except Fail:
            return None


# ---- the change-review run --------------------------------------------------

def read_session(session):
    """(run directories, cache references, last report) of a session, oldest first."""
    runs, refs, report = [], [], None
    for path in glob.glob(os.path.expanduser(f"~/.claude/projects/*/{glob.escape(session)}.jsonl")):
        with open(path, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                if '"assistant"' not in line:
                    continue
                try:
                    entry = json.loads(line)
                except ValueError:
                    continue
                if entry.get("type") != "assistant" or entry.get("isSidechain"):
                    continue
                content = entry.get("message", {}).get("content")
                for part in content if isinstance(content, list) else []:
                    if part.get("type") == "tool_use":
                        raw = json.dumps(part.get("input"), ensure_ascii=False)
                        runs += [(m[1], m[2]) for m in RUN_DIR.finditer(raw)]
                        refs += [m.groups() for m in CACHE_REF.finditer(raw)]
                    elif part.get("type") == "text" and REPORT.search(part["text"]):
                        report = part["text"]
    return runs, refs, report


def resolve(pr_arg, session):
    """(owner, repo, number, run directory or None, report or None)"""
    runs, refs, report = read_session(session) if session else ([], [], None)
    target = None
    if pr_arg:
        m = PR_URL.search(pr_arg)
        if m:
            target = m.groups()
        elif re.fullmatch(r"#?\d+", pr_arg):
            number = pr_arg.lstrip("#")
            target = next((r for r in reversed(refs) if r[2] == number), None)
            if not target:
                slug = json.loads(gh("repos/{owner}/{repo}"))["full_name"]
                target = (*slug.split("/"), number)
        else:
            raise Fail(f"not a PR URL or number: {pr_arg}")
    else:
        # The last run whose PR has a cache reference in the same session.
        for _, number in reversed(runs):
            target = next((r for r in reversed(refs) if r[2] == number), None)
            if target:
                break
        if not target:
            raise Fail("no change-review run in this session: pass the PR URL")
    owner, repo, number = target
    in_session = [d for d, n in runs if n == number and (owner, repo, number) in refs]
    run = next((d for d in reversed(in_session) if os.path.isdir(d)), None)
    if not run:
        stats = sorted(glob.glob(os.path.join(CONTEXT, "_stats", f"{owner}__{repo}__{number}__*.json")))
        if stats:
            run_id = os.path.basename(stats[-1])[:-len(".json")].rsplit("__", 1)[1]
            hits = (glob.glob(f"/tmp/claude-*/s/*/scratchpad/{run_id}")
                    + glob.glob(f"/tmp/claude-*/*/*/scratchpad/{run_id}"))
            run = hits[0] if hits else None
    return owner, repo, number, run, report if in_session else None


def load_json(path):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


def by_id(paths):
    out = {}
    for path in paths:
        data = load_json(path)
        for x in data if isinstance(data, list) else []:
            if isinstance(x, dict) and x.get("id"):
                out[x["id"]] = x
    return out


# ---- collect ----------------------------------------------------------------

def full_path(path, files):
    """The changed file a cached path names; earlier runs abbreviated long paths."""
    if path in files:
        return path
    hits = [f for f in files if path in f]
    return hits[0] if len(hits) == 1 else path


def moved_line(blocks, line):
    """The line number after the push of line `line` before it, or None when it changed."""
    return next((line - b.a + b.b for b in blocks if b.a < line <= b.a + b.size), None)


def hunk_line(comment):
    """The text of the line a stored comment sits on."""
    return comment["diff_hunk"].split("\n")[-1][1:].rstrip()


def anchor(pr, location, reviewed, texts):
    m = LOCATION.match(location)
    if not m:
        return {"commentable": False, "why": "the finding names no line"}
    path = full_path(m[1].strip(), pr.files)
    start, end = int(m[2]), int(m[3] or m[2])
    out = {"path": path, "line": end}
    if start != end:
        out["start_line"] = start
    if path not in pr.files:
        return {**out, "commentable": False, "why": "the file is not in the PR's diff"}

    def text(ref):
        if (path, ref) not in texts:
            texts[path, ref] = pr.text(path, ref)
        return texts[path, ref]

    if reviewed and reviewed != pr.head:
        old, new = text(reviewed), text(pr.head)
        if old is None or new is None:
            return {**out, "commentable": False, "why": "the file cannot be read at both heads"}
        if (path, "moved") not in texts:
            texts[path, "moved"] = difflib.SequenceMatcher(None, old, new, autojunk=False).get_matching_blocks()
        a, b = (moved_line(texts[path, "moved"], n) for n in (start, end))
        if a is None or b is None:
            return {**out, "commentable": False,
                    "why": "the line changed after the review; the finding may be fixed"}
        out["line"] = b
        if start != end:
            out["start_line"] = a
        start, end = a, b
    lines = pr.files[path]
    if lines is None:
        return {**out, "commentable": True, "why": "diff too large to check the line here"}
    right = lines["RIGHT"]
    body = text(pr.head) or []
    out["text"] = "\n".join(body[start - 1:end])[:600]
    if start in right and end in right and right[start][0] == right[end][0]:
        return {**out, "commentable": True}
    if end in right or start in right:
        near = end if end in right else start
        out.pop("start_line", None)
        return {**out, "line": near, "commentable": True, "why": "range cut to the part inside the diff"}
    return {**out, "commentable": False, "why": "the line is outside the diff"}


def frontmatter(path, key):
    with open(path, encoding="utf-8") as fh:
        for line in fh.read().split("\n---", 1)[0].splitlines():
            if line.startswith(key + ":"):
                return line.split(":", 1)[1].strip()
    return None


def collect(a):
    ids = [x for x in re.split(r"[,\s]+", a.ids or "") if x]
    exclude = set(re.split(r"[,\s]+", a.exclude or ""))
    owner, repo, number, run, report = resolve(a.pr, a.session)
    pr = PR(owner, repo, number)
    rows, trials, reviewed = [], {}, None
    if os.path.exists(pr.cache):
        cr = load_cache_rows()
        rows = cr.collect(pr.cache, None, "findings")
        trials = {t.get("finding"): t for t in cr.collect(pr.cache, None, "trials")}
        reviewed = frontmatter(pr.cache, "last_reviewed_head_sha")
    unknown = [i for i in ids if i not in {r["id"] for r in rows}]
    if unknown:
        raise Fail(f"not in the cache {pr.cache}: {', '.join(unknown)}")

    cands = by_id([os.path.join(run, "candidates.json")]) if run else {}
    mine = pr.my_comments()
    on_pr = {str(x["id"]) for x in mine}
    # A run numbers its candidates after every earlier id, so the smallest one marks where it starts.
    first = min((int(i[2:]) for i in cands if re.fullmatch(r"F-\d+", i)), default=None)

    def new(r):
        if first is not None:
            return int(re.match(r"F-(\d+)", r["id"])[1]) >= first
        return r["status"] == "open" or bool(run and r["source"].startswith(os.path.basename(run)))

    found, earlier, nits, skipped, raised = [], [], [], [], False
    for r in rows:
        if r.get("status") not in ("open", "nits") or (r["status"] == "nits" and not new(r)):
            continue
        raised = raised or (r["status"] == "open" and new(r))
        if r.get("submitted", "").startswith("posted") or on_pr & set(DISCUSSION.findall(r.get("evidence") or "")):
            skipped.append(r["id"])
        elif r["id"] not in exclude:
            (nits if r["status"] == "nits" else found if new(r) else earlier).append(r)
    paths = [x for x in (a.paths or "").split(",") if x]
    if ids or paths:
        picked = [r for r in rows if r["id"] in ids]
    else:
        picked = found + (earlier if a.open else []) + (nits if a.nits else [])
        if not (raised or a.open or a.nits):
            picked = earlier or nits

    def left(group):
        return [r["id"] for r in group if r not in picked]

    verdicts = by_id(sorted(glob.glob(os.path.join(glob.escape(run), "refute*.json")))) if run else {}
    fixes = by_id([os.path.join(run, "lookahead", "results.json")]) if run else {}
    texts, items = {}, []
    for r in picked:
        i = r["id"]
        item = {"id": i, "kind": "nit" if r.get("status") == "nits" else "finding",
                "severity": r.get("severity"), "status": r.get("status"), "location": r.get("location"),
                "anchor": anchor(pr, r.get("location", ""), reviewed, texts),
                "claim": r.get("claim"), "evidence": r.get("evidence")}
        an = item["anchor"]
        near = [x for x in mine if x["path"] == an.get("path") and (
            abs((x.get("line") or x.get("original_line") or -9) - an["line"]) <= 3
            or hunk_line(x) and hunk_line(x) == an.get("text", "").split("\n")[-1].rstrip())]
        if near:
            item["my_comments_here"] = [{"url": x["html_url"], "body": x["body"]} for x in near]
        if i in cands:
            item["detail"] = {k: cands[i].get(k) for k in ("claim", "impact", "harm", "fix", "evidence")}
        if i in verdicts:
            item["verification"] = {k: v for k, v in verdicts[i].items() if k != "id" and v}
        if i in trials:
            item["trial"] = {k: trials[i].get(k) for k in ("verdict", "chain")}
        patch = fixes.get(i, {}).get("patch")
        if patch and os.path.isfile(patch):
            with open(patch, encoding="utf-8", errors="replace") as fh:
                text = fh.read()
            item["tested_patch"] = text if len(text) < 6000 else patch
        items.append(item)

    now = datetime.datetime.now(datetime.UTC).strftime("%Y%m%dT%H%M%SZ")
    out_dir = run if run else tempfile.mkdtemp(prefix="pending-comment-")
    items_path = os.path.join(out_dir, f"pending.items.{now}.json")
    files = {}
    named = {x["anchor"].get("path") for x in items} | {full_path(x, pr.files) for x in paths}
    for n, path in enumerate(sorted(named & pr.files.keys())):
        files[path] = {"commentable_lines": ranges(pr.files[path]["RIGHT"]) if pr.files[path] else "unknown"}
        body = texts.get((path, pr.head)) or pr.text(path, pr.head)
        if body:
            files[path]["at_head"] = os.path.join(out_dir, f"pending.file{n}.{now}.txt")
            with open(files[path]["at_head"], "x", encoding="utf-8") as fh:
                fh.write("\n".join(body))
    with open(items_path, "x", encoding="utf-8") as fh:
        json.dump({"files": files, "items": items}, fh, ensure_ascii=False, indent=1)
    report_path = None
    if report:
        report_path = os.path.join(out_dir, f"pending.report.{now}.txt")
        with open(report_path, "x", encoding="utf-8") as fh:
            fh.write(report)
    comments = os.path.join(CONTEXT, "_comments", f"{pr.key}__{now}.md")
    os.makedirs(os.path.dirname(comments), exist_ok=True)
    review = pr.pending()
    print(json.dumps({
        "pr": pr.url, "title": pr.title, "state": pr.state, "me": pr.me, "head": pr.head,
        "reviewed_head": reviewed, "head_moved": bool(reviewed and reviewed != pr.head),
        "pending_review": review and {"id": review["id"], "comments": len(pr.review_comments(review["id"]))},
        "items_file": items_path, "report_file": report_path, "comments_file": comments,
        "first_line": f"<!-- pending-comment {pr.slug}#{pr.number} head={pr.head} -->",
        "left_out": {"nits": left(nits), "earlier_open": left(earlier), "already_on_the_pr": skipped},
    }, ensure_ascii=False, indent=1))
    for x in items:
        an = x["anchor"]
        span = f"{an['start_line']}-{an['line']}" if "start_line" in an else an.get("line", "-")
        print("\t".join(str(c) for c in (
            x["id"], x["kind"], x["severity"], f"{an.get('path', x['location'])}:{span}",
            "ok" if an["commentable"] else "NO LINE", an.get("why", ""),
            "HAS MY COMMENT" if "my_comments_here" in x else "")).rstrip())
    if not items:
        print("nothing to post")


# ---- post -------------------------------------------------------------------

def parse(path):
    with open(path, encoding="utf-8") as fh:
        lines = fh.read().split("\n")
    m = FILE_HEADER.match(lines[0])
    if not m:
        raise Fail("line 1 must be the first_line value that collect printed")
    comments = []
    for n, ln in enumerate(lines[1:], 2):
        h = COMMENT_HEADER.match(ln)
        if h:
            at = {k: q or b for k, q, b in ATTR.findall(h[1])}
            if not {"id", "path", "line"} <= at.keys():
                raise Fail(f"line {n}: a comment header needs id, path and line")
            c = {"id": at["id"], "path": at["path"], "side": at.get("side", "RIGHT"), "body": []}
            for k in ("line", "start_line"):
                if k in at:
                    if not at[k].isdigit():
                        raise Fail(f"line {n}: {k} is not a number")
                    c[k] = int(at[k])
            if c.get("start_line") == c["line"]:
                del c["start_line"]
            comments.append(c)
        elif comments:
            comments[-1]["body"].append(ln)
        elif ln.strip():
            raise Fail(f"line {n}: text before the first comment header")
    for c in comments:
        c["body"] = "\n".join(c["body"]).strip()
    return m.groups(), comments


def check(pr, comments):
    errors, seen = [], set()
    for c in comments:
        where = f"{c['id']} {c['path']}:{c['line']}"
        if not c["body"]:
            errors.append(f"{where}: empty body")
        if c["id"] in seen:
            errors.append(f"{where}: duplicate id")
        seen.add(c["id"])
        if c["side"] not in ("RIGHT", "LEFT"):
            errors.append(f"{where}: side must be RIGHT or LEFT")
            continue
        if c["path"] not in pr.files:
            errors.append(f"{where}: the file is not in the PR's diff")
            continue
        if pr.files[c["path"]] is None:
            continue
        lines = pr.files[c["path"]][c["side"]]
        start = c.get("start_line", c["line"])
        if start > c["line"]:
            errors.append(f"{where}: start_line is after line")
        elif start not in lines or c["line"] not in lines:
            errors.append(f"{where}: outside the diff; commentable: {', '.join(ranges(lines))}")
        elif lines[start][0] != lines[c["line"]][0]:
            errors.append(f"{where}: the range spans two hunks")
        else:
            c["text"] = lines[c["line"]][1]
        fences = re.findall(r"^```suggestion\b", c["body"], re.MULTILINE)
        if len(re.findall(r"^```", c["body"], re.MULTILINE)) % 2:
            errors.append(f"{where}: unclosed code fence")
        if fences and c["side"] == "LEFT":
            errors.append(f"{where}: a suggestion cannot target a removed line")
    if errors:
        raise Fail("nothing was posted:\n" + "\n".join(errors))


ADD_THREAD = """mutation($r:ID!,$p:String!,$b:String!,$line:Int!,$side:DiffSide,$start:Int,$startSide:DiffSide){
 addPullRequestReviewThread(input:{pullRequestReviewId:$r,path:$p,body:$b,line:$line,side:$side,startLine:$start,startSide:$startSide}){
  thread{comments(first:1){nodes{databaseId}}}}}"""


def send(pr, review, comments):
    """Post the comments; return (review, [errors])."""
    if review is None:
        payload = {"commit_id": pr.head, "comments": []}
        for c in comments:
            x = {"path": c["path"], "line": c["line"], "side": c["side"], "body": c["body"]}
            if "start_line" in c:
                x.update(start_line=c["start_line"], start_side=c["side"])
            payload["comments"].append(x)
        # No `event`: the review stays PENDING.
        # https://docs.github.com/en/rest/pulls/reviews#create-a-review-for-a-pull-request
        return json.loads(gh(f"{pr.api}/reviews", "--method", "POST", payload=payload)), []
    # REST has no call that adds a comment to a pending review; GraphQL does.
    # https://docs.github.com/en/graphql/reference/pulls
    errors = []
    for n, c in enumerate(comments):
        if n:
            time.sleep(1)
        v = {"r": review["node_id"], "p": c["path"], "b": c["body"], "line": c["line"], "side": c["side"]}
        if "start_line" in c:
            v.update(start=c["start_line"], startSide=c["side"])
        try:
            res = json.loads(gh("graphql", payload={"query": ADD_THREAD, "variables": v}))
            if res.get("errors") or not res["data"]["addPullRequestReviewThread"]["thread"]:
                raise Fail(json.dumps(res.get("errors"), ensure_ascii=False)[:400])
        except Fail as e:
            errors.append(f"{c['id']}: {e}")
    return review, errors


def norm(s):
    return "\n".join(ln.rstrip() for ln in s.replace("\r\n", "\n").strip().splitlines())


def record(pr, review_id, posted):
    """Set 提出 to posted: in the cache for an open row, in a new history file for a closed one."""
    if not os.path.exists(pr.cache):
        return ["no cache file; nothing recorded"]
    cr = load_cache_rows()
    rows = {r["id"]: r for r in cr.collect(pr.cache, None, "findings")}
    hdir = pr.cache[:-len(".md")] + ".history"
    notes, closed, edits = [], {}, {}
    for i, url in posted.items():
        if i not in rows:
            notes.append(f"{i}: no cache row")
            continue
        if rows[i].get("submitted") == "posted":
            continue
        src = rows[i]["source"]
        path = pr.cache if src == os.path.basename(pr.cache) else os.path.join(hdir, src)
        with open(path, encoding="utf-8") as fh:
            lines = fh.read().split("\n")
        hits = [n for n, ln in enumerate(lines) if re.match(rf"\|\s*{re.escape(i)}\s*\|", ln)]
        m = UNPOSTED.match(lines[hits[-1]]) if hits else None
        if not m:
            notes.append(f"{i}: 提出 is not `pending`; row left as it is")
            continue
        row = f"{m[1]}; 投稿 <{url}>（pending review {review_id}） | posted |"
        if path == pr.cache:
            edits[hits[-1]] = row
        else:
            top = hits[-1]
            while top and lines[top - 1].startswith("|"):
                top -= 1
            closed.setdefault((lines[top], lines[top + 1]), []).append(row)
    if closed:
        # One file per second at most: a history file is never overwritten.
        while True:
            now = datetime.datetime.now(datetime.UTC).strftime("%Y%m%dT%H%M%SZ")
            path = os.path.join(hdir, f"{pr.number}-{now}.md")
            if not os.path.exists(path):
                break
            time.sleep(1)
        with open(path, "x", encoding="utf-8") as fh:
            fh.write("## 既出の指摘\n" + "".join(
                f"\n{head}\n{sep}\n" + "\n".join(body) + "\n" for (head, sep), body in closed.items()))
        notes.append(f"closed rows written again to {path}")
    if edits:
        with open(pr.cache, encoding="utf-8") as fh:
            lines = fh.read().split("\n")
        for n, row in edits.items():
            lines[n] = row
        tmp = pr.cache + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            fh.write("\n".join(lines))
        os.replace(tmp, pr.cache)
    after = {r["id"]: r for r in cr.collect(pr.cache, None, "findings")}
    if len(after) < len(rows):
        notes.append(f"CACHE LOST ROWS: {len(rows)} before, {len(after)} after")
    done = [i for i in posted if after.get(i, {}).get("submitted") == "posted"]
    return [f"提出 = posted: {', '.join(done) or 'none'}", *notes]


def post(a):
    (owner, repo, number, head), comments = parse(a.file)
    if not comments:
        raise Fail("the file holds no comment")
    pr = PR(owner, repo, number)
    if pr.head != head:
        raise Fail(f"the PR head moved to {pr.head} since collect: run collect again")
    check(pr, comments)
    review = pr.pending()
    existing = pr.review_comments(review["id"]) if review else []
    have = {(x["path"], norm(x["body"])) for x in existing}
    todo = [c for c in comments if (c["path"], norm(c["body"])) not in have]
    print(f"{pr.url} head={pr.head[:9]} state={pr.state} "
          f"review={'add to ' + str(review['id']) if review else 'new'} "
          f"to_post={len(todo)} already_there={len(comments) - len(todo)}")
    if a.dry_run:
        for c in todo:
            print(f"{c['id']}\t{c['path']}:{c.get('start_line', c['line'])}-{c['line']}\t{c.get('text', '')[:80]}")
        print("dry run: nothing was posted")
        return 0
    errors = []
    if todo:
        review, errors = send(pr, review, todo)
    live = json.loads(gh(f"{pr.api}/reviews/{review['id']}"))
    stored = pr.review_comments(review["id"])
    posted = {}
    for c in comments:
        hit = next((x for x in stored if x["path"] == c["path"] and norm(x["body"]) == norm(c["body"])), None)
        if not hit:
            errors.append(f"{c['id']}: not found in the review after posting")
            continue
        posted[c["id"]] = hit["html_url"]
        if "text" in c and hunk_line(hit) != c["text"].rstrip():
            errors.append(f"{c['id']}: sits on another line: {hunk_line(hit)[:80]}")
        print(f"{c['id']}\t{c['path']}:{c['line']}\t{hit['html_url']}")
    print(f"review {review['id']} state={live['state']} comments={len(stored)} {live['html_url']}")
    for note in record(pr, review["id"], posted):
        print("cache:", note)
    if live["state"] != "PENDING":
        errors.append(f"the review is {live['state']}, not PENDING")
    for e in errors:
        print("ERROR", e)
    return 1 if errors else 0


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("collect")
    c.add_argument("--pr")
    c.add_argument("--session")
    c.add_argument("--ids")
    c.add_argument("--exclude")
    c.add_argument("--paths")
    c.add_argument("--nits", action="store_true")
    c.add_argument("--open", action="store_true")
    p = sub.add_parser("post")
    p.add_argument("file")
    p.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    try:
        return (collect if a.cmd == "collect" else post)(a) or 0
    except Fail as e:
        print(f"error: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())

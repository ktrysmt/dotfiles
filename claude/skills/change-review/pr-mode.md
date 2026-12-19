# change-review: PR mode

change-review's Step 0 sends you here when the target is a GitHub pull request.
Every rule in SKILL.md still applies. Steps 1, 2 and 2b below replace SKILL.md's
Step 2; Step 2c runs while the axis workers work; Steps 8 and 9 run after
SKILL.md's Step 7.

`<skill>` below is `~/.claude/skills/change-review`.

## GitHub rules

- Every list-type `gh api` call carries `--paginate`. After any comment fetch,
  if the item count is an exact multiple of 30, treat it as a paginated
  truncation and refetch with `--paginate` before trusting it.
- Diffs and comment streams are long output: write them to files under the work
  directory, as SKILL.md's Hard rules require, and read only the items you need.

## The store

Everything lives under `~/.claude/pr-context/`, under HOME on purpose: review
work often happens inside a throwaway worktree (`tmp-*`) that gets deleted, and
a repo-local `.claude/` directory would vanish with it and would dirty the
repository.

| Path | Holds | Read and written by |
|---|---|---|
| `<owner>__<repo>.sqlite3`, the store | What the reviews of every pull request of the repository recorded | `<skill>/scripts/repo_db.py` only |
| `_backup/<owner>__<repo>.sqlite3` | The store as it was before the last write | `repo_db.py write` |
| `_stats/<owner>__<repo>__<number>__<run id>.json` | One record per run (Step 9), the input of the light-depth threshold | Step 9 writes it; `<skill>/scripts/threshold.py` reads it |
| `<owner>__<repo>__<number>.checks.json` | The check commands the lookahead derived from the repository's CI definitions, with the listing of the files they came from (lookahead.md Step L0) | `<skill>/scripts/checks_cache.py` |
| `<owner>__<repo>__<number>.md` and `.history/` | The Markdown caches of earlier versions of this skill | `repo_db.py` imports each once and never changes it. Never read or write them yourself |

In this skill, "the cache" of a pull request means its rows in the store. Never
open the store with `sqlite3` or any other tool: `repo_db.py` checks every write
and refuses a bad one whole. `python3 -I <skill>/scripts/repo_db.py --help`
documents the commands; a run uses these:

- `repo_db.py init <owner>__<repo>` creates the store, or brings it up to date.
  Report every `warning:` line it prints to the user.
- `repo_db.py load <owner>__<repo> <number>` prints what a run needs of its own PR.
- `repo_db.py digest` and `repo_db.py rows` look rows up by path, in short and in
  full (SKILL.md Steps 4 and 6).
- `repo_db.py write` applies a run's results (Step 9).

Kinds of rows, each with the PR it belongs to and an id that never changes:

| Kind | Id | Columns |
|---|---|---|
| `finding` | `F-<n>` | `location`, `claim` (要旨, one line), `axes`, `severity`, `status`, `evidence` (根拠), `submitted` (提出), `element` |
| `decision` | `N-<hash>` | `text`: an agreed decision (確定した設計判断), with the URL of the comment that settled it |
| `question` | `N-<hash>` | `text`: an open question (未解決の疑問), and who owes the answer; `closed` |
| `note` | `N-<hash>` | `text`: how the code fits together, as a run found it, with its `path:line` |
| `reviewer` | `R-<hash>` | `reviewer`, `location`, `claim`, `relation` to our findings, `outcome` (統合結果); `closed` |
| `trial` | `T-<n>` | `finding`, `verdict` (判定), `chain` (連鎖), `record` |

Write every `location` as the file's path relative to the repository root,
exactly as the diff names it, then `:` and the line; never an abbreviation.
Paths in a `text` are written the same way. Rows are found by that path. The
store sets `element`, the code element the line lies in (SKILL.md Step 4), by
itself.

A candidate that ended UNCONFIRMED, or a lead left 未確認, is a `question` of the
form `未検証: <path:line> <要旨> / 足りない事実: <...> / 確かめ方: <...>` (SKILL.md
Step 5b).

`status` vocabulary (the store refuses any other):
- open — raised, not yet addressed.
- resolved — fixed in a later commit, as Step 2c established. Put what showed
  the problem before and what shows its absence now in `evidence`. Nothing else
  makes a finding `resolved`, since the status suppresses it for good.
- withdrawn — retracted by us: the facts did not hold (Step 5a did not reproduce
  it although its control did, or Step 5b Stage 1 refuted it). Put the refuting
  evidence in `evidence`. A candidate that merely could not be confirmed is never
  `withdrawn`: it is a `question`.
- out-of-scope — the facts hold, but it is a repository-wide gap rather than a
  defect of this PR (Step 5b Stage 2). Never raise it on this PR again; it stays
  as a follow-up candidate. Put the repo-wide grep count in `claim`.
- nits — the facts hold and it belongs to this PR, but no harm occurs now, or
  the harm is negligible (SKILL.md Severity and Step 5c). It is not a finding:
  never fixed, and posted only on request (Step 8). Raise it again only when a
  later change makes the harm real, as a new finding. Put its nit line without
  `path:line`, `<指摘> / <否定理由>` (SKILL.md Step 7), in `claim`, and
  `論拠: <...> / 否定の根拠: <...>` in `evidence`. A `nits` row whose `evidence`
  lacks `否定の根拠:` was recorded unverified by an earlier version of the skill;
  it suppresses nothing (SKILL.md Step 6).
- accepted-tradeoff — the author deliberately chose this; never raise it again
- superseded — replaced by another finding; put the successor id in `claim`

`severity` vocabulary: high | medium | low | nits, as SKILL.md Step 5c rated it.
Imported rows may hold `?` or none: their cache had no severity.

`submitted` vocabulary: posted | pending.

`verdict` vocabulary of a trial: 残す | 修正案を直す | 人に返す (lookahead.md
Step L4). Imported rows may hold other values. `record` points into the
scratchpad and may be gone later; `chain` is the durable record, so write it so
it stands on its own.

## Step 1: Load the cache

1. `mkdir -p ~/.claude/pr-context/_stats`
2. With `--no-cache`: skip this step and Step 9 entirely. The run is a first
   review.
3. `python3 -I <skill>/scripts/repo_db.py init <owner>__<repo> > <work dir>/store.json`,
   then
   `python3 -I <skill>/scripts/repo_db.py load <owner>__<repo> <number> > <work dir>/cache.jsonl`.
   The first line is the PR's state: `known` says whether an earlier run recorded
   anything, and `next_finding` and `next_trial` are the first free ids. The
   other lines are the open findings, the decisions, the open questions and other
   reviewers' rows, and the notes that name no file.
4. With `--fresh`: take only `next_finding` and `next_trial` from it, do the full
   fetch in Step 2, and run at full depth. Step 9 still adds to the existing rows.
5. Otherwise, when `known` is true, Read `<work dir>/cache.jsonl` in full: with
   the rows looked up by path (SKILL.md Step 4) it is the dedup context. When
   `known` is false, this is a first review: full fetch.

A run that read the cache in item 5 is a re-review. Every other run is a first
review.

## Step 2: Fetch the change (incremental fetch protocol)

1. Fetch the head state once, and only once, into a file:
   `gh pr view <number> --repo <owner>/<repo> --json number,title,body,state,headRefOid,baseRefName,headRefName,updatedAt,url > <work dir>/pr.json`
   Read the fields this step needs from it with a command, for example `jq`.
   Save the body on its own as `<work dir>/pr-body.txt`; the context file points
   workers to it (SKILL.md Step 4).
2. Compare `headRefOid` with the cache's `last_reviewed_head_sha`.
   - Equal, and no comment newer than the `last_seen_*_id` values: report
     "前回レビュー時点から差分なし" together with the cache's open findings, and
     skip the full diff fetch entirely. Do not re-read the PR diff. Then,
     without `--fast`, take the open findings that are fixable on a re-review
     (severity high, medium or `?`) and have no 修正の試行 row
     (`python3 -I <skill>/scripts/repo_db.py rows <owner>__<repo> --pr <number> --kind finding --status open --untried`).
     If there are any, write SKILL.md Step 4's context file and run SKILL.md
     Step 6b on exactly those, as with `trial:`; the lookahead's base is
     `headRefOid`, and its review of the fixes runs at full depth. Otherwise,
     or with `--fast`, go to Step 9. A `?` severity counts as fixable so that
     no high or medium finding from an early cache is skipped.
   - Different: fetch the PR head and the base branch first, so the shas
     resolve locally even for a fork PR:
     `git fetch origin "pull/<number>/head"` and
     `git fetch origin <baseRefName>`. Compute the new base,
     `git merge-base origin/<baseRefName> <headRefOid>`. Then check for a
     history rewrite (below), and write the diff under review to
     `<work dir>/diff.patch`:
     - The cache has a `last_reviewed_base_sha`:
       `sh <skill>/scripts/pr_interdiff.sh <last_reviewed_base_sha> <last_reviewed_head_sha> <new base> <headRefOid> <work dir>/diff.patch > <work dir>/diff.stat 2>&1; echo "exit=$?"`.
       Exit 0: the `mode=` value in `diff.stat` says whether it is an
       incremental diff (the base did not move) or an interdiff (the author
       took in the base branch, and the diff holds only the PR's own change).
       Exit 3: the PR's earlier change conflicts with the new base, so no
       PR-only diff exists; take the full diff below, and Step 2b runs at full
       depth. Exit 2: a commit is missing; treat it as a history rewrite.
       Exit 4: `git merge-tree` could not complete; an exit status other
       than 0 or 1 means an error, with unspecified output
       (`git help merge-tree`, EXIT STATUS). Report the line the script
       printed, and proceed as for exit 3.
     - It has none (an imported cache of an early version):
       `git diff <last_reviewed_head_sha>..<headRefOid> > <work dir>/diff.patch`.
       If the author took in the base branch, this diff carries the base
       branch's changes too; Step 2b runs at full depth anyway.
     - The full diff, on a first review, with `--fresh`, or after exit 3 or 4:
       `gh pr diff <number> --repo <owner>/<repo> > <work dir>/diff.patch`.
   - `last_reviewed_head_sha` absent: first review, take the full diff.
   - History rewritten (force push). Check both conditions after the fetch
     above: the object is missing (`git cat-file -e <sha>^{commit}` fails), or
     it is no longer part of the branch's history
     (`git merge-base --is-ancestor <last_reviewed_head_sha> <headRefOid>` exits
     non-zero). Either one means the incremental diff would be wrong. Do not
     proceed silently: report
     "キャッシュの sha がリモートに存在しない（force push の可能性）" and fall
     back to a `--fresh` full fetch, keeping every cached row.
3. Fetch all three comment streams, always with `--paginate`, each into its own
   file:
   - `gh api --paginate repos/<owner>/<repo>/pulls/<number>/comments > <work dir>/stream.review-comments.json`
   - `gh api --paginate repos/<owner>/<repo>/issues/<number>/comments > <work dir>/stream.issue-comments.json`
   - `gh api --paginate repos/<owner>/<repo>/pulls/<number>/reviews > <work dir>/stream.reviews.json`
   Then apply the multiple-of-30 check from the GitHub rules.
4. Read only items whose `id` exceeds the matching `last_seen_*_id`; select them
   from the stream files with a command rather than reading the files whole. If
   the total across a stream is under 50, reading all of it is fine.
5. Any mismatch between the cache and reality other than the force-push case
   (PR retitled, state changed to merged, a cached finding pointing at a file
   that no longer exists) is reported to the user before the review continues,
   and Step 2b runs at full depth.
6. Make the post-change state readable without touching the user's checkout:
   `git worktree add --detach <work dir>/tree <headRefOid>`. Workers read files
   there. List it in the report's closing with the removal command
   `git worktree remove <work dir>/tree` for the user to run.
7. On a first review there is no cache, so the dedup context is the comment
   streams from item 3. Combine them into `<work dir>/comments.json` and pass
   that path.

## Step 2b: Choose the depth

A re-review runs light when the cache can be trusted and the PR's own change
since the last full review is small; otherwise it runs at full depth. Light
depth means one axis worker for all four axes (SKILL.md Step 4), refuters in
batches (SKILL.md Step 5b), and the same for the lookahead's review of the fixes
(lookahead.md Steps L1b and L3). A run that starts light also defers the
lookahead until a finding it would fix is confirmed (SKILL.md Step 4).
Whatever the depth, a re-review fixes only high and medium findings (SKILL.md
Step 4b).

Run the checks in this order; the first that fails makes the run full depth,
with that check as the reason. Light depth needs all of them.

1. Re-review: Step 1 read a cache, and neither `--fresh`, `--no-cache` nor
   `--full` was given.
2. History: the cache has `last_full_review_head_sha`,
   `last_full_review_base_sha` and `last_reviewed_base_sha`. Without them nothing
   below could be checked.
3. Continuity: no history rewrite and no mismatch in Step 2, and
   `pr_interdiff.sh` did not exit 3 or 4.
4. Design documents unchanged. Get the current version of every design
   document of this run — the URLs in the arguments, and those the cache
   lists — the way this table says, and compare each with the version the
   cache records. A URL the cache does not list, a changed version, and a
   version that cannot be determined all fail this check, because axis 2
   judged the last full review against the documents as they were then.

   | Design document | Version | Command |
   |---|---|---|
   | Confluence page | The page's version number | The `light-confluence` skill, asked for the page's version number only |
   | GitHub pull request | Its head sha | `gh pr view <URL> --json headRefOid -q .headRefOid` |
   | GitHub file (`/blob/<ref>/<path>`) | The file's blob sha | `gh api 'repos/<owner>/<repo>/contents/<path>?ref=<ref>' -q .sha` |
   | Anything else | `unknown` | None |

   Get the versions on a first review too, so that Step 9 records them.
5. Small change since the last full review:
   - The threshold:
     `python3 -I <skill>/scripts/threshold.py ~/.claude/pr-context/_stats`.
     A threshold of -1 fails this check.
   - The PR's own change since the last full review:
     `sh <skill>/scripts/pr_interdiff.sh <last_full_review_base_sha> <last_full_review_head_sha> <new base> <headRefOid> <work dir>/cumulative.patch > <work dir>/cumulative.stat 2>&1; echo "exit=$?"`.
     It passes when the exit is 0 and its `lines` is at most the threshold.
   The change is measured from the last full review, not the last review, so
   that light runs never chain: a series of small pushes adds up, and the first
   run whose accumulated change exceeds the threshold is a full one.

Write `<work dir>/depth.json` with one `Write` call:
`{"depth": "light" | "full", "escalated": false, "deferred": <true when depth is light>, "reason": "<Japanese, one line>", "threshold": <T or null>, "cumulative_lines": <n or null>, "design_docs": [{"url", "version"}]}`.
The report's fourth line quotes the reason (SKILL.md Step 7). `deferred` never
changes after this step, escalation included (SKILL.md Step 4).

A light run can still turn full. When its own findings break the statistic
behind the threshold — a high finding, or two or more findings — SKILL.md
Step 4b escalates it: the four per-axis workers join, and `depth.json` is
rewritten with `depth` full and `escalated` true. From then on the run is a
full run in every respect, Step 9 included, except that its lookahead stays
deferred (SKILL.md Step 4).

## Step 2c: Re-check the open findings

On every re-review whose head moved, whatever the depth. A finding is fixed when
that has been observed. The author's reply, a commit message, or the cited lines
having changed is a reason to look, not an observation.

1. Once SKILL.md Step 4 has launched the axis workers, take the `open` rows whose
   file the change touches
   (`python3 -I <skill>/scripts/repo_db.py rows <owner>__<repo> --pr <number> --kind finding --status open --paths-file <work dir>/touched.txt`),
   and every other `open` row that a new comment says is fixed. The remaining
   open rows stay as they are, unchecked.
2. Re-check each between the old head (`last_reviewed_head_sha`) and the new one:
   - A row whose `evidence` holds a command: run it yourself on both, as SKILL.md
     Step 5a does, in scratch copies.
   - The others: refuters, in batches of at most 8, named `recheck-b<n>`,
     launched as SKILL.md Step 5b launches refuters. The prompt carries only:
     "Read `~/.claude/skills/change-review/refuter.md` in full and follow its
     section Re-checking open findings. You are <name>."; `<owner>__<repo>`, the PR
     number and the ids; the repository, both head shas and the tree; the diff path; the three
     comment files; the context file; and the output file
     `<work dir>/recheck-b<n>.json`.
   - The old head no longer resolves (history rewritten): the control of SKILL.md
     Step 5a takes the place of the observation at the old head.
3. Apply the result:

| State | Needs | What happens to the row |
|---|---|---|
| 修正済み | The consequence shows at the old head, no longer shows at the new one on any path, and the normal case still works or was removed on purpose | `resolved` |
| 残存 | The consequence still occurs, in whole or in part | Stays `open`; 要旨 is narrowed to what is left |
| 未確認 | Anything else | Stays `open`; 要旨 starts with `修正は未確認:` and the missing observation |

   A row rated high or medium that stays 残存 is fixable (SKILL.md Step 4b), like
   any open finding of an earlier run. The report's 既出 section gives the state
   of every re-checked row with its evidence, and the number of open rows that
   were not re-checked.

4. Open questions that can now be answered: for each `未検証` item of
   未解決の疑問 whose missing fact a new comment supplies, or a read with this
   run's `access` can supply (SKILL.md Live evidence), verify the point like a
   candidate (SKILL.md Step 5b), whether or not a worker raised it again. Step 9
   closes the item with the outcome. An item that stays unanswered is kept, with
   the failed read quoted.

SKILL.md Step 7 also waits for this step.

## Step 8: Posting (only on explicit instruction)

Do not post anything unless the user asked in this session. When asked:

- Summary comment: `gh pr comment <number> --repo <owner>/<repo> --body-file <file>`.
- Pending inline comments (pendingで, a draft the user submits): invoke the
  `pending-comment` skill and post nothing here. It runs on Sonnet in a fork
  that does not see this conversation, and finds this run's findings and report
  by itself after Step 9. Pass it which findings or nits to post, and every
  correction the user made after the report. It sets 提出 itself.
- Inline comments published at once: `gh api` POST to
  `repos/<owner>/<repo>/pulls/<number>/comments` with path, line, side and the
  body.
- A candidate rated nits (status `nits`) is left out when the user asks to
  post the findings or the review. Post a nit only when the user names it or
  asks for the nits. Tell the user how many nits were left out.
- Post a nit as its nit line and its two evidence lines (SKILL.md Step 7),
  and nothing else. As an inline comment, the body is
  `nits: <指摘> / <否定理由>` followed by the 論拠 and 否定の根拠 lines; the
  comment's position carries the `path:line`. In a summary comment, list the
  nits after the findings under the heading `nits`, each with its two
  evidence lines. A posted nit carries no impact scenario and no fix.
- Show the user what will be posted before posting when the finding count
  exceeds 5.
- After posting, set `submitted` to `posted` for each finding and each nit sent:
  in Step 9's file when Step 9 has not run yet, otherwise with one more
  `repo_db.py write` whose `changed_findings` hold only `id` and `submitted`. The
  `pending-comment` skill does this itself.

## Step 9: Write the cache back

Mandatory at the end of every PR-mode run except `--no-cache`.

1. Write `<work dir>/cache-write.json` with one `Write` call, or build it with
   `jq` from the run's files: one JSON object, in the shape `repo_db.py --help`
   gives (RUN_JSON), holding:
   - `pr` (the number, as a string), `run_id`, and `meta`: `title`, `state`,
     `base`, `head`, `last_reviewed_head_sha`, `last_reviewed_base_sha` (the new
     base of Step 2), `last_reviewed_at`, the three `last_seen_*_id` values, and
     `design_docs` with the versions of Step 2b item 4; on a run at full depth,
     escalated runs included, also `last_full_review_head_sha` and
     `last_full_review_base_sha`. A key left out keeps its value.
   - `new_findings`: every candidate of this run that ended as a finding (`open`),
     `withdrawn`, `out-of-scope` or `nits`, with the ids it has had since SKILL.md
     Step 4b. A candidate dropped as 根拠不足 (SKILL.md Step 4b) gets no row.
   - `changed_findings`: every earlier row this run changed, with its id and only
     the changed columns: what Step 2c established, an unverified `nits` row that a
     candidate matched (SKILL.md Step 6), a row posted in Step 8.
   - `trials`: one per candidate of this run's lookahead (lookahead.md Step L4),
     numbered from `next_trial`. A `--fast` run writes none, so a later run
     without `--fast` on the same head runs the lookahead on its fixable open
     findings (Step 2).
   - `entries`: new decisions, and new questions, UNCONFIRMED candidates and
     leads left 未確認 included; a `note` for each item of the workers' `structure`
     lists (worker.md, The record), its `fact` followed by its `evidence`; and, by
     id, every question this run closes, with `"closed": true` and the answer
     added to its `text`. A question is closed when it is answered. An unanswered
     or half-answered one stays open.
   - `reviewers`: new rows, and by id every row whose `outcome` this run settled,
     with `"closed": true`: the author addressed or answered the point, or it was
     merged into one of our findings or made us withdraw one. A row that records a
     wait stays open.
2. `python3 -I <skill>/scripts/repo_db.py write <owner>__<repo> <work dir>/cache-write.json --units <work dir>/units.json; echo "exit=$?"`.
   Exit 0 prints the row counts before and after. Exit 1 means that nothing was
   written: correct every reason it prints, and run it again. When it says that an
   id is taken, another run of this PR wrote in the meantime: run `load` again,
   renumber this run's new ids from its `next_finding` in the file and in the
   report, and drop what that run already recorded. Never leave a row out to make
   the write pass.
3. Statistics, on every run that reached SKILL.md Step 4: write
   `~/.claude/pr-context/_stats/<owner>__<repo>__<number>__<run id>.json` with
   one `Write` call:

   ```json
   {"pr": "<owner>/<repo>#<number>", "run_id": "<run id>", "at": "<ISO 8601>",
    "review": "first | re-review", "depth": "full | light", "escalated": false,
    "workers": 4,
    "fast": false, "deferred": false, "lookahead": "ran | none | fast",
    "diff": "full | incremental | interdiff",
    "lines": 0, "files": 0, "cumulative_lines": null,
    "candidates": 0, "findings_total": 0,
    "findings": {"high": 0, "medium": 0, "low": 0},
    "nits": 0, "refuted": 0, "out_of_scope": 0, "suppressed": 0,
    "ungrounded": 0, "unconfirmed": 0,
    "units": 0, "related_units": 0, "pairs": 0, "pairs_examined": 0,
    "followup_findings": 0,
    "combined_raised": 0, "combined_findings": 0,
    "rechecked": {"resolved": 0, "remaining": 0, "unconfirmed": 0},
    "other_pr_rows": 0, "other_pr_matches": 0, "aws_access": false,
    "lookahead_misses": 0, "source": "run"}
   ```

   `pairs` and `pairs_examined` are the two numbers of the report's 調べた範囲
   line, counted in elements; the records of 2026-12 up to the first one with
   `units` counted them in files. `units` and `related_units` are `changed` and
   `related` of the summary `structure.py` prints. `followup_findings` counts the findings that only the follow-up round
   raised (SKILL.md Step 4b), `combined_raised` and `combined_findings` the
   candidates of Step 5d and those that ended as findings, and `rechecked` the
   states of Step 2c. `other_pr_rows` is the number of lines of `other-prs.tsv`,
   `other_pr_matches` the candidates with a non-empty `other_pr`, and
   `aws_access` whether `access.aws` had an identity. They measure whether each
   of these steps earns its cost.

   `depth`, `escalated` and `deferred` are the final values of `depth.json`;
   `deferred` is false when it has no such key. `lookahead` is `ran` when
   SKILL.md Step 6b ran, `none` for a run without a trigger (SKILL.md
   Step 4), and `fast` with `--fast`. `workers` is 1 at light depth, and 5 for an escalated
   run. An escalated run counts as
   full in `threshold.py`, so an escalation for two or more findings counts against
   the threshold. `lines` and `files` are the size of
   `diff.patch` (the `lines=` and `files=` values in `diff.stat`, or
   `git apply --numstat` on a full diff); `cumulative_lines` is Step 2b's measure, when it ran; `candidates` counts
   what the axis workers raised, before deduplication; `findings_total` and
   the counts after it are this run's summary line (SKILL.md Step 7), for the
   original review only, not the review of the fixes. `lookahead_misses` is
   the number of misses of the original review that Step L4 item 2 reported
   as new findings (source 修正のレビュー); it is 0 when `lookahead` is not
   `ran`. It measures what the review of the fixes finds beyond the fixes
   (lookahead.md Step L3 question 4). `threshold.py` learns
   only from re-reviews at full depth, so every run's record matters: a full
   run above the threshold is what lets the threshold grow, and a full run at
   or below it that raised two or more findings lowers it once such runs pass
   20% of the full re-reviews up to that size.

Recording the rejections is the highest-value part of this step, not
bookkeeping. A `withdrawn` row with its refuting evidence is what stops the next
run from re-deriving the same wrong finding, and an `out-of-scope` row is what
stops the same true-but-broader point from being re-litigated on this PR every
time.

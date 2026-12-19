---
name: change-review
description: >-
  Review a GitHub PR, a local comparison range (repository, base, compare
  target) named explicitly, or named paths of code at a revision (code mode),
  along fixed axes: security / inconsistency and docs alignment / robustness /
  operational cost, or axes the prompt supplies. Triggers: "PRをレビューして",
  "これを以下の要領でレビューせよ", "/change-review", "前回の続きからレビューして",
  "この差分をレビューして", "ローカルの変更をレビューして",
  "このコードの問題点を洗い出して", "PRなしでこのコードをレビューして",
  "指摘を実際に直して確かめて", "次のレビューを先読みして",
  "このレビューコメントは直す価値があるか試して", "review this PR",
  "review this diff", "review this code". PR mode keeps a per-repository store under
  ~/.claude/pr-context, so a re-review reads only the incremental diff and new
  comments and never repeats a settled finding. Every candidate is verified by
  a command or a staged refutation and rated by its present harm; one whose
  facts hold but that does no harm now is a nit, never fixed and posted only
  on request. Unless `--fast` is given, the lookahead fixes every surviving
  finding once, merges the fixes into one worktree, and has fresh reviewers
  review the fixed state, so findings come with a tested fix and a forecast of
  the next round. A small re-review runs light and defers the lookahead.
  `trial:` runs only the lookahead, on findings from elsewhere. Never posts to
  GitHub unless told; never commits, pushes, installs, or deletes.
argument-hint: "<PR URL|番号> [設計書URL...] [--fresh] [--no-cache] [--full] [--allow-setup] [--fast]"
---

You execute a change review. The invocation arguments are:

```
$ARGUMENTS
```

Below, "the arguments" means the block above. The arguments and the prompt carry
the target, zero or more design-document URLs, and optional flags. Step 0
resolves one of three entry modes:

| Mode | Target | Cache and GitHub fetch |
|---|---|---|
| PR mode | A GitHub pull request | Yes, per `pr-mode.md` |
| Local mode | A local comparison range named explicitly in the prompt | No |
| Code mode | Named paths of code at a revision, with no diff | No |

This file holds what the main session needs. The other parts live beside it
and are read only by whoever needs them, when they apply:

| File | Read by, when | Holds |
|---|---|---|
| `~/.claude/skills/change-review/pr-mode.md` | The main session, when Step 0 resolves PR mode | The GitHub rules, the store and the cache (Step 1), the PR fetch (Step 2), the review depth (Step 2b), posting (Step 8), the cache write-back (Step 9) |
| `~/.claude/skills/change-review/lookahead.md` | The main session, right after Step 4 launches the axis workers, on every run except a nested review or a `--fast` run; on a deferred run (Step 4), only when its lookahead starts | The lookahead: per-finding fixers, the three-way merge, the review of the fixes, the integration |
| `~/.claude/skills/change-review/fixer.md` | Each fixer of the lookahead, in full; the main session reads only its Rules section, as lookahead.md directs | The Rules that bind the main session and every fixer, and the fixer's steps |
| `~/.claude/skills/change-review/worker.md` | Each axis worker, never the main session | The worker's rules, its rating, its output shape |
| `~/.claude/skills/change-review/refuter.md` | Each refuter, never the main session | The three stages, the refuter's output shape |
| `~/.claude/skills/change-review/combiner.md` | The combiner of Step 5d, never the main session | How verified facts are checked for harm they only do together |
| `~/.claude/skills/change-review/DESIGN.md` | Nobody at run time; a person revisiting the design | Why the steps are built this way, with the statistics behind each choice |
| `~/.claude/skills/change-review/scripts/` | Run by the main session; `repo_db.py` also by workers and refuters, to look rows up | `repo_db.py` (the store: what every review of the repository recorded, pr-mode.md The store), `structure.py` (the elements of the code under review, Step 4), `check_record.py` (what a worker's record leaves unexamined, Step 4b), `pr_interdiff.sh` (the PR's own change between two reviewed states), `threshold.py` (the light-depth threshold), `checks_cache.py` (the lookahead's check list, saved per PR). No run calls `cache_rows.py`, which `repo_db.py` uses to import old caches, or `migrate_v1.py`, which the store made obsolete |

A nested review is a run marked `invoked-by: lookahead`: the lookahead runs it
to review its own fixes. It is local mode, skips Step 6b, and reads neither
file. A run with `--fast` also skips Step 6b and never reads lookahead.md. A
deferred run (Step 4) reads lookahead.md only when its lookahead starts.

Follow the steps below literally and in order. Do not improvise a shorter path.
`DESIGN.md` records why the steps are built this way; no run reads it. Step 6b,
the lookahead, applies every fix in one worktree and has reviewers who did not
write the fixes review the fixed state, in a single pass overlapped with the
review itself (Step 4b). `--fast` gives this up for time: every finding is
still verified and rated, but its 修正案 stays untested and the report carries
no forecast of the next round.

## Hard rules

- Read-only against GitHub by default. Allowed: `gh pr view`, `gh pr diff`,
  `gh api` GET, `git fetch`, `git diff`. Forbidden unless the user explicitly
  asks in this session: posting comments or reviews, approving, requesting
  changes, resolving threads, pushing, closing, merging, editing PR body or
  labels. Never run a destructive git or `gh` command. Local mode and code mode
  make no GitHub calls at all.
- Evidence first. Every finding needs a primary source: the diff itself, a file
  in the repo cited as `path:line`, official documentation (use the aws-docs MCP
  for AWS behaviour), or a linked design document. Never fill a gap with
  inference and present it as fact. A finding you could not ground is not a
  finding.
- Cite evidence URLs wrapped in `<...>` (full URL) and code locations as
  `path:line`.
- Repository-wide grep before any convention claim. The moment an argument rests
  on "this repo does / does not do X" — whether to support a finding or to refute
  one — the search must cover the whole repository, not the subtree you happen to
  be reading. Run it from the repository root (`git grep -n <pattern>` or
  `grep -rn <pattern> src/`) and report the hit count. A subtree-scoped search
  produces confidently wrong conventions: scanning only `src/polaris/*/README.md`
  found 1 file documenting deploy-order prerequisites and suggested "this repo
  does not document ordering", while the repository actually had 20 such files
  and the convention was the opposite. State the exact command and its count
  alongside the claim.
- When the target repository is your current working directory, run git there
  without `-C`. A worktree-isolated agent has any `git -C` call refused when it
  points at another checkout, and the refusal discards the whole command.
- Intermediate files go under the run's work directory (Step 0), in any format
  except `.md`.
- Long command output goes to a file, never into the conversation. Redirect
  every command whose output can run long — diffs, test, lint and build runs,
  repository-wide greps, `git log -L`, `git blame`, API listings — to a file
  under the work directory (`<command> > <file> 2>&1; echo "exit=$?"`), then
  read only the lines a decision needs with `grep -n`, `head`, `tail`, `sed -n`
  or `wc -l`. Read further whenever those lines do not settle the question.
  This limits what is printed, not what is examined: the diff and the files
  under review are still read as fully as the review needs.
- Never delete anything. Do not run `rm`, `rmdir`, `unlink`, `git clean`,
  `git worktree remove`, or any other command whose purpose is deletion, even on
  byproducts or in your own scratch directory. The report gives the user the
  exact removal commands to run.
- Never commit, push, merge, or stash, in the user's working tree or in any
  worktree this run creates. Never install tools, packages or dependencies,
  except as `--allow-setup` permits (lookahead.md).
- Never point a worker at the user's checkout. Workers read the state under
  review from a detached worktree or an extract under the work directory.
- The main session's context is the scarce resource; agents read, the main
  session routes. The main session never reads a file under review or a design
  document whole: it reads only the lines a decision needs with `grep -n` or
  `sed -n`, for a Step 5a reproduction or a line of the report. It reads agent
  output files with `jq`, extracting only the fields a decision needs, and the
  full text only of the findings and nits that the report carries.
- Agent prompts carry only what differs per agent: names, paths, ids, the axis
  text and the `questions:`. The rules, the rating and the output shape live in
  worker.md, refuter.md, combiner.md and fixer.md, which each agent
  reads itself; never paste their text, or the Severity section, into a
  prompt. Every agent ends with the one-line message `done <output path>`.
- Model: every agent this skill launches — axis workers, refuters, the
  combiner, fixers, and the reviewers of the fixes, in every run including a nested review — is
  launched with `model: "sonnet"`, and so is every relaunch of one. The main
  session runs on the session's own model.
- The final report to the user is written in Japanese. No emojis anywhere, in
  this file's outputs or in anything posted.

## Arguments

| Token | Meaning |
|---|---|
| PR URL or number | Target PR. Optional; see Step 0. |
| Any other URL | Design document. Used for axis 2 (docs alignment). |
| `--fresh` | PR mode. Review as if there were no cache: refetch everything, at full depth. The results are still added to the existing rows. |
| `--no-cache` | PR mode. Neither read nor write the cache for this run. |
| `--full` | PR mode. Run a re-review at full depth even when pr-mode.md Step 2b would choose light. |
| `--allow-setup` | Lets the lookahead run the repository's own documented setup command inside the worktrees it created (lookahead.md). |
| `--fast` | Any mode. Skips Step 6b, the lookahead: no fixer, no merge, no check run, no review of the fixes, and none of the lookahead's worktrees (`wt-base`, `wt-fix`, `wt-<id>`). The read-only `<work dir>/tree` of PR mode and code mode is still created. Steps 3 to 6 run unchanged. `--allow-setup` has nothing to act on. Not combinable with `trial:` (Step 0). |
| `trial:` | A JSON file of findings, or findings written in the prompt, from outside this review (another reviewer's comments, another tool). Steps 3 to 6 are skipped, and Step 6b runs the lookahead on these findings against the resolved target. Format: the candidate shape of lookahead.md Step L1, item 1. |

Local mode reads these fields from the prompt, one per line:

| Field | Meaning |
|---|---|
| `repo:` | Absolute path of the repository or worktree root. Required. |
| `base:` | Base revision. Required. |
| `target:` | `worktree` (the working tree of `repo`, untracked files included) or a revision. Required. |
| `fixes:` | Optional, set by the lookahead. Path of a JSON array; each entry `{"id", "location", "claim", "patch", "evidence"}` names a finding of the outer review, the patch of its fix alone, and the evidence the outer review established for it. The state under review holds every listed fix, applied together on top of `base` (lookahead.md Step L2). Requires `output:`. |
| `warm:` | Optional, set by the lookahead. Path of a JSON object mapping each axis number, or `all` at light depth, to the name or id of an axis worker that is already running and has read the change (lookahead.md Step L1b). Step 4 sends those workers their prompt instead of launching new ones. |
| `light:` | Optional, set by the lookahead. `true` runs this review at light depth: one worker for all axes (Step 4) and batched refuters (Step 5b). |
| `axes:` | Optional. Replaces the Step 3 観点 list verbatim. |
| `questions:` | Optional. Added verbatim to every worker prompt in Step 4. |
| `findings:` | Optional. Path of a JSON array of findings already raised; the dedup context. |
| `context:` | Optional. Path of a context file (Step 4) written by an outer run. Used as is; this run writes no new one. |
| `output:` | Optional. Path where Step 7 writes JSON instead of the Japanese report. |
| `workdir:` | Optional. The run's work directory, used instead of `<scratchpad>/<run id>/`. |
| `exclude:` | Optional. Path of a file listing paths, one per line, to leave out of the diff and the review (for example, files a check run generated). |
| `name-prefix:` | Optional. Prefix for worker names and scratch directories, so nested runs never reuse a name. |
| `invoked-by: lookahead` | Marks a nested review. Step 6b is skipped and `output:` is required. |

Code mode reads these fields from the prompt, one per line. `axes:`,
`questions:`, `findings:`, `context:`, `output:`, `workdir:` and
`name-prefix:` work as in local mode.

| Field | Meaning |
|---|---|
| `repo:` | Absolute path of the repository root. Required. |
| `rev:` | The revision whose code is reviewed. Required. |
| `paths:` | One or more files or directories, relative to the repository root, separated by spaces. Required. |

## Step 0: Resolve the target

1. Local mode: if the prompt names `repo:`, `base:` and `target:`, enter local
   mode. In `repo`, resolve `base` to a full sha with
   `git rev-parse <base>^{commit}`; resolve `target` the same way when it is a
   revision. Every field must be explicit. Never derive a range from the
   current branch, the reflog, or "recent changes". Then go to item 6.
2. Code mode: if the prompt names `repo:`, `rev:` and `paths:`, enter code
   mode. Resolve `rev` to a full sha with `git -C <repo> rev-parse <rev>^{commit}`,
   and confirm every path exists at it with
   `git -C <repo> cat-file -e <rev sha>:<path>`. All three must be explicit.
   Never derive the paths from recent changes or from the current directory.
   Then go to item 6.
3. PR mode: if a PR URL or number is present in the arguments, parse `owner`,
   `repo`, `number` from it.
4. Otherwise resolve from the current branch:
   `gh pr view --json number,url,state,headRefName`. Take `owner` and `repo`
   from the `url` field (`https://github.com/<owner>/<repo>/pull/<number>`),
   which is always the base repository. Never derive them from
   `headRepositoryOwner` / `headRepository`: on a fork PR those name the fork,
   and every `gh api repos/<owner>/<repo>/...` call below must target the base
   repository.
5. If that fails, stop. Ask the user for the PR number, for the three local
   mode fields, or for the three code mode fields, and do nothing else. Never
   guess a PR number, never review "the most recent PR".
6. Work directory: `workdir:` when given. Otherwise pick a run id — the PR
   number, `local-<short base sha>` or `code-<short rev sha>`, then `-` and
   the UTC timestamp that `date -u +%Y%m%dT%H%M%SZ` prints, and nothing else
   (for example `1269-20261130T055000Z`) — and use `<scratchpad>/<run id>/`.
   Never name a run id yourself or add a word to it: the rows this run writes to
   the store carry it, and the `pending-comment` skill finds the work directory
   by it.
   Every file this run writes goes under the work directory, except the PR
   cache.
7. PR mode: Read `~/.claude/skills/change-review/pr-mode.md` in full now. Its
   Steps 1, 2 and 2b replace Step 2 below; Step 2b sets the review depth that
   Steps 4 and 5b use. Its Steps 8 and 9 run after Step 7. Local mode and code
   mode always run at full depth, except a nested review with `light: true`.
8. With both `trial:` and `--fast`, stop and ask the user which one to drop:
   `trial:` runs only the lookahead, and `--fast` skips it. With `trial:`
   alone, run Step 2 (or pr-mode.md's Steps 1 and 2) and Step 4's context
   file, then go to Step 6b.

## Step 2: Build what is reviewed (local mode, code mode)

Local mode. Run in `repo`, writing straight into `<work dir>/diff.patch` with
shell redirection; do not print the diff:

- `target` is a revision: `git diff <base> <target>`.
- `target` is `worktree`: `git diff <base>`, then append every untracked,
  non-ignored file listed by `git ls-files --others --exclude-standard`, each
  rendered with `git diff --no-index -- /dev/null <file>`. Exit code 1 from
  `--no-index` means "differences found", not failure. Without this step a
  newly created file is invisible to the review.
- Leave out every path listed in the `exclude:` file, if given.

The post-change state is the tree itself: workers read files under `repo`
directly, not only the diff.

Code mode. There is no diff: the code under review is every file under
`paths` at `rev`, read whole, together with what it calls and what calls it.

- Make the state readable without touching the user's checkout:
  `git -C <repo> worktree add --detach <work dir>/tree <rev sha>`. Workers read
  files there. List it in the report's closing with the removal command
  `git -C <repo> worktree remove <work dir>/tree` for the user to run.
- Write the file list:
  `git -C <repo> ls-tree -r --name-only <rev sha> -- <paths> > <work dir>/files.txt`.

## Step 3: The canonical review checklist

This is the contract. Do not paraphrase it away, do not drop axis 2's docs
alignment clause, do not renumber the axes.

```
観点
1. 安全性・情報漏洩・権限昇格・サプライチェーン・任意コード実行/リモートコード実行リスク
2. 技術的不整合・論理的矛盾・暗黙のトレードオフ・未決定トレードオフ、docsとの整合性
3. 堅牢性・可用性・レースコンディション
4. 運用工数・リソース効率

注意事項
* aws docs mcpなどエビデンスをフル活用し推論に頼らないファクトベースのレビューコメントとなるよう徹底すること
* 過去のコメントや差分遍歴を確認し、同じ指摘は行わないこと。
* 過去の指摘によりトレードオフとして任意の案をあえて選択している場合は改めてその点の指摘は行わない。ただし、わずかでも純粋技術的に指摘価値がある場合には指摘する。
* gh apiでリスト系エンドポイントを叩く際は必ず --paginate を付与せよ。コメント取得後、取得件数が30の倍数の場合はページネーション漏れを疑い、--paginate付きですべてのコメントを取得せよ。
```

Axes override: when the prompt supplies `axes:`, use those axes verbatim in
place of the 観点 list, in the given order, one worker per axis. The 注意事項
still apply; in local mode and code mode the `gh api` clause has nothing to act
on. Without `axes:`, the four axes above are used unchanged.

## Severity

Severity rates the present harm of a finding: what goes wrong, for whom, under
the code, configuration and operation as they stand now, including transient
errors that occur in normal operation. It never rates how wrong the code looks
or how many rules it breaks.

| Severity | Present harm |
|---|---|
| high, medium, low | Real harm that can occur now, rated by its size |
| nits | The facts are correct, but no harm occurs now, or the harm is negligible |

Typical nits:

- A failure that stops before any state change, says plainly what went wrong,
  and leaves the existing way of doing the work open. On PR #3857: an import
  Automation that fails at the bundle step for targets the tool cannot render.
- A deviation from a convention, or a wording error, with no functional effect:
  a style rule whose purpose the code does not touch, or a table that misnames
  a value while its conclusion holds.
- A path that only a future change could open, such as a procedure for adding
  types that would mislead someone adding an unsupported type.
- A window that the available production data never shows.

A nit is not a finding. Nothing raises it as a 指摘事項:

- It is verified like any candidate (Step 5), whoever first rated it nits. A
  worker's nits label is a claim about harm, and an unverified claim settles
  nothing: listed on a worker's word alone, a nit is noise the reader can
  trust neither way, and the PR cache would suppress it for good on that word.
  Only a candidate whose verification ends NITS is a nit. One whose facts are
  refuted is dropped like any refuted candidate; one whose harm the
  verification finds real is a finding.
- It is not fixed by the lookahead, not counted among the findings, and posted
  only when the user asks for it (pr-mode.md Step 8).
- The report lists it once, in the closing section nits (Step 7), as a nit
  line `<指摘> / <否定理由>` with two evidence lines: 論拠, the evidence that
  its facts hold, and 否定の根拠, the evidence that its harm is absent or
  negligible now. A candidate lacking either is not listed as a nit.
- PR mode caches it with status `nits`, so that no later run raises it again.
  A later change that makes the harm real makes it a new finding.

Never inflate a nit to low to keep it in the report, and never deflate real
harm to nits to shorten the report: either error defeats the rating.

## Live evidence

`access.aws` of the context file (Step 4) lists the AWS identities that work in
this session. With one, deployed state is a primary source like the repository,
and "the repository does not show it" ends no question that a read can settle.

- When a question turns on deployed state — an effective policy, a setting,
  whether a resource exists, what a log recorded — read it with the identity of
  that account, prefixing the command with its `command_prefix`. Before you leave
  such a question open (UNCONFIRMED, 未確認, a lead), run the read, and quote the
  error when it fails.
- Read only: `describe-*`, `get-*`, `list-*`, `head-*`, `lookup-events`,
  `filter-log-events`, `iam simulate-*`. Never run an operation that creates,
  changes, starts, invokes or deletes anything, and never log in, switch
  profiles or assume a role.
- Never fetch a credential, a secret value, or the contents of an object or a
  message, even where the operation is a read: no `secretsmanager
  get-secret-value`, no `ssm get-parameter*` with `--with-decryption`, no
  `s3api get-object`, no `ecr get-login-password`, no `sts get-*-token`. Compare
  metadata instead. Narrow every read with `--query`, so that an environment
  variable or a token does not land in a file by accident.
- Such evidence holds for one account, one region and one moment. Quote the
  command, the output line, the account, the region and the UTC time. The state
  of one account says nothing about another, and the deployed state is the one
  before this change: that it differs from the change is no defect.

## Step 4: Parallel fan-out — one agent per axis

Step 2 wrote what is under review to the work directory — `diff.patch` or
`files.txt` — so the agents read a path, not a pasted blob.

The context file holds what every worker needs besides the diff, so that no
hand-off drops it. With `context:`, use that file as is. Otherwise write
`<work dir>/context.json` with one `Write` call, a JSON object with:

- `intent`: what the change is meant to do. PR mode: `title`, and `body_file`,
  the path of the PR body that pr-mode.md Step 2 saved. Local mode and code
  mode: `stated`, what the prompt says the change or the code is for, or what
  the user suspects is wrong with it, verbatim.
- `design_docs`: every design-document URL in the arguments or the prompt.
- `settled`: the path of the decisions already agreed with the author. PR mode:
  `<work dir>/settled.jsonl`, written with
  `python3 -I ~/.claude/skills/change-review/scripts/repo_db.py rows <owner>__<repo> --pr <number> --kind decision > <work dir>/settled.jsonl`;
  or `<work dir>/comments.json` on a first review. Local mode and code mode: null.
- `user_constraints`: every constraint the user stated in this session,
  verbatim.
- `access`: `{"aws": [{"account", "arn", "region", "command_prefix", "checked_at"}], "aws_note": null}`,
  the identities agents may read deployed state with (Live evidence). Take every
  identity that `aws sts get-caller-identity` has already shown in this session,
  whoever ran it, with the prefix that made it work (for example
  `AWS_PROFILE=<name>`, or an empty string). When the session has shown none
  and the change involves AWS (infrastructure code, IAM, SDK calls, AWS resource
  names), run `aws sts get-caller-identity` once. When it fails, or there is no
  `aws` command, write `"aws": []` with the reason in `aws_note`, tell the user
  at once in one line that the review goes on without the live environment, and
  go on. A nested review takes the outer run's file as it is.

Write an empty value as null or `[]` rather than leaving a key out, so a reader
can tell "none" from "not passed". Every worker, every refuter, every fixer
and every nested review receives the path.

The deduplication context. No worker and no refuter reads it whole: it grows
with every round, and each agent would read it again. Build a digest of it once
here, and pass the digest together with the way to look rows up. The digest
`<work dir>/dedup.tsv` has one tab-separated row per earlier row of this PR, of
any kind and status, that names a file the change touches: PR, id, date, status,
place, and the first 120 characters of the text. First write the paths file
`<work dir>/touched.txt`, the files the change touches, one per line (renamed
files appear under both names):
`cd <work dir> && { git apply --numstat -z diff.patch | tr '\0' '\n' | cut -f3-; sed -n 's/^rename from //p' diff.patch; } | LC_ALL=C sort -u > touched.txt`.
Keep `LC_ALL=C`: in a UTF-8 locale, macOS `sort -u` treats different Japanese
names as equal and drops all but one.
Never take the paths from the `---` and `+++` lines: a binary file, a mode
change and a pure rename have none. The work directory lies in no repository;
in a subdirectory of one, `git apply` ignores the paths outside it. In code
mode the paths file is `<work dir>/files.txt`.
- PR mode, re-review:
  `python3 -I ~/.claude/skills/change-review/scripts/repo_db.py digest <owner>__<repo> --pr <number> --paths-file <work dir>/touched.txt > <work dir>/dedup.tsv`.
  Pass the digest, and for lookups `<owner>__<repo>` and the PR number. On a
  first review, pass `<work dir>/comments.json` instead, with no digest. With
  `--no-cache` and no comments, there is no dedup context, and the agents are
  told so explicitly.
- Local mode and code mode: the `findings:` file if given; otherwise there is
  none, and the agents are told so explicitly. With the file, build the digest
  with
  `jq -r --rawfile ps <paths file> '($ps | split("\n") | map(select(. != ""))) as $p | .[] | select((.location // "") as $l | any($p[]; . as $x | $l | contains($x))) | [.id, .location, (.status // .severity // ""), ((.claim // "")[:80])] | @tsv' <findings file> > <work dir>/dedup.tsv`,
  and pass the digest and the `findings:` file, the latter for lookups only.

Other pull requests. The context above knows this pull request only. What the
reviews of the repository's other pull requests recorded on the same files comes
from the store (pr-mode.md The store). In every mode, except a nested review and
a run with `--no-cache`, run:

- Local mode and code mode only, since pr-mode.md Step 1 did it in PR mode:
  `python3 -I ~/.claude/skills/change-review/scripts/repo_db.py init <owner>__<repo> --existing; echo "exit=$?"`,
  with `<owner>` and `<repo>` from `git -C <repo> remote get-url origin`. Exit 2
  means that no review of the repository is recorded: skip the next command, and
  name no such file to the agents.
- `python3 -I ~/.claude/skills/change-review/scripts/repo_db.py digest <owner>__<repo> --exclude <number> --paths-file <paths file> > <work dir>/other-prs.tsv`,
  without `--exclude` in local mode and code mode.

Pass `<work dir>/other-prs.tsv` and `<owner>__<repo>` to every worker and refuter
with the dedup context. It suppresses nothing by itself (Step 6).

The digest is a prefetch, not the whole context: every worker and refuter
looks a candidate's file up in the full rows before it relies on the digest
(worker.md item 4, refuter.md item 5).

The structure. Except in a nested review, split what is under review into its
elements — functions, types, Terraform blocks, document sections, YAML keys — so
that the records can say which of them were looked at:
`python3 -I ~/.claude/skills/change-review/scripts/structure.py <tree> <work dir>/units.json --patch <work dir>/diff.patch; echo "exit=$?"`,
with `--files <work dir>/files.txt` instead of `--patch` in code mode. `<tree>` is
the post-change state the workers read. With `axes:`, add `--related-axis` with
the number of the axis that judges consistency, or 1 when none does. The script
never asks a model, so nothing is left out because someone did not think of it:

- `changed`: every element the change touches, deleted ones included. Each
  changed line belongs to exactly one; what has no name of its own is
  `<path>#~rest` or `<path>#~file`. Each is examined on every axis.
- `related`: the elements outside the change that use a changed one, or that a
  changed line uses, found by name. Each is examined on the related axis only
  (axis 2), for whether it still holds beside the change.
- `skipped`: what the script saw but did not list, such as a name that too many
  elements use. The report says so (Step 7).

Never print the file; take counts from the summary line. When the script fails,
write `{"related_axis": 2, "changed": [], "related": [], "files": {}}` with one
`<path>#~file` entry in `changed` per line of the paths file (`unit` and `path`),
and say in the report that the structure could not be read.

Fan the axes out to parallel workers, one per axis. At light depth (pr-mode.md
Step 2b, or `light: true`) there is one worker instead, `axis-all`, which owns
every axis of Step 3; it is a single `Agent` call. The four per-axis workers
join it if the run escalates (Step 4b). One named teammate per axis
is the default otherwise: two or more parallel tasks must go through Agent Teams, and
`CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS=1` is exported from `.zshenv`. Spawn each
teammate with the `Agent` tool and a `name` that identifies its axis
(`axis1-security`, `axis2-consistency`, `axis3-robustness`, `axis4-ops`, or
`axis<N>-<slug>` for prompt-supplied axes) so it stays addressable through
`SendMessage`. There is no separate team-creation step: as of Claude Code
v2.1.178 the team is implicit and `TeamCreate` no longer exists. Only if Agent
Teams is unavailable — the env var is unset, or this session is itself a
teammate and cannot nest — fall back to plain `Agent`
(`subagent_type: general-purpose`) launches issued in a single message. Either
way, launch every worker with `model: "sonnet"` (Hard rules).

Worker names: with `name-prefix:`, every worker name is `<prefix>-<name>`. A
plain `Agent` call has no `name`, so state the name in the worker's prompt; it
names the worker's scratch directory. If a teammate name is already taken in
this session, append the run id.

With `warm:`, launch no new worker for an axis the file lists (`all` at light
depth): that axis already has a running worker that has read the change. Send
it the prompt below with `SendMessage`. An axis the file does not list, or a
worker that cannot be reached, gets a newly launched worker as above.

Each worker's deliverable is a file: `<work dir>/axis<N>.json`, or
`<work dir>/axis-all.json` at light depth, written with one `Write` call as its
final action. Detect completion only by that file existing and being non-empty,
never by a reply or a notification. Except in a nested review, the worker
writes its record just before it: `<work dir>/record-axis<N>.json`, or
`<work dir>/record-axis-all.json` at light depth (worker.md, The record; Step
4b, The follow-up round).

On a run that reaches Step 6b (every run except a nested review or a `--fast`
run), Read `~/.claude/skills/change-review/lookahead.md` in full as soon as
the workers are launched, and start its Step L0 (items 1 to 3; items 4 to 6
wait for the trigger, below). Then go to Step 4b. Do not wait for the workers.
A deferred run is the exception.

Deferred run: a PR-mode re-review that pr-mode.md Step 2b starts at light
depth. It stays deferred when it escalates (Step 4b). Light depth rests on the
statistic that such a run seldom raises two or more findings, and many raise none: of
the 6 re-reviews in `~/.claude/pr-context/_stats` up to 2026-11-27 that changed
at most 71 lines, 4 raised none. Reading lookahead.md, building its baseline
and starting fixers before a finding is confirmed is then wasted. On a
deferred run:

- Do not read lookahead.md here, and do not start its Step L0. Step 4b starts
  no fixer at dispatch: every fixer starts when its candidate's verification
  rates it fixable (Step 5c).
- The trigger is the first such rating. At the trigger, Read lookahead.md in
  full, run its Step L0 items 1 to 3, start that candidate's fixer (its
  Step L1), and finish Step L0 while it works.
- With no trigger, the lookahead does not run at all: lookahead.md is never
  read, no worktree is created besides `<work dir>/tree`, and Step 7 reports
  the run as `先読み: 対象なし`.

Every other run that reaches Step 6b starts its fixers at dispatch, but Step L0
items 4 to 6 (the checks, their baseline run, the combined worktree) wait for
the same trigger, the first fixable rating (Step 5c), because they serve only a
fix that exists. With no trigger, none of them is built, and Step 7 reports the
run as `先読み: 対象なし`.

Each worker's prompt is short, and carries only:

- "Read `~/.claude/skills/change-review/worker.md` in full and follow it. You
  are <worker name>."
- The target: `<owner>/<repo>#<number>` and the head sha,
  `local <repo> <base sha>..<target>`, or `code <repo> <rev sha> <paths>`.
- What to read:
  - PR mode and local mode: the diff file path; whether it is the full diff,
    an incremental diff or an interdiff (pr-mode.md Step 2), between which
    shas; and where the post-change files are read: `<work dir>/tree` in PR
    mode, `repo` in local mode.
  - With `fixes:`: the fixes file path.
  - Code mode: the file list `<work dir>/files.txt` and the tree
    `<work dir>/tree`.
- The dedup context paths, or "There is no dedup context."; and
  `<work dir>/other-prs.tsv` with `<owner>__<repo>`, when it was written.
- The axis or axes it owns, quoted from Step 3 or from `axes:`.
- The `questions:` text, if given.
- The context file path.
- Except in a nested review: the units file `<work dir>/units.json`, and the
  record file path.
- In a nested review: "This is a nested review: fill `base_holds` and
  `original_consequence`."
- The output file path.

The worker's rules, its rating, the 根拠 it must quote and the JSON shape of
its findings are in worker.md. Its output is a JSON array of finding objects
with the keys `location`, `axes`, `severity`, `claim`, `evidence` (an array of
`{source, quote}`), `impact`, `harm`, `verification_kind`,
`verification_command`, `fix`, `other_pr`, and, where they apply, `base_holds`,
`original_consequence` and `fix_ids`.

## Step 4b: Handle each axis as it reports

No step waits for every worker. Whenever you regain control (a notification, a
finished command, a finished agent), check which `axis*.json` files exist and
are non-empty, and handle each new one at once, while the other workers keep
running. Fit the lookahead's Step L0 and Step 5a reproductions in between.

A severity is fixable when the lookahead fixes findings of that severity: high,
medium or low, except on a PR-mode re-review (pr-mode.md Step 2b), where only
high and medium are fixable. A finding newly raised in a re-review is fixed
when it is rated high or medium, like any other.

For each new axis file:

1. Validate it with `jq empty <file>`. On failure, send the worker the error
   with `SendMessage` and ask it to rewrite the file; handle the file when it
   is valid. Give each finding an id, unique within this run (in PR mode,
   numbered from `next_finding` of `<work dir>/cache.jsonl`, so that Step 9 keeps
   them), and append the
   objects with their ids to `<work dir>/candidates.json` with `jq`, without
   printing them. Print only `{id, location, severity, claim,
   verification_kind}` per new candidate. A candidate that duplicates one
   already received from another axis (the same `location` and the same claim
   in substance) is merged into it, adding the axis, and is not dispatched
   again.
2. Run Step 6 on each new candidate against the dedup context. A candidate
   that Step 6 suppresses, or reports as a reminder of an `open` entry, stops
   here: nothing is spent verifying or fixing it.
3. Gate on 根拠 with `jq`; no agent. A candidate passes when its `evidence` is
   a non-empty array and every entry has a non-empty `source` (`path:line`,
   `<URL>` or a command) and a non-empty `quote`. A candidate that fails is
   dropped as 根拠不足: it is neither verified nor fixed nor reported, only
   counted in the summary line and recorded with its claim in
   `<work dir>/ungrounded.json`. PR mode does not cache it, so that a grounded
   raise of the same point in a later run is not suppressed. This gate is what
   keeps verifying every candidate cheap: a refuter starts from the quote
   (Step 5b), and an issue with nothing to start from would cost a refuter a
   search of its own.
4. Dispatch every candidate that passed, all in one message where agents are
   launched: its verification (Step 5a by you, or Step 5b), and, on a run that
   reaches Step 6b, its fixer (lookahead.md Step L1) when its worker's severity
   is high or medium. On such a run, lookahead.md Step L1b starts later, when
   the first fix is ready to merge, not at dispatch. On a deferred run
   (Step 4), dispatch starts only the verification.
5. A candidate whose worker's severity is low or nits is dispatched like any
   other: it is verified (Severity), but gets no fixer at dispatch, because a
   fixer started before the verification is discarded whenever the candidate
   ends NITS, REFUTED, UNCONFIRMED or OUT-OF-SCOPE. When its verification rates
   it fixable (low is not fixable on a re-review), start its fixer then, on a
   run that reaches Step 6b. When it ends NITS, list it under nits. When it ends
   REFUTED, UNCONFIRMED or OUT-OF-SCOPE, handle it as Step 5b's verdict table
   says.

When a verification ends, record its verdict. On a run that reaches Step 6b,
the fixer of a candidate that ends REFUTED, UNCONFIRMED, OUT-OF-SCOPE or NITS,
or whose rating is not fixable, is stopped and discarded (lookahead.md Step L1), and
Step 6b's merge (lookahead.md Step L2) takes each candidate as soon as it is
verified and its fixer is done.

Escalation, at light depth only. Light depth rests on the statistic that a
small re-review seldom raises two or more findings (pr-mode.md Step 2b); a run
that breaks it turns full at once. Whenever a verification ends, count this run's
findings so far: candidates of this review's axis workers that ended CONFIRMED
or SURVIVES and that Step 5c rated high, medium or low. As soon as one of them
is high, or there are two or more, escalate, once:

1. Rewrite `<work dir>/depth.json` with `depth` full, `escalated` true, and
   the reason, for example `軽量で開始し、high の指摘が出たためフルに昇格`.
2. Launch the four per-axis workers of Step 4 with their usual prompts, adding
   `<work dir>/candidates.json` to their dedup context as "the candidates this
   run already raised". Step 4b handles their axis files like any other, and
   Step 7 waits for them like any other.
3. Every candidate dispatched from now on is assigned as at full depth
   (Step 5b): its own refuter, except a worker-nits candidate, which is
   batched. Batch refuters already running finish their batches.
4. On a run that reaches Step 6b, the lookahead's review of the fixes turns full
   too (lookahead.md Step L1b). A deferred run stays deferred: escalating
   starts no lookahead, which still waits for its trigger (Step 4). Two low
   findings escalate a run but give a re-review nothing to fix.

A nested review and a `--fast` run both go through this step without fixers:
their candidates are verified as each axis reports. In a nested review, a
candidate whose `original_consequence` names a `findings:` entry is never
suppressed by item 2: it says that a fix left that finding's consequence in
place, and an earlier result about the base revision says nothing about the
fixed state. Every other nested candidate that items 2 and 3 keep is verified,
including one whose `base_holds` is はい; the lookahead reports it as a miss of
the original review.

Step 7 starts only when every axis file is handled, those of the follow-up round
included, every dispatched candidate is verified, and Step 5d is done (and, when
the lookahead has started, when it is done).

### The follow-up round (once)

Once per run, never in a nested review. An empty finding
list does not say whether the worker looked and found nothing or never looked;
its record does.

1. When you handle an axis file, check the worker's record against the units
   file, with the axes the worker owns (`1`, or `1,2,3,4` at light depth):
   `python3 -I ~/.claude/skills/change-review/scripts/check_record.py <work dir>/record-axis<N>.json <work dir>/units.json <axes> > <work dir>/check-axis<N>.json; echo "exit=$?"`.
   Exit 2 means an invalid record: ask the worker to rewrite it, as for an
   invalid axis file.
2. Once every launched worker's axis file is handled, write
   `<work dir>/followup-axis<N>.json` with `jq` for each axis worker that has
   anything in it: `missing` and `unsettled` from its own check, and `leads`,
   every lead of any record whose `axis` it owns. Leave out a lead that matches
   a candidate of this run, or that Step 6 would suppress.
3. Send each of those workers one `SendMessage`: "Follow-up: follow the section
   Follow-up of worker.md.", the follow-up file, and the output file
   `<work dir>/axis<N>-more.json` (`axis-all-more.json` at light depth). A
   worker that cannot be reached is relaunched with its Step 4 prompt plus this
   message. Verification and the lookahead go on meanwhile.
4. Handle the `-more.json` files like any axis file, and check the rewritten
   records once more. There is no second round: what is still missing or
   unsettled goes to the report's 調べた範囲 (Step 7), and a lead that ended
   未確認, or was raised during the follow-up, to 未解決の疑問.

When a light run escalates before its follow-up round, the round goes to the
four per-axis workers only: their records replace that of `axis-all`, whose
leads still join theirs.

## Step 5: Verification phase

No finding and no nit reaches the report unverified, and none reaches it
without a rating of its present harm (Step 5c). A worker's nits label is a
provisional severity like any other, and goes through this step like any
other. This phase is not optional; it is the
part of the review the user actually asks for. But do not spawn one refuter per
candidate blindly — twenty candidates would mean twenty agents, and for a large
share of them an agent is the weaker instrument. Route each candidate by the
機械検証可能 / 解釈依存 label it carried out of Step 4. Step 4b dispatches
candidates here per axis, as each axis reports; never hold one back to wait for
the other axes.

### Step 5a: Mechanical reproduction (for 機械検証可能 candidates)

Reproduce it yourself with a command. Do not delegate. A reproduction is stronger
evidence than any agent's reasoning, and it costs a fraction as much.

- Run the smallest command that settles the claim, with its output redirected to
  a file under the work directory. Quote in the report the lines of that output
  that settle the claim, and the exit code. Prefer an isolated reproduction over
  a full pipeline: a minimal synthetic template fed to the repo-pinned linter
  beats bundling the whole stack, and it cannot be confounded by unrelated
  errors.
- Never mutate the user's worktree to reproduce something. Extract the state
  under review into a scratch directory (`git archive <sha> <path> | tar -x -C
  <scratch>`) and work there. Never write into `dist/`, never check out a
  branch, never stash. In local mode with `target: worktree`, copy the needed
  files from `repo` into the scratch directory instead of archiving a sha.
- Reproduced: the candidate is CONFIRMED. Record the exact command in the report
  so the author can re-run it.
- Scope, for every CONFIRMED candidate: run the same command against the state
  before the change (PR mode: the merge-base of the base branch and the head;
  local mode: `base`). If it reproduces there too and the change did not touch
  the cited lines, the candidate is OUT-OF-SCOPE, exactly as Step 5b Stage 2
  would route it. Record both runs. Code mode has no state before a change: a
  CONFIRMED candidate is OUT-OF-SCOPE only when its cause lies entirely outside
  `paths`.
- Did not reproduce: silence refutes nothing until the command has been shown to
  detect the problem. Run the control: the same command on an input that
  certainly has the claimed defect, such as a minimal synthetic input, or a
  scratch copy with the defect put in by hand.
  - The control shows the problem: the candidate is REFUTED. Record it as
    `withdrawn`, with both commands and both outputs as the refuting evidence.
  - The control shows nothing either, or none can be built: the command proves
    nothing. Re-label the candidate 解釈依存 and send it through Step 5b, with
    both outputs.
- The command cannot be run here (it needs an account that `access` does not
  list, a change to deployed resources, a vendor console): do not guess and do not silently keep it.
  Re-label the candidate 解釈依存 and send it through Step 5b instead.

Candidates that belong here in practice: a linter or validator that rejects the
template, a template that will not render with the shipped params, two files that
must agree and do not, a grep whose count contradicts the claim, a value that can
be computed from the diff.

### Step 5b: Staged refutation (for 解釈依存 candidates)

A refuter is an independent worker that runs refuter.md's three stages — the
facts, the scope, the present harm — and reports them separately. Keeping them
separate is the point: a single blended verdict with "treat ambiguity as
refuted" folded in rejects sound findings for reasons that have nothing to do
with whether they are true. On a mature PR that bias silently eats almost
everything. The same holds for harm: whether a finding is true, whether it
belongs to this change, and whether it hurts anyone now are three questions.

Assigning candidates:

- Full depth: one refuter per candidate, named `refute-<finding id>`, except
  a candidate whose worker's severity is nits: those of one axis file are
  batched like the light-depth ones below, and a batch holds no other
  candidate. Batching skips no stage: refuter.md has the refuter judge each
  nit through all three stages on its own evidence, as it does at light depth.
- Light depth (pr-mode.md Step 2b, or `light: true`): the 解釈依存 candidates
  of one axis file go out in batches of at most 8, one refuter per batch, named
  `refute-b<n>`, n counting the batches of this run. refuter.md has a refuter
  judge each candidate on its own evidence, one at a time.

Two or more refuters at once are named teammates, launched with the `Agent`
tool in one message, with `model: "sonnet"` (Hard rules); a single refuter may
be a single `Agent` call, with the same model. If this session is itself a
teammate, issue plain `Agent` calls in a single message instead.

Each refuter's prompt carries only: "Read
`~/.claude/skills/change-review/refuter.md` in full and follow it. You are
<name>."; the candidates file `<work dir>/candidates.json` and the ids it owns;
the target identifier; the diff path; the dedup context paths; the context file
path; with `fixes:`, the fixes file path; and its output file
`<work dir>/<refuter name>.json`, a JSON array with one verdict object per
candidate. Read a finished output file with
`jq -c '.[] | {id, verdict, stage3_harm}'`; read the reasons and the evidence
only of the candidates the report carries.

Verdicts and what to do with each:

| Stage 1 | Stage 2 | Stage 3 | Verdict | Action |
|---|---|---|---|---|
| refuted | not run | not run | REFUTED | Drop. Cache as `withdrawn` with the refuting evidence, so no future run raises it. |
| unconfirmed | not run | not run | UNCONFIRMED | Neither a finding nor refuted. List it under 未解決の疑問 with `missing_fact`. PR mode caches it there, never as `withdrawn`: nothing contradicted it, and a `withdrawn` row would suppress it for good. |
| survived | PR-specific, or in the code under review | high, medium or low | SURVIVES | Report it with the Stage 3 severity. Attach the refutation attempt's evidence to strengthen the write-up. |
| survived | PR-specific, or in the code under review | nits | NITS | Not a finding. List it under nits with the Stage 3 reason, `stage1_evidence` as its 論拠 and `stage3_evidence` as its 否定の根拠; cache as `nits`. |
| survived | repo-wide, outside the code under review, or already settled | not run | OUT-OF-SCOPE | Do NOT drop. Cache as `out-of-scope` and report it under 別作業候補 with the evidence that put it there. |

A finding whose facts hold is never discarded merely for being broader than this
change. That is a routing decision, not a refutation, and throwing it away loses
real work — the refuter has already established it is true.

### Step 5c: Present harm (every candidate Step 5 keeps)

Every candidate that ends CONFIRMED (Step 5a) or survives Stage 2 (Step 5b) is
rated by its present harm before it can become a finding. The facts being true
is not enough: a true fact that hurts no one now is a nit (Severity).

- A Step 5b candidate: Stage 3 of its refuter gives the rating.
- A Step 5a candidate: rate it yourself, right after the scope run, with the
  Stage 3 question, and write the reason next to the reproduction in the
  report's evidence. The reproduction proves that the fact holds; it does not
  prove harm. Ask what the reproduced behaviour does to whom, now: a template
  that fails to render before any state change, for a target the tool was not
  meant to serve, is a reproduced fact and a nit.
- A rating of nits makes the candidate NITS: stop its fixer if it has one, list it under
  nits, and, in PR mode, cache it as `nits`. For a Step 5a candidate, its
  論拠 is the reproduction command with the output line that settles it, and
  its 否定の根拠 is the command, `path:line` or URL that shows the harm absent
  or negligible; a rating you cannot back with such evidence is not nits.
- A rating of high, medium or low replaces the worker's provisional severity.
  When the rating is fixable (Step 4b) and the candidate has no fixer yet (its
  worker's severity was low or nits, or the run is deferred), start its fixer
  now, on a run that reaches Step 6b. The first fixable rating of a run is its
  trigger (Step 4). When the rating is not fixable (low on a re-review), stop
  its fixer if it has one; the report lists it under 未深掘り with that reason.

### Step 5d: Combination pass (once)

Steps 5a to 5c judge every candidate alone, so a fact that is harmless only
because of a condition that another verified fact removes stays a nit. This pass
looks for exactly that, with one agent. It does not run in a nested review or
with `trial:`.

1. Start it when every candidate raised so far, the follow-up round included, is
   verified. Count the facts: this run's candidates that ended CONFIRMED,
   SURVIVES, NITS or OUT-OF-SCOPE, plus the `open` and `nits` rows of the
   digest. With fewer than two facts, or none from this run, skip the pass.
2. Write `<work dir>/verified.json` with `jq`, without printing it: per
   candidate of this run, its id, verdict, severity, the reason for its harm or
   its absence (Stage 3 or Step 5c), and the evidence of that reason.
3. Launch one `Agent` call, with `model: "sonnet"`. Its prompt carries only:
   "Read `~/.claude/skills/change-review/combiner.md` in full and follow it. You
   are `combine`."; the target; `<work dir>/candidates.json`;
   `<work dir>/verified.json`; the digest, if any; the diff path or the file
   list; the tree; the context file; and its output file
   `<work dir>/axis-combined.json`.
4. Handle that file like any axis file (Step 4b items 1 to 4), without a record.
   Each candidate is verified like any other, at any depth by its own refuter
   when it is 解釈依存. The facts in its `combines` are established; only the
   links between them, and the harm, are in question.
5. One that ends as a finding is reported on its own, with the ids it joins; the
   facts keep their own ratings. One that ends NITS is dropped, neither listed
   nor cached: its facts already are. Neither counts for the escalation
   (Step 4b).

## Step 6: Deduplication

Step 4b runs this step on each candidate as it arrives, before Step 5, so that
nothing is spent verifying or fixing a known finding. Match every candidate
against the dedup context. In PR mode on a re-review that is the cache: what
pr-mode.md Step 1 loaded (the open findings, the decisions, other reviewers'
rows, the open questions), and the closed rows that concern the candidate's file.
Look those up per candidate. Never put a path taken from the change into
a command line, quoted or not: a file name can carry shell syntax. Write the
candidate's path, and its old path when this change renamed the file, one per
line, to `<work dir>/lookup.txt` with the `Write` tool, then run
`python3 -I ~/.claude/skills/change-review/scripts/repo_db.py rows <owner>__<repo> --pr <number> --paths-file <work dir>/lookup.txt`
for every row of any kind that names the path. On a first review
the dedup context is `<work dir>/comments.json`. In local mode and code mode it
is the `findings:` file. When the context file's `settled` is not null, also
match against the decisions it holds. Match on `file:line` plus semantic
equivalence of the 要旨, not string equality — the same defect moves lines
between pushes. A row's `element` stays the same when its lines move.

A `nits` row whose `evidence` lacks `否定の根拠:` was cached by an
earlier version of this skill on a worker's word, unverified. It suppresses
nothing: a candidate matching it goes on to Step 4b's gate and verification,
and Step 9 records the outcome under the same id (pr-mode.md Step 9).

- Matches an `open` entry: not new. Report it as a reminder in the 既出 section,
  do not restate it as a fresh finding.
- Matches `resolved` / `withdrawn` / `out-of-scope` / `nits` /
  `accepted-tradeoff` / a 確定した設計判断: suppress. A `nits` entry is raised
  again only when a later change has made its harm real; it is then a new
  finding. The one exception is the canonical clause — if there
  is a genuine purely technical point left, raise it and say explicitly that it is
  being raised despite the accepted tradeoff, and why.
- Matches an unanswered `未検証` item of 未解決の疑問: not new. While the fact the
  item names is still missing, keep the item and spend nothing on it. When this
  change, a comment or a source now within reach supplies the fact, verify the
  candidate, and close the item with the outcome (pr-mode.md Step 9).
- Matches a row of `other-prs.tsv`: not suppressed for that. The other review
  judged another state of the code, and its scope was the other pull request.
  Add the row to the candidate's `other_pr` (`#<PR> <id>`) when the worker did
  not, and verify the candidate as usual, starting from that row (refuter.md
  Stage 1).
- Matches another reviewer's finding: merge them into one entry, credit the
  other reviewer, and drop ours if theirs is equivalent or stronger.
- Local mode, matches an entry of the `findings:` file: not new. Mark it
  `still-present: <that id>` and keep the evidence that the listed problem still
  occurs in the post-change state. The lookahead uses this to see whether a fix
  actually removed the problem.
- With `fixes:`, a candidate is `still-present` only for an entry that has a
  fix in the fixes file. A match with any other entry is not new and is
  suppressed, because a finding with no applied fix is expected to hold.

## Step 6b: Lookahead (every run except a nested review or `--fast`)

Runs on every run except a nested review, because a nested review is the
lookahead reviewing its own fixes and a second lookahead inside it would loop,
and except a run with `--fast`, because the user traded the lookahead for time.
A `--fast` run starts no fixer, creates none of the lookahead's worktrees, and
goes from Step 6 straight to Step 7.
It is not a separate phase: Step 4 already read
`~/.claude/skills/change-review/lookahead.md` and started its Step L0, and
Step 4b started its fixers. Follow lookahead.md to its end. With `trial:`, or
after an unchanged PR (pr-mode.md Step 2), Steps 4 to 6 did not run: Read
lookahead.md in full here and start at its Step L0. A deferred run (Step 4)
read it at its trigger; a deferred run without a trigger skips this step. A
run that is not deferred and has no trigger does only what lookahead.md
Step L0 says for it, and Step L5.
On a PR-mode re-review the lookahead fixes only fixable findings (Step 4b):
high and medium, whether newly raised in this run or still open from an
earlier one. A low finding is reported with its 修正案 untested.

## Step 7: Report

On a call with `output:`, write the surviving findings to that path as a JSON
array with one `Write` call, and stop. A finding raised by several axis workers
is one object. Each object has these keys:

| Key | Content |
|---|---|
| `id` | A fresh id, `R-<n>`, unique within this output file |
| `location` | file:line |
| `severity` | high, medium, low or nits, as Step 5c rated it |
| `claim` | 要旨 |
| `evidence` | 根拠: the worker's array of `{source, quote}` |
| `impact` | 影響シナリオ |
| `verification_kind` | 機械検証可能 or 解釈依存 |
| `fix` | 修正案 |
| `axes` | Array of the axis numbers whose workers raised it |
| `verdict` | CONFIRMED, SURVIVES, NITS, UNCONFIRMED or OUT-OF-SCOPE |
| `missing_fact` | For verdict UNCONFIRMED, the fact that could not be established and where it could be; otherwise null |
| `harm` | 実害: the Step 5c reason |
| `still_present` | The matched `findings:` id, or null |
| `base_holds` | 基点で成立: はい, いいえ or 不明, with its evidence |
| `original_consequence` | 元の帰結: the `findings:` entry id, or null |
| `verification` | The reproduction command, or `段階反証` |
| `nit_evidence` | For verdict NITS, `{"論拠": ..., "否定の根拠": ...}` as Step 5b's table or Step 5c defines them; otherwise null |
| `fix_ids` | 対象の修正: with `fixes:`, the array of finding ids whose fixes the issue concerns (several for an issue that arises from fixes together), or `[]` for 無し; otherwise null |

Do not write the Japanese report in that case.

Otherwise the report is Japanese. When the lookahead drafted it
(`<work dir>/report.draft.txt`, lookahead.md Waiting), complete that draft
instead of writing from the start. Open with the summary lines, then one
chapter per axis.

```
新規 N件 / nits X件 / 既出につき抑制 M件 / 根拠不足で不採用 G件 / 反証により却下 K件 / 未確認 H件 / 別作業候補 S件 / 未深掘り U件
先読み T件: 残す a / 修正案を直す c / 人に返す d / 修正のレビューで見つかった見落とし m件
対象: <owner>/<repo>#<number> <head sha 短縮> (前回レビュー: <sha 短縮> / <日付>)
深さ: <フル | 軽量> (<pr-mode.md Step 2b の理由>)
調べた範囲: <examined>/<pairs> 組 (要素 × 観点)。変更 <changed> 要素、関係 <related> 要素
実環境: <AWS アカウント ID とロール名 | 参照なし (<理由>)>
```

新規 counts findings only; nits are counted apart and never appear in the
per-axis chapters.

In local mode the third line is `対象: <repo> <base 短縮>..<target>`. In code
mode it is `対象: <repo> <rev 短縮> <paths>`. The fourth line appears in PR
mode only; its reason is the one `<work dir>/depth.json` records, for example
`軽量 (前回のフル実行からの PR 自身の変更 23 行、基準 71 行以下)`,
`フル (base を取り込み、差分の差を計算できない)` or
`フル (軽量で開始し、high の指摘が出たためフルに昇格)`. The 調べた範囲 line adds up
`examined` and `pairs` of the final record checks (Step 4b), one per axis; it is
omitted with `trial:`. The 実環境 line comes from `access`; it is omitted when the
change does not involve AWS. When it says 参照なし, add how many items of
未解決の疑問 a read of the live environment would settle. Never write the ARN. With `trial:`, the first line
is omitted too, and the findings are grouped by source instead of by axis. With
`--fast`, the second line is `先読み: 省略 (--fast)`. On a run without a
trigger (Step 4), it is
`先読み: 対象なし (軽量の再レビューで、修正を試す high・medium の指摘なし)` on a
deferred run, and `先読み: 対象なし (修正を試す指摘なし)` otherwise.

Then, per axis: each finding as `path:line`, severity, the point, the evidence
URL in `<...>`, the concrete impact scenario, and its 実害. State how each was verified —
the reproduction command for a 機械検証可能 finding, or that it survived
staged refutation for a 解釈依存 one. An axis with nothing to report says so in
one line, with the number of elements its worker examined; never write 問題なし
for an element the record does not list as examined. A finding with `other_pr` names
those pull requests and ids, and, when its verdict on the facts differs from
theirs, what made the difference.

A finding that the lookahead fixed is reported with what its fix showed:

- 指摘 — what the review found
- 試した修正 — the change and its patch path; say when it is 試行者の案
- 修正のレビュー — whether the consequence still occurs, the side effects, the
  conflicts and interactions with other fixes, and the check results against
  the base, each with its evidence
- 推奨 — the verdict and why. For 修正案を直す, the direction of the revision;
  for 人に返す, the reason or both sides. Then 修正するときの注意.

The misses of the original review that the review of the fixes found are
reported as new findings, with the source 修正のレビュー.

On a `--fast` run, and on a run without a trigger, no finding was fixed:
report each finding's 修正案 as its worker wrote it, labelled 未試行, or 無し.

After the axes, the closing sections:

- 全修正後の見通し — the lookahead's outlook: whether the fixes apply
  together, the checks on the combined state against the base, the issues the
  review of the fixes left open, and what the next review round is expected
  to raise. In PR mode this is the forecast of the author's next push.
- 別作業候補 — every `out-of-scope` finding from this run: the point, why it is
  out of scope (with the grep command and count), and the suggested scope of
  the separate work. These are not noise; they are true findings deliberately
  not filed against this change or this code.
- nits — every candidate whose verification ended NITS, from this review and
  from the review of the fixes, as a nit line and its two evidence lines:

  ```
  - <path:line> <指摘> / <否定理由>
    論拠 — <the evidence that the facts hold>
    否定の根拠 — <the evidence that the harm is absent or negligible now>
  ```

  指摘 says what is off. 否定理由 says why it is a nit: why the harm is absent
  or negligible now, taken from the Stage 3 reason or the Step 5c reason,
  never from the worker's 実害 alone. Write each half as one short Japanese
  sentence. 論拠 and 否定の根拠 come from Step 5b's table or Step 5c; each
  quotes its source (`path:line` with the text, `<URL>` with the sentence, or
  a command with its output line). A nit needs no impact scenario and no fix.
  For the import Automation nit of PR #3857 (Severity), the halves read
  `描画できない対象では、import Automation が bundle 段階で失敗します / 失敗は状態を変える前に起きるため、実害はありません`.
  Append `(修正のレビュー)` to a nit the review of the fixes raised. Nits are
  not findings, and are posted only as pr-mode.md Step 8 allows.
- 未深掘り — every candidate the lookahead did not fix, and why. On a
  re-review this includes every low finding, with the reason
  `2 回目以降のレビューのため、修正を試すのは high と medium のみ`.
- 調べた範囲 — every element and axis the final record check still reports as
  `missing`, `unsettled` or `not_examined`, with the reason, grouped by axis. When
  there is none, the one line `変更した全要素を全観点で調べました。`. Then one line for
  what `structure.py` did not list (`skipped` and `collapsed` in the units file),
  if anything: the names, and how many elements use them. This section says what
  was looked at, never that nothing was overlooked.
- 未解決の疑問 — every candidate that ended UNCONFIRMED and every lead left 未確認,
  each named 未検証 with the fact that is missing and how to establish it, never
  folded in with the verified ones.
- 実行できなかった確認 — each check the lookahead marked 実行できず, with its
  error and the exact setup command for the user.
- 後片付け — every worktree this run created, what it holds, and the exact
  removal command for the user to run (lookahead.md Step L5).

On a `--fast` run, 全修正後の見通し, 未深掘り and 実行できなかった確認 are
replaced by the one line `先読みは --fast により省略しました。修正案は試していません。`,
and 後片付け lists only `<work dir>/tree` in PR mode and code mode; local mode
has nothing to list there. On a run without a trigger, 全修正後の見通し and
実行できなかった確認 are replaced by the one line
`修正を試す指摘がなかったため、先読みは行っていません。` (`修正を試す high・medium の指摘がなかったため、…`
on a deferred run); 未深掘り lists the low findings as usual, and 後片付け
lists `<work dir>/tree` and any `wt-<id>` that Step L1 created (lookahead.md
Step L5).
On a run whose lookahead ran but merged no fix, so that the review of the fixes
did not run (lookahead.md Step L3), 全修正後の見通し is replaced by the one line
`merge できた修正がなかったため、修正のレビューは行っていません。`; the other
closing sections are written as usual.

Close with the design-document alignment result.

Never claim you checked something you did not check. If an axis could not be
covered — no access to a service, documentation unavailable — say so instead of
producing a filler finding.

## Steps 8 and 9 (PR mode only)

pr-mode.md holds them. Step 8 posts only on explicit instruction in this
session. Step 9 writes the cache back, and is mandatory at the end of every
PR-mode run except `--no-cache`.

## Design documents

- A design-doc URL in the arguments feeds axis 2's docs alignment judgement,
  through the context file (Step 4).
- Confluence URLs are read through the `light-confluence` skill. Never call
  `mcp__confluence__*` directly from this review.
- A design-doc PR (for example a coincheck-docs PR) is read with
  `gh pr diff` / `gh pr view` on that repository.
- When the alignment check needs to go deeper than "does the diff contradict the
  document", delegate it to the `spec-sync` skill and cite its result here.

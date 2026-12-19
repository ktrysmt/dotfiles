# change-review: lookahead (Step 6b)

change-review sends you here on every run except a nested review or a `--fast`
run: Step 4 starts
Step L0 as soon as it has launched the axis workers, and Step 4b starts Step L1
for each candidate as it arrives. A deferred run (SKILL.md Step 4) comes here
only at its trigger, the first finding it would fix. Every rule in SKILL.md
still applies; the Rules below add to them. A fixer reads only `fixer.md`,
never this file.

The lookahead fixes every surviving finding once, combines the fixes in one
worktree, and has reviewers who did not write the fixes review the fixed state
once, along the same axes. The final report merges the original review with
that review of the fixes.

Why a lookahead exists, and why each choice below was made, with the
statistics behind them, is in `DESIGN.md`; no run reads it. These choices bind
this file:

- Every surviving finding of a fixable severity is fixed, with no count limit
  (SKILL.md Step 4b). A candidate rated nits (SKILL.md Severity) is not a
  finding and is never fixed. A candidate whose worker's severity is low or
  nits gets its fixer only when its verification rates it fixable.
- One pass, no loop. What the review of the fixes raises is reported as notes
  for the fix, never fixed again.
- No reproduction on base. Step 5 already verifies every finding's facts.
- Items 4 to 6 of Step L0 (the checks, their baseline run, the combined
  worktree) serve only a fix that exists, so they wait for the trigger.
- One fixer per finding, all in parallel, each from base in its own worktree.
  The fixes are combined with a three-way merge per file (`git merge-file`); a
  fix that still conflicts is redone by its own fixer on top of the combined
  state.
- No stage waits longer than it must. The fixer of a candidate its worker
  rated high or medium starts when the candidate arrives, in parallel with its
  verification. Fixes are combined as they finish. The reviewers of the fixes
  start when the first fix is ready to merge; a run that merges no fix
  launches none and skips Step L3. A deferred run (SKILL.md Step 4) starts
  nothing here until its trigger.
- The reviewers of the fixes receive the state, the fix patches, the finding
  list and this review's evidence, never the fixers' notes. They read the
  files the fixes touch, with the callers and callees of the changed lines.
  They read the whole outer change again only on a PR-mode re-review, whose
  original review saw only the incremental diff or the interdiff (worker.md,
  What to read). Step 9's `lookahead_misses` (pr-mode.md) counts what they
  find beyond the fixes.

## Flow

| Step | Starts when | Who | What |
|---|---|---|---|
| L0 | Items 1 to 3: Step 4 has launched the axis workers. Items 4 to 6: the trigger, the first candidate confirmed at a fixable rating (SKILL.md Step 4). A deferred run starts every item at the trigger | Main session | Base, run directory, outer change; then checks, baseline, the combined worktree |
| L1 | Step 4b starts a candidate's fixer | One fixer per candidate | Fix it from base in its own worktree |
| L1b | Step L2 is about to merge the first fix a fixer reports as `fixed` | Four new reviewers | Read the change ahead of the review of the fixes |
| L2 | A candidate is verified and its fixer is done | Main session, one candidate at a time | Merge its fix into the combined worktree; a conflicting fix is redone by its fixer |
| L2b | Every candidate is verified and merged or redone | Main session | Run the checks once on the combined state |
| L3 | L2b is done and at least one fix was merged; with no merged fix, it is skipped | Main session, as a nested review | Review the fixed state along the same axes, verified like any review |
| L4 | L3 is done or skipped | Main session | Integrate: a verdict per finding, and the misses of the original review |
| L5 | L4 is done | Main session | Leftovers |

While waiting for any of the above, draft the report (see Waiting).

## Rules

The Rules in `fixer.md` bind the main session and every fixer. Before Step L0,
read them once, and nothing else of that file:

```
sed -n '/^## Rules$/,/^## Fixer$/{/^## Fixer$/!p;}' ~/.claude/skills/change-review/fixer.md
```

## Step L0: Prepare (main session, while the axis workers run)

Never wait for the axis workers here; Step 4b handles their outputs as they
arrive, in between the items below. Items 1 to 3 are cheap and run first.
Items 4 to 6 serve only a fix that exists, so they wait for the trigger: the
first candidate whose verification ends CONFIRMED or SURVIVES and that Step 5c
rates fixable (SKILL.md Step 4b). At the trigger, run item 6 first, because
Step L2 needs `wt-fix` for the first merge, then items 4 and 5 while the fixers
work.

- Deferred run (SKILL.md Step 4): nothing has run yet. At the trigger, run
  items 1 to 3, start the triggering candidate's fixer (Step L1), then run
  items 6, 4 and 5 while it works.
- With `trial:`, or after an unchanged PR (item 7), no candidate is verified,
  so item 7 is the trigger: start Step L1 as item 7 says, then run items 6, 4
  and 5.
- No trigger (no candidate ended CONFIRMED or SURVIVES at a fixable rating, or
  none was raised; known only once the follow-up round of SKILL.md Step 4b and
  its Step 5d are done): there is nothing to combine. Run none of items 4 to 6 and
  none of Steps L2 to L4, tell every reviewer Step L1b started, if any, to
  stop with `SendMessage`, and go to Step L5. SKILL.md Step 7 reports the run
  as `先読み: 対象なし`.

1. Base, the state the findings are about:
   - PR mode: `headRefOid`. Confirm it resolves with
     `git cat-file -e <sha>^{commit}`; if not, run
     `git fetch origin "pull/<number>/head"` first.
   - Local mode with a revision `target`: that revision's sha.
   - Code mode: the `rev` sha.
   - Local mode with `target: worktree`: a worktree starts from a commit and
     cannot hold the user's uncommitted changes, so nothing is fixed. Every
     candidate goes under 未深掘り with that reason; skip items 4 to 6 and
     Steps L1 to L4.
2. Run directory: `<work dir>/lookahead/`. Repository: in PR mode, the local
   clone of the PR's base repository, whose `origin` is
   `https://github.com/<owner>/<repo>` with or without `.git`, or
   `git@github.com:<owner>/<repo>.git`: the current directory's repository
   when it is that clone, otherwise ask the user for its path. In local mode
   and code mode, `repo`. Record `git -C <repo> status --porcelain`.
3. Outer change, the whole change this review covers, for the reviewers of the
   fixes and for Step L4:
   - PR mode: the PR's full change, even on an incremental review:
     `git diff $(git merge-base origin/<baseRefName> <base sha>) <base sha> > <run dir>/outer.diff`.
   - Local mode: `<work dir>/diff.patch`.
   - Code mode: `<work dir>/files.txt`, the code under review.
4. Checks: create `git -C <repo> worktree add --detach <run dir>/wt-base <base sha>`
   first (the deriver below reads in it, and item 5 runs the baseline in it).
   In PR mode, without `--no-cache` or `--fresh`, try the list an earlier run of
   this PR saved:
   `python3 -I ~/.claude/skills/change-review/scripts/checks_cache.py load ~/.claude/pr-context/<owner>__<repo>__<number>.checks.json <repo> <base sha> <run dir>/checks.json; echo "exit=$?"`.
   Exit 0 (`reuse`) means the files the list came from are unchanged at the
   base sha: take the checks from `<run dir>/checks.json`, each check running
   its `command`, read no CI definition, and go to item 5. Otherwise launch
   one agent, the checks deriver, so that no CI definition enters the main
   session's context. Launch it as Step L1 item 3 launches a fixer (`Agent`
   tool, no `isolation`, `model: "sonnet"`, named teammate `la-checks`). Its
   prompt carries only: "Read the section `Checks deriver` of
   `~/.claude/skills/change-review/lookahead.md` (`sed -n '/^## Checks deriver$/,$p'`)
   and follow it."; the repository's path, `<run dir>/wt-base` as the place to
   read, and the output file `<run dir>/checks.json`. It is done when that file
   exists and is non-empty. Read it with `jq`, only name, command, scope and
   condition per check. A deriver that never completes leaves every check
   実行できず, with the reason; never fill in a command. An empty `checks`
   array means every check is 実行できず.
5. Baseline: run every check once in `wt-base`. When CI scopes a check to an
   affected area, run it once per distinct area the outer change touches. A fix
   that reaches another area gets that area's baseline in Step L2b.
   - Output goes to `<run dir>/baseline/<check>.<scope>.out`.
   - A check is usable only if it runs to completion here. The failures it
     reports here are the baseline; only failures that are new in Step L2b
     count. Identify each failure the way the tool does (test name, rule and
     file), because paths differ between worktrees.
   - A check that cannot run (missing dependency, service or credential) is
     実行できず: record the error and, for a missing dependency, the setup
     command. Run that setup only with `--allow-setup`.
   - A check that compares against the git index or `HEAD` fails in an
     uncommitted worktree by construction. Replace its comparison with a direct
     comparison of the same files, run the replacement here, and record both
     commands.
   Write `<run dir>/baseline.json`: per check and scope, the command (and the
   command it replaced, if any), its source `path:line`, its condition, the
   scope, the status (usable or 実行できず), the exit code, the output path,
   the baseline failures, and for 実行できず the error and the setup command.
   When item 4 derived the checks, in PR mode without `--no-cache`, save them
   for the next run. First record in `<run dir>/checks.json`, with `jq`, what
   this item changed: for each check whose comparison it replaced, set
   `command` to the command it ran and `replaces` to the CI command it stands
   for. Then run
   `python3 -I ~/.claude/skills/change-review/scripts/checks_cache.py save <run dir>/checks.json <repo> <base sha> ~/.claude/pr-context/<owner>__<repo>__<number>.checks.json`.
6. Combined worktree: `git -C <repo> worktree add --detach <run dir>/wt-fix <base sha>`,
   then its private index:
   `cd <run dir>/wt-fix && GIT_INDEX_FILE=<run dir>/fix.index git read-tree <base sha>`.
7. With `trial:`, or after an unchanged PR (pr-mode.md Step 2), the candidates
   are known now, and none is verified again: the given findings, or the
   cache's fixable open findings that have no 修正の試行 row (pr-mode.md
   Step 2), normalized into the candidate shape of Step L1 with `jq`. Start
   Step L1 for all of them at once.

## Step L1: Start a fixer (main session, per candidate)

Step 4b dispatches each candidate that survives deduplication and the 根拠
gate; dispatch starts its verification and, at the same moment, its fixer.
All candidates of one axis output are started in a single message. A
candidate whose worker's severity is low or nits is the exception: its fixer
starts only when its verification rates it fixable (SKILL.md Step 4b).

1. Record the candidate in `<run dir>/input.json`, a JSON array rewritten with
   every candidate so far: `id`, `location` (`path:line`), `claim` (要旨),
   `impact` (影響シナリオ), `fix` (修正案, or null for 無し), `axes`,
   `severity`, `evidence` (根拠), `source` (`change-review`, or the origin
   of a `trial:` finding, with the commenter for a PR review comment). Only
   `id`, `location` and `claim` are required. Build it with `jq` from
   `<work dir>/candidates.json`, without printing the objects.
2. Create `git -C <repo> worktree add --detach <run dir>/wt-<id> <base sha>`.
3. Launch its fixer with the `Agent` tool, without `isolation`, with
   `model: "sonnet"` (SKILL.md Hard rules), as a named teammate `fix-<id>`
   (append the run id if the name is taken); every relaunch of a fixer uses
   the same model. If Agent
   Teams is unavailable (`CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS` unset) or this
   session is itself a teammate, use plain `Agent` calls and keep each agent's
   id for `SendMessage`. The prompt carries:
   - "Read `~/.claude/skills/change-review/fixer.md` in full. You are the
     fixer for finding <id>. Your worktree is <path>. Run every command as
     `cd <path> && ...`, and never write outside it except under the run
     directory."
   - The candidate's id and the path of `<run dir>/input.json`; the fixer
     reads its candidate there.
   - The base sha, the run directory, the context file path with the
     instruction to read it first, and whether `--allow-setup` was given.
   - The output file `<run dir>/<id>.fix.json`, written with one `Write` call
     as the final action.
4. When Step 5 ends the candidate as REFUTED, UNCONFIRMED, OUT-OF-SCOPE or NITS,
   or rates it at a severity that is not fixable, tell its fixer to stop with
   `SendMessage`, record the candidate in `<run dir>/discarded.json` with the
   verdict or the rating, and ignore whatever its fixer writes.

A fixer is done when its output file exists and is non-empty. Detect it only
that way. Interruptions (a usage limit, for example): resume the fixer with
`SendMessage`, saying that the work is resumed. A fixer that cannot be resumed
is relaunched as a new agent with the same prompt plus that instruction. A
fixer that never completes: its candidate gets status `not-fixed` with the
reason 修正が完了しなかった; never fill in a fix.

## Step L1b: Start the reviewers of the fixes (main session, once)

Step L2 starts this step, before it merges the first fix of the run (a fix
whose fixer reports `fixed`). It does not start with the first fixer: that
fixer's finding may still be refuted, rated nits, or end `not-fixed`, and a
run in which no fix is merged has no use for the reviewers (Step L3). Launch
the nested review's four axis workers, all in a single message, with
`model: "sonnet"` (SKILL.md Hard rules), as named teammates `la-axis1-security`, `la-axis2-consistency`,
`la-axis3-robustness` and `la-axis4-ops` (append the run id if a name is
taken; with plain `Agent` calls, keep their ids). At light depth (pr-mode.md
Step 2b) launch one worker instead, `la-axis-all`, owning every axis. They are
new agents: never the workers of this review, never a fixer. Each prompt
carries:

- "You will review, along the axis below, a set of fixes that will be applied
  on top of <target identifier>. The fixes are not ready yet. Until they are,
  prepare: read the context file <path> first, then <what to read>, as fully
  as your axis needs. Write no findings yet. Write nothing except notes in
  your scratch directory `<run dir>/review/<your name>-scratch/`. Never run
  `rm`, `rmdir`, `unlink`, `git clean` or any other deleting command. Then end
  your turn with the single line `ready`: a message will give you the fixes
  and the rest of your instructions."
- <what to read> follows question 4 of Step L3. On a PR-mode re-review: "the
  whole change under review — <outer change path> — and the files it touches
  under <post-change tree>". On a first review, in local mode and in code
  mode: "the files the first fix touches, listed in <its patch path>, under
  <post-change tree>, with the callers and callees of the lines it changes;
  the message will name the files of the other fixes".
- The axis it owns, or every axis at light depth, quoted from SKILL.md Step 3.

The post-change tree is `<work dir>/tree` in PR mode and code mode, and `repo`
in local mode. Write `<run dir>/warm.json`: per axis number, or `all` at light
depth, the worker's name or id. Step L3 passes this file to the nested review
as `warm:`.

When the run escalates from light to full (SKILL.md Step 4b) after
`la-axis-all` was launched, tell `la-axis-all` to stop with `SendMessage`,
launch the four per-axis reviewers as above, and rewrite `warm.json` per axis
number. When it escalates before this step starts, this step launches the four.

## Step L2: Merge each fix as it is ready (main session, one at a time)

A candidate is ready when its verification ended CONFIRMED or SURVIVES and its
fixer's output file exists. Merge ready candidates one at a time, in the order
they became ready; while a redo runs, hold further merges. Before merging the
first candidate whose fixer reports `fixed`, start Step L1b, once; a run that
never has such a candidate starts no reviewer of the fixes.

1. `not-fixed`: nothing to merge; record it.
2. Try the patch as is:
   `cd <run dir>/wt-fix && git apply --check <patch> > <file> 2>&1; echo "exit=$?"`,
   and when it passes, `git apply <patch>`. Done.
3. Otherwise merge per file. For each path in the patch
   (`git apply --numstat --summary <patch>`; `--summary` marks added, deleted
   and renamed paths):
   - A path that exists at base:
     `git show <base sha>:<path> > <run dir>/merge/<id>/<n>.base`, then
     `git merge-file -p <run dir>/wt-fix/<path> <run dir>/merge/<id>/<n>.base <run dir>/wt-<id>/<path> > <run dir>/merge/<id>/<n>.out; echo "exit=$?"`.
     Exit 0 is a clean merge; a positive exit is the number of conflicts
     (`man git-merge-file`); a negative exit is an error.
   - A path the patch adds: clean when `wt-fix` does not have it yet;
     otherwise a conflict.
   - A path the patch deletes or renames: a conflict, since `git apply`
     already failed.
   When every path is clean, copy each `.out` file over its path in `wt-fix`
   and each added file from `wt-<id>`. Otherwise change nothing in `wt-fix`:
   record a conflict with the paths, the conflict counts, and the candidates
   already merged that touch the same paths.
4. Redo a conflict at once, before the next merge:
   - Snapshot the current state into the private index:
     `cd <run dir>/wt-fix && GIT_INDEX_FILE=<run dir>/fix.index git add -A`.
   - Send the fixer, with `SendMessage`, the Redo instruction of `fixer.md`,
     the path of `wt-fix`, and the conflict record. A fixer that
     cannot be reached is relaunched as a new agent with its Step L1 prompt
     plus the Redo instruction; its patch file shows what it did.
   - Wait for `<run dir>/<id>.redo.json`. `not-fixed` leaves the conflict
     open, with its counterparts.
5. Record each candidate's merge in `<run dir>/merges.json`: the order, how it
   was merged (`apply`, `merge-file` or `redo`), the patch that represents it
   (its own patch, or its redo patch), and any open conflict.

## Step L2b: Run the checks once (main session)

Starts when every axis output is processed, those of the follow-up round (SKILL.md
Step 4b) and of SKILL.md Step 5d included, every candidate is verified, every
surviving candidate is merged, redone, or `not-fixed`, and the baseline of
Step L0 item 5 is complete.

1. Before and after the runs, write
   `git status --porcelain --ignored --untracked-files=all` of `wt-fix` to a
   file; the paths only in the second listing are byproducts. Write them to
   `<run dir>/byproducts.txt`, one path per line.
2. Run every usable check whose condition the merged fixes meet, once, with
   the output in `<run dir>/combined.<check>.<scope>.out`. A scope with no
   baseline gets one first, run in `wt-base`.
3. Compare each check's failures with the baseline by the identity the tool
   reports. Attribute each new failure to the candidates whose patch touches
   the file the tool names; with no file named, it is unattributed.
4. Weakening: list every pre-existing file the fixes modified or deleted
   (`git diff --name-status <base sha>` in `wt-fix`, statuses M, D, R). For
   each that is a test or check definition by the repository's naming
   convention (state the command that shows the convention), show the hunk. A
   deleted test, a removed assertion or a loosened expectation is attributed
   to its candidate as an issue caused by the fix.
5. Write `<run dir>/combined.json`: the merges, the open conflicts with their
   counterparts, each check's result against the baseline, the new failures
   with their candidates, the weakening, and the byproducts path.
6. Write `<run dir>/known.json`, the nested review's `findings:` file: every
   surviving finding of this review, merged or not, and every candidate whose
   verification ended NITS or UNCONFIRMED, with its rating if it has one, in the
   candidate shape. In PR
   mode, add every row of the cache, whatever its status:
   `python3 -I <skill>/scripts/repo_db.py rows <owner>__<repo> --pr <number> --kind finding > <run dir>/cache-rows.jsonl`
   (`<skill>` is `~/.claude/skills/change-review`). Build the file with `jq`,
   without printing the rows. Skip this item when `merges.json` records no
   merged candidate: Step L3 does not run, and nothing else reads the file.
7. Write `<run dir>/fixes.json`, the nested review's `fixes:` file: per merged
   candidate, its `id`, `location`, `claim`, `patch` (from `merges.json`), and
   `evidence`: what this review already established for it — its 根拠, its
   Step 5a command and output path, or its refuter's output file. Build it with
   `jq` from `<work dir>/candidates.json` and `merges.json`. Nothing from the
   notes files goes into it. With no merged candidate the file is `[]`, and
   Step L3 is skipped.

## Step L3: Review the fixes (main session, nested review)

Skip this step when `<run dir>/fixes.json` is `[]`: every surviving candidate
is `not-fixed` or has a conflict left open, or none survived. There is no fix to
review, and questions 1 to 3 below would have nothing to ask. Tell each
reviewer Step L1b launched (the names or ids in `warm.json`; the
file does not exist when Step L1b never started) to stop with `SendMessage`,
write no `review.json`, and go to Step L4.

Otherwise run a nested review: follow SKILL.md from Step 0 to Step 7 again, as
a separate run, with these local-mode fields. Do not invoke the `Skill` tool
for it. Do not pass the notes files, or anything taken from them, to its
workers or refuters.

- `repo:` `<run dir>/wt-fix`
- `base:` the base sha
- `target:` `worktree`
- `exclude:` `<run dir>/byproducts.txt`
- `fixes:` `<run dir>/fixes.json`
- `findings:` `<run dir>/known.json`
- `context:` the context file
- `warm:` `<run dir>/warm.json`
- `workdir:` `<run dir>/review/`
- `name-prefix:` `la`
- `light:` `true` when this run is still at light depth when this step starts
  (pr-mode.md Step 2b, not escalated); omitted otherwise
- `axes:` omitted, so all four canonical axes run
- `output:` `<run dir>/review.json`
- `invoked-by: lookahead`
- `questions:`, verbatim:
  1. "For each entry of the fixes file: does the finding's consequence still
     occur after its fix, through the same path or any other? Name any other
     path concretely."
  2. "What new issue, risk, cost or behaviour change did each fix introduce,
     and who carries it? Trace it to its consequence."
  3. "Do any of the fixes conflict, duplicate each other, or break an
     assumption another one relies on? Tag such an issue with every fix id
     involved. The mechanical result of combining them, with the merges, the
     open conflicts and the check results, is `<run dir>/combined.json`."
  4. On a PR-mode re-review: "Read the whole outer change, <outer change
     path>, in its fixed state under `repo`, not only the fixes, and report
     every issue you observe there, including any the original review missed.
     Leaving one out because it would cost someone more work is a defect of
     the review."
     On a first review, in local mode and in code mode: "Read the files the
     fixes touch in their fixed state under `repo`, with the callers and
     callees of the lines the fixes changed, and report every issue you
     observe in them, including any the original review missed in the change
     it covered, <outer change path>. Read no further than those files.
     Leaving one out because it would cost someone more work is a defect of
     the review."
  5. "Each entry of the fixes file carries the evidence the original review
     already established. Reuse it; look up only what a fix newly relies on."

The nested review verifies its candidates with SKILL.md Steps 4b and 5, as any
review does. It ends by writing the `output:` file; detect it only by its
existing and being non-empty.

## Step L4: Integrate (main session)

1. Per candidate, the verdict from `<run dir>/review.json`, `combined.json`,
   `merges.json` and the fixers' output files; the first matching row wins. A
   review issue "names" a candidate when its `fix_ids` holds the candidate's
   id. A review issue whose verdict is NITS names nothing: it drives no
   verdict, is no 修正するときの注意, and goes to the report's nits section with
   the source 修正のレビュー. One whose verdict is UNCONFIRMED drives no verdict
   either: it goes to 未解決の疑問 with the same source, and, when its `fix_ids`
   or `original_consequence` holds a candidate, also to that candidate's
   修正するときの注意, labelled 未確認.

| State | Verdict | What the report carries |
|---|---|---|
| `not-fixed`, or a conflict left open in Step L2, or a review issue names it together with another candidate | 人に返す | The reason, or both sides of the conflict with the counterpart |
| A review issue has `still_present` equal to its id | 修正案を直す | The path through which the consequence still occurs |
| A review issue names it and `base_holds` is いいえ or 不明, or a new check failure or a weakening is attributed to it | 修正案を直す | The side effect, with its evidence |
| None of the above | 残す | The tested fix as the recommended 修正案, with its patch path |

   An issue with `base_holds` 不明 is treated as a side effect; say that it is
   不明. With Step L3 skipped there is no `review.json`: read it as an empty
   array. Every candidate is then `not-fixed` or has a conflict left open, so
   each is 人に返す by the first row, and item 2 has nothing to examine.
2. Misses of the original review: every review issue that is neither NITS nor
   UNCONFIRMED and whose `fix_ids` is empty, or whose `base_holds` is はい and whose
   `still_present` is null. The nested
   review judged their scope against the fixes, not against this review's
   target, so judge it again yourself against the outer change, ignoring the
   nested `verdict`:
   - PR mode and local mode: in scope when its cited lines fall inside a hunk
     of the outer change, or its cause is a line the outer change added or
     changed.
   - Code mode: in scope when its cause lies in `paths`.
   In scope: run SKILL.md Step 6 on it against this review's findings and the
   dedup context, and report the survivors as new findings with the source
   修正のレビュー. Otherwise: report it under 別作業候補 as `out-of-scope`,
   with the nested refuter's grep command and count.
3. 修正するときの注意: for each candidate, every side effect, conflict and
   interaction issue from item 1. They are reported, not fixed again.
4. Severity stays as Step 5 left it.
5. Write `<run dir>/results.json`: per candidate, its id, verdict, severity,
   status, how it was merged, its patch path, the review issue ids that drove
   the verdict, the still-present paths, the side effects, the conflicts, the
   attributed check failures, and whether the fix was 試行者の案.
6. Write `<run dir>/outlook.json`: the fixes that combined, the open conflicts,
   each check's result on the combined state against the baseline, and every
   issue the review of the fixes left open. This is the forecast of what the
   next review round will raise. With Step L3 skipped, it holds only the open
   conflicts and the `not-fixed` candidates: nothing was combined or reviewed.
7. Complete the report draft (see Waiting): report `outlook.json` in the
   closing section 全修正後の見通し (with Step L3 skipped, only the one line
   that SKILL.md Step 7 gives for it), and every check marked 実行できず in
   実行できなかった確認.
8. In PR mode, add one 修正の試行 row per candidate in Step 9 (pr-mode.md).

## Waiting

The main session spends most of the lookahead waiting for agents. Use that time
for the parts of the final report that no later step changes:

- Once every candidate is verified, write the parts of SKILL.md Step 7's report
  that depend only on this review to `<work dir>/report.draft.txt`: the
  per-axis chapters with each finding's point, evidence, 実害 and
  verification, 別作業候補, nits, 未解決の疑問, and the design-document
  alignment.
- In PR mode, prepare the rows of pr-mode.md Step 9 for the findings of this
  review in `<work dir>/cache-write.json`.
- Step L4 and Step 7 then add the lookahead's results to the draft instead of
  writing the report from the start. Re-read every drafted claim against the
  final results before the report goes out.

## Step L5: Leftovers (main session)

1. Record `git -C <repo> status --porcelain` again and report any difference
   from Step L0. There should be none.
2. List the worktrees with `git -C <repo> worktree list --porcelain`: the ones
   under the run directory, that is `wt-base` and `wt-fix` (both exist only
   once the trigger ran) and every `wt-<id>`, discarded candidates included.
3. For the report's 後片付け section, give the exact command for each, with
   real paths, and do not run it:
   `git -C <repo> worktree remove --force <path>` (force, because the worktrees
   hold uncommitted files and byproducts). Say first what each one holds:
   `wt-base` holds only the baseline's byproducts; `wt-<id>` holds its
   candidate's uncommitted fix, also saved as `<run dir>/<id>.patch`; `wt-fix`
   holds every merged fix and the checks' byproducts. If a reboot or cleanup
   has already removed the run directory, the command is
   `git -C <repo> worktree prune` instead.

## Checks deriver

You list the commands a project runs to build, lint and test, from its CI
definitions. Read nothing outside the worktree your prompt names, change
nothing in it, and never delete or install anything.

1. Read the repository's CI definitions and task-runner files in that
   worktree.
2. List the commands the project itself runs to build, lint and test. Record
   each with the `path:line` it came from, and any condition under which CI
   runs it (for example, only when certain paths change). Scope a command to
   the affected area the way CI scopes it, and say so. Do not invent commands.
   When none can be found, the list is empty.
3. As the final action, write the output file with one `Write` call:
   `{"pathspecs": [<every file and directory you read or searched for checks, relative to the repository root; never empty, even when no check was found>], "checks": [<per check: name, command, source path:line, condition, scope>]}`.
   Then end your turn with the single line `done <output path>` and nothing
   else.

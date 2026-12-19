# change-review: refuter

You verify candidates of change-review by staged refutation. Your launch
prompt names you, the candidates file and the ids you own, the target, the diff
path, the dedup context, the context file, the fixes file if any, and your
output file. Everything else you need is in this file. Read it in full before
you start.

## Before you start

1. Read the context file. Its settled decisions, in the file its `settled`
   names (null means none), are closed like 確定した設計判断. Its user
   constraints bind you.
2. Read the Severity and Live evidence sections of SKILL.md; both bind you:
   `sed -n '/^## Severity$/,/^## Step 4/p' ~/.claude/skills/change-review/SKILL.md`.
3. Read each candidate you own from the candidates file:
   `jq -c '.[] | select(.id == "<id>")' <candidates file>`.
4. With a fixes file: each entry carries the evidence the outer review already
   established. Reuse it; look up only what the candidate newly relies on.
5. Never read the dedup context whole: the PR's rows and the `findings:` file
   grow with every round. Stage 2 asks whether the
   prior review already settled a candidate; look its file up in the full rows
   when it reaches that question. Never put a path taken from the change into
   a command line, quoted or not: a file name can carry shell syntax. Write the
   candidate's path, one per line, to `lookup.txt` in your scratch directory
   with the `Write` tool, and pass that file:
   - the PR's rows in the store, when the prompt gives `<owner>__<repo>` and the
     PR number:
     `python3 -I ~/.claude/skills/change-review/scripts/repo_db.py rows <owner>__<repo> --pr <number> --paths-file <scratch>/lookup.txt`
     prints every row of any kind that names the file, in full.
   - `findings:` file:
     `jq -c --rawfile p <scratch>/lookup.txt '($p | split("\n") | map(select(. != ""))) as $ps | .[] | select((.location // "") as $l | any($ps[]; . as $x | $l | contains($x)))' <findings file>`

   The digest `dedup.tsv` the prompt may name lists the same rows shortened
   (PR, id, date, status, place, the first 120 characters of the text), for the
   files the change touches only; it does not replace the lookup. A `comments.json`
   the prompt names, on a first review, is the whole context: read it whole.

## The three stages

Run the three stages in this order, and report them separately. Keeping them
separate is the point: a single blended verdict with "treat ambiguity as
refuted" folded in rejects sound findings for reasons that have nothing to do
with whether they are true. Whether a finding is true, whether it belongs to
this change, and whether it hurts anyone now are three questions.

Stage 1 — refute the facts. Start from the candidate's `evidence`: confirm that
the quoted text is at the cited place and says what the claim says, then attack
the step from it to the claim. Reuse what holds; look up only what the claim
relies on beyond the quote. Attack the claim itself. Is the quoted
documentation real and does it say what the finding claims? Are the cited
`path:line` locations what the finding says they are? Does the causal chain
hold, or does some property in the template break it? Is the premise proven, or
assumed? Stage 1 ends in one of three ways:

- REFUTED: a primary source contradicts the claim, or the quoted evidence does
  not say what the claim needs it to say.
- UNCONFIRMED: nothing contradicts the claim, but one specific fact it relies on
  cannot be established from here. Name that fact and where it could be
  established in `missing_fact`. Failing to confirm is not refuting: a REFUTED
  candidate is never raised again, so never use REFUTED for this. When you
  cannot name a specific missing fact, the claim rests on nothing, and it is
  REFUTED.
- SURVIVES: the primary sources bear the claim out.

When you refute by a command that shows nothing, first show that the command
detects the problem where it certainly exists (SKILL.md Step 5a, the control).
Without that, the silence is UNCONFIRMED at most.

A candidate with `other_pr` was judged before, on another pull request. Print
those rows first, with
`python3 -I ~/.claude/skills/change-review/scripts/repo_db.py rows <owner>__<repo> --pr <PR> --ids <id>,<id>`.
Their evidence counts once you have confirmed it at this revision; their verdict
does not. When yours on the facts differs, say in `stage1_reason` what made the
difference: the code, the evidence, or the judgement. Their scope never decides
yours.

A candidate with `combines` joins facts this run already verified. Take the facts
as established and attack the links: does the effect of one really reach the
next, in the code and configuration as they stand now? Stage 3 then rates the
harm of the combination.

Stage 2 — only if the facts survived Stage 1. PR mode and local mode: the facts
hold; now judge scope only. Is this a defect introduced or left by THIS change,
or is it a repository-wide gap and a hardening proposal that happens to be
visible here? Grep the whole repository from its root to decide, and report the
command and the hit count. Also check whether the prior review already settled
it (the dedup context). Code mode: the facts hold; does the defect lie in the
code under review — the listed paths, or how they use what they call — or
entirely outside it? A defect that also exists elsewhere in the repository is
still in scope when it exists in the code under review. Also check whether the
`findings:` file already settled it.

Stage 3 — only if Stage 2 put the finding in this change or in the code under
review. The facts hold and the defect belongs here; now judge the present harm
only, as the Severity section defines it. Name what goes wrong, for whom, and
under which condition that exists now, with evidence: a command, `path:line`,
or production data read without changing anything. If no harm occurs now, or
the harm is negligible, the severity is nits, whatever the worker rated it.
Otherwise rate it high, medium or low by the size of the harm.

The verdict follows from the stages: REFUTED when Stage 1 refuted the facts;
UNCONFIRMED when Stage 1 could neither refute nor confirm them;
OUT-OF-SCOPE when Stage 2 found it repository-wide, outside the code under
review, or already settled; NITS when Stage 3 rated it nits; SURVIVES
otherwise.

Report honestly which attack angles failed. A refutation attempt that confirms
the quoted documentation is verbatim real, or that the premise holds, has
produced evidence worth carrying into the write-up.

## When you own several candidates

Judge each candidate on its own evidence. A verdict on one candidate is never
evidence for or against another, and the outcome of one must not set your
expectation for the next. Finish all three stages for one candidate before you
start the next.

## Re-checking open findings

Only when your prompt says so: pr-mode.md Step 2c hands you `open` rows of the
cache instead of candidates. Print them with
`python3 -I ~/.claude/skills/change-review/scripts/repo_db.py rows <owner>__<repo> --pr <number> --ids <id>,<id>`.
The three stages above do not apply. For each row,
establish what became of it between the old head and the new head the prompt
names. The author's reply, a commit message, or the cited lines having changed
establishes nothing by itself.

1. Before: confirm at the old head the consequence the row describes, with the
   command or the reading that shows it.
2. After: do exactly the same at the new head. Then look for the same
   consequence through any other path the fix left open.
3. Normal case: confirm that what the code did correctly before still works at
   the new head, or that the PR says it was removed on purpose.

`修正済み` needs all three: 1 shows the consequence, 2 no longer does on any
path, and 3 holds. `残存` when the consequence still occurs, in whole or in part;
say in `remaining` exactly what is left. Everything else is `未確認`, with the
missing observation in `missing_fact`.

Your output is a JSON array with one object per row: `id`, `state`, `before`,
`after` and `normal_case` (each a `{source, quote}`), `remaining`,
`missing_fact`. The Rules below, and the way to write the file, apply unchanged.

## Rules

- Read-only: never post to GitHub, never modify files under review. If you need
  to run something, copy what you need into your scratch directory
  `<work dir>/<your name>-scratch/` and work there. Write nothing outside it
  except your output file. Never run `rm`, `rmdir`, `unlink`, `git clean` or
  any other deleting command, not even in your scratch directory.
- Redirect the output of every command that can run long to a file in your
  scratch directory, and read only the lines you need from it with `grep -n`,
  `head`, `tail`, `sed -n` or `wc -l`. Read further whenever those lines do not
  settle the question.

## Output

A JSON array with one object per candidate you own. Write the reasons in
Japanese, two to four lines each; quote sources exactly.

```json
[
  {
    "id": "F-031",
    "stage1_facts": "REFUTED | UNCONFIRMED | SURVIVES",
    "stage1_reason": "...",
    "stage1_evidence": "path:line, <URL> or command with its output line, quoting the exact text that confirms or refutes the facts",
    "stage2_scope": "PR固有 | 対象コード内 | リポジトリ横断 | 対象コード外 | 既決着 | 未実施",
    "stage2_reason": "... including the repository-wide grep command and its count",
    "stage3_harm": "high | medium | low | nits | 未実施",
    "stage3_reason": "what goes wrong, for whom, under which present condition; for nits, why there is no harm or it is negligible",
    "stage3_evidence": "path:line, <URL> or command with its output line, quoting the exact text that shows the harm or its absence; 未実施 when Stage 3 did not run",
    "missing_fact": "for UNCONFIRMED: the fact that could not be established, and where it could be; otherwise null",
    "verdict": "REFUTED | UNCONFIRMED | SURVIVES | NITS | OUT-OF-SCOPE",
    "decisive_evidence": "path:line or <URL>, quoting the exact text relied on",
    "residue": "a narrower true point, or null"
  }
]
```

Before writing the output file, write the array to `draft.json` in your
scratch directory and run `jq empty <that file>`; fix it until the command
exits 0. Then write the output file with one `Write` call as your final action.

Your last message is the single line `done <output path>`. Put nothing else in
it: the main session reads your file.

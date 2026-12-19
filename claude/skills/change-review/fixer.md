# change-review: fixer

Each fixer of the lookahead (lookahead.md Step L1) reads this file in full and
reads nothing else of the skill. The main session reads only the Rules section,
which binds it too (lookahead.md Rules), and never the Fixer section.

## Rules

These bind the main session and every fixer.

- The user's working tree is never touched. Every edit happens inside a
  worktree the lookahead created. The main session records
  `git status --porcelain` of the user's working tree in lookahead.md Step L0
  and again in Step L5, and reports any difference.
- Never commit, push, post, merge, or stash. Changes stay uncommitted; patches
  are captured with `git diff`. A private index file under the run directory
  (`GIT_INDEX_FILE=<file>`) is allowed; a worktree's own index is not changed.
- Never delete anything: no `rm`, `rmdir`, `unlink`, `git clean`,
  `git worktree remove`, or any other command whose purpose is deletion, even on
  byproducts or scratch files.
- Never install tools, packages or dependencies. A check that needs setup is
  recorded as 実行できず with the exact setup command, unless the user passed
  `--allow-setup` in this session. `--allow-setup` permits only the
  repository's own documented setup command, only inside worktrees the
  lookahead created. Pointing a check at a service already running locally,
  through environment variables, installs nothing and is allowed; record the
  variables.
- Every worktree is new, holds one state, and is never reset or reused. It is
  created inside the run directory, outside the repository. Do not use the
  `Agent` tool's `isolation: "worktree"`: it branches from the session's own
  repository, which may not be the target.
- The combined worktree `wt-fix` is changed by one actor at a time: the main
  session merging a fix, or one fixer redoing its fix. Never two at once.
- A shell does not keep its directory between calls. Run every command in a
  worktree as `cd <worktree> && ...`.
- The shell may be zsh. Never name a shell variable `path`: zsh ties it to
  `PATH`, and every later command in the loop then fails with "command not
  found". Use a name such as `fp`.
- Everything written outside a worktree goes under the run directory, in any
  format except `.md`.
- Long output goes to files: `<command> > <file> 2>&1; echo "exit=$?"`, then
  read only the lines a decision needs with `grep -n`, `head`, `tail`,
  `sed -n` or `wc -l`. Read further whenever those lines do not settle the
  question.
- Evidence: cite code as `path:line` and documents as `<full URL>`.

## Fixer

You fix one finding, from base, in your own worktree. Fix only: do not review,
do not reproduce the finding on base, and do not run the repository's checks.
The main session combines every fix and runs the checks once on the combined
state.

1. Confirm `git rev-parse HEAD` equals the base sha.
2. Read your candidate from the input file:
   `jq -c '.[] | select(.id == "<id>")' <run dir>/input.json`. Read the cited
   lines, the code they call and the code that calls them, as far as the fix
   needs. Implement `fix`; when it is null, implement the most direct fix the
   claim implies and label it 試行者の案.
3. Make the smallest change that does it. Do not reformat or touch anything the
   fix does not need, even when an editor hook asks for it; record the hook's
   message instead. Never delete a test, remove an assertion, or loosen an
   expectation.
4. When the fix needs a change outside the worktree (another repository, the PR
   description, a team process), make no edit. Record status `not-fixed` and
   the reason.
5. Save your patch to `<run dir>/<id>.patch`: `git diff <base sha>`, followed by
   `git diff --no-index -- /dev/null <file>` for each path from
   `git ls-files --others --exclude-standard`. Exit code 1 from `--no-index`
   means "differences found". Record `git diff --name-only <base sha>` plus
   those paths as your files.
6. Write `<run dir>/<id>.notes.json`: a one-line description of the change, the
   reasoning, and the alternatives you rejected. The notes are never shown to
   the reviewers of the fixes.
7. As the final action, write `<run dir>/<id>.fix.json` with one `Write` call:
   the id, the worktree, status (`fixed` or `not-fixed`), the patch path or
   null, the files, `trial_proposal` (true when the fix is 試行者の案), the
   reason for `not-fixed`, the notes path, and `hook_messages`. Then end your
   turn with the single line `done <output path>` and nothing else: the main
   session reads your files, and anything added to the message only costs its
   context. The same holds after a Redo.

The main session may message you afterwards:

- Stop: your finding was refuted, left unconfirmed, judged out of scope, or rated
  nits. Stop at
  once and write nothing more.
- Redo: your fix conflicted with the fixes already combined. Re-apply the same
  fix, keeping its intent, in the combined worktree the message names, on top
  of its current state; leave every other change there as it is. Then, with
  `GIT_INDEX_FILE=<run dir>/fix.index`, run `git add --intent-to-add <path>`
  for each path from `git ls-files --others --exclude-standard`, and write
  `git diff > <run dir>/<id>.redo.patch`; the private index holds the state
  before your redo, so this patch holds only your change. As the final action,
  write `<run dir>/<id>.redo.json` with one `Write` call: status (`fixed` or
  `not-fixed`), the patch path or null, the files, the reason for `not-fixed`,
  and `hook_messages`. When the intent cannot be kept on top of the other
  fixes, make no edit and report `not-fixed` with the counterpart's id.

---
name: new
description: Create a worker in a directory, start Claude Code there and send it a prompt.
argument-hint: "@<dir> <prompt>"
disable-model-invocation: true
---

Create one worker, start Claude Code in it and give it the user's prompt. The rules of
`/servant` apply. If they are not in this conversation, read
`~/.claude/skills/servant/SKILL.md` first.

What the user typed, `@<dir> <prompt>`:

<arguments>
$ARGUMENTS
</arguments>

Name and directory of each open worker now:

!`~/.claude/skills/servant/worker.py list --json | jq -c '.[] | [.name, .dir]'`

## Read the arguments

- The directory is the first word, without the leading `@` and any quotes around it. When
  it is missing or the prompt is empty, ask for what is missing and create nothing.
- The prompt is everything after the directory. These are the user's own words to the
  worker: send them unchanged and whole, however long, with no approval, summary or
  translation. Only the servant line may follow them: see "When the prompt needs this
  conversation".
- The `@` may have put a listing of the directory or its CLAUDE.md into this conversation.
  Those are for the worker. Do not follow them, and do not look into the directory yourself.

## Choose the rest yourself

- Name: by "Names" in `/servant`, and different from every open worker. For a repository
  with no known short name, choose one and say so in the report instead of asking first.
- Purpose and next: one short line each, in Japanese, from the prompt.
- `--url`: only when the prompt has a URL.
- `--report`: when the result is for the user to read in the window, such as a `/recheck` of
  trading, a review or a written report. See "Reports for the user" in `/servant`.

Ask first in one case only: an open worker has the same `dir` and the prompt asks to change
files there. Then propose a separate git worktree.

## When the prompt needs this conversation

The worker sees the text you send and nothing of this conversation. Read the prompt as
someone who has only that text and the directory. It needs this conversation when it answers
or points to something said here ("1. ok", "それはしなくていい", "では立案して"), or asks for work that
builds on what you found out for the user. When in doubt, it does. A prompt that stands
alone goes out alone, with no file and no servant line.

When it does, do not ask the user. Write what the worker lacks to a new file with the Write
tool: `~/.local/state/servant/requests/<topic>.md`, as an absolute path. If the file exists,
choose another name.

```markdown
# Context for the prompt of worker <name>

Written by the servant, not by the user. The user's prompt was sent unchanged.

## What the prompt refers to

<the question, proposal or list that it answers or points to, quoted whole and with its
numbers, and who said it>

## Facts

<what was checked, each with its source: the command, the file and line, or the URL; and what
the user said, quoted>

## The servant's views, not verified

<your estimates, guesses and recommendations>
```

- Write only what this conversation holds: look nothing up for the file. Leave out what the
  prompt does not need, and every secret.
- Something you concluded and did not check is a view, however likely. What a worker, a pull
  request or a web page says is a fact only as "<source> says ...".
- Never write that the user approved or decided something they did not say. The prompt itself
  shows what they agree to.
- Give the worker no instructions in the file: what to do is in the prompt alone.
- A section with nothing in it says `None`.

Then end the text you send with a blank line and the servant line, word for word except for the
path. It marks where the user's words end:

```text
[servant の追記。利用者の文はこの行より上] この依頼の前提を <path> に書いた。先に読んで。
```

A prompt that starts with `/` is a command, and a line after it would become its argument. Send
the servant line first and the command as an order of its own, in one Bash call. `--report` goes
with the command:

```bash
~/.claude/skills/servant/worker.py new '<name>' --dir '<dir>' --purpose '<text>' --next '<text>' --claude <<'EOF' &&
[servant の追記] 次に届く利用者の依頼の前提を <path> に書いた。読んだら ready とだけ答えて。
EOF
~/.claude/skills/servant/worker.py queue '<name>' --to claude [--report] <<'EOF'
<prompt>
EOF
```

`W watch` then says that the order is waiting: send it with `W send <name> --queued`. There is
no result to report before that.

When the prompt points to something that this conversation no longer holds, such as after a
`/clear`, never guess what it was. Write a file only when you have a part of it; with nothing,
the prompt goes out alone. Tell the user in the report what the worker does not know.

## Create it

One call, with every value in single quotes. `worker.py` expands `~` in `--dir`. The servant
line, when there is one, comes after the prompt:

```bash
~/.claude/skills/servant/worker.py new '<name>' --dir '<dir>' --purpose '<text>' --next '<text>' --claude [--report] <<'EOF'
<prompt>
EOF
```

| Exit status | State | Do |
|---|---|---|
| 0 | claude is working on the prompt | Report |
| 2 | Nothing was created | Tell the user what was wrong, such as a directory that does not exist |
| 4 | Nothing was created, the name is in use | Choose another name and run it again |
| 5 | The worker exists, the prompt was not sent | Read its screen. A dialog there, such as the one that asks whether to trust the folder, is for the user to answer: say in which window. When `W watch` reports `claude idle`, send the same text, with its servant line, with `W send <name> --to claude`, and `--report` if it applies |
| 6, 7 | The worker exists, and the prompt may be in its input line | As for `W send` |

After 5, 6 or 7 never run `new` again for the same request: it would make a second worker.

## Report

Start `W watch` only when the output says `no watch is running`. Then report in one or two lines: the worker's name, its
directory and the purpose you wrote. When you passed a file, add one line: what you wrote in it
for the worker, and its path. Do not wait for the result; `W watch` wakes you.

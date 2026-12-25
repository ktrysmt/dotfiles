---
name: next
description: Give a worker new work in an empty conversation, as soon as it is free.
argument-hint: "%<window number> <prompt>"
disable-model-invocation: true
---

A hook handles this command before you see it: `worker.py next` puts the order into the
worker's queue, and a process without a model sends `/clear` and the order. With it goes a copy of
what was said in this conversation last. You see this text only when something is left to do.

What the user typed: `$ARGUMENTS`

- A `worker.py next:` line is in this conversation, for this command: the order is
  registered. Start `W watch` as in "Watching" of `/servant`, and pass the line on to the
  user in one sentence. Do nothing else for the order: do not send, queue or `/clear`
  anything, and write no file for the worker.
- There is no such line: the hook did not run, and nothing is registered. Tell the user, and
  that `~/.local/state/servant/deliver.log` and `/hooks` are the places to look. Do not do the
  work of the hook yourself.

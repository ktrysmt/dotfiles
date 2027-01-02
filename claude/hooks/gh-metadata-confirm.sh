#!/usr/bin/env bash
# PreToolUse hook: stop the agent from setting issue / PR metadata on its own.
#
# Labels, assignees, reviewers, milestones and projects on a shared tracker are
# signals to other people (for example a "ready to execute" label on a
# command-order issue tells the executor to start). The agent once added such a
# label that nobody asked for. This hook routes every gh call that would set one
# of these fields to a user confirmation prompt, so the agent cannot set them
# silently. Creating or editing the title / body alone is not affected.
#
# Scope (Bash only):
#   gh issue create|edit  and  gh pr create|edit  with a metadata flag
#   gh api calls that write labels / assignees / reviewers or pass labels= / assignees=
#
# Registered in settings.json under hooks.PreToolUse matcher "Bash".

set -uo pipefail

payload="$(cat)"
tool_name="$(printf '%s' "$payload" | jq -r '.tool_name // empty' 2>/dev/null)" || exit 0
[ "$tool_name" = "Bash" ] || exit 0

cmd="$(printf '%s' "$payload" | jq -r '.tool_input.command // empty' 2>/dev/null)"
[ -n "$cmd" ] || exit 0

# Only gh invocations are in scope.
printf '%s' "$cmd" | grep -qE '(^|[|&;([:space:]])gh[[:space:]]' || exit 0

# Look at each gh command by itself. The flags of the commands around it (git commit -m, wc -l,
# mkdir -p) and the text of a title, a body or a heredoc are not its metadata flags.
hit="$(CMD="$cmd" python3 - <<'PY'
import os, re, shlex

cmd = re.sub(r"<<-?\s*(['\"]?)(\w+)\1(.*?)\n.*?^\s*\2\s*$", r"\3", os.environ["CMD"].replace("\\\n", " "), flags=re.S | re.M)
try:
    lexer = shlex.shlex(cmd.replace("\n", " ; "), posix=True, punctuation_chars=";|&()<>")
    lexer.commenters, lexer.whitespace_split = "", True
    words = list(lexer)
except ValueError:
    words = re.split(r"([;|&()\n])|\s+", cmd)  # an unclosed quote: rather ask once too often
commands = [[]]
for w in words:
    if w and re.fullmatch(r"[;|&()\n]+", w):
        commands.append([])
    elif w:
        commands[-1].append(w)

TEXT = {"-t", "--title", "-b", "--body", "-F", "--body-file", "-B", "--base", "-H", "--head", "-T", "--template"}
FLAG = r"--((add-|remove-)?(label|assignee|reviewer|project)|(remove-)?milestone)(=.*)?|-[lampr]\S*"
for c in commands:
    if "gh" not in c:
        continue
    c = c[c.index("gh") + 1:]
    if len(c) > 1 and c[0] in ("issue", "pr") and c[1] in ("create", "new", "edit"):
        if any(re.fullmatch(FLAG, w, re.S) and before not in TEXT for before, w in zip(c, c[1:])):
            print("gh issue/pr create|edit with a label / assignee / reviewer / milestone / project flag")
            break
    if c[:1] == ["api"]:
        fields = [w for before, w in zip(c, c[1:]) if before in ("-f", "-F", "--field", "--raw-field")]
        if any(re.search(r"/(issues|pulls)/[^/\s]+/(labels|assignees|requested_reviewers)", w) for w in c if w not in fields) or any(
                re.match(r"(labels|assignees|reviewers|milestone)(\[\])?=", w) for w in fields):
            print("gh api call that writes labels / assignees / reviewers / milestone")
            break
PY
)"

[ -n "$hit" ] || exit 0

reason="Confirm before setting tracker metadata (${hit}). Labels, assignees, reviewers, milestones and projects signal workflow state to other people; set them only when the user explicitly asked for those exact values in this session. If they did not, cancel and rerun without the metadata flags. Hook: ~/.claude/hooks/gh-metadata-confirm.sh"
jq -cn --arg r "$reason" '{hookSpecificOutput:{hookEventName:"PreToolUse",permissionDecision:"ask",permissionDecisionReason:$r}}'
exit 0

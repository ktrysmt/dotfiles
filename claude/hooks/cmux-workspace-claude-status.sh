#!/bin/bash

# Usage: cmux-workspace-claude-status <action>
#   action: start | thinking | notification | done | reset
#
# Called from Claude Code hooks, next to tmux-window-claude-status.sh, to color
# the cmux workspace that runs Claude by Claude's state, with the same colors:
#   notification (waiting for an answer) = Amber
#   thinking (working)                   = Blue
#   start | done (idle)                  = Green
# The sidebar draws the color as a rail on the workspace row. This overwrites
# a color set on the workspace by hand, and reset clears it.
#
# Supports several Claude sessions per workspace (split panes): each terminal
# surface stores its own state, and the workspace color aggregates them with
# the same priority as the tmux script. A state whose Claude process exited
# without SessionEnd is ignored.
#
# Prints nothing to stdout: UserPromptSubmit adds a hook's stdout to Claude's
# context (https://code.claude.com/docs/en/hooks#exit-code-0).

[ -n "$CMUX_WORKSPACE_ID" ] && [ -n "$CMUX_SURFACE_ID" ] || exit 0

# Skip when running inside session_summarizer subprocess
[ "$CLAUDE_SUMMARIZER_RUNNING" = "1" ] && exit 0

cmux_bin="${CMUX_BUNDLED_CLI_PATH:-$(command -v cmux)}"
[ -n "$cmux_bin" ] && [ -x "$cmux_bin" ] || exit 0

action="$1"
case "$action" in
  start | thinking | notification | done | reset) ;;
  *)
    echo "cmux-workspace-claude-status: unknown action '$action'" >&2
    exit 1
    ;;
esac

# The per-user temp dir from getconf, not $TMPDIR, so every Claude session
# in the workspace reads the same state files.
tmp_root="$(getconf DARWIN_USER_TEMP_DIR 2> /dev/null)"
state_dir="${tmp_root:-/tmp/}cmux-claude-status/${CMUX_WORKSPACE_ID}"
mkdir -p "$state_dir" || exit 0
state_file="${state_dir}/${CMUX_SURFACE_ID}"

# --- 0. Skip if this surface already has the same status ---
current=""
{ read -r current _ < "$state_file"; } 2> /dev/null
[ "$current" = "$action" ] && exit 0

# --- 1. Update per-surface status ---
# CMUX_CLAUDE_PID is the Claude process, exported by cmux's claude wrapper.
printf '%s %s\n' "$action" "${CMUX_CLAUDE_PID:-}" > "$state_file"

# --- 2. Collect statuses of live Claude sessions in the workspace ---
has_thinking=false
has_notification=false
has_active=false

for f in "$state_dir"/*; do
  [ -f "$f" ] || continue
  status="" pid=""
  { read -r status pid < "$f"; } 2> /dev/null
  if [ -n "$pid" ] && ! kill -0 "$pid" 2> /dev/null; then
    continue
  fi
  case "$status" in
    start | done)
      has_active=true
      ;;
    thinking)
      has_thinking=true
      has_active=true
      ;;
    notification)
      has_notification=true
      has_active=true
      ;;
  esac
done

# --- 3. Update workspace color ---
run_workspace_action() {
  local socket_args=()
  [ -n "$CMUX_SOCKET_PATH" ] && socket_args=(--socket "$CMUX_SOCKET_PATH")
  CMUXTERM_CLI_RESPONSE_TIMEOUT_SEC=0.5 "$cmux_bin" "${socket_args[@]}" \
    workspace-action --workspace "$CMUX_WORKSPACE_ID" "$@" > /dev/null 2>&1
}

if [ "$has_active" = true ]; then
  if [ "$has_notification" = true ]; then
    color=Amber
  elif [ "$has_thinking" = true ]; then
    color=Blue
  else
    color=Green
  fi
  run_workspace_action --action set-color --color "$color"
else
  run_workspace_action --action clear-color
fi

exit 0

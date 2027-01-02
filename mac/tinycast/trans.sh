#!/bin/bash

# Required parameters:
# @raycast.schemaVersion 1
# @raycast.title trans
# @raycast.mode fullOutput

# Optional parameters:
# @raycast.icon 🌐
# @raycast.argument1 { "type": "text", "placeholder": "Text to translate" }
# @raycast.packageName trans

# Documentation:
# @raycast.description Translate text between English and Japanese using Claude

# PATHを設定（claudeコマンド用）
export PATH="$HOME/.local/bin:$HOME/.local/share/mise/shims:$PATH"

text="$1"

# ASCII（英語と記号）のみなら日本語へ、それ以外があれば英語へ
# macOS の bash 3.2 は [[:ascii:]] を扱えないため、文字の範囲で判定する
LC_ALL=C
case "$text" in
  *[!\ -~]*) target="English" ;;
  *) target="Japanese" ;;
esac
unset LC_ALL

# 個人設定（CLAUDE.md、hooks、MCP）を読むと訳文に余計な文が混ざるため、読み込まない
prompt="You are a translation engine. Translate the text from the user into ${target}. Output only the translation."
if ! result=$(printf '%s' "$text" | claude -p --model haiku --no-session-persistence \
  --setting-sources "" --tools "" --strict-mcp-config --system-prompt "$prompt" 2>&1); then
  echo "$result" >&2
  exit 1
fi

# クリップボードにコピー
printf '%s' "$result" | pbcopy

# 結果を表示
printf '%s\n\ntarget: %s\n\nCopied to clipboard\n' "$result" "$target"

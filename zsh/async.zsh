# completion
autoload -Uz compinit
if [[ -n ~/.zcompdump(#qN.mh+24) ]]; then
  compinit
  { zcompile ~/.zcompdump } &!
else
  compinit -C
fi
# lazy load
function zmv() {
  unfunction zmv
  autoload -Uz zmv
  zmv "$@"
}

# -----
# alias
# -----
# global
alias -g gm='gca -m "`trans @@`"'
# alias -g ss="fd . -t f ~/.claude/session-summaries | sed 's#^.*session-summaries/##' | fzf | xargs -I{} bat ~/.claude/session-summaries/{}"
alias -g ss="fd . -t f ~/.claude/session-summaries | sed 's#^.*session-summaries/##' | fzf --preview 'bat --style=numbers --color=always ~/.claude/session-summaries/{}' | xargs -I{} bat ~/.claude/session-summaries/{}"

# general
alias history='fc -il 1' # for HIST_STAMPS in oh-my-zsh
alias ghl='cd $(ghq list -p | peco)'
alias rg='rg -S'
alias rgn='rg -S --hidden --no-heading'
alias l="eza -lha"
alias ll="ls -lha"
alias lt="eza -lhTa --ignore-glob '.git|node_modules'"
alias ltt="eza -Ta --ignore-glob '.git|node_modules'"
alias tsync="tmux set-window-option synchronize-panes"
tm() { tmux new-session -A -s "${1:-0}"; }
alias bat="bat -p"
alias batn="bat --number"
alias batd="bat -l diff"
alias f='fzf --preview "bat --color=always --style=header,grid --line-range :100 {}"'
alias cdg='cd $(git rev-parse --show-toplevel)'

# git
alias g="git"
alias gf="git fetch --prune"
alias glog="git log"
alias gd="git diff"
alias gdd="git diff | delta"
alias gdc="git diff --cached"
alias gds="git diff --stat"
alias gdt="GIT_EXTERNAL_DIFF=difft git diff"
alias gp="git push"
alias gpf="git push --force-with-lease"
alias gl="git pull"
alias gs="git status"
alias gss="git status -s"
alias ga="git add"
alias gc="git commit"
alias gca="git commit -a"
alias gcam="git commit -a -m"
alias gco="git checkout"
alias gcm="git checkout master"
alias gcn="git checkout main"
alias ggpush="git push origin"
alias ggpull="git pull origin"
alias gdw="git diff --color-words"
alias gdww="git diff --word-diff-regex=$'[^\x80-\xbf][\x80-\xbf]*' --word-diff=color"
alias glogg='git log --graph --name-status --pretty=format:"%C(red)%h %C(green)%an %Creset%s %C(yellow)%d%Creset"'
alias glogo='git log --oneline --pretty=format:"%C(red)%h %C(green)%an %Creset%s %C(yellow)%d%Creset"'
alias grebase='git rebase -i $(git log --date=short --pretty="format:%C(yellow)%h %C(green)%cd %C(blue)%ae %C(red)%d %C(reset)%s" |fzy| cut -d" " -f1)'
alias gb="git branch"
alias gbc="~/dotfiles/bin/git-checkout-remote-branch"
alias gw="git worktree"

gd0() {
  git diff -U0 "$@"
}
compdef gd0=git-diff

alias delta='delta --syntax-theme zenburn'

# claude
alias cl='claude'
alias clc='claude -c'


# k8s
alias k="kubectl"
alias kg="kubectl get"
alias kgp="kubectl get pods"
alias ka="kubectl apply -f"
alias kd="kubectl describe"
alias krm="kubectl delete"
alias klo="kubectl logs -f"
alias kex="kubectl exec -i -t"
alias kns="kubens"
alias kctx="kubectx"
# other
alias py="/usr/local/bin/python3.9"
alias vi="nvim"
alias vim="nvim"
alias vimf='nvim $(fzf)'
alias vimdiff='nvim -d'

alias nvim12='NVIM_APPNAME=nvim-012 mise x neovim@0.12 -- nvim'

alias typora='open -a typora'
alias rs='evcxr'
alias glow="glow -t -l"
alias csvlens="csvlens -S"

# memd
alias mm="memd"

mml() { local f=/tmp/index.html; memd --html "$@" > "$f" && open "$f"; }
mmh() {
  local f=/tmp/index.html
  memd --html "$@" > "$f" || return 1
  printf '<script>const b=new Blob(['"'"'setInterval(()=>fetch("/__hb",{method:"POST"}),2e3)'"'"'],{type:"text/javascript"});new Worker(URL.createObjectURL(b))</script>' >> "$f"
  local pf=$(mktemp)
  ~/dotfiles/bin/serve-until-close 0 /tmp/ "$pf" &
  local pid=$!
  while [ ! -s "$pf" ]; do sleep 0.05; done
  open "http://localhost:$(cat "$pf")"
  rm -f "$pf"
  trap "kill $pid 2>/dev/null; trap - INT" INT
  wait $pid
}
pmm() { printf '```mermaid\n%s\n```\n' "$(pbpaste)" | memd; }

# devcontainer
dc() {
  local dir="${1:-.}"
  dir="${dir:a}"
  local rel="${PWD#$dir}"
  rel="${rel#/}"
  docker pull "$(jq -r .image ~/dotfiles/.devcontainer/devcontainer.json)" || return
  local up_output
  up_output=$(devcontainer up --config ~/dotfiles/.devcontainer/devcontainer.json --remove-existing-container=true --workspace-folder "$dir") || return
  local cid
  cid=$(printf '%s\n' "$up_output" | grep 'containerId' | jq -r '.containerId')
  [[ -z "$cid" || "$cid" == "null" ]] && { echo "dcu: failed to get container ID"; return 1; }
  devcontainer exec --config ~/dotfiles/.devcontainer/devcontainer.json --workspace-folder "$dir" env TMUX="$TMUX" TMUX_PANE="$TMUX_PANE" bash -c "cd '$rel' && exec bash"
  docker stop "$cid" && docker rm "$cid"
}
alias -g dcls='docker ps --filter "label=devcontainer.local_folder" --format "table {{.Names}}\t{{.ID}}\t{{.Status}}\t{{.Label \"devcontainer.local_folder\"}}"'
alias -g dcrm='docker ps --filter "label=devcontainer.local_folder" --format "table {{.Names}}\t{{.ID}}\t{{.Status}}\t{{.Label \"devcontainer.local_folder\"}}" | fzf | cut -d " " -f1 | xargs docker stop | xargs docker rm'

# python
alias va="source .venv/bin/activate"
alias vd="deactivate"

# ---------
# bindkey
# ---------
bindkey -M menuselect 'h' vi-backward-char
bindkey -M menuselect 'j' vi-down-line-or-history
bindkey -M menuselect 'k' vi-up-line-or-history
bindkey -M menuselect 'l' vi-forward-char
function insert_and_execute_gss_fzf() {
  emulate -L zsh
  LBUFFER+="\$(gss | fzf | awk '{print \$2}')"
}
zle -N insert_and_execute_gss_fzf
bindkey '^v' insert_and_execute_gss_fzf
# # expand global alias with space
function expand-alias() {
    emulate -L zsh
    local word="${LBUFFER##* }"
    # global alias の場合のみ展開
    if (( ${+galiases[$word]} )); then
        zle _expand_alias
        local placeholder='@@'
        local pos=${BUFFER[(i)$placeholder]}
        if (( pos <= $#BUFFER )); then
            BUFFER="${BUFFER[1,pos-1]}${BUFFER[pos+$#placeholder,-1]}"
            CURSOR=$((pos - 1))
        fi
    fi
    zle self-insert
}
zle -N expand-alias
bindkey -M main ' ' expand-alias

# -----
# env
# -----
# zsh
export EDITOR='nvim'
export HIST_STAMPS="yyyy/mm/dd"
export MANPAGER="sh -c 'col -bx | bat -l man -p'"
# go
export GOPATH=$HOME/go
export GOBIN="$HOME/go/bin" # avoid to call "mise reshim" w/ mise use -g go
# k8s/docker
export DOCKER_BUILDKIT=1
export KREW_NO_UPGRADE_CHECK=1
# PATH
path=(
  "$GOPATH/bin"
  /usr/local/opt/llvm/bin
  /usr/local/go/bin
  "$HOME/.cargo/bin"
  "${KREW_ROOT:-$HOME/.krew}/bin"
  $path
)

# ----------------
# lazy completion
# ----------------
_lazy_load_completion() {
  local cmd=$1; shift
  if (( $+commands[$cmd] )); then
    eval "function $cmd() {
      unfunction $cmd
      source <($*)
      $cmd \"\$@\"
    }"
  fi
}
_lazy_load_completion kubectl kubectl completion zsh
_lazy_load_completion helm helm completion zsh
_lazy_load_completion eksctl eksctl completion zsh
_lazy_load_completion kind kind completion zsh
_lazy_load_completion gh gh completion -s zsh
_lazy_load_completion pnpm pnpm completion zsh
unset -f _lazy_load_completion

# Cache tac command (tail -r on BSD, tac on GNU)
if (( $+commands[tac] )); then
  ZSH_TAC_CMD=(tac)
else
  ZSH_TAC_CMD=(tail -r)
fi


# -----------
# custom fzf: peco
# -----------
# bat -l=sh --color=always .snippet| fzf --ansi で代替できる
function peco-select-snippet() {
  emulate -L zsh
  BUFFER=$(cat ~/.snippet | peco)
  CURSOR=$#BUFFER
  zle -Rc
  zle reset-prompt
}
zle -N peco-select-snippet
function chpwd() {
  emulate -L zsh
  powered_cd_add_log
  _tmux_auto_rename
}

# -----------
# custom fzf: powered_cd
# -----------
function powered_cd_add_log() {
  emulate -L zsh
  local log_file="$HOME/.powered_cd.log"
  local temp_file="${log_file}.tmp"
  local current_pwd="$PWD"

  [[ -f "$log_file" ]] || touch "$log_file"

  {
    grep -Fvx "$current_pwd" "$log_file" 2>/dev/null | head -n 9999
    echo "$current_pwd"
  } > "$temp_file"

mv "$temp_file" "$log_file"
}
# OLD powered_cd_add_log
# function powered_cd_add_log() {
#   emulate -L zsh
#   local log_file="$HOME/.powered_cd.log"
#   local temp_file="${log_file}.tmp"
#   local current_pwd="$PWD"
#   typeset -i i=0
#
#   # Create log file if it doesn't exist
#   [[ -f "$log_file" ]] || touch "$log_file"
#
#   {
#     while IFS= read -r line; do
#       (( i++ ))
#       # Skip if we've hit 10000 lines or this is a duplicate
#       if (( i >= 10000 )) || [[ "$line" == "$current_pwd" ]]; then
#         continue
#       fi
#       echo "$line"
#     done < "$log_file"
#     echo "$current_pwd"
#   } > "$temp_file"
#
#   mv "$temp_file" "$log_file"
# }
function powered_cd() {
  emulate -L zsh
  local log_file="$HOME/.powered_cd.log"
  [[ -f "$log_file" ]] || : >| "$log_file"

  if [[ $# -eq 0 ]]; then
    local dir
    dir=$("${ZSH_TAC_CMD[@]}" "$log_file" | fzf)
    if [[ -z "$dir" ]]; then
      return 1
    elif [[ -d "$dir" ]]; then
      builtin cd -- "$dir"
    else
      # remove stale entry using builtin read loop
      local tmp="${log_file}.tmp"
      : >| "$tmp"
      local line
      while IFS= read -r line; do
        [[ "$line" == "$dir" ]] || print -r -- "$line" >> "$tmp"
      done < "$log_file"
      mv -f -- "$tmp" "$log_file"
      print -r -- "powerd_cd: deleted old path: ${dir}"
    fi
  elif [[ $# -eq 1 ]]; then
    builtin cd -- "$1"
  else
    print -r -- "powered_cd: too many arguments"
  fi
}
_powered_cd() {
  _files -/
}
alias c="powered_cd"

# -------
# private
# -------
if [[ -e ~/.zshrc.private ]]; then
  source ~/.zshrc.private
fi

# -----------
# tmux window auto-rename
# -----------
# Rename window to basename of $PWD on cd / shell init.
# Skips when: (1) @manual-rename is set, (2) Claude status is active,
# (3) this pane is not the active pane of the window.
function _tmux_auto_rename() {
  [[ -n "$TMUX" && -n "$TMUX_PANE" ]] || return

  local info
  info=$(tmux display-message -t "$TMUX_PANE" -p '#{pane_active}|#{window_id}')
  local is_active="${info%%|*}"
  local window="${info#*|}"
  [[ "$is_active" == "1" ]] || return

  # manual rename flag
  local manual
  manual=$(tmux show-options -wv -t "$window" @manual-rename 2>/dev/null)
  [[ "$manual" == "1" ]] && return

  # Claude status active (saved-window-name exists while Claude owns the title)
  local saved
  saved=$(tmux show-options -wv -t "$window" @saved-window-name 2>/dev/null)
  [[ -n "$saved" ]] && return

  tmux rename-window -t "$window" "$(basename "$PWD")"
}

# One-shot: rename window on first prompt (new window / shell startup)
typeset -g _tmux_initial_rename_done=0
function _tmux_initial_rename() {
  if (( _tmux_initial_rename_done == 0 )) && [[ -n "$TMUX" ]]; then
    _tmux_initial_rename_done=1
    _tmux_auto_rename
  fi
}
autoload -Uz add-zsh-hook
add-zsh-hook precmd _tmux_initial_rename

# fzf
eval "$(fzf --zsh)"

# --------
# AI tools
# --------
function trans() {
  local text="${*:-$(cat)}"
  local target result prompt

  # ASCII（英語と記号）のみなら日本語へ、マルチバイトがあれば英語へ
  # zshネイティブでASCII判定（0x00-0x7F以外があるか）
  if [[ "$text" == *[^$'\x00'-$'\x7f']* ]]; then
    target="English"
  else
    target="Japanese"
  fi

  prompt="Translate to ${target}. Output ONLY the translation, nothing else:"
  result=$(printf '%s' "$text" | claude -p --model haiku --no-session-persistence "$prompt" 2>&1)
  printf '%s' "$result" | pbcopy
  printf '%s\n' "$result"
}

function howto() {
  local backend="claude"
  while [[ "$1" == -* ]]; do
    case "$1" in
      -c|--codex)  backend="codex";  shift ;;
      -g|--gemini) backend="gemini"; shift ;;
      --claude)    backend="claude"; shift ;;
      --) shift; break ;;
      *) break ;;
    esac
  done

  local text="${*:-$(cat)}"
  local result
  local prompt="Output ONLY a single shell one-liner for ${OSTYPE} (${SHELL##*/}) that accomplishes the task. No explanations, no markdown, no code fences, no comments, no trailing newline. Just the raw command. Task:"

  case "$backend" in
    claude)
      result=$(printf '%s' "$text" | claude -p --model sonnet --no-session-persistence "$prompt" 2>&1)
      ;;
    codex)
      result=$(codex exec --model gpt-5-mini --color never "${prompt} ${text}" 2>&1)
      ;;
    gemini)
      result=$(printf '%s' "$text" | gemini -m gemini-2.5-flash -p "$prompt" 2>&1)
      ;;
  esac

  printf '%s' "$result" | pbcopy
  printf '%s\n' "$result"
}

# --------------
# git worktree
# --------------
# gwa <pr-number>
# Create a throwaway worktree tmp-<pr-number> alongside sibling worktrees, cd in,
# check out the PR with `gh pr checkout`, then `uv sync --frozen`.
# Works for both bare-repo and normal-repo worktree layouts.
function gwa() {
  emulate -L zsh
  local num="$1"
  if [[ -z "$num" || "$num" != <-> ]]; then
    echo "usage: gwa <pr-number>" >&2
    return 1
  fi

  # Resolve the directory under which worktrees live.
  local common parent
  common="$(git rev-parse --git-common-dir 2>/dev/null)" || {
    echo "gwa: not a git repository" >&2
    return 1
  }
  if [[ "$(git rev-parse --is-bare-repository 2>/dev/null)" == "true" ]]; then
    parent="${common:a}"                       # bare repo: worktrees sit under the bare dir
  else
    parent="$PWD"                              # normal repo: create under the current directory
  fi

  # Create a detached worktree; `gh pr checkout` sets the PR branch afterwards.
  local wt="$parent/tmp-$num"
  git worktree add --detach "$wt" || return 1

  cd "$wt" || return 1
  gh pr checkout "$num" || return 1
  if [[ -e uv.lock ]]; then
    uv sync --frozen && source .venv/bin/activate
  fi
}
# gwflush [-n|--dry-run]
# Sweep the throwaway worktrees created by `gwa`. A worktree is removed only when
# GitHub reports its pull request as MERGED or CLOSED; anything else is skipped or
# reported, never deleted. Requires an authenticated `gh`: when the PR state cannot
# be fetched the worktree is left alone. Uses `git worktree remove` / `git branch -d`
# only -- never `rm -rf`, never `git branch -D`.
function gwflush() {
  emulate -L zsh

  local dry_run=false arg
  for arg in "$@"; do
    case "$arg" in
      -n|--dry-run) dry_run=true ;;
      -h|--help)    print -r -- "usage: gwflush [-n|--dry-run]"; return 0 ;;
      *)            print -r -- "gwflush: unknown argument: $arg" >&2
                    print -r -- "usage: gwflush [-n|--dry-run]" >&2
                    return 1 ;;
    esac
  done

  git rev-parse --git-common-dir >/dev/null 2>&1 || {
    print -r -- "gwflush: not a git repository" >&2
    return 1
  }

  local JQ='[.state,(.number|tostring),.url,.headRefName]|@tsv'

  # --- collect every worktree (process substitution: no subshell, counters survive)
  local -a records
  local line wtpath wtbranch wtflags
  wtpath="" wtbranch="" wtflags=""
  while IFS= read -r line; do
    case "$line" in
      "worktree "*) wtpath="${line#worktree }" ;;
      "branch "*)   wtbranch="${line#branch refs/heads/}" ;;
      detached)     wtflags+="detached," ;;
      bare)         wtflags+="bare," ;;
      locked*)      wtflags+="locked," ;;
      prunable*)    wtflags+="prunable," ;;
      "")           [[ -n "$wtpath" ]] && records+=("${wtpath}"$'\t'"${wtbranch}"$'\t'"${wtflags}")
                    wtpath="" wtbranch="" wtflags="" ;;
    esac
  done < <(git worktree list --porcelain)
  [[ -n "$wtpath" ]] && records+=("${wtpath}"$'\t'"${wtbranch}"$'\t'"${wtflags}")

  (( ${#records} )) || { print -r -- "gwflush: worktree が見つからない"; return 0 }

  # git always lists the main (or bare) worktree first: never a deletion target.
  local main_wt="${${records[1]}%%$'\t'*}"
  local here="${PWD:A}"

  local -i deleted=0 skipped=0 warned=0 idx=0 stash_hit=0
  local rec wt branch flags name last pr_raw cand pr_state pr_num pr_url ahead upstream stash_msg
  local -a fields

  for rec in "${records[@]}"; do
    (( idx++ ))
    fields=("${(@ps:\t:)rec}")
    wt="${fields[1]}"; branch="${fields[2]}"; flags="${fields[3]}"
    name="${wt:t}"

    (( idx == 1 )) && continue
    [[ "$flags" == *bare* ]] && continue
    [[ "${wt:A}" == "${main_wt:A}" ]] && continue

    if [[ "$flags" == *prunable* ]]; then
      printf '%-7s %-26s %s\n' WARN "$name" "作業ディレクトリが消えている (最後に git worktree prune で回収)"
      (( warned++ )); continue
    fi

    # guard 4: never touch the worktree the shell is standing in
    if [[ "$here" == "${wt:A}" || "$here" == "${wt:A}"/* ]]; then
      printf '%-7s %-26s %s\n' SKIP "$name" "現在このworktree内にいる"
      (( skipped++ )); continue
    fi

    last="$(git -C "$wt" log -1 --format=%cs 2>/dev/null)"

    # guard 5: detached HEAD has no branch to reason about -- warn only
    if [[ "$flags" == *detached* || -z "$branch" ]]; then
      printf '%-7s %-26s %s\n' WARN "$name" "detached HEAD のため判定不能 (最終コミット ${last:-不明})"
      (( warned++ )); continue
    fi

    if [[ "$flags" == *locked* ]]; then
      printf '%-7s %-26s %s\n' SKIP "$name" "worktree が locked"
      (( skipped++ )); continue
    fi

    # --- PR state is the sole deletion criterion ---------------------------
    # The branch is the ground truth. `cd -q` keeps chpwd hooks quiet; gh needs the
    # worktree as cwd because it resolves the repository from the working directory.
    pr_raw="$(cd -q -- "$wt" 2>/dev/null && gh pr view "$branch" --json state,number,url,headRefName --jq "$JQ" 2>/dev/null)"

    # Merged PRs usually have their head branch deleted upstream, so the lookup above
    # fails. Fall back to the PR number encoded in the `gwa` directory name, and accept
    # it only when the PR's head branch is exactly the branch checked out here.
    if [[ -z "$pr_raw" && "$name" == tmp-<-> ]]; then
      cand="$(cd -q -- "$wt" 2>/dev/null && gh pr view "${name#tmp-}" --json state,number,url,headRefName --jq "$JQ" 2>/dev/null)"
      [[ -n "$cand" && "${cand##*$'\t'}" == "$branch" ]] && pr_raw="$cand"
    fi

    if [[ -z "$pr_raw" ]]; then
      local note=""
      [[ -n "$(git -C "$wt" status --porcelain 2>/dev/null)" ]] && note=" / 未コミットの変更あり"
      printf '%-7s %-26s %s\n' WARN "$name" "PRが引けない: ${branch} (最終コミット ${last:-不明}${note}) 手動確認が必要"
      (( warned++ )); continue
    fi

    fields=("${(@ps:\t:)pr_raw}")
    pr_state="${fields[1]}"; pr_num="${fields[2]}"; pr_url="${fields[3]}"

    if [[ "$pr_state" != "MERGED" && "$pr_state" != "CLOSED" ]]; then
      printf '%-7s %-26s %s\n' SKIP "$name" "PR #${pr_num} は ${pr_state} (${pr_url})"
      (( skipped++ )); continue
    fi

    # --- safety guards, applied only to deletion candidates ----------------
    # guard 1: uncommitted changes
    if [[ -n "$(git -C "$wt" status --porcelain 2>/dev/null)" ]]; then
      printf '%-7s %-26s %s\n' SKIP "$name" "PR #${pr_num} は ${pr_state} だが未コミットの変更あり"
      (( skipped++ )); continue
    fi

    # guard 3: stash entries left on this worktree's branch.
    # refs/stash lives in the *common* git dir, so `git -C "$wt" stash list` returns the
    # identical repo-wide list for every worktree. Testing it unfiltered would skip every
    # candidate as soon as a single unrelated stash existed anywhere in the repository,
    # and would blame the wrong worktree for it. Attribute each entry with the branch
    # recorded in its reflog subject ("WIP on <branch>:" / "On <branch>:") instead.
    stash_hit=0
    for stash_msg in ${(f)"$(git -C "$wt" stash list --format='%gs' 2>/dev/null)"}; do
      if [[ "$stash_msg" == "WIP on ${branch}:"* || "$stash_msg" == "On ${branch}:"* ]]; then
        stash_hit=1; break
      fi
    done
    if (( stash_hit )); then
      printf '%-7s %-26s %s\n' SKIP "$name" "PR #${pr_num} は ${pr_state} だが ${branch} の stash が残っている"
      (( skipped++ )); continue
    fi

    # guard 2: unpushed commits (an unresolvable upstream counts as unknown -> skip).
    # `git rev-parse` echoes the literal "@{upstream}" back on stdout and exits non-zero
    # when the upstream is configured but its remote-tracking ref is gone -- the usual
    # state after a merged branch is deleted upstream and `git fetch --prune` runs. Test
    # the exit status, not the emptiness of stdout, or that case silently falls through
    # to the "解決できない" branch below and reports "@{upstream}" as the upstream name.
    upstream="$(git -C "$wt" rev-parse --abbrev-ref --symbolic-full-name '@{upstream}' 2>/dev/null)" || upstream=""
    if [[ -z "$upstream" ]]; then
      printf '%-7s %-26s %s\n' SKIP "$name" "PR #${pr_num} は ${pr_state} だが upstream なし (push未確認)"
      (( skipped++ )); continue
    fi
    ahead="$(git -C "$wt" rev-list --count "${upstream}..HEAD" 2>/dev/null)"
    if [[ -z "$ahead" ]]; then
      printf '%-7s %-26s %s\n' SKIP "$name" "PR #${pr_num} は ${pr_state} だが upstream ${upstream} を解決できない"
      (( skipped++ )); continue
    fi
    if (( ahead > 0 )); then
      printf '%-7s %-26s %s\n' SKIP "$name" "PR #${pr_num} は ${pr_state} だが未pushのコミット ${ahead} 件"
      (( skipped++ )); continue
    fi

    # --- delete ------------------------------------------------------------
    if $dry_run; then
      printf '%-7s %-26s %s\n' DELETE "$name" "(dry-run) PR #${pr_num} ${pr_state} / ${branch} -> ${wt}"
      (( deleted++ )); continue
    fi

    if ! git worktree remove -- "$wt"; then
      printf '%-7s %-26s %s\n' WARN "$name" "git worktree remove に失敗したため残置"
      (( warned++ )); continue
    fi
    if git branch -d -- "$branch" >/dev/null 2>&1; then
      printf '%-7s %-26s %s\n' DELETE "$name" "PR #${pr_num} ${pr_state} / worktree とブランチ ${branch} を削除"
    else
      printf '%-7s %-26s %s\n' DELETE "$name" "PR #${pr_num} ${pr_state} / worktree のみ削除 (ブランチ ${branch} は -d で消せず残置)"
    fi
    (( deleted++ ))
  done

  # once, at the end -- and never in dry-run, which must stay read-only
  $dry_run || git worktree prune

  print -r -- ""
  if $dry_run; then
    print -r -- "削除予定 ${deleted} 本 / スキップ ${skipped} 本 / 警告 ${warned} 本 (dry-run のため実際には削除していない)"
  else
    print -r -- "削除 ${deleted} 本 / スキップ ${skipped} 本 / 警告 ${warned} 本"
  fi
}


# ------
# sheldon wrapper: clear cache on lock/add/remove
# ------
sheldon() {
  command sheldon "$@"
  local ret=$?
  case "$1" in
    lock|add|remove) rm -f "${XDG_CACHE_HOME:-$HOME/.cache}/sheldon.zsh" ;;
  esac
  return $ret
}

# ------
# mise wrapper: pass gh's token only to mise itself (anonymous GitHub API is 60 req/h)
# ------
mise() {
  if [[ -z "${MISE_GITHUB_TOKEN:-}${GITHUB_TOKEN:-}" ]] && (( $+commands[gh] )); then
    MISE_GITHUB_TOKEN="$(command gh auth token 2>/dev/null)" command mise "$@"
  else
    command mise "$@"
  fi
}

# ------
# Record the last command of a worker pane for claude/skills/servant/worker.py:
# @servant-last = "<start time> <command without whitespace> <exit status>".
# Costs one tmux call per command in the other panes.
# ------
zmodload zsh/datetime
typeset -g _servant_cmd=
function _servant_preexec() {
  _servant_cmd="$EPOCHSECONDS ${${1//[[:space:]]/}[1,500]}"
}
function _servant_precmd() {
  local ret=$? cmd="$_servant_cmd"
  [[ -n "$cmd" && -n "$TMUX_PANE" ]] || return
  _servant_cmd=
  [[ -n "$(tmux show-options -pqv -t "$TMUX_PANE" @servant-id 2>/dev/null)" ]] || return
  tmux set-option -p -t "$TMUX_PANE" @servant-last "$cmd $ret"
}
add-zsh-hook preexec _servant_preexec
add-zsh-hook precmd _servant_precmd

# ------
# servant: the Claude Code session I talk to, which owns the tmux windows it creates
# (claude/skills/servant). Runs in the current pane; a second call jumps to the
# session that is already running. --model reaches only this session, not the claude
# in the other windows: https://code.claude.com/docs/en/model-config
# servant [--model <model>]
# servant list [--all]
# ------
function servant() {
  emulate -L zsh
  local dir="$HOME/.local/state/servant"
  local skill="$HOME/.claude/skills/servant"
  local usage="usage: servant [--model <model>] | servant list [--all]"
  local -a model
  case "${1:-start}" in
    start|--model)
      if [[ "$1" == --model ]]; then
        [[ $# -eq 2 && -n "$2" ]] || { print -r -- "$usage" >&2; return 1; }
        model=(--model "$2")
      fi
      [[ -n "$TMUX" && -n "$TMUX_PANE" ]] || { print -r -- "servant: run it inside tmux" >&2; return 1; }
      # The session files are the only place that maps a session to its tmux pane.
      local pid pane f
      for f in "$HOME"/.claude/sessions/*.json(N); do
        jq -r 'select(.kind == "interactive" and .name == "servant" and .tmux != null) | "\(.pid) \(.tmux | split(".") | last)"' "$f" 2>/dev/null
      done | while read -r pid pane; do
        kill -0 "$pid" 2>/dev/null || continue
        if (( $#model )); then
          print -r -- "servant: already running in $pane, --model not applied: /exit it first, or run /model there and press s" >&2
          return 1
        fi
        print -r -- "servant: already running in $pane"
        tmux switch-client -t "$pane"
        return
      done
      mkdir -p -- "$dir" || return 1
      tmux set-option -w -t "$TMUX_PANE" @manual-rename 1 \; rename-window -t "$TMUX_PANE" SERVANT
      ( builtin cd -q -- "$dir" && claude "${model[@]}" --name servant --settings "$skill/settings.json" "/servant" )
      ;;
    list)
      "$skill/worker.py" "$@"
      ;;
    *)
      print -r -- "$usage" >&2
      return 1
      ;;
  esac
}


# --------
# os type
# --------
if [[ "$OSTYPE" == "linux-gnu" ]]; then # ubuntu(common)
  # common linux
  alias rm="trash"
  if [[ "$USERNAME" == "vagrant" ]]; then # vagrant
    alias vagrant="vagrant.exe"
  fi
  if [[ -n "$WSL_DISTRO_NAME" ]]; then # WSL2
    function open() { wslview "$@"; }
    alias sshon='sudo systemctl start ssh'
    alias sshoff='sudo systemctl stop ssh'
    alias sshst='systemctl is-active ssh'
    alias pbcopy='clip.exe'
    alias pbpaste='powershell.exe Get-Clipboard'
  fi
elif [[ "$OSTYPE" == "darwin"* ]]; then
  #
elif [[ "$OSTYPE" == "cygwin" ]]; then
  #
elif [[ "$OSTYPE" == "msys" ]]; then
  #
elif [[ "$OSTYPE" == "win32" ]]; then
  #
elif [[ "$OSTYPE" == "freebsd"* ]]; then
  #
else
  # Unknown.
fi

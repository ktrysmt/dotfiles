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

# -----------
# cmux sidebar: directory and branch status rows
# -----------
# sidebar.compactAgentStatus (mac/cmux.json) hides cmux's own branch/directory
# line, but keeps status rows set under a non-agent key. Show the basename of
# $PWD as the "dir" row and the git branch as the "branch" row below it, one
# per line because a branch name can be long. Outside a git repository the
# branch row is cleared. Runs on every prompt, so a checkout is picked up too,
# and calls cmux only for a row whose text changed. The keys are per
# workspace, so with split panes the pane whose text changed last wins.
# Priority 11 and 10 keep the two rows together above cmux's program_status (2).
# The initial newline never equals a real value, so the first prompt always
# sets both rows.
typeset -g _cmux_dir_status_last=$'\n' _cmux_branch_status_last=$'\n'
function _cmux_dir_status() {
  emulate -L zsh
  [[ -n "$CMUX_WORKSPACE_ID" ]] && (( $+commands[cmux] )) || return
  local dir="${${(D)PWD}:t}" branch
  branch=$(command git symbolic-ref --quiet --short HEAD 2>/dev/null) \
    || branch=$(command git rev-parse --short HEAD 2>/dev/null)
  if [[ "$dir" != "$_cmux_dir_status_last" ]]; then
    _cmux_dir_status_last="$dir"
    command cmux set-status dir "$dir" --icon folder --priority 11 \
      --workspace "$CMUX_WORKSPACE_ID" &>/dev/null &!
  fi
  if [[ "$branch" != "$_cmux_branch_status_last" ]]; then
    _cmux_branch_status_last="$branch"
    if [[ -n "$branch" ]]; then
      command cmux set-status branch "$branch" --icon arrow.triangle.branch --priority 10 \
        --workspace "$CMUX_WORKSPACE_ID" &>/dev/null &!
    else
      command cmux clear-status branch \
        --workspace "$CMUX_WORKSPACE_ID" &>/dev/null &!
    fi
  fi
}
add-zsh-hook precmd _cmux_dir_status
_cmux_dir_status

# -----------
# cmux tab title: git change state, branch and short hash
# -----------
# Port of the tmux pane-border-format (bin/tmux-pane-border). At the prompt the
# terminal title reads "<state> <branch> [<short hash>]", where state is
# x = conflicts, ? = untracked files, * = unstaged changes, + = staged changes
# only, o = clean. In a linked worktree the branch reads
# "<main worktree branch>|<branch>"; a detached HEAD shows no branch.
# Outside a work tree the title is the directory name.
# The title leaves the directory out inside a work tree: cmux 0.65.2 caps a pane
# tab at 220pt (Bonsplit TabBarMetrics.tabMaxWidth, not configurable) and cuts
# the tail of a longer title, and the sidebar "dir" row already shows it.
# cmux shows the title on the pane's tab and as the workspace name in the
# sidebar. mac/ghostty.conf turns Ghostty's own title hook off (no-title), so
# preexec takes over its other half: a running command shows its command line.
# git runs in a background process, so the prompt never waits for it. Its
# result is written only while zle waits at the prompt, and preexec drops a
# result that has not arrived, so a slow git status never overwrites the title
# of a running command. Until it arrives, the prompt shows the last title
# computed for the same directory.
typeset -g _cmux_title_fd=0 _cmux_title_pwd='' _cmux_title_text=''
function _cmux_title_emit() {
  print -rn -- $'\e]2;'"${1//[[:cntrl:]]}"$'\a' >/dev/tty
}
function _cmux_title_git() {
  emulate -L zsh
  # ${PWD:t} is empty at /, so fall back to "/".
  local title="${${${(D)PWD}:t}:-/}" raw line head branch main hash state=o
  local -a info
  local -i conflict=0 untracked=0 unstaged=0 staged=0
  raw=$(command git --no-optional-locks status --porcelain=v2 --branch \
    --ignore-submodules=dirty 2>/dev/null) || { print -r -- "$title"; return }
  # https://git-scm.com/docs/git-status#_porcelain_format_version_2
  for line in "${(@f)raw}"; do
    case "$line" in
      ('# branch.head '*) head="${line#'# branch.head '}" ;;
      ('u '*) conflict=1 ;;
      ('? '*) untracked=1 ;;
      ([12]' '*)
        [[ "${line[3]}" != . ]] && staged=1
        [[ "${line[4]}" != . ]] && unstaged=1
        ;;
    esac
  done
  # Lines: git dir, common git dir, short hash (absent before the first commit).
  info=("${(@f)$(command git rev-parse --path-format=absolute \
    --git-dir --git-common-dir --short HEAD 2>/dev/null)}")
  hash="${info[3]}"
  if [[ "$head" != '(detached)' ]]; then
    branch="$head"
    if [[ "${info[1]}" != "${info[2]}" ]]; then
      main=$(command git --git-dir="${info[2]}" symbolic-ref --quiet --short HEAD 2>/dev/null) \
        && branch="${main}|${branch}"
    fi
  fi
  if (( conflict )); then state=x
  elif (( untracked )); then state='?'
  elif (( unstaged )); then state='*'
  elif (( staged )); then state=+
  fi
  title="$state"
  [[ -n "$branch" ]] && title+=" ${branch}"
  [[ -n "$hash" ]] && title+=" [${hash}]"
  print -r -- "$title"
}
function _cmux_title_cancel() {
  (( _cmux_title_fd )) || return 0
  zle -F "$_cmux_title_fd" 2>/dev/null
  exec {_cmux_title_fd}<&-
  _cmux_title_fd=0
}
function _cmux_title_ready() {
  emulate -L zsh
  local title
  IFS= read -r -u "$1" title
  _cmux_title_cancel
  [[ -n "$title" && "$title" != "$_cmux_title_text" ]] || return 0
  _cmux_title_text="$title"
  _cmux_title_emit "$title"
}
function _cmux_title_precmd() {
  emulate -L zsh
  _cmux_title_cancel
  if [[ "$PWD" != "$_cmux_title_pwd" ]]; then
    _cmux_title_pwd="$PWD"
    _cmux_title_text="${${${(D)PWD}:t}:-/}"
  fi
  _cmux_title_emit "$_cmux_title_text"
  exec {_cmux_title_fd}< <(_cmux_title_git)
  zle -F "$_cmux_title_fd" _cmux_title_ready
}
function _cmux_title_preexec() {
  emulate -L zsh
  _cmux_title_cancel
  _cmux_title_emit "$1"
}
if [[ -n "$CMUX_WORKSPACE_ID" ]]; then
  add-zsh-hook precmd _cmux_title_precmd
  add-zsh-hook preexec _cmux_title_preexec
  _cmux_title_precmd
fi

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
# servant: a pass over my Jira issues every 20 minutes in a Claude Code background
# session (claude/skills/servant). The session re-runs /servant by itself.
# It runs in dontAsk mode, not the bypassPermissions default of my settings, and
# its settings.json hooks in guard.py, which blocks every tool call a pass does
# not need: the session reads text other people wrote, with my credentials.
# stop (and restart) also ends servant.py commands left running in the background.
# servant [start|restart|status|open|stop]
# ------
function servant() {
  emulate -L zsh
  local dir="$HOME/.local/state/servant"
  local settings="$HOME/.claude/skills/servant/settings.json"
  local live id
  # A stopped session can stay listed as "working"; only a live one has a pid.
  live=$(claude agents --json 2>/dev/null \
    | jq -r '.[] | select(.kind == "background" and .name == "servant" and .pid != null and .state != "stopped" and .state != "failed") | .id')
  case "${1:-start}" in
    start)
      if [[ -n "$live" ]]; then
        print -r -- "servant: already running (${(j: :)${(f)live}}). Use 'servant restart' to start over."
        return 0
      fi
      mkdir -p -- "$dir" || return 1
      ( builtin cd -q -- "$dir" && claude --bg --name servant --model sonnet --effort low \
          --permission-mode dontAsk --settings "$settings" "/servant" )
      ;;
    restart)
      servant stop
      servant start
      ;;
    status)
      claude agents --json --all 2>/dev/null \
        | jq -r '.[] | select(.kind == "background" and .name == "servant") | [.id, .state, (.status // "-")] | @tsv'
      [[ -f "$dir/lock.json" ]] && jq -r '"last pass: \(.state) since \(.since)"' "$dir/lock.json"
      # Written by the session's StopFailure hook (servant.py halted); the next pass clears it.
      [[ -f "$dir/halt.json" ]] && jq -r 'select(.active) | "halted: \(.error) since \(.since)"
        + (if .resets_at != "" then ", limit resets \(.resets_at)" else "" end)
        + ", resumes on the next scheduled pass"
        + (if .message != "" then "\n  \(.message)" else "" end)' "$dir/halt.json"
      [[ -f "$dir/canvas.html" ]] && print -r -- "canvas: $dir/canvas.html"
      ;;
    open)
      [[ -f "$dir/canvas.html" ]] || { print -r -- "servant: no canvas yet: $dir/canvas.html" >&2; return 1; }
      open "$dir/canvas.html"
      ;;
    stop)
      if [[ -n "$live" ]]; then
        for id in ${(f)live}; do claude stop "$id"; done
      else
        print -r -- "servant: not running"
      fi
      "$HOME/.claude/skills/servant/servant.py" drain
      ;;
    *)
      print -r -- "usage: servant [start|restart|status|open|stop]" >&2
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

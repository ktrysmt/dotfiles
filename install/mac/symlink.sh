#!/usr/bin/env bash
# macOS specific symlinks (idempotent)

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "${SCRIPT_DIR}/../lib.sh"

log_info "Setting up macOS specific symlinks..."

# tmux config
link_file "${DOTFILES_DIR}/.tmux.conf.osx" ~/.tmux.conf

# gitconfig (copy, not symlink - may need local modifications)
[[ ! -e ~/.gitconfig ]] && copy_file "${DOTFILES_DIR}/.gitconfig_macos" ~/.gitconfig

# Karabiner
ensure_dir ~/.config/karabiner/assets/complex_modifications
link_file "${DOTFILES_DIR}/mac/karabiner-complex.json" ~/.config/karabiner/assets/complex_modifications/karabiner-complex.json

# WezTerm
link_file "${DOTFILES_DIR}/mac/wezterm.lua" ~/.config/wezterm/wezterm.lua

# Ghostty
link_file "${DOTFILES_DIR}/mac/ghostty.conf" ~/.config/ghostty/config

# LinearMouse
link_file "${DOTFILES_DIR}/mac/linearmouse/linearmouse.json" "${HOME}/.config/linearmouse/linearmouse.json"

# Rectangle
link_file "${DOTFILES_DIR}/mac/RectangleConfig.json" "${HOME}/Library/Application Support/Rectangle/RectangleConfig.json"

# Tinycast (rewritten by the app through the link; turn on Settings > Backup > Settings File and choose Import)
link_file "${DOTFILES_DIR}/mac/tinycast/settings.json" "${HOME}/.config/tinycast/settings.json"

log_success "macOS symlinks complete"

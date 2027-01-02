---
entity: macos-apps
category: environments
sources:
  - path: /Users/dew/dotfiles/mac/karabiner-complex.json
    source_type: primary
    sha256: fe1e135dcd352b022af82ec43a9f58a762f6e1b3d92c80135b3387f2b0416478
    ingested: 2026-04-06
  - path: /Users/dew/dotfiles/mac/karabiner-complex-naginata.json
    source_type: primary
    sha256: 9b2c700091e73cb3e9cab42ff68dfa0393911082670ba506b9843c8aca4a7108
    ingested: 2026-04-06
  - path: /Users/dew/dotfiles/mac/RectangleConfig.json
    source_type: primary
    sha256: 2e8a39cb30d4b9ba16832a684f4c49d476b7a215514dc50f5cb3b1bd926b0448
    ingested: 2026-04-06
  - path: /Users/dew/dotfiles/mac/com.googlecode.iterm2.plist
    source_type: primary
    sha256: aae7b847f39a6cd71f363d90491f7e2d7907c134c96b6acb803edd53eaa8946e
    ingested: 2026-04-06
  - path: /Users/dew/dotfiles/mac/customized.itermkeymap
    source_type: primary
    sha256: 06bf4d5567e2b6a39ada9f2fa454e358e0810f1fc8ab718cbeb79553389840e8
    ingested: 2026-04-06
  - path: /Users/dew/dotfiles/mac/google_imekey_map.txt
    source_type: secondary
    sha256: 3f50fc3902654f7b6394628588063af374d0b437b834651235154597787ad0b4
    ingested: 2026-04-06
  - path: /Users/dew/dotfiles/mac/linearmouse/linearmouse.json
    source_type: primary
    sha256: a632bc4ff6734fded0aa1040e3c6864345ede135c11034fe75e56a878d87b351
    ingested: 2026-04-06
  - path: /Users/dew/dotfiles/mac/macgesture.txt
    source_type: secondary
    sha256: 8b33ebaeff692c40cf3d3b64ad9c8fd5916859c7efdb989a80b3e0b7de6e4898
    ingested: 2026-04-18
  - path: /Users/dew/dotfiles/mac/tinycast/browser-debug.sh
    source_type: secondary
    sha256: 5a898b427647aa2509dc4c882ac64ea72e70b38f8f0d7ad7bc25d733af280853
    ingested: 2027-01-03
  - path: /Users/dew/dotfiles/mac/tinycast/trans.sh
    source_type: secondary
    sha256: 1eb503f386c463d322fe946da7aa810d2c0fe9fcd747c807dc524f304e5d1f8f
    ingested: 2027-01-03
  - path: /Users/dew/dotfiles/mac/wezterm.lua
    source_type: primary
    sha256: 5cc97b2b651ded8c9fc581b7b331d25d9907c5bba7b4cd2419ed3523531f5bc6
    ingested: 2026-04-18
  - path: /Users/dew/dotfiles/mac/readme.md
    source_type: secondary
    sha256: 072da01d51165c46d1eba38bda2c7fc607029b3e2e29206fb88deb7f39a06ac5
    ingested: 2026-04-06
  - path: /Users/dew/dotfiles/mac/linearmouse/README.md
    source_type: secondary
    sha256: 301a58e18dbb34d35e3d5241d0d0b3cf4e3a21bb759b26cf4fbbdfa397a8f0e3
    ingested: 2026-04-06
  - path: /Users/dew/dotfiles/mac/tinycast/README.md
    source_type: secondary
    sha256: e6e7399e204113279aa6abee4f1ba7ce0e1dc7508c7ccac5db8fd8f2649d03c5
    ingested: 2027-01-03
related:
  - homebrew
  - tmux-config
  - chrome-extensions
  - windows-apps
created: 2026-04-06
updated: 2027-01-03
---

# macOS Application Configs

## Overview
macOS-specific application configurations. Karabiner-Elements for keyboard remapping (kana->Enter, eisu->Backspace, Apple keyboard cmd/opt swap, Naginata IME integration). Rectangle for window tiling. iTerm2 as terminal emulator with custom keymaps and Japanese input. LinearMouse for disabling mouse acceleration. Tinycast as launcher with custom commands (browser-debug, translation). WezTerm as GPU-accelerated terminal with Lua config. MacGesture for trackpad gestures.

## Key Facts
- Karabiner: kana->Enter, eisu->Backspace, Apple cmd/opt swap; Naginata IME rules
- Rectangle: window snapping/tiling with custom gap size and autoProp
- iTerm2: plist config, custom itermkeymap, Google IME key map
- LinearMouse: disable mouse acceleration; config at ~/.config/linearmouse/linearmouse.json
- Tinycast: launcher; settings at mac/tinycast/settings.json (linked from ~/.config/tinycast/settings.json), custom command scripts (browser-debug.sh, trans.sh) in mac/tinycast/
- WezTerm: GPU-accelerated terminal; Lua configuration at mac/wezterm.lua; font PleckJP @16pt, freetype Light/Normal, WebGpu front-end, color scheme Ayu Mirage, background #08090c, scrollback 99999, use_ime=true, macos_forward_to_ime_modifier_mask=SHIFT|CTRL; keys Alt+v (Paste), Ctrl+Shift+f (ToggleFullScreen), Shift+Enter -> META+Enter [source: wezterm.lua, primary, 2026-04-18]
- MacGesture: trackpad gesture recognition config (plist)

## Relations
- [[homebrew]] -- macOS casks installed via Brewfile.mac
- [[tmux-config]] -- macOS-specific tmux variant (.tmux.conf.osx)
- [[chrome-extensions]] -- Browser extensions used alongside macOS apps
- [[windows-apps]] -- Counterpart platform configs

## Source Files
| Date | File | Type |
|---|---|---|
| 2026-04-06 | mac/karabiner-complex.json | primary |
| 2026-04-06 | mac/karabiner-complex-naginata.json | primary |
| 2026-04-06 | mac/RectangleConfig.json | primary |
| 2026-04-06 | mac/com.googlecode.iterm2.plist | primary |
| 2026-04-06 | mac/customized.itermkeymap | primary |
| 2026-04-06 | mac/google_imekey_map.txt | secondary |
| 2026-04-06 | mac/linearmouse/linearmouse.json | primary |
| 2026-04-18 | mac/macgesture.txt | secondary |
| 2027-01-03 | mac/tinycast/browser-debug.sh | secondary |
| 2027-01-03 | mac/tinycast/trans.sh | secondary |
| 2026-04-18 | mac/wezterm.lua | primary |
| 2026-04-06 | mac/readme.md | secondary |
| 2026-04-06 | mac/linearmouse/README.md | secondary |
| 2027-01-03 | mac/tinycast/README.md | secondary |

## Changelog
- 2026-04-06: Initial creation from 14 macOS application config files
- 2026-04-06: Updated macgesture.txt sha256 (SULastCheckTime and other app state changes)
- 2026-04-18: wezterm.lua details captured (font PleckJP, Ayu Mirage, WebGpu, key bindings); macgesture.txt sha refreshed (plist state update)
- 2027-01-03: launcher moved from Raycast to Tinycast; scripts moved from the raycast folder to mac/tinycast

# Dafny と dafny-gutter.nvim

記録日: 2026-12-15

Dafny は Homebrew の 4.11.0 が入っていて、Neovim で行ごとの検証状態が sign column に出ます。後でやる作業は、Dafny の入れ方を Homebrew から mise に切り替えることだけです。Homebrew の dafny は、2027-11-10 に無効になる予定です。

## 今の状態

| 対象 | 状態 |
|---|---|
| Dafny | Homebrew の 4.11.0（`Brewfile.mac` の `brew "dafny"`） |
| LSP の設定 | `nvim/lua/plugins/nvim-lspconfig.lua:188-192` |
| プラグインの設定 | `nvim/lua/plugins/ft.dafny-gutter.lua` |
| プラグインの fork | <https://github.com/ktrysmt/dafny-gutter.nvim>（手元の clone は `~/project/src/github.com/ktrysmt/dafny-gutter.nvim`） |
| dotfiles の commit | `51a8e43`（記録日の時点で push していない） |

fork では、次の不具合を PR #1 で直し、main に取り込みました。上流の `tttendo14/dafny-gutter.nvim` には送りません。

- README の lazy.nvim の例が、存在しないリポジトリを指していた。
- Dafny のバッファーをどのウィンドウにも出していない間も、アニメーションの再描画が続いていた。
- `:DafnyGutterEnable` を実行しても、次の通知が届くまで sign が戻らなかった。
- 開いていないファイルの通知が届くたびに、空のバッファーが増えていた。

Dafny 4.11.0 が古い version の通知を後から送ることは、ありませんでした。2 つのファイルを 75 秒ずつ編集し続け、届いた 278 件の通知で確かめました。

## mise に切り替える理由

dotfiles の CLI ツールは、すでに mise で管理しています。mise が取り込む GitHub の配布物は .NET を同梱しているため、Homebrew の `dotnet@8` が要らなくなります。

| 入れ方 | 別に必要な物 | 2026-12-15 の確認結果 |
|---|---|---|
| mise（GitHub の配布物） | なし | `mise install --dry-run` で 4.11.0 を認識した。実際のインストールは未確認 |
| GitHub の zip を手で展開 | なし | Homebrew と .NET を PATH から外しても、検証が成功した |
| `dotnet tool install --global dafny` | .NET と Z3 4.12.1 | 未確認（公式の手順による） |

GitHub の 4.11.0 が同梱する .NET 8 も、2026-11-10 にサポートが終わっています。Dafny の開発版は <https://github.com/dafny-lang/dafny/pull/6696> で .NET 10 に移りました。.NET 10 を使う正式版は、記録日の時点では出ていません。

## mise への切り替え手順

### 1. mise の設定に Dafny を足す

対象: `mise/mac.toml`。Mac だけで使う mise の設定で、`~/.config/mise/config.local.toml` から symlink で参照されています。`[tools]` の末尾に次の 1 行を足します。

```toml
"github:dafny-lang/dafny" = "latest"
```

### 2. mise で Dafny を入れる

実行場所: 手元の terminal です。

```sh
mise install github:dafny-lang/dafny
```

新しい terminal を開いて、mise 版が先に見つかることを確かめます。

```sh
whence -a dafny
dafny --version
```

期待値: `whence` の 1 行目は `/Users/dew/.local/share/mise/shims/dafny`、2 行目は `/opt/homebrew/bin/dafny` です。`dafny --version` は `4.11.0+fcb2042d6d043a2634f0854338c08feeaaaf4ae2` か、4.11.0 より新しい版を出します。Homebrew 版の出力は `4.11.0` だけなので、`+` の有無で見分けられます。

### 3. mise 版で検証と Neovim の表示を確かめる

実行場所: 手順 2 で開いた新しい terminal です。検証が通るメソッド `Abs` と、事後条件を満たさないメソッド `Bad` を持つ見本を作ります。

```sh
DIR="$(mktemp -d)"
cat > "$DIR/sample.dfy" <<'EOF'
method Abs(x: int) returns (y: int)
  ensures y >= 0
{
  if x < 0 { y := -x; } else { y := x; }
}

method Bad(x: int) returns (y: int)
  ensures y > 0
{
  y := x;
}
EOF
dafny verify "$DIR/sample.dfy"; echo "exit=$?"
nvim "$DIR/sample.dfy"
```

期待値: `dafny verify` は `1 verified, 1 error` と `exit=4` を出します。Neovim では、`Abs` の行に緑の印、`Bad` の行に赤の印が出ます。`Bad` の `y := x;` を `y := 1;` に直して保存すると、`Bad` の行の印も緑になります。

### 4. Homebrew の Dafny を消す

実行場所: 手元の terminal です。

```sh
brew uninstall dafny
brew list --versions dafny dotnet@8 icu4c@79
whence -a dafny
```

期待値: `brew list` は何も出しません。`dotnet@8` と `icu4c@79` は Dafny だけが使っているため、`brew uninstall` が一緒に消します。どちらかが残っていたら、`brew autoremove` で消します。`whence` は mise の shims の 1 行だけを出します。

続けて、dotfiles の次の 2 か所を直します。

- `Brewfile.mac` の `brew "dafny"` の行を消します。
- `nvim/lua/plugins/nvim-lspconfig.lua:188` のコメントを `-- dafny: installed by mise (mise/mac.toml), not by mason` に直します。

### 5. dotfiles に commit する

実行場所: 手元の terminal です。

```sh
git -C ~/dotfiles add mise/mac.toml Brewfile.mac nvim/lua/plugins/nvim-lspconfig.lua
git -C ~/dotfiles diff --cached --stat
git -C ~/dotfiles commit -m "mise: install dafny from GitHub releases instead of Homebrew"
```

期待値: `diff --cached --stat` は 3 ファイルの変更を出します。

## 切り戻し

承認者は、この Mac を使う ktrysmt です。どの時点でも、失うデータはありません。

### 手順 4 の `brew uninstall` より前

手順 1 で `mise/mac.toml` に足した行を消し、次を実行します。Homebrew 版が再び使われます。

```sh
mise uninstall --all github:dafny-lang/dafny
```

### 手順 4 の `brew uninstall` より後

Homebrew 版を入れ直してから、mise 版を消します。`mise/mac.toml` に足した行も消します。

```sh
brew install dafny
mise uninstall --all github:dafny-lang/dafny
```

手順 5 の commit も済んでいる場合は、その commit を `git revert` で戻します。2027-11-10 より後は `brew install dafny` が使えなくなるため、Homebrew 版には戻せません。

## 使い方

メソッドが満たすべき条件を `ensures` に書くと、その条件が常に成り立つかを Dafny が実行前に証明します。

| 操作 | コマンド |
|---|---|
| 証明だけを行う | `dafny verify hello.dfy` |
| 証明してから実行する | `dafny run hello.dfy` |
| Python に変換して実行する | `dafny run --target py hello.dfy` |
| 書式を確かめる | `dafny format --check hello.dfy` |

mise 版に切り替えると、`dafny run hello.dfy` は失敗します。既定の変換先の C# が `dotnet` を必要とし、GitHub の配布物には `dotnet` コマンドがないためです。`--target py` を付ければ、mise 版でも .NET なしで実行できます。

Neovim では `.dfy` ファイルを開くと、検証が自動で始まります。

- 緑の `●` は証明できた行、赤の `●` は証明できない行を示します。
- 黄色の `~` は検証中の行、`?` は検証を省いた行を示します。
- `┃` は、直前の印と同じ状態が続くことを示します。
- `gn` と `gp` で次と前のエラーに移り、`I` でエラーの全文を開きます。
- `:DafnyGutterDisable` で印を消し、`:DafnyGutterEnable` で戻します。
- `:Lazy update dafny-gutter.nvim` で、fork の main の最新を取り込みます。

LSP の設定に付けた `--notify-line-verification-status` は、印に使う通知を Dafny に送らせるオプションです。Dafny のヘルプには `experimental, API will change` と書かれています。Dafny を更新して印が出なくなったら、このオプションの変更を最初に疑います。

## 参照

- Dafny の導入手順: <https://github.com/dafny-lang/dafny/blob/master/docs/Installation.md>
- Dafny 4.11.0 の配布物: <https://github.com/dafny-lang/dafny/releases/tag/v4.11.0>
- fork の修正: <https://github.com/ktrysmt/dafny-gutter.nvim/pull/1>
- Homebrew の dafny: <https://formulae.brew.sh/formula/dafny>
- .NET のサポート期限: <https://builds.dotnet.microsoft.com/dotnet/release-metadata/releases-index.json>

# servant の設計

この文書は、servant の方針を記録します。実装済みなのは、「導入の順序」の手順 1 から手順 5 までです。専用コマンドは `worker.py`、servant への指示は `SKILL.md`、起動は `zsh/async.zsh` の `servant` 関数にあります。

Jira を 20 分ごとに巡回していた旧版は廃止しました。`servant.py` と `guard.py` は旧版のファイルで、今はどこからも使いません。Jira との連携は、旧版を引き継がずに新しく設計します。

## 目的

利用者は servant という 1 つの Claude Code セッションと会話します。servant は、ワーカーに作業を割り当て、進み具合を見て、結果を利用者に報告します。利用者は、必要なときにワーカーの window を開いて直接操作できます。

## 用語

| 語 | 意味 |
|---|---|
| servant | 利用者が会話する Claude Code セッション |
| ワーカー | servant が管理する tmux の window。servant が作ったものと、利用者が作った後で servant に任せたものがある。中では zsh、または zsh から起動した `claude` が動く |
| 手動の window | 利用者が作り、servant に任せていない window |
| 台帳 | ワーカーの記録を持つ sqlite のファイル |

## 管理の範囲

servant が管理するのは、servant が作った window と、利用者が名指しで任せた window だけです。

- servant は手動の window に文字を送りません。改名、終了、台帳への記録、状態の監視もしません。
- 目印のない pane は、すべて利用者のものとして扱います。ワーカーを利用者が分割して増やした pane も、利用者のものです。

### 手動の window を任せる

利用者が window を名指しすると、servant は `worker.py adopt` で目印を付け、台帳に載せます。中で動いている `claude` や zsh は止まりません。

- servant の判断では追加しません。追加を提案することもしません。管理の対象が知らないうちに増えることを防ぐためです。
- 名前は変えません。同じ名前の window が複数あるときや、window に pane が複数あるときは、利用者に pane を選んでもらいます。
- 台帳の `origin` に、servant が作った window なら `servant`、利用者が作った window なら `user` と残します。許可の範囲は、どちらのワーカーでも同じです。

### ワーカーを利用者に返す

利用者が「自分でやる」と言うと、servant は `worker.py release` で目印を外します。window は開いたまま残り、その後は手動の window として扱います。台帳の記録は、終了した作業として残ります。

## 構成

```mermaid
flowchart TB
  user["利用者"]
  servant["servant<br>Claude Code セッション"]
  cli["専用コマンド<br>送信と台帳の更新"]
  db[("台帳<br>sqlite")]
  worker["ワーカー<br>servant が管理する window"]
  watch["監視スクリプト<br>LLM を使わない"]
  manual["手動の window<br>管理の対象外"]

  user -->|会話| servant
  servant --> cli
  cli --> db
  cli -->|send-keys| worker
  worker -->|状態| watch
  watch -->|変化があれば起こす| servant
  user -.->|必要なときに直接操作| worker
  user --> manual
  manual -.->|利用者が名指しで任せる| worker

  classDef person fill:#4a5568,stroke:#718096,color:#e2e8f0
  classDef core fill:#3d5a6c,stroke:#5f7f92,color:#e2e8f0
  classDef store fill:#5a5240,stroke:#7d7359,color:#e2e8f0
  classDef out fill:#3f3f46,stroke:#63636b,color:#d4d4d8
  class user person
  class servant,cli,watch,worker core
  class db store
  class manual out
```

## ワーカーの置き場所

servant は、利用者が普段使う tmux セッション `0` にワーカーを作ります。利用者が tab を切り替えるだけで、いつでもワーカーの画面を見られるようにするためです。

- 新しい window は背後に作り、利用者が見ている window を切り替えません。
- tab の名前の前に `+` を表示し、手動の window と見分けられるようにします。`+` は `.tmux.conf.osx` の `window-status-format` が付ける表示で、window の名前には含みません。

## ワーカーの識別と名前

servant はワーカーごとに `w12` のような ID を振ります。ID は、台帳と、pane の user option `@servant-id` に書きます。`@servant-id` のある pane だけがワーカーです。

window の番号と名前は、送り先を探す手段に使いません。`.tmux.conf.osx` の `renumber-windows on` により、window を閉じると番号が変わるためです。

window の名前は、利用者が読むために付けます。

| 作業の種類 | 形 | 例 |
|---|---|---|
| PR や Issue がある作業 | `番号/略称` | `1773/etf` |
| 番号のない作業 | 短い話題名 | `cfn-guard` |

- 長さは半角 12 文字、全角 6 文字までを目安にします。
- servant は名前と一緒に `@manual-rename` を設定します。設定しないと、`zsh/async.zsh` の `_tmux_auto_rename` が、`cd` のたびに名前をディレクトリ名へ変えます。
- 利用者がワーカーの名前を変えたら、servant は台帳の名前を合わせます。
- 状態は名前に入れません。`claude/hooks/tmux-window-claude-status.sh` が tab の色で示します。

tmux-resurrect は user option を保存しません。`bin/tmux-resurrect-manual-rename` が `@servant-id` を保存し、復元します。目印を戻すのは、次の条件をすべて満たす pane だけです。

- 保存したときとは別の tmux サーバーにある。同じサーバーでは、window の番号がずれていることがあるためです。
- 現在のディレクトリが、保存したときと同じである。
- 同じ ID の pane がほかにない。

目印を戻さなかった window は、手動の window として扱います。

## 台帳

台帳は `~/.local/state/servant/servant.db` に置きます。書き込むのは専用コマンドだけです。専用コマンドを使うのは、servant、監視スクリプト、利用者が打つ `servant list` だけです。

| 記録すること | 例 |
|---|---|
| ワーカーの ID、名前、ディレクトリ | `w12`、`1773/etf` |
| 目的と関連 URL | レビューの対象の PR |
| Claude Code の session ID | 再開に使う |
| servant が送った内容と時刻 | 指示文、コマンド |
| 利用者の判断 | 許可した操作とその範囲 |
| 次にすること | 利用者の回答待ち |

作業中か待機中かという現在の状態は、台帳を根拠にせず、使うたびに tmux と Claude Code から読みます。servant を `/clear` や再起動の後に始めるときは、台帳と現在の状態を突き合わせます。

## 送信

送信は `tmux send-keys` で行います。`SendMessage` は起動中の Claude Code にしか届かず、zsh を操作できないためです。servant は `tmux send-keys` を直接実行せず、次の手順を踏む専用コマンドを使います。

1. `@servant-id` のある pane であることを確かめます。なければ中止します。
2. pane の中で動いているものが、zsh か `claude` かを確かめます。想定と違えば中止します。zsh が aws-vault の中で動いていれば、profile も確かめます。手動で作った window は、認証済みの zsh のまま任されることがあるためです。
3. `claude` が作業中か、質問や許可を待っていれば中止します。質問の画面に文字を送ると、`claude` が文字を回答として扱うためです。
4. 入力欄に書きかけの文があれば中止し、利用者に知らせます。
5. 利用者が `claude` に直接入力していれば中止します。
6. 指示文を `paste-buffer -p` で貼ります。入力欄の文が指示文と一致したときだけ、指示文を台帳に書き、Enter を `send-keys` で送ります。
7. 指示文が届いたことを確かめます。`claude` では会話の記録、zsh ではカーソルの移動で判定します。

`worker.py send` は、動いているプログラムを、pane の tty で前面にあるプロセスから判定します。`claude` のプロセスは、`~/.claude/sessions` に記録があることで見分けます。`pane_current_command` は、別のコマンドを介して起動した `claude` を見分けられません。

### 利用者の直接入力

利用者がワーカーの `claude` に直接入力したら、servant は、利用者が入力したワーカーへの送信を止めます。servant は会話を読み直し、続きを引き受けるかを利用者に尋ねます。

Claude Code は、利用者の入力と `send-keys` の入力を同じ種類として記録します。`worker.py send` は、最後の送信より後の入力を会話の記録から読み、台帳にある指示文と照合します。指示文と一致しない入力を、利用者の直接入力と判定します。

会話の記録の形式は、Claude Code の更新で変わることがあります。形式が変わって指示文の到着を確認できなくなると、`worker.py send` は終了コード 7 を返します。

zsh への直接入力は、`zsh/async.zsh` の `_servant_precmd` が pane に残す最後のコマンドを、台帳と照合して判定します。`_servant_precmd` を読み込む前から開いている zsh では、直接入力を検出できません。

### 指示文の長さ

指示文は 3 行までにします。4 行以上の文を貼ると、Claude Code は文を `<pasted_content>` で囲んでワーカーに渡します。ワーカーは、囲まれた文を指示ではなく資料として扱うことがあります。長い資料はファイルに書き、servant はファイルのパスを送ります。

## 監視

`worker.py watch` は 5 秒ごとにワーカーの状態を読みます。servant は `worker.py watch` を背景の Bash として起動します。対応の要る変化があると `worker.py watch` が終了し、Claude Code が servant を起こします。変化がない間は、利用枠を消費しません。

`worker.py watch` は、同じ変化を 2 回続けて読んだときだけ報告します。`claude` が、応答と応答の間に一瞬だけ待機中になることがあるためです。利用者が直接操作しているワーカーの変化は報告しません。

| 変化 | servant の動き |
|---|---|
| 指示を受けた `claude` が待機中になった | 結果を読み、報告するか、続きを命じる |
| `claude` が質問や許可を待っている | 待っている内容を利用者に伝える |
| zsh のコマンドが終わった | 終了コードと画面を読み、報告する |
| `claude` が、servant の指示なしに終了した | 利用者に伝え、再開するかを尋ねる |
| `claude` が 15 分続けて作業中である | 画面を読み、止まっていないかを判断する |
| `claude` の起動が 20 秒たっても終わらない | 画面を読み、確認画面が出ていれば利用者に伝える |
| ワーカーの window がなくなった | 作り直すか、記録を閉じるかを尋ねる |

zsh は、終わったコマンド、開始時刻、終了コードを、`precmd` で pane の user option `@servant-last` に書きます。書くのは、`@servant-id` のある pane だけです。

## aws-vault の認証

TOTP は利用者だけが入力します。servant とワーカーは TOTP を生成しません。

- servant は、AWS を使う指示を送る前に `aws-vault list` で session の残り時間を調べます。
- 入力が要る見込みなら、ワーカーの名前、profile、目的を利用者に伝えてから送ります。
- 認証をやり直すときは、`claude` の session ID を台帳に書き、`/exit` を送り、利用者に案内してから、aws-vault を介して `claude --resume <session ID>` を実行します。

## 許可の範囲

ワーカーは、servant が送った文と利用者が入力した文を区別できません。servant の誤解が利用者の承認として扱われないように、送ってよい内容を分けます。

| 操作 | 利用者の許可 |
|---|---|
| ワーカーの作成と命名 | 不要 |
| 調査とレビューの指示、続行の指示 | 不要 |
| 待機中の `claude` の終了と再開 | 不要 |
| 作業中のプログラムの停止 | 必要 |
| ワーカーの window を閉じる | 必要 |
| push、apply、削除、外部への投稿 | 操作ごとに必要 |

ワーカーの出力には、PR のコメントのように他人が書いた文が混ざります。servant は、出力に書かれた依頼を利用者の指示として扱いません。

ファイルを変更する作業には、ワーカーごとに git worktree を割り当てます。同じディレクトリを複数のワーカーで共有すると、1 つのワーカーがブランチを切り替えたときに、ほかのワーカーのファイルも変わるためです。

## 導入の順序

1. 専用コマンドと台帳を作り、ワーカーの作成、目印、命名、一覧、手動の window の追加と返却を動かします。
2. 送信を加えます。
3. 監視を加えます。同時に動かすワーカーは 3 個までにします。
4. tmux-resurrect からの復元を加えます。
5. `claude` の終了と再開を加えます。
6. aws-vault の認証の案内とやり直しを加えます。
7. window を閉じる機能、git worktree の割り当て、Jira との紐づけを加えます。内容は、着手するときに利用者と決めます。

## 確かめたこと

隔離した tmux サーバーで、次の動作を確かめました。環境は tmux 3.8a と Claude Code 2.1.358 です。

- window の名前や番号が変わっても、pane の user option で同じ pane を見つけられます。
- 目印の有無で、ワーカーの pane と、それ以外の pane を見分けられます。
- 書きかけの文がある入力欄に `send-keys` で送ると、2 つの文がつながります。
- `paste-buffer -p` で貼った 3 行の文は、改行で送信されず、1 つの入力に収まります。
- zsh の `preexec` と `precmd` で、実行中のコマンドと終了コードを user option に書けます。
- `worker.py send` は、zsh と `claude` の両方に指示を届け、台帳に残します。
- `worker.py send` は、書きかけの文、作業中の `claude`、質問の画面、copy mode、目印のない pane、想定と違うプログラムに対して、何も入力しません。
- 利用者が `claude` に直接入力した後の `worker.py send` は、何も入力せずに終了コード 6 を返します。
- 4 つの `worker.py send` を同時に実行しても、文は混ざりません。
- servant は、利用者が何も入力しなくても `worker.py watch` の終了で起き、ワーカーの結果を報告します。背景の Bash は 135 秒動かしても打ち切られませんでした。
- tmux サーバーを作り直して tmux-resurrect で復元すると、`worker.py list` に同じ ID のワーカーが並びます。
- `/exit` の後に `claude --resume <session ID>` を送ると、同じ会話が続きます。

## まだ確かめていないこと

- 本物の aws-vault の中の zsh への送信。profile の照合は、同じプロセス構成の代用プログラムで確かめました。
- TOTP のダイアログが出ている間の、ワーカーの状態の見え方
- aws-vault を介して起動した `claude` の、pane ID による判定
- `-d 12h` で作った aws-vault の session を、`-d` のない alias が使い回すかどうか

## 決まっていないこと

- Jira のチケットとワーカーを結び付ける方法。台帳には URL の欄だけを用意しました。

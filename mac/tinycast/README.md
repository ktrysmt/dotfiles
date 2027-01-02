# Tinycast の設定とスクリプト

- `settings.json`: Tinycast の設定ファイルです。`install/mac/symlink.sh` が `~/.config/tinycast/settings.json` から symlink を張ります。
- `browser-debug.sh`: ポート 9222 を開けてブラウザを起動します。ブラウザを完全に終了してから実行します。
- `trans.sh`: 英語と日本語を `claude` で相互に翻訳し、訳文をクリップボードにコピーします。

## スクリプトを Tinycast に登録する

カスタムコマンドは `settings.json` に含まれないため、Mac ごとに登録します。

1. Tinycast の「設定 → コマンド」で「カスタムコマンドを有効にする」をオンにします。
2. 「Raycastスクリプトを読み込む」を押し、このフォルダ（`mac/tinycast`）を選びます。

同じ名前のコマンドが登録済みの場合、Tinycast はそのスクリプトを読み込みません。フォルダを移したときは、古いコマンドを削除してから読み込みます。

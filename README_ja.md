# PyEmuera（ぱみゅーら）

PyEmuera 3.2.0 · [English](README_en.md)

PyEmuera は、Emuera 用のバリアント（ERB・ERH・CSV）を Python で実行する独立した互換実装です。端末でゲームを遊ぶほか、バリアント開発、入力の再生による動作検証、外部ツールとの連携に使えます。Emuera 専用バリアントが動く高機能な eramaker のような感じです。互換性の参照対象は Emuera1824+v24 です。

## 起動

`PyEmuera-3.2.0-runtime.zip` を展開します。Python 3.10 以上が必要です。Windows では、`ERB` と `CSV` を含むバリアントフォルダーを `Start_PyEmuera.bat` にドラッグ＆ドロップして起動できます。端末では次のコマンドを使います。

```sh
python PyEmuera.pyz "variant-folder"
```

コマンドは展開先で実行し、`variant-folder` には手持ちのバリアントフォルダーのパスを指定してください。環境に応じて `python3` を使えます。端末で遊ぶには単体の `PyEmuera.pyz` も使えます。ソースとテストは `PyEmuera-3.2.0-source.zip` に収録しています。

![端末でのゲームプレイ](docs/images/gameplay-demo.webp)

## 3.2.0 の GUI 表示と翻訳

端末で遊ぶのに Tk は不要です。端末プレイと、翻訳を使わない GUI はオフラインで動作します。ウィンドウで遊ぶには、Tcl/Tk と画面を使える環境で、実行用 ZIP の展開先から次を実行します。参照 GUI は JSONL v2 でゲームに接続して画像やボタンを表示します。3.2.0 の描画とクリックは Windows 10、CPython 3.12.10、Tk 8.6.15 で確認しました。

```sh
python -m tools.reference_gui "variant-folder" --engine PyEmuera.pyz
```

**翻訳 → 翻訳設定…** で DeepL Free／Pro、OpenAI、LM Studio（PLaMo Translate など）、その他のOpenAI互換サービスを設定できます。翻訳を有効にすると対象の画面テキストが選んだ接続先に送られ、訳文は別欄に表示されます。ゲームは元の入力とボタン値で進みます。APIキーは既存のものを使うか、今回だけ入力できます。WindowsとLinuxではキーを保存でき、既存値を置き換える前に確認されます。[翻訳の設定とPLaMoの初回接続](docs/gui-jsonl_ja.md)

外部ツールからは、`--jsonl-api` で状態・選択肢・入力を扱う v1 に、`--jsonl-api --jsonl-version 2` で画面と入力を扱う v2 に接続します。どちらもローカルの標準入出力を使います。翻訳サービスだけを起動する入口は `--translation-jsonl` です。

## 3.1.0 の変更

- Emuera の実測に基づき、式、配列、制御構文、入力、SAVE/LOAD などの動作を改善しました。
- 実行用 ZIP に ZORKERB I・II を収録しました。
- JSONL API で実行状態、選択肢、変数の取得と入力操作ができます。
- 初期化、式評価、反復処理、入力応答に関わる処理を見直しました。効果はバリアントと実行経路によって異なります。
- 3.1.0 の固定経路の計測では、3.0.0 に比べて処理時間が最大 25.9% 短縮されました。

![ERBによるリアルタイムのワイヤーフレーム描画](docs/images/wireframe-demo.webp)

## 同梱ゲーム

[ZORKERB r30](https://github.com/Meistertech-JP/ZORKERB/releases/tag/r30) は Infocom の Zork I・II を ERB に移植したテキストアドベンチャーです。遊ぶ作品のバッチ（`ZORKERB-I.bat` または `ZORKERB-II.bat`）をダブルクリックするか、展開先で次のように起動します。タイトル画面で `0` を入力すると新規ゲームを開始します。ゲーム内のコマンドは英語です。

```sh
python PyEmuera.pyz ZORKERB-I
python PyEmuera.pyz ZORKERB-II
python PyEmuera.pyz sample --inputs sample/replay.txt --no-wait
```

`sample` は「ぱみゅーら散歩帳」です。ZORKERB の移植と原作のライセンス・出典は [ZORKERB の権利表示](examples/zorkerb/THIRD_PARTY_NOTICES.md) と [原作情報](examples/zorkerb/docs/SOURCES.md) を参照してください。実行用 ZIP では `zorkerb/` に共通文書とライセンスがあります。

ソース用 ZIP では、同じエンジンに `examples/zorkerb/ZORKERB-I` または `examples/zorkerb/ZORKERB-II` をバリアントとして指定します。`examples/zorkerb/` 内の原版文書は r30 の単独配布用です。ソース用 ZIP の照合には展開先直下の `SHA256SUMS.txt` を、原版の照合には r30 の配布物と付属の一覧を使います。

## PyPy

端末での実行には、対応する Python バージョンの PyPy も使えます。計算や反復の多い ERB では JIT による高速化が期待でき、効果はプログラムと環境に依存します。

```sh
pypy3 PyEmuera.pyz "variant-folder"
```

[BadAppleERB v1.0.0](https://github.com/Meistertech-JP/BadAppleERB/releases/tag/v1.0.0) は『Bad Apple!!』の影絵を ERB で計算し、79 桁 × 24 行の端末文字画面に描画します。6,573 フレーム、30 fps の時間軸で 3 分 39.1 秒です。Windows・Linux 向けの公開配布物には PyEmuera 3.0.0 と PyPy 8.0.1（Python 3.12.15）が同梱されています。

PyEmuera 3.1.0 で時間同期モードを全編再生したときの平均は、**PyPy 8.0.1 で 29.4 fps**、**CPython 3.12.10 で 5.9 fps** でした（Windows 10、80×25 の ConPTY 端末）。

## スマートフォン

スマートフォンの Python ターミナルでも、PC と同じ `PyEmuera.pyz` を使えます。Python 3.10 以上を用意し、`python PyEmuera.pyz "variant-folder"`（環境に応じて `python3`）で起動します。バリアントを読み込めて、保存先に書き込める場所から実行してください。

## ドキュメント

- [起動オプション一覧](docs/cli_ja.md) · [セーブの使い方](#セーブ)
- [対応機能](docs/features_ja.md) · [互換性と検証範囲](COMPATIBILITY_ja.md)
- [JSONL API v1](docs/jsonl-api_ja.md) · [変更履歴](CHANGELOG_ja.md)
- [ライセンス](LICENSE) · [第三者の権利表示](THIRD_PARTY_NOTICES.md)

## 起動オプション

[起動オプション一覧](docs/cli_ja.md)に、表示・文字コード、保存形式、入力再生、解析、レポートなど、すべての引数と既定値をまとめています。端末で一覧を表示するには `python PyEmuera.pyz --help` を実行してください。

## 事前確認と解析

```console
python PyEmuera.pyz "バリアントフォルダー" --check --report check-01.json
```

`--check` はバリアントを開始せずに、読み込み・登録・宣言の静的な確認だけを行います。終了コードは、問題が見つからなければ 0、検査で問題を報告した場合は 2、致命的なエラーでは 1 です。バリアントが最後まで動くことの証明にはなりません。

```console
python PyEmuera.pyz --analysis "バリアントフォルダー/ERB" --analysis-root "バリアントフォルダー"
python PyEmuera.pyz --analysis "対象A.ERB" "対象B.ERB" --analysis-root "バリアントフォルダー" --analysis-log "analysis-01.log"
```

`--analysis` は本家の解析モードに相当する出力（UTF-16LE BOM・CRLF の `Analysis.log`）を作ります。出力先を指定しない場合は、バリアントフォルダーに `Analysis.log` を書き込みます。既存のファイルを残したい場合は `--analysis-log` で別の場所を指定してください。

## ファイルの書き込み先

バリアントの ERB・ERH・CSV と既存の本家セーブ（`.sav`）は読み込み元です。ゲームのセーブや ERB 命令によるログ・テキストの出力先は、バリアントフォルダー内の `.pyemuera` にあります。

| 場所 | 内容 |
| --- | --- |
| `.pyemuera/saves` | PyEmuera 形式（JSON）のセーブ（既定） |
| `.pyemuera/native-saves` | `--save-format emuera-text` / `emuera-binary` を指定したときのセーブ |
| `.pyemuera/deleted-saves` | ゲームがセーブを削除したときの記録（本家のセーブ自体は消しません） |
| `.pyemuera/logs` | バリアントが OUTPUTLOG で出力したログ |
| `.pyemuera/character-data`、`.pyemuera/text-root`、`.pyemuera/text-sav` | バリアントが保存したキャラクターデータ・テキストファイル |

参照 GUI で設定を保存すると、バリアント内の `emuera.config` または `debug/debug.config` を更新します。編集したキーマクロは `macro.txt` に保存されます。デバッグウィンドウを閉じると、監視式とログを `debug/watchlist.csv` と `debug/console.log` に保存する場合があります。GUI の「ログを保存」は選択したログファイルに、`--record` は表示内容・入力・ホストの応答を含むゲームとの通信記録を指定ファイルに書き込みます。

このほか、`--report`・`--session-report`・`--error-report`・`--record-inputs`・`--trace-report`・`--profile-vm` で指定した JSON ファイルは、指定した場所に作られます（相対パスは、コマンドを実行したフォルダーからの位置です）。これらの JSON ファイルは、バリアントの `ERB`・`CSV`・`.pyemuera` の中には作れず、同名のファイルがあると上書きせずに停止します（`--overwrite-reports` で上書き）。`--analysis` の `Analysis.log` は、指定した場所、または指定がなければバリアントフォルダーに作られます。

## セーブ

PyEmuera では、本家 Emuera のテキスト形式・バイナリ形式でもセーブできます。次のいずれかで起動し、バリアント内の保存操作を行ってください。

```console
python PyEmuera.pyz "バリアントフォルダー" --save-format emuera-text
python PyEmuera.pyz "バリアントフォルダー" --save-format emuera-binary
```

本家形式で作成したセーブは、バリアントフォルダー内の `.pyemuera/native-saves` に入ります。既定の形式は PyEmuera の JSON（`--save-format json`）です。既存の本家セーブ（`save00.sav` など）は読み込み元として使えます。同じ番号に保存すると、PyEmuera 側のファイルが更新されます。バックアップには `.pyemuera` も含めてください。

本家で読み戻せるデータの範囲と乱数の引き継ぎは、[互換性と検証範囲](COMPATIBILITY_ja.md)と[起動オプション一覧](docs/cli_ja.md)を参照してください。

# PyEmuera（ぱみゅーら）

[English](README_en.md) · [3.2.0 をダウンロード](https://github.com/Meistertech-JP/PyEmuera/releases/tag/v3.2.0) · [変更履歴](CHANGELOG_ja.md)

PyEmuera は、Emuera 用のゲーム（バリアント）を Python で遊べる互換エンジンです。Emuera 1.824+v24 の動作をお手本にしています。Emuera 専用バリアントが動く高機能な eramaker のような感じです。

3.2.0 では、画像やボタンを表示するウィンドウで遊べるようになりました。翻訳を有効にするとゲームの原文と訳文を見比べられます。

![参照GUIでスプライトを表示し、湖畔の場面の下に英訳を表示したところ](docs/images/translation.png)

## Windows で初めて遊ぶ

1. [Python](https://www.python.org/downloads/windows/) を用意します。3.10 以上が必要です。初めてなら、インストール後にスタートメニューから Python を開き、バージョンを確認してください。
2. [配布ページ](https://github.com/Meistertech-JP/PyEmuera/releases/tag/v3.2.0) から `PyEmuera-3.2.0-runtime.zip` をダウンロードし、右クリックして「すべて展開」を選びます。
3. 遊びたいゲームのフォルダーを開き、`ERB` と `CSV` が見える場所に、展開した `PyEmuera.pyz` をコピーします。**そのまま `PyEmuera.pyz` をダブルクリック**すると文字画面で始まります。今ある `Emuera.exe` は残しておけます。

```text
ゲームのフォルダー
├─ ERB/
├─ CSV/
├─ emuera.config    （ある場合）
├─ Emuera.exe       （ある場合）
└─ PyEmuera.pyz     ← ここにコピー
```

ファイルを開くアプリを聞かれたら「プログラムから開く」で Python を選びます。うまく開けないときやゲームごとにコピーしたくないときは、**ゲームのフォルダーごと、展開先の `Start_PyEmuera.bat` にドラッグ＆ドロップ**してください。

![端末で同梱の「ぱみゅーら散歩帳」をプレイ](docs/images/game-cli.png)

## 画像やマウスを使って遊ぶ

1. ゲームのフォルダーに、同じ実行用 ZIP の `PyEmuera.pyz`、`tools` フォルダー全体、`examples` フォルダー全体（翻訳の設定例）を置きます。既に同名のフォルダーがある場合は、下の「展開先から起動」を使ってください。
2. そのフォルダーの空いている場所で Shift を押しながら右クリックし、PowerShell を開きます。メニューに見当たらないときは、エクスプローラーのアドレスバーに `cmd` と入力して Enter を押します。
3. 次の1行を入力します。`.` はいま開いているゲームのフォルダーです。

```console
python -m tools.reference_gui . --engine PyEmuera.pyz
```

ウィンドウの表示には Python の Tcl/Tk が必要です。`python -m tkinter` で小さな確認用ウィンドウが開けば準備できています。ゲームの設定やマクロを保存すると Emuera と共通のファイルも更新するため、初めて試すときはゲームのコピーを使うと安心です。

| 同梱の「ぱみゅーら散歩帳」 | 画像・スプライトの表示例 |
| --- | --- |
| ![店で地図を購入して公園を散歩](docs/images/game-gui.png) | ![撮影用の短いERB「星見台の灯り」で夕暮れの湖を描画](docs/images/sprite-gui.png) |

### 展開先から起動

ゲームを別の場所に置いたまま遊ぶには、実行用 ZIP の展開先で次のどちらかを実行します。`variant-folder` をゲームのフォルダーのパスに置き換えてください。上が文字画面、下がウィンドウです。Linux では環境に応じて `python3` を使います。

```sh
python PyEmuera.pyz "variant-folder"
python -m tools.reference_gui "variant-folder" --engine PyEmuera.pyz
```

## 表示文を翻訳する

**翻訳 → 翻訳設定…** から、DeepL Free／Pro、OpenAI、LM Studio（PLaMo Translate など）、その他の OpenAI 互換 API を選べます。翻訳元と翻訳先の言語、必要に応じて接続先、モデル、API キーを設定します。接続を確認して「翻訳を有効にする」を押すと、表示中の対象文が自動で翻訳されます。

![LM Studio と PLaMo 3 Translate を選択した翻訳設定](docs/images/translation-settings.png)

文字を右クリックすると、その文を手動で翻訳できます。メッセージ送りの待機中は Shift＋右クリックを使います。`INPUTMOUSEKEY` の待機中はゲームが右クリックを受け取ります。ゲームに渡す入力やボタンの値、原文、セーブ内容は翻訳で変わりません。

通常のプレイはオフラインでできます。翻訳では、画面に表示された名前なども選んだ接続先に送られることがあります。外部サービスにはインターネット接続が必要です。API キーは既存の値を使うか、今回だけ入力できます。保存を選ぶと Windows ではユーザー環境変数、Linux では所有者だけが読める設定フォルダー内の平文ファイルに記録されます。既存値の置き換えには確認があり、保存後は同じユーザーで動く他のプログラムからも読み取れます。[詳しい設定方法](docs/gui-jsonl_ja.md)

## 3.2.0 の変更

- 独立した参照 GUI で、背景・スプライト・アニメーション、マウスとキーの入力、設定、診断、再起動と終了を扱います。正式 GUI に向けた参照実装です。音声再生には対応していません。
- 画像処理には Windows の GDI+ と、Linux などで使えるポータブルな処理経路があります。JPEG やメタファイルなどは形式や描画命令によって対応範囲が異なり、フォントによって字形や幅も変わります。
- 入力待ちの履歴、セーブ処理、式の評価順序、構文エラーの診断を Emuera の実測に合わせて修正しました。
- 端末版と JSONL v1 を引き続き使えます。新しい JSONL v2 は画面・画像・入力などを外部の表示プログラムに提供します。翻訳サービスはゲームと別のプロセスで動きます。

Windows 10 と Linux で CPython の正式回帰を実施しました。開発中の実ゲームでは、両 OS の CPython と PyPy で画像表示、会話、戦闘からの復帰を確認しました。検証した経路と制限は[互換性資料](COMPATIBILITY_ja.md)にまとめています。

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

Python 3.10 以上の端末アプリで試す場合は、ゲームを読み込めて保存先に書き込める場所から `python PyEmuera.pyz "variant-folder"` を実行してください。3.2.0 のスマートフォンでの動作は未確認です。

## ドキュメント

- [起動オプション](docs/cli_ja.md) · [セーブ](#セーブ) · [GUI の操作](docs/gui-jsonl_ja.md)
- [対応機能](docs/features_ja.md) · [互換性と検証範囲](COMPATIBILITY_ja.md) · [変更履歴](CHANGELOG_ja.md)
- [JSONL v1](docs/jsonl-api_ja.md) · [JSONL v2](docs/gui-protocol_ja.md) · [翻訳サービス](docs/translation-jsonl_ja.md)
- [開発者ガイド](README_DEVELOPERS_ja.md) · [アーキテクチャ](ARCHITECTURE_ja.md) · [Emuera Compatibility Survey](https://github.com/Meistertech-JP/Emuera-Compatibility-Survey)
- [ライセンス](LICENSE) · [第三者の権利表示](THIRD_PARTY_NOTICES.md) · [出典](SOURCES.md)

ソースとテストは `PyEmuera-3.2.0-source.zip` に収録しています。以下の動画は従来の端末表示の例です。

![端末でのゲームプレイ](docs/images/gameplay-demo.webp)
![ERBによるリアルタイムのワイヤーフレーム描画](docs/images/wireframe-demo.webp)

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

# PyEmuera 3.2.0 の対応機能

[English](features.md)

| 分野 | 対応範囲 |
| --- | --- |
| バリアント実行 | ERB・ERH・CSV・Emuera の設定を読み込み、イベント関数、式、配列、制御構文、文字出力を実行します。参照対象は Emuera1824+v24 です。EE・EM 固有の拡張は対象外です。 |
| 端末 | 文字表示とキーボード入力に対応します。数値、文字列、時間制限付き入力を扱い、ボタンのラベルを文字で表示できます。本家 GUI のマウス入力、フォント、ピクセル配置、音声は対象外です。 |
| CLI の画像データ | 一部の命令で画面外ビットマップの生成、ピクセル操作、メモリ上での描画、ファイル入出力、スプライト情報の照会を行えます。読み込みは非圧縮 24 ビット BMP と非インターレースの 8 ビット RGB・RGBA PNG の一部に対応し、書き出しは PNG です。これらの画像は端末には表示されません。 |
| セーブ | 既定は JSON 形式です。Emuera のテキスト・バイナリ形式も選べます。新規保存先は元ファイルと分かれています。相互運用の範囲はバリアントにより異なります。 |
| 開発・検証 | `--check` で読み込みと宣言を確認し、`--analysis` で解析ログを出力します。`--inputs` で入力を再生し、`--record-inputs` で受理した入力を記録できます。 |
| JSONL v1 | `--jsonl-api` を付けると、ローカルの標準入出力から文字出力、実行状態、選択肢、変数を取得し、対象の入力待ちの revision を指定して入力できます。[v1 の仕様](jsonl-api_ja.md) |
| JSONL v2 | `--jsonl-api --jsonl-version 2` を付けると、ローカルの標準入出力で画面フレーム、テキスト、画像データを受け取れます。GUI クライアントはフォントを実測して画面を描画し、キー入力やクリックをゲームに返します。[v2 の仕様](gui-protocol_ja.md) |
| Tk 参照 GUI | 実行用 ZIP の展開先で `python -m tools.reference_gui "variant-folder" --engine PyEmuera.pyz` を実行します。JSONL v2 で文字・画像・スプライト・背景を表示し、キー入力、マウス入力、メニュー操作を扱います。[GUI の起動手順](gui-jsonl_ja.md) |
| 翻訳 | 参照GUIから DeepL Free／Pro、OpenAI、LM Studio（PLaMo Translate など）、その他のOpenAI互換APIを設定できます。独立した翻訳プロセスが対象の画面テキストを選択した接続先に送ります。[GUIの設定](gui-jsonl_ja.md)・[翻訳プロトコル](translation-jsonl_ja.md) |

起動オプションは `python PyEmuera.pyz --help` または[使い方](../README_ja.md#起動オプション)を参照してください。`INPUTMOUSEKEY` の制限は [CLI の仕様](cli-inputmousekey.md)、命令単位の動作は [Emuera-Compatibility-Survey](https://github.com/Meistertech-JP/Emuera-Compatibility-Survey) に記載しています。

## 検証範囲

CPython での正式回帰（pyz `72db8900…`）は各 OS で 4,290 件です。Windows は 4,279 件合格・11 件スキップ、Linux は 4,263 件合格・27 件スキップで、いずれも失敗・エラーは 0 件でした。両環境でスキップした本家の表示比較 1 件は、Windows の隔離環境で単独実行して合格しました。

Windows 10 と Linux の両方で、CPython と PyPy を使って Tk ウィンドウを開き、JPEG の表示、会話、戦闘、スペル演出、戦闘画面への復帰を確認しました。このゲームでの個別の画素・状態確認には開発ビルド `0d22fcfc…` を使いました。両 OS で翻訳設定と訳文の表示もローカルの模擬サービスで確認しました。検証した操作の範囲は OS ごとに異なります。

別の開発ビルド `e821a080…` では、Windows 10 の CPython 3.12.10 と PyPy 8.0.1（Python 3.12.15）で、同梱の ZORKERB I の短い経路を確認しました。

Pythonの要件は用途で異なります。

| 用途 | 最低要件・追加要件 |
| --- | --- |
| CLI・zipapp・インストール版で実行 | Python 3.10。実行に追加のPythonパッケージは不要です。 |
| 参照 GUI | Python 3.10に加えてTcl/Tkと画面表示環境が必要です。 |
| 製品テストと正式回帰ランナー | Python 3.11。標準ライブラリを使います。 |
| zipapp・配布アーカイブの作成 | Python 3.10と標準ライブラリ。wheelまたはsource distributionの作成には `setuptools` 77以上などのパッケージ作成ツールが必要です。 |
| Surveyの再生 | Survey再生モードはPython 3.10と標準ライブラリ、`regression` モードはPython 3.11以上が必要です。 |

[GUI 調査台帳](../dev/3.2.0/gui-inventory.jsonl) は、本家 v24 のソースと計画した操作を対応付けた資料です。`PLANNED` は計画を固定した時点の値です。実測結果と検証環境・制限は、[3.2.0 の受入記録](../dev/3.2.0/acceptance.jsonl) に受入 ID ごとに記載しています。

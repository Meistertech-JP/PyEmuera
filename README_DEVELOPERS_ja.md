# PyEmuera 3.2.0 開発者向けガイド

このソース用 ZIP には PyEmuera `3.2.0` のソースコード、単体テスト、テスト用データ、ビルド用スクリプトが入っています。実行用 ZIP は別です。

バリアントを遊ぶ場合は、実行用 ZIP の `PyEmuera.pyz` と起動用バッチを使います。使い方は実行用 ZIP の `README_ja.txt` と `HOW_TO_USE_ja.txt` を参照してください。

以下のコマンドは、特に断りがなければ、`pyproject.toml` のあるソースのフォルダー（GitHubでcloneした場合も同じ）で実行します。Windows では `python` の代わりに `py -3` も使えます。

## 必要な Python

| 用途 | 必要なバージョン | 過去版を含む確認環境の例 |
| --- | --- | --- |
| バリアントの実行（`PyEmuera.pyz`、ソースからの実行、インストール版） | 3.10 以上 | Windows 10、Linux x86_64で動作確認 |
| 参照 GUI | 3.10 以上と Tcl/Tk、画面表示環境 | Windows 10 と Linux で CPython・PyPy を使った代表操作 |
| pyz と配布 ZIP の作成 | 3.10 以上 | Python 標準ライブラリ |
| 正式回帰・テスト用スクリプト | 3.11 以上 | Windows 10 の CPython 3.12.10、Linux の CPython 3.14.10 |
| Survey の再生・照会 | 3.10 以上 | 製品正式回帰の再生には 3.11 以上が必要 |
| wheel / sdist の作成、`pip install` | 3.10 以上と、ビルド用ツール（下記） | Pythonのパッケージング環境が必要 |

- バリアントの実行と単体テストには、Python 標準ライブラリ以外のパッケージは使いません。
- 単体テストと一部のスクリプトは `hashlib.file_digest`（3.11 以上）を使います。Python 3.10 で全テストを実行すると、配布用スクリプトのテストがエラーになり、`tomllib` を使うテストはスキップされます。これはテスト用の要件で、バリアントの実行には 3.10 で問題ありません。
- Python 3.15 以降は確認していません。
- 過去版の環境例はその測定時点の記録です。開発時の確認は [項目別の記録](dev/3.2.0/acceptance.jsonl)、正式回帰は[集計表](#製品の正式回帰)を参照してください。

## ディレクトリ構成

```
./
├─ pyemuera/              エンジン本体（Python パッケージ）
│  ├─ specs/              命令・関数・構文・変数の定義（JSON。実行時に読み込む）
│  └─ resources/          Windows 以外で使う日本語照合データと、その権利表示
├─ tests/                 単体テスト（unittest）
│  └─ fixtures/           テストの期待値と入力データ（本家・.NET Framework の測定結果を含む）
├─ verification/          テストと検証用スクリプトが読む、保存済みの測定結果
│  ├─ r50/native-arraysort/  本家 Emuera で ARRAYSORT を実行したときの原ログ
│  └─ b1/r51_test_ids.json   r51の3,296テストID（削除・改名の検出用）
├─ tools/                 ビルド・テスト・検証用スクリプト（下記）
├─ examples/smoke/        サンプルバリアント（テストでも使用）
├─ examples/zorkerb/      ZORKERB r30（Zork I・II の ERB 移植、同梱ライセンスあり）
├─ packaging/public/      公開ZIPの利用者向け文書・起動用バッチの原稿と、収録ファイルの選定規則
├─ licenses/              第三者のライセンス文書
├─ PyEmuera.pyz           テスト用 pyz（一部のテストが直接実行します）
├─ run_pyemuera.py        ソースから直接起動するためのスクリプト
├─ build_zipapp.py        pyz ビルドの互換スクリプト（tools/build_pyz.py と同じ処理）
├─ pyproject.toml         パッケージ設定（wheel / sdist / pip 用）
├─ README_DEVELOPERS_ja.md  この文書
└─ *.md / SOURCE_AUDIT_*.json  pyz に同梱される文書（下記）
```

主なモジュールの役割は [アーキテクチャ](ARCHITECTURE_ja.md) を参照してください。`tools/reference_gui/` は Tk を使用する外部クライアントです。ソースまたは実行用 ZIP の展開先で `python -m tools.reference_gui "バリアントフォルダー" --engine PyEmuera.pyz` として起動できます。CLI、JSONL v1、JSONL v2 のランタイムは単独で起動できます。

GUI から設定を保存すると、ランタイムがバリアント内の `emuera.config` または `debug/debug.config` を更新します。ウォッチ一覧やデバッグコンソールを保存すると `debug/watchlist.csv` や `debug/console.log` が書き込まれます。参照 GUI は変更したマクロを `macro.txt` に保存します。書き込みを試すときは、バリアントの作業用コピーを使用してください。

通常のローカルプレイはオフラインで動作します。翻訳を有効にすると独立サービスが選択された表示文をプロファイルの接続先へ送信します。DeepL・OpenAI の公式接続先用のキーは GUI で既存値を使うか、今回だけ入力できます。明示的に保存したキーは、Windows ではユーザー環境変数、Linux では PyEmuera 設定フォルダー内の `translation-keys/` に保存します。既存値を置き換える前に確認します。[GUI の使い方](docs/gui-jsonl_ja.md)・[翻訳サービス仕様](docs/translation-jsonl_ja.md)

## ソースから直接実行する

```console
python run_pyemuera.py "バリアントフォルダー"
python run_pyemuera.py --help
```

`PyEmuera.pyz` と同じオプションが使えます。例：同梱サンプルを入力の再生で最後まで動かす。

```console
python run_pyemuera.py examples/smoke --inputs examples/smoke/replay.txt --no-wait
```

（実行すると `examples/smoke/.pyemuera/` が作られることがあります。）

## 単体テストを実行する

### 公開版の検証（release）

```console
python -X utf8 -B tools/run_final_tests_r47.py --pyz PyEmuera.pyz --suite release --out ../test-result/release.json
```

- `--pyz` で指定した pyz からエンジンを読み込んでテストします（ソースの `pyemuera/` は使いません）。ソースを変更した場合は、先に pyz をビルドし（次の章）、そのファイルを `--pyz` に指定してください。なお `test_r35_diagnostics` は、このフォルダーの `PyEmuera.pyz` を直接実行します。ソースを変更したときは、原本を保管した別の開発用コピーで、直下の `PyEmuera.pyz` と `--pyz` の両方を変更後の pyz に揃えてテストしてください。
- テストIDの一覧とscopeは、ソース内の `tests/fixtures/public_suite/` から読みます。`--baseline-ids` を省略すると同梱の初期3,384 IDsを使い、IDの削除・改名があれば実行前に停止します。明示的な別一覧も指定できます。
- 3.1.0 の 3,947 件（release 3,925 件、characterization 22 件）を基準に、3.2.0 の追加試験を `tests/fixtures/public_suite/release-3.2.0-additions.json` に収録しています。runner は両方の一覧と検出した全 ID を照合してから実行します。
- 結果は `--out` の JSON（全テストID・成否・スキップ理由・失敗の詳細）と、同名の `.log`（詳細なログ）に保存されます。`--out` はこのフォルダーの外を指定することをおすすめします。
- 画面の最後に要約が表示され、`"successful": true` で終了コード 0 なら、選択したsuiteで失敗・エラーはありません。失敗・エラーが1件でもあれば終了コードは 1 です。SKIPの有無と理由は結果JSONで別に確認してください。
- テストはテストデータを UTF-8 として読みます。runner はUTF-8モードでの実行を確保し、子プロセスにも `PYTHONUTF8=1` を引き継ぎます。既に `-X utf8` などでUTF-8モードになっている場合は再起動せず、そのまま実行します。
- 全テストには数分かかります。途中で `[PyEmuera warning] ...` が多数表示されますが、テストが意図的に起こしている警告です。
- テストの実行中に `examples/smoke/.pyemuera/` などが作られることがあります。

### characterizationを別に実行する

```console
python -X utf8 -B tools/run_final_tests_r47.py --pyz PyEmuera.pyz --suite characterization --out ../test-result/characterization.json
```

この22件はPython内部のメソッド置き換え・呼び出し回数など、NativeのERB互換契約外の条件を記録します。元のテストID・本文を残して実行し、FAIL・ERRORはそのまま出力して終了コード1を返します。スキップ・xfailによって成功扱いにはしません。releaseの成否と混ぜず、元の失敗ログも保存してください。新規状態のsentinelを0とする検証はreleaseに含み、この22件には含めません。

全 ID を実行するときは `--suite all` を指定します。この集計には characterization の失敗も含まれます。標準 runner は指定した pyz をテストとソースより先に読み込みます。通常の `unittest` discovery では展開したソース内の実装を使用します。

### 一部のテストだけを実行する

ソースの `pyemuera/` を使って、テストファイル単位で実行できます。Windows では、先に Python の UTF-8 モードを有効にしてください（コマンド プロンプト：`set PYTHONUTF8=1`、PowerShell：`$env:PYTHONUTF8=1`）。テストが起動する PyEmuera にも引き継がれるよう、`-X utf8` ではなく環境変数で指定します。

```console
python -m unittest discover -s tests -t tests -p "test_r50_arraysort.py"
python -m unittest discover -s tests -t tests -p "test_r50_*.py" -v
python -m unittest discover -s tests -t tests -p "test_survey_printdata53.py"
```

Windows のコマンド プロンプトで実行すると、入力処理を検査する一部のテストがキーボード入力を待って止まることがあります。標準入力を空にして実行してください（コマンド プロンプト：末尾に `< nul`、Linux：`< /dev/null`）。全テストの runner は、この処理を自動で行います。

### 単体テスト結果の確認

実行環境によってSKIP数が異なるため、結果のJSONにあるIDごとの結果・理由を確認してください。過去の開発リビジョンの集計を現在の実行結果として扱わないでください。

### 既知の不安定なテスト

割り込み処理を検証する `test_r45_windows_interrupts.WindowsInterruptR45.test_repeated_signal_during_cancellation_preserves_first_receipt` は、実行タイミングによってまれに失敗することがあります。r50・r51の反復試験では、それぞれ300回中2回の失敗を観測しました。SIGINTの配送とスレッド開始の競合が疑われますが、原因は確定しておらず、この版で割り込み処理は改修していません。

該当テストが失敗した場合は、最初の失敗ログを保存してから、対象テストを単独で再実行してください。再実行で成功しても、最初の失敗記録は残してください。対象を単独で実行する例：

```console
python -m unittest discover -s tests -t tests -p "test_r45_windows_interrupts.py" -k test_repeated_signal_during_cancellation_preserves_first_receipt -v
```

これは通常プレイの中断失敗率を示す値ではありません。実利用への影響がないとも断定していません。異なる失敗をこの既知事象にまとめず、最初の結果と再実行結果を分けて記録します。

### SAVE/LOADの保存観測を照合する（3.1.0開発版）

ソースルートから次のコマンドを実行すると、同梱した入力と期待値を使って、指定したpyzを検査できます。出力先はソースツリーの外に指定してください。

```text
python -X utf8 tools/replay_survey_save_load.py --all --run --pyz PyEmuera.pyz --output-root ../save-load-results
```

36ケースを38回実行します。破損したグローバルセーブの2ケースは、本家テキスト形式をEmuera1824+v24の保存観測、JSON形式をPyEmuera 3.0.0の保存観測と照合します。ケースごとの照合範囲は `tests/fixtures/survey-save-load/inputs/manifest.json` の `replay` にあります。各実行の `result.json` には使用したエンジン、入力のSHA-256、終了コード、比較項目ごとの結果が残ります。個別に再実行するときは `--all` を `--case ケースID` に置き換えてください。

## 製品の正式回帰

PyEmuera 3.2.0 の実測対象は pyz SHA-256 `72db890058df19c6b98e8571809231c1b1691dc6b86bbe04413088067ead0ea6` です。配布版は文書を更新したためハッシュが異なります。実行コード、仕様データ、試験資産が同一であることを確認して次の結果を引き継ぎました。

| 環境 | PASS | SKIP | FAIL | ERROR | 合計 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Windows 10 / CPython 3.12.10 | 4,279 | 11 | 0 | 0 | 4,290 |
| Alpine Linux / CPython 3.14.10 | 4,263 | 27 | 0 | 0 | 4,290 |

両方でスキップした本家の表示比較 1 件は、Windows の隔離デスクトップで単独実行して合格しました。表は元の一括実行の件数です。個々の理由は [Survey の再生手順](https://github.com/Meistertech-JP/Emuera-Compatibility-Survey/blob/v1.2.0/harness/playlists/README.ja.md)に従い、`regression --mode evidence` で参照できます。PyPy での実ゲームの確認や本家との比較は別の記録です。[確認した経路](docs/features_ja.md)

## GUI調査台帳と受入記録

[GUI 調査台帳](dev/3.2.0/gui-inventory.jsonl) は、本家 v24 のソース箇所、責務、想定した操作と検証条件を対応付けた計画時の資料です。40 件の契約にある `product_acceptance: "PLANNED"` は計画を固定した時点の値です。提案した操作名と実際の公開メソッド名が異なる場合があります。

実装の確認には [v2 の公開仕様](docs/gui-protocol_ja.md) を、観測した結果には [3.2.0 の受入記録](dev/3.2.0/acceptance.jsonl) を参照してください。後者は初期ビルド（pyz `e821a080…`）での入力・描画領域、設定保存、デバッグ、メニューなどの確認記録です。台帳の `host.diagnostic` と `host.editor` の操作・通知と公開APIとの対応は [互換性資料](COMPATIBILITY_ja.md#参照-gui-の診断と外部エディター) にまとめました。

## pyz をビルドする

```console
python tools/build_pyz.py --out ../build/PyEmuera.pyz
```

- 生成した pyz の SHA-256 が表示されます。
- ファイルの順序・日時・属性・圧縮条件を固定しているため、同じソースと同一のPython・圧縮実装・ビルド設定では同じバイト列の pyz ができます。pyz に自分自身の SHA-256 や生成日時は書き込みません。
- 配布 pyz の SHA-256 は、実行用 ZIP に付属するチェックサムで確認してください。
- 圧縮には Python に組み込まれた zlib を使用します。Python・zlibの実装が違うとZIP全体のSHA-256が変わる場合があります。内容の同一性を調べる場合は、pyzのメンバーごとのハッシュも確認してください。

### pyz に同梱される文書

次のファイルは pyz の中にも入るため、内容を変えると pyz の SHA-256 が変わります。

`LICENSE`、`README_ja.md`、`ARCHITECTURE_ja.md`、`COMPATIBILITY_ja.md`、`SOURCES.md`、`THIRD_PARTY_NOTICES.md`、`THIRD_PARTY_MS_NLS_NOTICE_ja.md`、`SOURCE_AUDIT_1824.json`、`SOURCE_AUDIT_1824_v24.json`、`licenses/` 以下

## 通常の Python パッケージとしてインストールする

仮想環境（venv）へのインストールをおすすめします。

```console
python -m venv ../venv
```

仮想環境を有効にします。

- Windows：`..\venv\Scripts\activate`
- Linux：`source ../venv/bin/activate`

インストールします。

```console
python -m pip install .
pyemuera --version
pyemuera "バリアントフォルダー"
```

- `pip install .` は、ビルドに setuptools 77 以上を使います。pip がこれを外部から取得する場合はインターネット接続が必要です。
- インストールされるのはエンジン（`pyemuera` パッケージ）と `pyemuera` コマンドです。命令定義（`specs/`）と照合データ（`resources/`）も含まれます。

wheel と sdist を作る場合は、ビルド用ツール `build` を使います。

```console
python -m pip install build
python -m build --outdir ../dist
```

`../dist` に `.whl`（wheel）と `.tar.gz`（sdist）ができます。

```console
python -m pip install ../dist/pyemuera_experimental-3.2.0-py3-none-any.whl
```

インストールした PyEmuera で、文字列の並べ替えが本家の記録と一致するかを確認できます（インストールした仮想環境の Python で実行します。ソースの `pyemuera/` ではなく、インストールされたものを使って確認します）。

```console
python tools/verify_arraysort_native.py --installed --out ../arraysort-installed
```

## 配布物について

実行用 ZIP とソース用 ZIP は別の配布物です。次のコマンドでソースから `PyEmuera.pyz` を作り、2種類の ZIP と SHA-256 一覧を生成できます。ZIP の出力先には、ソース外または `dist/` 配下の新しいディレクトリを指定します。

```console
python tools/build_pyz.py --out PyEmuera.pyz
python tools/build_release_archives.py --out ../release3-dist
```

生成物は `PyEmuera-3.2.0-runtime.zip`、`PyEmuera-3.2.0-source.zip`、単独配布用の `PyEmuera.pyz` と `SHA256SUMS.txt` です。公開用の分割 ZIP に含めるファイルは `packaging/public/source-files.txt` で指定します。

`tools/assemble_public.py` と `packaging/public/selection.json` は、旧来の一体型ZIPを作る互換ツールです。現在の正式な分割配布物には使用しません。

## 補助スクリプト（tools/）

| ファイル | 内容 | 必要な環境 |
| --- | --- | --- |
| `build_pyz.py` | pyz のビルド | Python 3.10 以上 |
| `build_release_archives.py` | 実行用・ソース用ZIPとSHA-256一覧の生成 | Python 3.10 以上 |
| `run_final_tests_r47.py` | 全テストの実行と記録 | Python 3.11 以上 |
| `assemble_public.py` | 公開ZIPの生成 | Python 3.10 以上 |
| `verify_arraysort_native.py` | 文字列 ARRAYSORT を、本家 Emuera の保存済み原ログ（6 条件と 32 条件）と比較 | Python 3.10 以上 |
| `replay_new_framework_r49.py` | 互換照合の比較結果・並べ替えを、保存済みの .NET Framework 測定結果と比較 | Python 3.10 以上 |
| `*.cs` | .NET Framework / Windows の比較・並べ替えを測定するプログラム（期待値の作成に使ったもの） | Windows、.NET Framework 4.8 の `csc.exe` |
| そのほかの `.py` | テストが読み込む補助モジュール（過去の検証で使った比較・梱包処理） | テストから使用 |

```console
python tools/verify_arraysort_native.py --pyz PyEmuera.pyz --out ../arraysort-check
python tools/replay_new_framework_r49.py --out ../collation-replay.json
```

- `verify_arraysort_native.py` は、既定の照合（Windows では OS、それ以外では互換実装）と、互換実装を強制した場合の両方を実行し、`summary.json` に実行した OS を記録します。Windows で互換実装を強制した結果は、Linux での実行結果の代わりにはなりません。
- `replay_new_framework_r49.py` は互換実装を使います。結果と終了コードは実行した版の記録で確認してください。比較結果の記録では、実行した版とfixtureを必ず明示してください。
- `.cs` の測定プログラムは、ビルドやテストには必要ありません。各ファイル冒頭のコメントにコンパイル方法があります。生成した実行ファイルは配布していません。

## 3.0.0 の変更範囲

- 変数・参照・添字に対する重複した検査を減らしました。実行時間の変化はバリアントや経路によって異なります。
- raw文字列代入では、リテラル部分の境界にあるASCII空白を本家に合わせて処理し、全角空白（U+3000）と展開値の空白を保持します。
- 新規状態の `NEXTCOM`・`PREVCOM` は0です。`BEGIN TRAIN` で-1になる動作とは区別しています。
- `SAVEDATA` は保存成功時に `RESULT` を上書きしません（引数評価による変更は維持します）。
- システムメニューでは入力した文字列をそのまま一度だけ表示し、不正な入力では再入力を求めます。

## 互換性の検証方針

- 開発では Emuera1824+v24 の意味論を優先します。ERB から読み取る戻り値・変数・描画状態、診断の順序、利用者の操作結果を対象とし、保存した本家の観測と照合します。
- 新機能を含め、対応プラットフォームと標準ライブラリで動く構成を維持します。OS 固有の高速経路を追加する場合は、他の対応環境に必要な代替経路を設け、利用者が同じ機能を使えることを確かめます。
- 参照対象は Emuera1824+v24 です。期待値は、本家ソースの読み取り、本家 Emuera の実行結果、.NET Framework の実測から作り、種類を区別して扱います（`COMPATIBILITY_ja.md`）。
- 期待値をエンジンの出力から作り直すことはしません。互換性の修正では、本家の実測と推定モデルを区別し、根拠となる資料を `SOURCES.md` に記録します。
- 本家と異なる挙動を意図的に選んだ箇所や、未対応の機能は、成功を装わずにエラーとして扱います。
- テストの成功は、すべてのバリアントでの互換性を意味しません。

## リリース受入

- 同じ候補を Windows と Linux で実行し、両方に適用できる正式回帰、CLI、JSONL、GUI の操作を環境ごとに判定します。GUI は実際の Tk ウィンドウを使い、描画、入力、画面遷移を観測します。各環境のエンジン・実行環境・入力・原票を記録します。
- 実装の確認、実行、目的の結果の観測を区別します。未実装・未実行・観測不足は未達として記録し、SKIP には適用外となる具体的な理由を付けます。画素や戻り値の差を許容する場合は、根拠と影響を示して利用者側の承認を得ます。
- 検証範囲を固定し、同じ条件で確認済みの原票を再利用します。変更や異なる実行環境のために必要な受入は対象に含めます。意味論・対応環境・受入基準を変更する場合は、所有者の明示承認を得ます。

## 既知の制限

- 文字列の照合は、Windows では OS の NLS API（`CompareStringEx`）を、それ以外では互換実装（`pyemuera/collation_portable.py`、`collation_jamo.py`）を使います。3.1.0 以前に測定した Windows 10、ja-JP、NLS 0x60305 の Jamo 比較 36,864 方向では、互換実装と保存された .NET Framework の測定結果が 36,864/36,864 で一致しました。この測定範囲外や他の Windows・NLS 環境での完全互換は保証しません。比較の一致は全ての並べ替え結果の一致を意味しません。
- 利用者が照合方式を切り替える設定はありません。
- 過去版の Windows 手動確認では、IMEを使った日本語入力、およびWindows Terminal（ConPTY）上での入力・中断が正常に動作することを確認しています。すべてのIME製品・バージョン・設定の組み合わせを網羅したものではありません。
- macOSでの動作は確認していません。
- 時刻取得処理は固定時計、日付・秒境界、結果書き込み順序を試験しています。`test_r40_flow_commands.R40FlowCommands.test_gettime_component_boundary_and_write_order` と `test_gettime_result_write_failure_prevents_eighth_sample` が対応する試験です。`GETTIMES()`の書式は `test_source_functions_a7.SourceFunctionsA7.test_gettimes_shape` で確認します。本家とPyEmueraの実時計を同期させたすべての境界での厳密な値比較を確認したものではありません（`COMPATIBILITY_ja.md`）。

## 検証用メタデータを生成する

`tools/build_release_status.py --tests 結果.json --out ../CAPABILITIES.json` で現行ソースと実行結果からメタデータを生成します。複数環境の結果には `--tests` を繰り返します。正式版の受入は別の最終検証記録に基づいて判定します。`--beta-accepted` は旧Beta用であり、正式版の合格判定には使いません。これはリリースの検証メタデータで、過去版の `CAPABILITIES.json` や歴史的な監査・ゲート記録を現行結果として流用しません。受入の判定は公開操作が済んだことを意味しません。

## 開発中の式評価器を比較する

既定の式評価器は `legacy` です。開発候補の `closures` は、ASTの構造を通常のPythonクロージャへ変換します。Pythonのコード生成・実行機能へERBを渡しません。

```text
python -m pyemuera バリアントフォルダー --expression-backend legacy
python -m pyemuera バリアントフォルダー --expression-backend closures
```

`PYEMUERA_EXPRESSION_BACKEND` 環境変数でも選択できます。明示したCLI引数が優先されます。比較には、同じ初期ファイル・入力・乱数条件を持つ別々のプロセスを使ってください。副作用のある式を一つのVMで二重実行しても差分検証にはなりません。

クロージャの表はVMごとにASTの同一性で管理し、値・変数の参照先・配列寸法・LOCAL/REF・キャラクター添字を保持しません。複合代入の構造を再利用しても、既存の定数処理、参照解決、検査、部分更新は毎回行います。構造だけの表は有界で、値のリセットやロード後も以前の値を返すことはありません。

評価順序の基準は旧評価器です。除算・剰余の右辺先行とゼロ検査、論理演算の短絡、単項マイナスの2回評価を維持します。未実行の分岐を変換時に評価しません。既定の評価器は `legacy` を維持します。

## ファイル名の rNN / aN について

テスト・ツール・テストデータのファイル名にある `r43`、`a8` などは、その機能や測定を追加した開発段階の番号です。テストIDの互換性を保つため、名前は変更していません。`Oracle` は本家や .NET Framework で測定した期待値、`Holdout` は照合モデルの調整に使わずに後から評価した測定集合を指します。

## 出典とライセンス

- PyEmuera 本体は MIT License（`LICENSE`）です。
- 第三者の権利表示はソースの `THIRD_PARTY_NOTICES.md` と実行用 ZIP の `THIRD_PARTY_NOTICES.txt` にあります。
- `tests/fixtures/r44_native_diagnostics/` には、テストで原文と照合するため、Emuera のソースファイル 5 点を改変せずに収録しています。これらは PyEmuera の MIT License ではなく、Emuera のライセンス（`licenses/Emuera1824.txt`）に従います。
- 文字列の照合順序に使うデータは Microsoft の公開データを元にしています（`THIRD_PARTY_MS_NLS_NOTICE_ja.md`）。この文字列照合データの生成スクリプトは配布物に含まれていません。
- CMYK・YCCK JPEG の表示色には、Windows の色変換 API の入出力を独立に測定した較正データを使います。ソース ZIP に同梱したツールで再生成できます。[較正の再現手順](docs/cmyk-calibration_ja.md)
- 参照した資料は `SOURCES.md` にあります。テストデータにバリアント本体やバリアントの文章は含まれていません。

# PyEmuera 3.2.0 コマンドラインリファレンス

[English](cli.md)

## バリアントの起動

Python 3.10 以上が必要です。`PyEmuera.pyz` のあるフォルダーで実行するか、アーカイブへのパスを指定してください。空白を含むパスは引用符で囲みます。環境に応じて `python3` を、対応する PyPy では `pypy3` を使えます。

```sh
python PyEmuera.pyz "バリアントフォルダー"
python PyEmuera.pyz "バリアントフォルダー/ERB"
python PyEmuera.pyz "バリアントフォルダー/ERB/Main.ERB" --check
python PyEmuera.pyz -h
```

Windows では、実行用パッケージの `Start_PyEmuera.bat` にバリアントフォルダーをドラッグ＆ドロップできます。ソースツリーからは `python -m pyemuera "バリアントフォルダー"` または `python run_pyemuera.py "バリアントフォルダー"` で起動できます。Python パッケージとしてインストール済みなら `pyemuera "バリアントフォルダー"` も使えます。

位置引数 `game` は省略でき、指定する場合はパスを1つ渡します。`ERB` と `CSV` を含むフォルダー、`ERB` フォルダーそのもの、または単一の `.ERB` ファイルを指定できます。`ERB` フォルダーを渡すとその親がバリアントのルートになります。単一ファイルを渡すとそのファイルがスクリプトの対象になり、ファイルの親がルートになります。ファイルが `ERB` 直下にある場合は `ERB` の親がルートです。ルートには `CSV` が必要です。省略時は、現在の作業フォルダー、次にアーカイブのあるフォルダー（その他の起動方法では起動ファイルのあるフォルダー）の順で、直下に `ERB` がある場所を探します。

実行用 ZIP の同梱サンプルは `python PyEmuera.pyz sample --inputs sample/replay.txt --no-wait` で試せます。ソースツリーでは2か所の `sample` を `examples/smoke` に置き換えます。

## ヘルプと実行モード

| オプション | 動作 |
| --- | --- |
| `-h`、`--help` | 使い方とオプション一覧を表示して終了します。 |
| `--version` | エンジンのバージョンを表示して終了します。 |
| `--describe NAME` | バリアントを読み込まず、指定した命令・関数・構文・変数の同梱仕様を JSON で表示します。名前の大文字と小文字は区別しません。例は `--describe PRINTL`。登録があれば終了コードは 0、見つからなければ 2 です。 |
| `--check` | ゲームを開始せず、スクリプトとデータの読み込み、一覧化、宣言や初期化の確認を行います。終了コードは問題がなければ 0、問題が報告されれば 2、致命的なエラーでは 1 です。`--report` で結果を保存できます。 |
| `--entry NAME` | 指定した ERB 関数を最初に呼び出します。`@MAIN` なら `--entry MAIN` と指定します。関数から戻ると実行を終了します。関数内の `BEGIN` や `LOADDATA` からはシステムフローに移行できます。省略時は通常のゲーム進行を開始し、JSON リプレイに開始関数が記録されていればその指定を引き継ぎます。 |
| `--debug` | `[IF_DEBUG]` ブロックを有効にします。既定では無効です。デバッグ有効で記録された JSON リプレイでも有効になります。 |
| `--traceback` | 端末のエラー表示に Python のトレースバックやエンジン開発用のフレーム情報を追加します。既定では無効です。 |

引数の解析後、`--translation-jsonl` は翻訳サービスを起動します。`--jsonl-api` とは同時に指定できません。それ以外は `--jsonl-api`、`--describe`、`--analysis`、通常の CLI（プレイまたは `--check`）の順で実行モードが決まります。`--jsonl-api` の既定は v1 で、`--jsonl-version 2` を指定すると v2 になります。このオプションは `--jsonl-api` と併用します。`--profile` は `--translation-jsonl` 専用です。ヘルプとバージョン表示は引数の解析中に終了します。

## 入力・リプレイ・VM の実行上限

| オプション | 動作 |
| --- | --- |
| `--inputs FILE` | ファイルから入力を再生します。拡張子が `.json` の場合は `PyEmueraInput1` 形式、それ以外は1行につき1入力のテキストとして読みます。どちらも UTF-8 で、BOM は任意です。ファイルは最大 64 MiB、JSON の入力レコードは最大100万件です。通常プレイでは既定で端末または標準入力から受け取ります。 |
| `--wait` | `WAIT` が入力を消費します。新しいセッションの既定動作です。 |
| `--no-wait` | `WAIT` が入力を消費せずに戻ります。`--wait` と同時には指定できません。両方を省略して JSON リプレイを使うと、記録された設定を引き継ぎます。 |
| `--seed N` | 整数の下位32ビットを Emuera の SFMT 乱数の初期シードに使います。省略時は JSON リプレイにシードがあれば引き継ぎ、それ以外は自動で初期化します。入力を記録する際にシードが未指定なら、ランダムな64ビット値を生成して保存します。旧形式の Python 乱数を使う JSON セーブの読み込み時は、保存済みの乱数列を引き継ぐ場合があります。 |
| `--allow-replay-mismatch` | ソース・エンジン・照合対象の設定に不一致があっても、警告を出してリプレイを続行します。既定では無効です。 |
| `--max-steps N` | VM が実行する命令の累計上限を指定します。既定の `0` は無制限です。正の整数で上限を指定し、負の値はエラーになります。 |
| `--max-frames N` | ERB の呼び出しスタックの上限を 1〜100,000 フレームで指定します。既定は 4,096 です。 |
| `--expression-backend {legacy,closures}` | 式の評価方式を選択します。既定は `legacy` で、`closures` は試験的な方式です。オプションを省略した場合は環境変数 `PYEMUERA_EXPRESSION_BACKEND` でも指定できます。 |

## 端末表示とソースの文字コード

| オプション | 動作 |
| --- | --- |
| `--color {auto,always,never}` | ANSI の文字色や装飾を切り替えます。既定の `auto` は出力先が端末の場合に有効にします。`always` はリダイレクト時も装飾を有効にし、`never` は無効にします。 |
| `--renderer {auto,diff,stream}` | 既定の `auto` は再描画が必要になると画面を保持する描画に切り替えます。`diff` は初めからその方式を使用します。`stream` は追記表示で始め、画面全体の背景を再描画するとメイン画面の表示領域を保持します。画面を保持する描画は端末の対応状況に依存します。 |
| `--columns N` | 罫線文字列などに使う論理幅を 1〜10,000 で指定します。既定は 100 です。 |
| `--layout {terminal,raw}` | 既定の `terminal` は CP932 の論理セル配置を端末表示に合わせます。`raw` はその補正を行わず、元の文字を出力します。 |
| `--ambiguous-width {1,2}` | Unicode の East Asian Width が Ambiguous の文字について、使用中の端末での表示幅を指定します。既定は1セルです。端末が全角幅で表示する場合は `2` を指定します。 |
| `--unbuffered-output` | 診断用にエンジンによる端末出力のまとめ書きを無効にします。既定ではまとめ書きを行います。 |
| `--encoding ENCODING` | ERB・ERH・CSV・設定ファイルの読み込みに使う文字コードを指定します。既定の `auto` は BOM があればそれに従い、なければ CP932 を使います。`cp932` や `utf-8` などの Python コーデックを明示すると、その文字コードで厳密にデコードします。リプレイ入力は UTF-8 で読み込みます。 |

## セーブと本家形式の乱数状態

| オプション | 動作 |
| --- | --- |
| `--save-format {json,emuera-text,emuera-binary}` | バリアントの `.pyemuera` に書き込むセーブ形式を選びます。本家互換のテキスト形式とバイナリ形式は `.pyemuera/native-saves` に保存します。既存の本家形式 `.sav` は読み込み時に自動判別します。省略時はリプレイの設定を引き継ぎ、新規セッションでは `json` を使います。 |
| `--native-rng {source,restore}` | `source` は ERB の `INITRAND` と `DUMPRAND` によって本家形式の RANDDATA を同期します。`restore` は本家形式のセーブとともに乱数状態を自動で保存・復元します。省略時はリプレイの設定を引き継ぎ、新規セッションでは `source` を使います。 |
| `--allow-rng-reseed` | 旧形式の Python 乱数を使う JSON セーブを本家形式に書き出すとき、新しい SFMT 状態の生成を許可します。明示した場合にだけ有効です。 |

## 診断用 JSON ファイル

以下の出力は指定した場合に作成します。相対パスの基準は現在の作業フォルダーです。`game` と `--inputs` の相対パスも同じ基準です。出力ファイルの拡張子には `.json` が必要で、大文字と小文字は区別しません。通常の CLI では、バリアントの `ERB`・`CSV`・`.pyemuera` の外に置き、各出力先にはリプレイ入力とも重ならない別々のパスを指定します。書き込み時に親フォルダーがなければ作成します。たとえば `python PyEmuera.pyz "バリアントフォルダー" --check --report "reports/check.json"` は作業フォルダーの `reports` に出力します。

| オプション | 動作 |
| --- | --- |
| `--report FILE.json` | 静的な互換性調査の一覧と診断を出力します。通常プレイと `--check` で使えます。解析モードでは解析用のレポートを出力します。 |
| `--error-report FILE.json` | 実行時にエラーが発生し、出力先を使用できる場合に、エラーの詳細を JSON で出力します。 |
| `--session-report FILE.json` | ソースのハッシュ、到達した関数、保持件数に上限のある命令履歴、終了結果を記録します。 |
| `--record-inputs FILE.json` | 実際の入力テキストと再生用の情報を `PyEmueraInput1` 形式で記録します。共有前に内容を確認してください。 |
| `--profile-vm FILE.json` | プレイ中の VM の実行時間や後方分岐回数を計測します。計測は実行速度に影響します。 |
| `--trace-report FILE.json` | プレイ中に監視対象の変数値や関数への進入を記録します。キャラクター名や値を含む場合があるため、共有前に内容を確認してください。 |
| `--trace-vars NAMES` | 監視する変数名をカンマ区切りで指定します。`--trace-report` が必要です。既定は `TARGET,MASTER,ASSI,PLAYER` です。 |
| `--trace-functions NAMES` | 進入を監視する関数名をカンマ区切りで指定します。`--trace-report` が必要です。既定では関数名の指定はありません。 |
| `--overwrite-reports` | 診断用 JSON の既存ファイルの置き換えを許可します。既定では既存ファイルを出力先に指定するとエラーになります。解析ログの上書きは次節の規則に従います。 |

## 解析モード

```sh
python PyEmuera.pyz --analysis "バリアントフォルダー/ERB"
python PyEmuera.pyz --analysis "対象A.ERB" "対象B.ERB" --analysis-root "バリアントフォルダー" --analysis-log "reports/analysis.log" --report "reports/analysis.json"
```

| オプション | 動作 |
| --- | --- |
| `--analysis ERB_OR_FOLDER [ERB_OR_FOLDER ...]` | 1つ以上の ERB ファイルまたはフォルダーを引数の順に解析し、ゲームを開始せずに本家の解析モードに沿った記録を表示します。フォルダーを指定すると、その中の ERB ファイルが対象になります。サブフォルダーの検索とファイルの並び順はバリアントの設定に従います。 |
| `--analysis-root GAME` | 設定ファイルと `CSV` を読むフォルダーを指定します。省略時は最初の対象フォルダー（ファイルの場合はその親）から上位へたどり、`ERB` の親、または `CSV` を含むフォルダーを探します。 |
| `--analysis-log FILE.log` | 解析ログの出力先を指定します。既定は解析ルート直下の `Analysis.log` です。明示した相対パスは作業フォルダーが基準で、拡張子は `.log` です（大文字・小文字は不問）。ログは BOM 付き UTF-16LE、改行は CRLF です。既存ログは `--overwrite-reports` の指定にかかわらず上書きします。 |

解析ルートとログの指定には `--analysis` が必要です。このモードでは位置引数 `game`、`--check`、`--entry`、`--inputs`、`--session-report`、`--record-inputs`、`--profile-vm`、`--trace-report` は指定できません。`--encoding` と `--debug` が解析に適用され、`--report` と `--error-report` で JSON を出力できます。解析時のエラー用 JSON にはバリアント内のフォルダーを除外する検査が適用されないため、各 JSON はゲームデータの外に個別のパスを指定してください。解析ログは成功時の JSON レポートより先に書き込みます。

## JSON Lines API

`--jsonl-api` を指定すると、標準入力・標準出力で1行につき1つの JSON オブジェクトをやり取りするランタイム API を起動します。既定では無効です。通常どおり `game` を指定し、入力にはプロトコル対応クライアントを使います。`--jsonl-version` を省略すると v1、`--jsonl-version 2` を指定するとフレーム・画像・ホスト操作・入力を扱う GUI プロトコルになります。入出力は API 専用の経路で処理します。[v1 API](jsonl-api_ja.md) と [v2 GUI プロトコル](gui-protocol_ja.md) を参照してください。

## GUI と翻訳サービス

ゲームの標準入出力を GUI に接続するには `python PyEmuera.pyz "バリアントフォルダー" --jsonl-api --jsonl-version 2` を使います。`--jsonl-api` のみの起動は v1 です。翻訳は別プロセスで、たとえば `python PyEmuera.pyz --translation-jsonl --profile examples/translation/local-plamo3.json` として起動します。`--profile` で指定した設定は起動時に読み込みます。参照 Tk GUI では `--translation-profile PATH` で保存済み設定を指定できます。接続先の設定や有効化は GUI の **翻訳** メニューから行います。表示文やボタンを右クリックすると手動翻訳を要求しますが、`WAIT` 中は通常の右クリックがゲーム操作に使われるため、訳すときは Shift+右クリックを使います。`INPUTMOUSEKEY` 中の右クリックはゲームが受け取ります。[GUI の操作](gui-jsonl_ja.md)・[翻訳要求と応答](translation-jsonl_ja.md)

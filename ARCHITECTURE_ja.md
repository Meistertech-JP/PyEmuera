# PyEmueraの実行経路と責務

PyEmuera 3.5.0 の入口から、評価・状態変更・出力・保存・失敗を追うための案内です。文字列の直接比較は二つの文字列の文脈を同時に評価するモデル、並べ替えは .NET Framework 相当の実装を使います。以下のパスは、ソース一式のフォルダー（`pyemuera/` があるフォルダー）からの位置です。

## 入口から実行まで

単体 pyz は内蔵の `__main__.py` から `pyemuera/launch.py` に入ります。対話的な引数なし起動と明示した GUI は Tk を開き、同じ処理系と pyz で JSONL v2 の子を起動します。通常の位置引数、リダイレクト、解析、自動処理、サービスは Tk の初期化前に分岐します。暗黙起動時だけ、Tk 初期化失敗から端末版へ移ります。GUI から CLI への切替では、利用者の確認と端末・起動先の事前確認を行い、元のランタイムの終了を確認してからゲームを起動し直します。VM の状態は引き継ぎません。

| 段階 | 主な担当モジュール | 読むべき契約 |
|---|---|---|
| CLI選択・引数・報告先 | `pyemuera/cli.py` | 通常実行、analysis、checkを分岐。既定encoding auto、max-steps 0 |
| 原バイトの読み込み | `pyemuera/source_encoding.py` | BOM優先、BOMなしCP932、不正列とEOFの本家契約 |
| ロード・関数登録 | `pyemuera/program.py`、`pyemuera/load_registration.py` | ソース位置・登録・静的診断。ユーザー関数やRANDを静的に実行しない |
| 宣言・引数の静的確認 | `pyemuera/load_arguments.py`、`pyemuera/custom_function_arguments.py` | 個数→型→descriptor等の既存優先順。動的値の評価と分ける |
| 宣言表と接続検証 | `pyemuera/registry.py`、`pyemuera/dispatcher.py` | 閉じたJSON定義。familyから静的ownerへ接続。legacy fallbackを復活させない |
| VMと式評価 | `pyemuera/runtime.py`、`pyemuera/expr.py`、`pyemuera/builtins.py` | 呼出しframe、PC、REF、短絡、評価順、RNG、副作用 |
| 各命令family | `pyemuera/dispatcher.py`と`pyemuera/specs/commands.json` | 命令に対応するowner。VM controlはVMが処理。個別の契約は `--describe 命令名` で表示 |
| 直接Python API | `pyemuera/commands.py`、`pyemuera/direct_commands.py` | 通常VMと歴史的な直接APIの契約を無条件に統一しない |

ERBをPython evalとして実行しません。構文・ASTを解釈し、参照の解決、値の評価、変更のcommitを各ownerで扱います。どの段階で失敗したかによって保持すべき先行副作用が異なるため、検査を先頭へ移して「安全な処理」に変えることも互換性変更です。

3.0.0の高速化でも、既定の式評価は `VM.eval_node` → `expr.evaluate` → 変数参照・関数呼び出しという明示的な経路を維持しています。変数参照・添字・代入では、純粋な重複検査を局所的に省いたため一部の処理をインライン化していますが、実行時の参照先・寸法・添字を固定しません。表示、保存、照合、命令familyの責務を評価器へ集約せず、評価・書き込み・例外の順序をソースで追える構造を保ちます。実験用のクロージャ評価器は既定にせず、選択はVM構築時に行います。

## 端末、外部フロントエンド、翻訳の境界

| 入口 | 実行経路と責務 |
| --- | --- |
| CLI | VM がバリアントを実行し、Console が論理履歴を管理して端末へ出力します。 |
| JSONL v1 | `pyemuera/jsonl_api.py` が標準入出力でテキストの状態・選択肢・変数と入力操作を公開します。 |
| JSONL v2 | `pyemuera/jsonl_v2.py` がセッションを管理します。VM は原文・待機・入力判定を保持し、ホストに表示領域や文字幅を問い合わせてフレームとクリック範囲を決定します。設定保存・デバッグ操作は `v2_controls.py` と `v2_debug.py` が扱います。 |
| GUI | `tools/reference_gui/` は別プロセスの Tk クライアントです。ランタイムとは v2 で通信し、フォント測定、描画、入力イベント、ダイアログ、診断への応答、外部エディターの起動、マクロと翻訳表示を担当します。GUIの言語と翻訳設定はユーザーのPyEmuera設定に保存します。 |
| 独立翻訳サービス | `--translation-jsonl` は別プロセスで `pyemuera/translation/` を起動します。GUI が翻訳対象の表示文を渡し、サービスが選択した接続先へ要求します。訳文は GUI の表示に使い、ERB の原文・入力値・保存状態を保持します。 |

通信手順と保存を伴う操作は [v2 仕様](docs/gui-protocol_ja.md)、翻訳先の選択とキーの扱いは [翻訳サービス仕様](docs/translation-jsonl_ja.md) を参照してください。

## 画像の読み込みから描画まで

1. 端末では一部の画像命令がメモリー上の画素やスプライトを扱います。画像を表示するには JSONL v2 と描画ホストを使います。GUI は Tk クライアントです。
2. Windows の `raster_windows.py` は GDI+ を呼び出し、対応する処理では BGRA のバッファーを利用します。ポータブル経路は `raster_stdlib.py`、`jpeg_stdlib.py`、`image_*.py` などが復号を分担します。CMYK・YCCK JPEG の表示色は `jpeg_cmyk.py` が[独立に測定した変換表](docs/cmyk-calibration_ja.md)から求めます。
3. WMF・EMF の文字は描画命令の順に、座標変換、配置、色、背景、クリップを適用します。`metafile_text.py` と `metafile_fonts.py` は利用可能なフォントから字形を得ます。TrueType の処理は Python で行い、CFF アウトラインには利用できる場合に限りシステムの FreeType を使います。フォントの違いは字形、幅、画素に影響します。
4. `jsonl_v2_frames.py` と `v2_assets.py` がフレーム差分と画像参照を管理します。通信する画素は RGBA8 です。`tools/reference_gui/chunks.py` が分割データを取得し、クライアントが世代を確認して描画後に `frame.ack` を送ります。取得に失敗したフレームへの応答と描画は行いません。詳しくは [転送仕様](docs/gui-protocol_ja.md)と[形式ごとの制限](docs/gui-jsonl_ja.md)を参照してください。

## GUI の受信と再描画

Windows では、通信が続く間だけ、Tk を所有するスレッドが入力やメッセージを待ちます。受信スレッドは上限付きキューへ格納した後、待機中のスレッドに WM_NULL を送ります。通知にはデータを載せません。待機の指定は最長 1 ms で、実際の遅延は OS のスケジューリングにも依存します。待機中に Tk のコールバックは呼びません。Windows の通知を使えない場合は Tk のタイマーで受信を確認します。連続処理中も約 4 ms ごとにタイマーへ戻り、アイドル処理に順番を渡します。

Tk 画像の更新は別の画像を用意してから反映します。変更箇所が上下に離れた大きな画像では、変更のない行が最も長く続く部分を境に分け、合計が高さの 4 分の 1 以内なら最大 2 領域だけを変換します。元の画像の複写は残ります。処理が失敗しても、表示中の画像に書き込みません。

圧縮を使うかどうかはチャンク内の 8 か所を標本として見積もります。復元後の画像の検査、全量への切替、描画完了後の ACK は同じ手順です。

## 特に順序を維持する処理

`registry.validate_document`はdocumentのschemaを検査し、登録時の挿入順で各entryを検査し、全entry成功後にfreezeします。JSON読込時の重複キーは`_unique`、syntax closer→expression bindingの相互参照は`_validate_cross_references`が担当します。未知キー・未知kindの既存扱いをリファクタリングで厳格化しません。同時に複数の誤りがある場合の最初の診断を保持します。

`custom_function_arguments`の個数境界は、CSV scalar→CSV numeric/STRFIND→RANGE→FINDELEMENT→既定の先勝ち順です。集合の重なりを考慮し、辞書へ機械的に置き換えません。count検査を型・REF・動的評価より後へ移しません。

通常の代入、複合代入、命令の順次更新はそれぞれ本家の評価順を持ちます。途中で配列範囲外となった場合の先行書き込み、RNGの消費、RESULTの保持まで試験対象です。後置演算子やREFは値キャッシュへ変換しません。

3.5.0 の画像経路では、viewport が選択された接続でクライアントが `asset.delta` を通知すると、変更範囲または単色画素表現で動的 RGBA8 画像を転送できます。`asset.zlib` は明示的に対応したクライアントへのチャンク圧縮です。差分世代と CRC32 を照合し、適用できない場合は全画像を読み直します。Tk の画面更新では画像オブジェクトの保持を抑えます。差分量や圧縮率によって転送・展開コストが変わるので、これは単一の描画速度値へ換算できません。

## Consoleの二層

`pyemuera/console.py`は利用入口と処理順、`pyemuera/console_history.py`は論理行・罫線由来・履歴操作、`pyemuera/terminal_frame.py`は物理フレーム、`pyemuera/printing.py`と`pyemuera/display_elements.py`は表示要素と文字幅の投影を担当します。

logical lines・pending・logsとstdout bytes・ANSI・cursor・repaintを別軸で観測します。`write`/`flush`故障時の更新境界は `tests/test_r43_console_failures.py` などのテストで確認しています。物理表示を直すためにERB文字列やOUTPUTLOGを正規化しません。

## ソートと文化比較

`pyemuera/sort1824.py`はFramework List capacity・introsort・tie順序・比較後の順次書き込みを所有します。`pyemuera/collation1824.py`は比較器の選択、`pyemuera/collation_windows.py`はWindows NLS ABI、`pyemuera/collation_portable.py`は固定ja-JPの重みstreamと比較、`pyemuera/collation_jamo.py`はL/V/T文脈解釈を所有します。

UTF-16単位、文脈Jamo、expansion、記号word sortをUnicode正規化へ一括置換しません。文化規則をソート本体へ埋め込まず、行番号や対象fixtureの特別扱いをしません。Windows 10のflat表と保存済みの実測で制約した一般モデルを使い、旧Windowsのtransition疑似コードを現代の内部実装と同一視しません。文脈境界と記号位置には推定部分があり、既知の制限は[互換性資料](COMPATIBILITY_ja.md)に記載しています。公開NLSデータの由来は[Microsoft notice](THIRD_PARTY_MS_NLS_NOTICE_ja.md)に保持します。

## 保存・RNG・解析

`pyemuera/save_commands.py`は保存命令の評価とRESULT/flow、`pyemuera/persistence.py`と`pyemuera/native_store.py`は`.pyemuera`への保存・検証・復元、`pyemuera/random1824.py`は本家SFMTとRANDDATAの契約を担当します。原本sav保護、復元前の全体検証、atomic writeを保持します。

`pyemuera/analysis_mode.py`は本家式の非実行解析とログ投影、`pyemuera/audit.py`はCLIの静的インベントリです。静的診断を生成するためにバリアントを進行したりRNGを消費したりしません。analysisとcheckは別の利用入口です。

## 内部状態を追う

VM/Consoleの遅延キャッシュと補助属性は、creator・reader・writer・寿命・依存・無効化・途中失敗の観点で扱います。未生成と空辞書の区別、初回アクセス時のimport、private scope/REFのlive値を保ちます。キャッシュの管理主体や無効化を変更する作業は構造的リファクタリングとして独立に比較し、書式AST一致だけで安全と判断しません。

## 改修の入口

互換性の修正では、本家ソースの読み取り・本家の実行結果・.NET Framework の実測・推定モデルを区別し、根拠を[互換性資料](COMPATIBILITY_ja.md)と[参照資料一覧](SOURCES.md)で確認してください。各モジュール冒頭のdocstring、本家C#への参照、短絡・境界・副作用の理由を示すコメントを残します。テストの実行方法は、ソース一式に同梱の `README_DEVELOPERS_ja.md` を参照してください。

## Windowsの入力・出力モード境界

入力reader、SIGINT/SIGBREAKの配送、EOF、キャンセルは `pyemuera/cli_interrupts.py` と入力系モジュールが所有します。Consoleのstdout modeはstdin modeと別の資源として扱い、取得・エンジンによる変更・終了時の復元・API失敗をそれぞれ扱います。テスト環境での確認は、Windows実機での人間のキー操作やIMEの確認とは別のものです。

## 再現可能ビルド

`tools/build_pyz.py` と互換CLI `build_zipapp.py` は同じビルダーを使用します。`pyemuera/`、`licenses/`、同梱文書9点（`LICENSE`、`README_ja.md`、`ARCHITECTURE_ja.md`、`COMPATIBILITY_ja.md`、`SOURCES.md`、`THIRD_PARTY_NOTICES.md`、`THIRD_PARTY_MS_NLS_NOTICE_ja.md`、`SOURCE_AUDIT_1824.json`、`SOURCE_AUDIT_1824_v24.json`）、GUI の固定ファイル一覧、翻訳プロファイル 4 点、固定の`tools/zipapp_inputs/__main__.py`を読み、順序・時刻・ZIP属性・DEFLATE level 9を固定します。pyzに自身のSHAや生成時刻を埋め込みません。同一Python/zlibをビルド条件とし、異なるクリーンディレクトリで全バイトを照合します。

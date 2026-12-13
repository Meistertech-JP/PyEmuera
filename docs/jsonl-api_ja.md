# PyEmuera 3.5.0 JSONL API v1

[English](jsonl-api.md)

画像やマウス入力を扱うフロントエンドには [GUI プロトコル v2](gui-protocol_ja.md) を使用します。表示テキストの翻訳には[翻訳サービス](translation-jsonl_ja.md)を利用できます。

## 起動と通信

3.5.0 開発版の単体 pyz では、`--jsonl-api` でランタイムだけを起動します。版の指定を省略した場合も `--jsonl-version 1` を付けた場合も v1 です。`--gui`、`--cli`、`--translation-jsonl` は併用できません。ゲームのパスだけを渡すと通常の CLI で起動します。

```sh
python PyEmuera.pyz "variant-folder" --jsonl-api
```

ローカルの子プロセスとして起動し、標準入出力で UTF-8 の JSON オブジェクトを 1 行ずつ送受信します。ゲームの文字出力や診断は JSON のフィールドに入ります。最初の `hello` から `session` を取得します。プロトコルは `pyemuera.jsonl.1` です。プロセスごとにセッションを一つ持ちます。

リクエストには `protocol`、`session`、空でない文字列の `id`、`method`、`params` を入れます。引数のないメソッドには `{}` を渡せます。送信ごとに改行を付け、送信側のバッファをフラッシュします。たとえば `input_wait` で revision 1 を受け取ったときに整数 9 を送るには次のようにします。`example` は実際のセッション ID に置き換えます。

```json
{"protocol":"pyemuera.jsonl.1","session":"example","id":"play","method":"input","params":{"revision":1,"value":{"type":"integer","value":"9"}}}
```

応答は `id` で対応付けます。成功は `type: "result"`、`ok: true` で、データは `result` に入ります。失敗は `type: "error"`、`ok: false` で、`error.code` と `error.message` が付きます。応答の間に `type: "event"` が届くことがあります。

## 状態と入力

`hello` の revision は 0 です。状態は `starting`、入力待ちの `input`、実行中の `running`、正常終了の `exited`、失敗の `error`、閉鎖の `closed` です。次の待機を知らせる `input_wait`、終了・失敗を知らせる `session` などのイベントには状態のスナップショットが付きます。

新しい入力待ちや終端への遷移で revision が進みます。入力を受け付けると同じ revision のまま `running` になり、消費済みの待機は状態に表示されなくなります。一つの待機に送れる値は一つです。期限付き入力ではゲームの期限が進み続け、期限に達するとコマンドの既定動作に従います。

| メソッド | 引数と応答 |
| --- | --- |
| `get_state` | 引数なし。状態、revision、文字出力 `output`、選択肢 `choices`、エラー情報 `error` を返します。入力待ちでは `input.kind` と `input.revision` も返します。 |
| `get_choices` | 引数なし。`result.choices` に、現在の入力が受理できる表示中のボタンの `id`、`revision`、`label`、型付きの `value` を返します。待機していなければ空です。ID の番号には欠番があり得ます。文字で表示しただけのメニューはボタンになりません。 |
| `get_variable` | `name` を渡すと `result.variable` に `name`、`type`、`value` が入ります。添字には範囲内の整数リテラルを使います。 |
| `get_range` | 通常の一次元配列の `name`、0 始まりの `offset`、0〜100 の `count` を渡します。`result.range` に `name`、`type`、`dimensions`、`offset`、実際の `count`、`values` が入ります。末尾で切り詰められ、長さと同じ offset は空の範囲です。キャラクター配列、REF 別名、特殊変数は対象外です。 |
| `input` | 現在の `revision` と、`value: {"type":"integer","value":"9"}` のような型付き値、または `choice: "choice-1"` を渡します。受理時は `running` の状態を返します。 |
| `resume` | 引数なし。現在の状態を返します。 |
| `shutdown` | 引数なし。セッションを閉じて最終状態を返します。 |

変数・配列・選択肢の整数値は符号付き 64 ビットの十進文字列で返ります。入力の整数値には JSON 数値または十進文字列を使えます。JavaScript の安全な整数範囲を超える場合は文字列を送ってください。文字列は `type: "string"` を使います。

空の Enter は待機の型を指定し、`value` に空文字列を渡します。コマンドの既定値や期限に従います。既定値のない整数待ちや空白だけの整数入力では `invalid_input` が返り、待機は維持されます。

## エラーと終了

入力時は、終端なら `session_closed`、入力待ちがなければ `not_waiting`、待機の revision が変わっていれば `stale_revision` が返ります。古い入力は再送せず、最新の状態と選択肢を取得してください。型・値・選択肢 ID が不正なら `invalid_input`、変数や添字・範囲が不正なら `invalid_variable` です。ゲーム状態の準備前の変数照会は `not_ready` になります。

リクエストの問題は `invalid_json`、`invalid_request`、`protocol_mismatch`、`unknown_session`、`unknown_method` で識別できます。内部例外は `internal_error` です。構文エラーなどで ID を取得できなければ、エラー応答に `id` は付きません。

通常は `shutdown` の応答を受け取ってからプロセスの終了を待ちます。入力待ちでの明示終了は `E_INPUT_EOF` を発生させず、既に発生したゲームエラーは最終状態に残ります。標準入力を閉じると最後に `eof` イベントが届きます。入力待ちで EOF になると `E_INPUT_EOF` です。正常終了のコードは 0、ゲームエラーは 1 です。ホストによる中断は `interrupt` イベントの `E_INTERRUPTED` を伴い、プロセスの終了コードは 130 です。中断済みのセッションへの要求は `interrupted` を返します。

## Python と Node.js の実行例

[Python](jsonl-example.py) と [Node.js](jsonl-example.mjs) のクライアントは、同梱の「ぱみゅーら散歩帳」の最初の入力待ちで状態・選択肢・`RESULT` を読み、整数 9 を送信して終了します。タイトルメニューは文字出力なので、選択肢一覧は空です。ソースのルートで実行してください。1 行目は API の直接起動、2 行目と 3 行目は各クライアントの実行例です。実行用 ZIP ではバリアントのパスは `sample` です。クライアントのサンプルコードはソース版にあります。

```sh
python PyEmuera.pyz examples/smoke --jsonl-api
python docs/jsonl-example.py PyEmuera.pyz examples/smoke
node docs/jsonl-example.mjs python PyEmuera.pyz examples/smoke
```

環境に応じて `python` を `python3` に置き換えてください。API の回帰試験は `python -X utf8 -m unittest discover -s tests -p test_jsonl_api.py` で実行できます。

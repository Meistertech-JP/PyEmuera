# 独自GUIから使う翻訳JSONL

PyEmuera 3.5.0 翻訳仕様 · [English](translation-jsonl.md) · [正式 GUI の使い方](gui-jsonl_ja.md)

翻訳を有効にするフロントエンドは、ゲームと翻訳の二つの子プロセスに接続します。ゲーム側から原文の表示ノードを受け取り、プレイヤーの入力をゲーム側へ返します。翻訳側には選んだノードを通知し、非同期で返る訳文を原文に対応付けます。期限付き入力でも翻訳を待たずにゲームフレームを描画し、提示確認を返してください。[ゲーム側の GUI プロトコル](gui-protocol_ja.md)

## 起動

正式 GUI は同じ Python と単体 pyz から、接続確認や翻訳の有効化に合わせて `--translation-jsonl` で翻訳用の子プロセスを起動し、`configure` で設定を渡します。内蔵のプロファイルを使う場合、ゲーム側に `examples/` は不要です。翻訳欄の表示・非表示、分離・再結合、書体や色の変更は GUI 内の操作です。欄を隠しても翻訳要求は止まりません。

以下は外部プロファイルを読み込んで翻訳サービスだけを起動する例です。1 行目は実行用 ZIP の展開先、2 行目はソースツリーから実行します。`--profile` はファイルシステム上のパスを受け取ります。`--gui`、`--cli`、`--jsonl-api` は併用できません。実行中のゲームごとに翻訳サービスを一つ起動し、標準入力を開いたまま使います。

```sh
python PyEmuera.pyz --translation-jsonl --profile examples/translation/local-plamo3.json
python run_pyemuera.py --translation-jsonl --profile examples/translation/local-plamo3.json
```

`--translation-jsonl` だけでも起動できます。最初に届く `type:"hello"` には `protocol:"pyemuera.translation.1"`、7つのメソッド、状態、`profile_generation` が含まれます。profileを省略した直後の世代は `"0"`、有効なprofileを指定して起動した場合は `"1"` です。起動時のprofileが不正なら `id:null` のエラーを出力し、終了コード2で終了します。

## プロバイダーと検証範囲

サービスは DeepL、OpenAI の chat/completions、OpenAI 互換 API に対応します。正式 GUI では DeepL Free／Pro、OpenAI、LM Studio（PLaMo Translate または他のチャットモデル）、その他の OpenAI 互換 API を選べます。`profile` には通信方式、接続先、モデル、言語、必要なプロンプトを指定します。認証情報は別に渡し、GUI から書き出すプロファイルにはキーの実値を含めません。同梱の PLaMo 3 プロファイルの出力上限は 1,024 トークンです。[GUIの設定とキーの保存](gui-jsonl_ja.md#表示文を翻訳する)

3.2.0 の開発ビルド `e821a0802ecaaac207c1a0e0c5f52e010808556dd7903c5cacbb5a087db82117` で DeepL Free、LM Studio の PLaMo Translate、OpenAI の公式 API に接続し、それぞれ双方向の翻訳を確認しました。記録はソース版の `dev/3.2.0/acceptance.jsonl` にあります。3.2.0 の正式回帰（pyz `72db8900…`）では、ローカルの模擬サービスとテスト用の認証情報で要求と応答を確認しました。3.5.0 での接続可否は、DeepL Pro やその他の互換 API も含め、使用する設定で個別に確認してください。

通信はUTF-8のJSONオブジェクトを1行に一つ、末尾にLFを付けて送ります。要求ごとにflushし、標準出力は専用の読み取りスレッドなどで継続して読みます。標準エラーは別に扱います。要求にはクライアントが決める `id`（整数または256文字以内の文字列）、`method`、オブジェクト `params`（省略時は `{}`）を使います。`protocol` は省略可能で、指定する場合はサービスの値に合わせます。応答待ちの要求にはそれぞれ異なるIDを割り当ててください。1要求は改行込みで1 MiBまでです。

次のPython例は、ソース版・pyz版どちらのエンジンパスでも使えます。次節の例では `start_translation(engine, None)` で起動します。GUIのイベントループで `inbox` から受信済みのメッセージを取り出します（`None` はEOF）。`send` は一つのI/O処理側から呼び、要求の順序を保ちます。

```python
import json
import queue
import subprocess
import sys
import threading


def start_translation(engine, profile):
    args = [sys.executable, str(engine), "--translation-jsonl"]
    if profile is not None:
        args.extend(["--profile", str(profile)])
    child = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    inbox = queue.Queue()

    def read_stdout():
        try:
            for line in child.stdout:
                inbox.put(json.loads(line.decode("utf-8")))
        finally:
            inbox.put(None)

    threading.Thread(target=read_stdout, daemon=True).start()
    return child, inbox


def send(child, request_id, method, params):
    msg = dict(protocol="pyemuera.translation.1", id=request_id, method=method, params=params)
    child.stdin.write((json.dumps(msg, ensure_ascii=False) + "\n").encode("utf-8"))
    child.stdin.flush()
```

## 表示フレームから訳文を組み立てる

次の例では**profileを省略して起動**します。LM Studioが公開している実際のモデルIDを指定して次の1行を送り、要求1の成功応答から `result.profile_generation` を保持します。

```jsonl
{"protocol":"pyemuera.translation.1","id":1,"method":"configure","params":{"profile":{"id":"local-plamo3","transport":"openai_completions","base_url":"http://127.0.0.1:1234/v1","model":"plamo-3-translate-2b","prompt_profile":"plamo3_translate","source_lang":"ja","target_lang":"en","max_tokens":1024}}}
```

PLaMo 3 の同梱プロファイルの出力上限は 1,024 トークンです。GUI で保存済みの既定接続先・既定モデルの PLaMo 3 設定は、上限が旧既定値の 192 の場合、読み込み時に更新します。JSON から手動で読み込むプロファイルの上限は指定どおりです。応答が上限に達した場合は、途中までの訳文を表示せずエラーを報告します。

ゲームから、同じ論理行の得点ラベルと数値が二つの装飾付きノードとして届いたとします。GUIはノードを表示順に並べ、公開APIのIDと改訂番号を渡します。例の `demo` や各番号には、実際にはランタイムから受け取った値を使います。

```jsonl
{"protocol":"pyemuera.translation.1","id":2,"method":"observe","params":{"session":"demo","epoch":"1","nodes":[{"node_id":"8.0","node_revision":"2","type":"text","logical_line_id":"8","text":"得点 "},{"node_id":"8.1","node_revision":"2","type":"text","logical_line_id":"8","text":"12"}],"deleted":[],"visible":["8.0","8.1"],"stable":"input"}}
```

次は返ってくるレコードの例です。要求2への応答で受付件数とjob IDを取得し、`translation.result` イベントで訳文を受け取ります。訳語はproviderによって変わります。イベントが受付応答より先に届くこともあるため、要求への応答は `id`、jobイベントは `job_id` で振り分けます。`seq` は翻訳サービス内の通番です。

```jsonl
{"protocol":"pyemuera.translation.1","type":"result","id":2,"ok":true,"result":{"job_ids":["job-1"],"queue_full":0,"profile_generation":"1"}}
{"protocol":"pyemuera.translation.1","type":"event","event":"translation.result","seq":"3","job_id":"job-1","target":{"session":"demo","epoch":"1","node_id":"8.0","node_revision":"2"},"source_refs":[{"node_id":"8.0","node_revision":"2"},{"node_id":"8.1","node_revision":"2"}],"profile_generation":"1","source_text":"得点 12","translated_text":"Score 12","target_lang":"en","overlays":[{"node_id":"8.0","node_revision":"2","field":"text","text":"Score "},{"node_id":"8.1","node_revision":"2","field":"text","text":"12"}],"cached":false}
```

次の二つの関数は、ゲームのフレーム更新と翻訳イベント受信の際に使えます。取得が完了した `display.snapshot`、GUIで見えているID、GUIの表示文書から削除したIDを渡します。`current_nodes` は**現在の**ノードを `node_id` で引ける辞書です。採用した訳文は `source_refs` と一緒に組単位で保持し、次のフレームでも照合します。一部でも古くなれば、その組の訳文をすべて取り下げます。profile切替中は訳文の反映を止めて旧表示をクリアし、`configure` の成功応答で新世代を受け取ってから現在のフレームを再度 `observe` します。

```python
def observe_params(session, epoch, snapshot, visible_ids, removed_ids, stable):
    return {
        "session": session, "epoch": epoch,
        "nodes": snapshot["nodes"], "deleted": list(removed_ids),
        "visible": list(visible_ids), "stable": stable,
    }


def overlay_for(event, session, epoch, generation, current_nodes):
    if event.get("event") != "translation.result":
        return None
    target = event["target"]
    if (target["session"], target["epoch"], event["profile_generation"]) != (
        session, epoch, generation
    ):
        return None
    for ref in event["source_refs"]:
        node = current_nodes.get(ref["node_id"])
        if node is None or node["node_revision"] != ref["node_revision"]:
            return None
    refs = {(r["node_id"], r["node_revision"]) for r in event["source_refs"]}
    parts = event["overlays"]
    if not parts or any((p["node_id"], p["node_revision"]) not in refs for p in parts):
        return None
    return {(p["node_id"], p["field"]): p["text"] for p in parts}
```

返されたフィールドを別の訳文欄や表示用のオーバーレイに描きます。装飾、位置、クリック判定、型付きボタン値には元のノードを使います。`field` は `text`、`title`、`label`、`spans.0.text` などの表示ノード内のパスです。このパスは訳文の辞書のキーとして使えます。入力文字列はそのままゲームへ返します。ERB変数、セーブ、HTMLの読み戻し、OUTPUTLOGはランタイムが管理します。

## 要求とイベント

| メソッド | 指定する値と応答 |
| --- | --- |
| `configure` | 初回は `profile` に完全なprofileオブジェクトを指定します。以降は現在のprofileを再利用できます。`params` 直下の `source_lang` と `target_lang` はprofileの言語を上書きします。ほかに `auto`（既定true）、`output_mode`（既定 `separate`、または `replace`）、`context`（既定は空）、`protected_terms`（各1〜256文字、最大256件）、`debounce_ms`（既定250、範囲0〜60000）を指定できます。省略したサービス設定は保持されます。別profileへ切り替える場合も、以前の文脈を外すには `context:""` を渡します。応答は `profile_generation` と `target_lang` です。表示モードに応じた描画はGUI側で行います。 |
| `observe` | `session` と `epoch` は必須です。`nodes` は追加・更新、`deleted` は削除するIDです。更新一覧から省いただけの既存ノードは保持されます。`visible` は現在可視のID配列で、スクロール時にも更新します。`true` なら今回渡したノード、`false` なら空集合です。`stable` は真偽値または `input`、`key`、`page`、`printw`、`timed` です。表示内容を変更する際は安定状態も渡してください。省略して内容が変わると安定フラグは解除されます。応答には `job_ids`、上限超過件数 `queue_full`、`profile_generation` が入ります。 |
| `submit` | 手動選択です。`target` は `session`、`epoch`、`node_id`、`node_revision` の組です。観測済みノードは完全一致する `source_refs` や `source_text` で候補を絞り、その中の `unit_index`（既定0）を選べます。新規の単独対象は `source_text` を指定し、`source_refs` を省略します。`context` でそのjobの文脈を上書きできます。応答は `job_id` です。同じ対象・文脈の処理中jobがあれば、優先度を上げて再利用します。 |
| `cancel` | `job_id`、完全な `target`（構成ノードのいずれか）、`profile_generation` のうち一つを指定します。応答の `cancelled` は取り消したjob IDの配列です。該当する処理中・待機中のjobがなければ空配列です。 |
| `get_status` | `{}` を送ると `configured`、`profile_generation`、言語、`output_mode`、`queued`、`busy_workers`、`workers`、`queue_limit`、`cache_entries`、`cache_limit`、`last_error`、`closed`、`probing`、現在の世代の直近の `probe`（なければnull）が返ります。`configured` はprofileがローカル検証を通ったことを示します。 |
| `probe` | `{}` で選択中の接続先を調べます。ゲームの文章は送信しません。応答は元の要求IDに対応します。接続先ごとの結果フィールドは後述します。 |
| `shutdown` | `{}` で保留中のjobを取り消し、`{"closed":true}` を返します。GUIはEOFまで出力を読んで子プロセスの終了を回収します。標準入力を閉じた場合もサービスは終了します。 |

`session` と `node_id` は1〜256文字の文字列です。`epoch` と `node_revision` は符号のない10進**文字列**です（32桁以内、`"0"` 以外は先頭ゼロ不可）。`profile_generation` も返された文字列のまま扱います。`observe` 1回につき追加・更新ノードと削除IDは合計4096件までです。保持する表示文書は4096ノード、抽出した本文の合計は1,048,576文字までです。1 jobの上限は原文65,536文字、1024部分です。

### 右クリックと手動要求の応答

翻訳を有効にしてキャンバス上の表示ノードを右クリックすると、正式 GUI はそのノードの `target` を翻訳子プロセスへ送ります。`WAIT` 系の待機で翻訳を要求するには Shift+右クリックを使います。`INPUTMOUSEKEY` 待ちではゲーム側が右ボタンを受け取ります。独自 GUI では同じ要求をメニューやショートカットに割り当てられます。手動要求だけを使う場合は翻訳サービスの `configure` の `params` に `"auto":false` を指定し、表示ノードは引き続き `observe` で渡します。

上例の数値側のノードを選ぶ要求が1行目です。2行目以降は取消、ページ削除の通知、状態照会、終了の各要求です。

```jsonl
{"id":3,"method":"submit","params":{"target":{"session":"demo","epoch":"1","node_id":"8.1","node_revision":"2"}}}
{"id":4,"method":"cancel","params":{"target":{"session":"demo","epoch":"1","node_id":"8.1","node_revision":"2"}}}
{"id":5,"method":"observe","params":{"session":"demo","epoch":"1","deleted":["8.0","8.1"],"visible":[],"stable":"page"}}
{"id":6,"method":"get_status","params":{}}
{"id":7,"method":"shutdown","params":{}}
```

次の1行目は要求 3 が同じ文について処理中の `job-1` を再利用した場合の応答です。`id` で要求を、`job_id` で翻訳イベントを識別します。訳文は前節の `translation.result.overlays` に入ります。文の最初のノードがイベントの `target` になるので、クリックしたノードとは異なる場合があります。完了済みの job を取り消すと `result.cancelled` は空配列です。2行目はページ削除後に同じ対象を `id:"late-click"` で再送した場合の応答です。

```jsonl
{"protocol":"pyemuera.translation.1","type":"result","id":3,"ok":true,"result":{"job_id":"job-1"}}
{"protocol":"pyemuera.translation.1","type":"error","id":"late-click","ok":false,"error":{"code":"stale_target"}}
```

翻訳が有効で、セッション・epoch・プロファイル世代が一致し、全 `source_refs` が現在のノードの版を指す場合だけ描画します。構成ノードの一つが変わったら、その文の表示済みの訳もまとめて取り下げます。

受理したjobは `translation.queued`、開始した場合は `translation.started` を送り、最後に `translation.result`、`error.code` 付きの `translation.failed`、または `reason` 付きの `translation.cancelled` を1回送ります。取消理由は `requested`、`display_changed`、`profile_changed`、`shutdown` です。各イベントには `job_id`、`seq`、`target`、`source_refs`、`profile_generation` が付きます。要求の拒否は `type:"error"`、`ok:false`、`id`、`error.code` で返り、要求を識別できないときは `id:null` です。代表的な要求エラーは `invalid_profile`、`not_configured`、`stale_target`、`stale_revision`、`stale_epoch`、`queue_full` です。

## 対象選択、キャッシュ、取消

分割PRINT、条件分岐、変数展開を終えた隣接テキストノードは、`logical_line_id`（または明示した `paragraph_id`）と言語が一致し、結合可能なら一文になります。装飾の境界ごとに訳文フィールドが返ります。ボタンやtooltipは個別の翻訳単位です。自動モードは安定点で可視の自然文を対象とし、statusと明示した文は更新が落ち着くと処理できます。`lang`（省略時は設定した原文言語）が訳先言語と同じなら、その言語への自動翻訳は省かれます。明示的に翻訳したい場合は `submit` を使えます。

サービスは送信前に、部分間の境界、認識した数値・識別子、ゲージ、配置用空白、指定した保護語をマーカーに置き換えます。返答のマーカーが欠落、重複、順序変更された場合は `token_mismatch` になります。失敗時は原文を表示し続けます。HTTPエラー、拒否、途中切れ、空出力、不正な応答は失敗jobとして返ります。`error.code` で `auth`、`quota`、`rate_limit`、`unsupported_model`、`connection`、`timeout`、`truncated`、`invalid_response` などを区別できます。

CLI起動時はworkerが1個、未開始キューが128件です。手動選択、可視対象の順に優先します。`observe` が上限超過を返したら、空きができた時点で引き続き必要な対象を再度 `observe` します。成功訳は最近使用した順に最大256件をメモリに保持し、ヒット時は結果に `cached:true` が付きます。キーには正規化済みprofileの設定（接続先、モデル、言語、prompt、用語集IDなど）、文脈、保護語、原文とその区切りが入ります。ノードIDが変わっても条件が一致すれば訳文を再利用できます。失敗・遅着した結果は登録されません。再起動でキャッシュは消えます。

各jobは受付時の設定を保持します。設定を変更すると世代が進み、既存jobが取り消されます。構成ノードの更新・削除、セッションやepochの切替でも対象の訳文は無効になります。job全体の期限にはキューの待ち時間も含まれます。取消を受理した時点で結果の適用は止まりますが、開始済みの同期HTTP処理は戻るまでworkerを占有することがあります。取消や `deadline_exceeded` の後で `busy_workers` が1のままでも、ゲームの入力処理とフレーム受領は続けてください。

## Provider profile

profileはUTF-8のJSONオブジェクトです。`id`、`transport`、`base_url` は必須で、`id` には空でない名前を付けます。OpenAI互換の2方式では `model` も必須です。原文・訳先言語の既定は `ja` と `en` です。`base_url` には配下のパスを含められ、DeepLは末尾の `/v2`、OpenAI互換方式は `/v1` を省略できます。URLに埋めた認証情報、クエリ、フラグメントや、未定義のprofileフィールドはエラーになります。

| 方式と設定例 | 翻訳・接続確認 |
| --- | --- |
| `deepl` · [DeepL Free](../examples/translation/deepl-free.json) | `POST /v2/translate` にJSONの `text[]`、大文字の言語コード、指定時には `context` と `glossary_id` を送ります。`api_key_env` が必須です。アダプターは1回につき最大16部分、エンコード後のリクエスト本文128 KiB以内に分割します。`probe` は `GET /v3/languages?resource=translate_text` を呼び、`source_languages` と `target_languages` を返します。 |
| `openai_chat` · [OpenAI](../examples/translation/openai.json) | `POST /v1/chat/completions` を使い、`prompt_profile` は `generic_translation` です。システムメッセージには `system_prompt` の `{source_lang}` と `{target_lang}` を展開し、指定時は文脈を追記します。ユーザーメッセージが保護済みの本文です。`probe` は `GET /v1/models` の結果とモデルIDの完全一致を確認します。 |
| `openai_completions` · [PLaMo 2](../examples/translation/local-plamo2.json) · [PLaMo 3](../examples/translation/local-plamo3.json) | `POST /v1/completions` にモデル固有のraw `prompt` を送ります。モデルに合わせて `plamo2_translate`（既定）または `plamo3_translate` を選びます。PLaMo 2には `ja` と `en` の言語名が登録済みです。ほかの対応言語は `language_names` に `{"fr":"French"}` のように指定できます。PLaMo 2に空でない文脈を渡すと `unsupported_context` になります。PLaMo 3は言語コードと任意の文脈を受け取ります。どちらも本文・文脈内の予約文字列 `<\|plamo:` を拒否します。 |

chatとrawでは `temperature` は0〜2、`stop` は空でない文字列を最大4件指定できます。rawの既定はtemperature 0とモデル固有の停止文字列です。出力長を制限する場合は正の整数で `max_tokens`、またはchatに限り `max_completion_tokens` の一方を使います。DeepLは `glossary_id` を使用できます。`request_timeout_seconds`（1要求、既定45秒）と `max_job_seconds`（job全体、既定90秒）の範囲は0より大きく86400以下です。`max_attempts` の既定は1です。2を指定すると、流量制限や一時的なサービスエラーについて、残り期限内で `Retry-After` を考慮して1回再試行できます。送信済みか判断できないタイムアウトでは自動再送しません。

### LM Studioとlmsによる接続確認

LM Studio が公開するモデル ID をプロファイルに指定します。文章を送る前にサーバーとモデル一覧を確認するには、設定済みの翻訳サービスに次の要求を送ります。同梱プロファイルをそのまま使う場合はサーバーを手動で起動してください。

```jsonl
{"id":"check","method":"probe","params":{}}
```

ループバックのraw completionsを選んだ場合、サービスはPATHからWindowsなら `lms.exe`、ほかのOSなら `lms` を探します。見つかれば `lms server status --json --quiet` を実行します。明示的に停止中と判定され、かつprofileで `"lms_start":true` を指定した場合に限り、接続先URLのポートで `lms server start --port PORT` を実行し、状態を再確認します。既定はfalseです。補助機能が起動するのはサーバーです。モデルは利用者が選択してロードします。lmsが見つからなくてもHTTPで接続を確認します。

`lms_available` と、取得できた場合の `lms_server_running`・`lms_server_port` は、HTTPの `http_ready`・`model_available` とは別の観測値です。ローカルの `probe` は `ok:true` でも、結果の中に `http_ready:false`、`model_available:null`、`error` コードを返すことがあります。モデル一覧に目的のIDがあれば、短い中立文を一つ `submit` すると推論まで確認できます。`probe_busy` または `provider_busy` は別のprobeまたはHTTP処理が実行枠を使用中であることを示します。

次の応答ではサーバーからモデル一覧を取得できていますが、プロファイルに指定したモデル ID は一覧にありません。

```jsonl
{"protocol":"pyemuera.translation.1","type":"result","id":"check","ok":true,"result":{"lms_available":true,"lms_server_running":true,"lms_server_port":1234,"http_ready":true,"model_available":false}}
```

正式 GUI で「接続確認・モデル取得」を押すと、GUI は `probe` を送ります。パラメーターに `{"include_models":true}` を指定すると、OpenAI互換の一覧取得に成功した場合に `models` も返ります。表示可能なモデルIDを各256文字、一覧のJSON表現を約128 KiBまで返します。モデルIDは直接入力もできます。DeepLは対応する翻訳元・翻訳先言語の一覧を返します。「翻訳を有効にする」を押すとゲームの表示ノードの通知が始まります。`lms_start` の指定場所はプロファイル内です。付属の PLaMo プロファイルでは既定の `false` が使われます。CLI を調べるのは raw completions でホストが `localhost` またはループバック IP リテラルのときです。状態が不明なら開始命令を省きます。CLI が別のポートを報告しても、モデル一覧はプロファイルの URL に問い合わせます。`lms` が見つからない場合は `lms_available:false` となり、CLI のサーバー状態・ポートのフィールドは省略されます。

### 認証情報と送信される本文

`api_key_env` には `DEEPL_AUTH_KEY` や `OPENAI_API_KEY` のように、子プロセスが継承する**環境変数名**を書きます。アダプターはHTTP要求時にその値を読み、Authorizationヘッダーに入れます。キャッシュ用のprofile識別値には環境変数名も鍵の値も入りません。認証付きの非ループバック接続にはHTTPSが必要です。リダイレクトは拒否し、ループバックへの要求はプロキシを経由しません。

各翻訳ワーカーは、ループバック用と外部接続用の HTTP ハンドラーを分けて再利用します。ループバックではプロキシを使いません。検出したプロキシ設定が変わると、次の外部リクエストでハンドラーを作り直します。認証ヘッダーと本文は毎回生成します。信頼する CA 証明書を変更した場合は、翻訳サービスを再起動してください。

正式 GUI では既存のキーを利用するか、マスクされた入力欄に一時キーを入力できます。「設定保存時にキーも保存」を選んで「設定を保存」を押すと、Windows では `HKEY_CURRENT_USER\Environment`、Linux では PyEmuera 設定フォルダー内の `translation-keys/` に保存します。Linux のキーファイルは平文で、所有者のみがアクセスできます。同じユーザーで動く他のプログラムも保存値を読み取れます。GUI は保存値を優先し、保存値がなければ起動時の環境変数を参照します。公式設定では `DEEPL_AUTH_KEY` または `OPENAI_API_KEY`、独自接続先では接続先と通信形式から決まる環境変数名を使います。初回保存と既存値の置き換えには確認を求めます。既存プロファイルで指定した独自の環境変数名も利用できます。単体起動の翻訳サービスは起動時の環境を参照します。正式 GUI の「設定を保存」はエンジンとプロファイルを `translation.json` に保存します。「JSONを書き出す…」で出力したプロファイルは再度読み込めるほか、サービスの `--profile` にも指定できます。表示言語と翻訳欄の設定は `gui.json` に保存します。

選択したproviderには、保護処理後の表示本文と指定した文脈が送られます。`protected_terms` は表示本文内の一致箇所に効きます。別途指定した `context` は、文脈対応のproviderにそのまま渡ります。通信記録や `translation.result` には原文と訳文が含まれます。本文の確認が不要な診断ではjob IDとエラーコードで追跡できます。

## 実ERBを使う固定例

| 試験 | GUIで維持する表示と入力 |
| --- | --- |
| TF01 / TF02 | 分割・展開された `Open/Mira/17` を一文として扱い、装飾を保ちます。ボタンの整数 `7` と文字列 `"7"` をそれぞれ保持し、番号付き表示の種類は公開ノードの型から判断します。 |
| TF03 / TF04 | コマンド `go n`、名前、空Enterをそのままゲームへ返します。得点ラベルは翻訳し、`12/30`、ゲージ、列間の空白を保ちます。 |
| TF05 / TF06 | 地図のtooltipと中央揃え・太字の見出しを翻訳します。罫線、元のHTML、再表示後に `HTML_GETPRINTEDSTR` で読んだ原文を保ちます。 |
| TF07 / TF08 | 連続する2回のPRINTWでページを送り、消去したページの訳文を破棄します。通信中でもTINPUTは既定値 `17` で満了し、期限内の手入力なら `23` を受け取れます。 |

ソース版の `tests/fixtures/translation_runtime/README.md` に、原典のソース位置と各経路の起動方法があります。ソース版の結合試験 `tests/test_translation_runtime.py` は、次のコマンドでループバックの固定HTTP応答を使って実行できます。

```sh
python -B -S -m unittest discover -s tests -p test_translation_runtime.py -v
```

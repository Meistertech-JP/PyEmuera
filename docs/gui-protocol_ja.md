# PyEmuera JSONL v2 ワイヤ仕様

PyEmuera 3.6.0 · [English](gui-protocol.md) · [正式 GUI の使い方](gui-jsonl_ja.md)

フロントエンドはゲームごとに子プロセスを1個起動し、標準入力に要求を書き、標準出力から応答とイベントを読みます。診断用の標準エラー出力は別に受け取ります。GUIのダイアログ表示中や要求の応答待ちでも、標準出力の読取りを続けてください。実行中の要求を完了させるため、VMからホストへ問い合わせが届くことがあります。

```sh
python PyEmuera.pyz "variant-folder" --jsonl-api --jsonl-version 2
```

このコマンドはランタイムだけを起動します。`--jsonl-api` のみなら v1、`--jsonl-version 2` を加えると v2 です。`--gui`、`--cli`、`--translation-jsonl` は併用できません。ソースツリーでは `PyEmuera.pyz` を `run_pyemuera.py` に置き換えます。デバッグ操作には `--debug` を追加します。

単体 pyz の正式 GUI は、同じ Python と pyz を使って上記のランタイムを起動します。翻訳には別の子プロセスと[専用のプロトコル](translation-jsonl_ja.md)を使います。GUI の表示言語や翻訳欄の位置・書式はフロントエンドが管理し、ゲームの `config.set` には渡しません。

## 接続とメッセージの識別

最初の1行 `type:"hello"` を受け取ります。ここには `protocol:"pyemuera.jsonl.2"`、起動ごとの UUID 文字列 `session`、初期値 `epoch:"1"`、ランタイムのメソッド一覧 `capabilities`、ホストに必須の操作 `required_host_capabilities`、上限 `limits` と、任意の `image_backend` が入ります。`image_backend` は `"GDI+"` または `"portable"` で、ランタイムが選択したビットマップ合成経路を示します。Windows では GDI+、それ以外ではポータブルなラスタ経路が選ばれます。これは経路の表示であり、ネイティブライブラリのロード成功やビットマップ操作の動作試験結果を示しません。旧 v2 ランタイムでは省略される場合があるため、クライアントはフィールドがない場合も扱える必要があります。`client.attach` の `host_capabilities` にはホストが実装している操作を、`required_capabilities` にはクライアントの動作に必要なランタイムメソッドを指定します。いずれも文字列の配列です。能力の照合に成功してからゲームが始まります。不足で拒否された場合は、未接続のまま再度 attach できます。

`client.attach` 前に `config.get` で `{"scope":"main","key":"AllowMultipleInstances"}` を照会できます。通常と同じ記述子の `active` と `persisted` に、その時点で読み込んだ同じ設定値を返します。この照会ではゲームを開始せず、排他制御も行いません。旧 v2 は `not_attached` を返します。他の設定操作は従来どおり接続後に行います。

次はソース版で `python run_pyemuera.py tests/fixtures/translation_runtime --entry MAIN --jsonl-api --jsonl-version 2` を起動した際の記録から、接続と最初のホスト問い合わせを抜き出したものです。`SESSION` は hello で得た文字列に置き換えます。1行目と4行目がクライアントからの要求、残りはランタイムからの応答またはイベントです。間に届いた別のイベントは省略しています。この試験ホストの描画領域は 320 × 120 px で、フォント測定値には固定値を使っています。

```jsonl
{"protocol":"pyemuera.jsonl.2","session":"SESSION","epoch":"1","id":"attach","method":"client.attach","params":{"host_capabilities":["viewport","font.measure","input.edit"],"required_capabilities":["display.snapshot","input.submit"]}}
{"protocol":"pyemuera.jsonl.2","session":"SESSION","epoch":"1","type":"result","id":"attach","ok":true,"result":{"phase":"starting","input":null,"error":null,"frame_id":null}}
{"protocol":"pyemuera.jsonl.2","session":"SESSION","epoch":"1","type":"event","event":"host.request","seq":"3","request_id":"1","operation":"viewport","params":{}}
{"protocol":"pyemuera.jsonl.2","session":"SESSION","epoch":"1","id":"host-1","method":"host.reply","params":{"request_id":"1","result":{"width":320,"height":120,"dpi":96,"focused":true}}}
{"protocol":"pyemuera.jsonl.2","session":"SESSION","epoch":"1","type":"result","id":"host-1","ok":true,"result":{"request_id":"1"}}
```

1レコードは UTF-8 の JSON オブジェクト1個と末尾の LF です。書き込んだら flush します。文字列中の改行はエスケープし、数値は有限値を使います。行サイズは区切り文字を含むエンコード後のバイト数です。

| 種類 | フィールドと対応関係 |
| --- | --- |
| クライアント要求 | `protocol,session,epoch,id,method,params`。`id` は要求ごとに異なる1～256文字の文字列。`params` はオブジェクトで、省略時は `{}`。 |
| 成功応答 | `type:"result",id,ok:true,result` と `protocol,session,epoch`。`id` で送信済み要求に対応付ける。 |
| エラー応答 | 同じ共通フィールドに `type:"error",id,ok:false,error:{code,message}`。要求を識別できない場合、`id` は null になり得る。 |
| イベント | `protocol,session,epoch` と `type:"event",event,seq`。イベント固有の値も直下にある。`seq` は `"1"` で始まり、epoch をまたいで増加する。成功・エラー応答と hello に `seq` は付かない。 |

識別子は文字列として扱います。`epoch,seq,input_id,request_id`、フレーム番号、各リビジョンは十進文字列です。ノード、行、画像の ID には記号を含むものもあります。`host.reply` 自体には新しい要求 `id` を振り、ランタイムが発行した `request_id` を `params` にそのまま返します。要求の応答より先にイベントが届く場合があります。同じ `id` を再送しても、変更操作の二重実行は防げません。

### hello が通知する上限

| キー | 現行値 | 単位・用途 |
| --- | ---: | --- |
| `max_line_bytes` | 1048576 | JSONL 1行のエンコード後のバイト数 |
| `asset_chunk_bytes` | 196608 | Base64 化する前の1チャンクの最大バイト数 |
| `pending_bytes` / `control_reserve_bytes` | 8388608 / 65536 | 出力バッファの総バイト数／制御用の予約分 |
| `unacked_frames` | 2 | 生成側が待機に入る未確認フレーム数 |
| `snapshot_bytes` | 8388608 | 直列化した画面1枚の上限。未確認の画面の合計にも適用 |
| `history_bytes` | 2097152 | 各スナップショットに保持する末尾ログのバイト予算 |
| `asset_pin_bytes` | 134217728 | 現行画像とフレームが保持する旧世代画像の合計バイト予算 |
| `upload_bytes` | 134217728 | 上り転送のバイト予算。画素データと同じバイト数の受信済みマップを含む |
| `host_timeout_ms` / `upload_timeout_ms` | 5000 / 30000 | 通常のホスト操作／画素転送操作全体の期限（ms） |
| `shutdown_ms` | 1000 | 終了処理の時間予算（ms） |

接続先の hello の値を使います。保留フレーム数と同様に、応答待ちの要求数にも上限を設けてください。VM の要求キューが満杯になると `request_queue_full` で終了する場合があります。

## フレームを提示する

ポインター位置にボタンマップの不透明な画素（α = 255）があれば、重なった HTML ボタンよりマップを優先します。画素の値が正なら、対応する背景レイヤーの `tooltip` を表示します。値が 0 の場合や対応する説明がない場合は、何も表示しません。画素が部分透明または完全に透明（α < 255）の場合やマップの範囲外では、ポインター位置のノードに `title` があれば表示します。スナップショットの `tooltip` オブジェクトには、ERB が指定した表示遅延 `delay`・表示時間 `duration`（ミリ秒）と、文字色 `foreground`・背景色 `background`（24 ビット RGB 整数）が入ります。省略された項目にはホストの既定値を使います。表示時間 0 は通常のツールチップと同じ長さです。ポインターが離れたときや対象が消えたときは、表示待ちのヒントも取り消します。

1. `asset.created`、`asset.changed`、`asset.deleted`、`display.patch` を受け取ったら変更を一時保持し、`frame.present` を提示の境界にします。通常実行中、自動・強制再描画、`AWAIT 0`、入力待ち、正常終了の各時点で提示が起こり得ます。`REDRAW 0` の間でも、最初のフレームより先に viewport やフォント測定の要求が届きます。
2. `frame.present` の `frame_id,snapshot_id,document_revision,layout_revision` を記録します。小さい初回フレームでは画面全体がイベントに入ることがあります。短い形式では参照 ID が届き、`scene` が付く場合もあります。最初の実装では、毎回その `snapshot_id` で `display.snapshot` を取得すると、両方の形式を扱えます。取得中もホスト問い合わせに応答します。
3. 必要な画像世代を取得し、描画領域全体を組み立てて一度に提示します。提示後に `frame.ack {"frame_id":"…"}` を1回送り、そのフレームが保持していた画像世代を解放します。未確認の旧スナップショットは引き続き読めます。現行スナップショットは ack 後でも、次の画面に置き換わるまで読めます。`session.ended` が先に処理されても、最後のフレームの取得・提示・ack を完了させます。
4. キャッシュのキーには session、epoch と対象の ID・リビジョンを含めます。画像の削除イベントや同じスロットの再利用後も、未確認の旧フレームから旧世代が参照される場合があります。最後の参照を解放すると、その旧世代は失効し得ます。差分の基準フレームが手元にない場合は、提示対象のスナップショットを取り直します。

`display.subscribe` は `enabled`（真偽値、初期値 true）と任意の `scroll_y`（非負整数の px、null で末尾追従）を受け、`{enabled}` を返します。差分配信を無効にしても、フレーム提示イベントは届きます。`operation:"patch"` は `base_frame_id`（初回は null）を基準とします。`nodes` と `rows` のそれぞれについて、`remove` の ID を削除し、`upsert` のオブジェクトを挿入・置換し、`order` が null 以外ならその ID 順に並べます。更新された行にはその行のフラグメント一式が入ります。`operation:"snapshot"` は画面の再取得を指示します。差分で更新するのはノードと行です。描画領域、scene、当たり判定の全情報は確定したスナップショットから取得できます。

`client.attach.params.display_patch_view` が true の場合、差分の `view` に描画領域、当たり判定、ツールチップ設定、フレーム識別子が入ります。scene は変更時に入り、省略時は基準フレームから引き継ぎます。基準と確定イベントの識別子を照合してください。差分の欠落・不一致や再取得の指示がある場合は、確定済みのスナップショットを取得します。既定のイベント形式は従来どおりです。

動的画像を差分で受け取るには、`asset_scope="viewport"`、`display_patch_view=true` とし、`host_capabilities` に `asset.delta` を加えます。`display.patch` に動的画像 ID をキーとする `asset_deltas` が付くことがあります。各要素の `base_revision` と `asset_revision` は同一エポックの旧世代と新世代を示します。寸法と形式が同じストレートアルファの RGBA8 画像について、`spans` に並ぶ範囲を `data` の Base64 復号結果で順に置き換えます。各範囲は先頭からのバイト位置とバイト数の組で、どちらも 4 の倍数です。範囲は昇順で重複しません。`solid=true` の場合は `spans` を空配列とし、`data` を復号した 1 画素分の RGBA8 を画像全体に繰り返します。通常の差分で範囲が空配列なら画素を保ったまま世代を進めます。復元した画像全体の符号なし `crc32` を照合します。1 回の差分で最大 16 画像、置換データは復号後の合計で最大 64 KiB です。

フレームの差分と両世代を照合できた場合にだけ差分を使います。元画像や差分がない場合や検証に失敗した場合は、`asset.read` で新世代の全体を取得します。旧フレームの画素を保持し、全画像の復元と描画が済んでから ACK を送ります。
`host_capabilities` の任意項目 `asset.zlib` は `asset.read` だけに適用します。指定しない場合は従来どおり `base64` です。指定すると、ランタイムがチャンクごとに `base64` または `zlib+base64` を選びます。後者は Base64 を復号してから単一の zlib ストリームを展開します。位置、長さ、容量制限はすべて非圧縮時のバイト数を基準にします。展開は要求範囲内に制限し、結果が正確に `length` バイトであることを確認します。未知の形式、途中で切れたストリーム、末尾の余分なデータは拒否します。未完成のフレームは表示せず、ACK も送りません。


スナップショットには確定時の識別子と `width,height,content_height,scroll_y,background,history_first,nodes,rows,hit_regions,scene` が入ります。`rows` は描画領域と交差する表示行です。行と当たり判定領域の座標は文書内の px なので、画面に描く際に Y から `scroll_y` を引きます。行の `row_id,logical_line_id,y,height,alignment,pending,fragments` を使い、各フラグメントの `node_id,start,end,x,y,width,height` に従って配置します。テキストの `start` と `end` は Unicode コードポイント単位で、終端は含みません。JavaScript では UTF-16 のサロゲートペアに注意してください。折返しと測定はランタイムで確定しています。

テキストやボタンの省略可能な `explicit_color: true` は HTML で明示した文字色を示します。履歴表示でもこの色を保ちます。省略時は標準色と一致する文字だけにログ色を使います。選択中のボタンでは選択色を優先します。

ノードは `node_id,node_revision,logical_line_id,type,text,style` を持ちます。style にはフォント名、サイズ（px）、文字色、選択色、装飾が入ります。画像などの表示要素にも、ボタンの `button_id,value_type,value,title` が付く場合があります。文字、ボタン、画像、図形は同じ行に混在します。画像では通常・選択時の参照（`src,srcb,selected`）、切出し、符号付き寸法を扱います。`scene` は画像記述子、名前付きスプライト、表示順のレイヤー、ボタンマップ、`animation_timer_ms` を含みます。各レイヤーの位置、深度、通常・選択画像、ボタン値、ツールチップを扱い、下端基準の位置指定を適用します。アニメーションは確定した `current_frame` が指す `frames` の要素を使います。各要素は画像参照、切出し、位置、`duration_ms` を持ち、`current_frame` が null の場合は表示するコマがありません。タイマーによる追加提示はランタイムが期限なし入力待ちで発行します。通常実行中や期限付き入力中に、GUI側だけでコマを進めると画面が食い違います。

## スナップショット・履歴・画像の取得

`client.attach.params.asset_scope` で、そのセッションの `scene.assets` に列挙する画像を選ぶ。指定は再読み込み後も有効。既定の `"all"` は生存する全グラフィックススロットを列挙する。正式 GUI が指定する `"viewport"` は背景レイヤー、ボタンマップ、表示行の画像を対象とし、選択時のスプライトとアニメーションの各コマも含む。スクロールや画面切替で対象を外れた画像は、再表示時に再び公開される。ゲームは画面外のビットマップも読み取り・描画できる。`image.draw` を引き受けたホストには、描画元と描画先の両方を読める記述子が渡る。

どちらの指定でもRGBA8の上限は134,217,728バイト。同じ画像の同じ世代を複数箇所で参照した場合は一度だけ計上する。未応答フレームが参照する世代は描画後の `frame.ack` まで保持する。必要な世代だけで上限を超えると、提示は `E_ASSET_LIMIT` になる。新しいepochでは画像とフレームのキャッシュを作り直す。

| メソッド | 要求パラメーター | 結果 |
| --- | --- | --- |
| `display.snapshot` | 任意の `snapshot_id`（別名 `frame_id`、省略時は現行）。任意の `offset,length`。 | 小さい画面の通常取得は画面オブジェクト。それ以外は直列化した JSON のチャンク。 |
| `display.history` | 同じ画面識別子と十進文字列の `cursor`（省略時は先頭）、1～100行の整数 `limit`（既定100）。チャンクを求める場合は `offset` を指定。 | `snapshot_id,first_cursor,next_cursor,has_more,lines,current`。`lines` は確定したログ行、`current` は未確定のログバッファ。 |
| `asset.describe` | `asset_id` と任意の `asset_revision`（省略時は最新）。 | `asset_id,asset_revision,width,height,format,source_format,stride,alpha,total_bytes,updated_rect`。ファイル由来の画像には `source_sha256` が付く場合がある。 |
| `asset.read` | `asset_id,asset_revision,offset,length`。 | 同じ画像識別子と `offset,length,total_bytes,encoding,data`。`length` は返されたデータの非圧縮時のバイト数。 |

チャンク・履歴ページをまたいでも `snapshot_id` を固定します。履歴1ページを分割して読む間は `cursor` と `limit` も固定します。保持する最古のカーソルが進むと `history.truncated` が `snapshot_id,first_cursor` を通知します。`has_more` が true の間、次のページは `next_cursor` から読みます。画面の `history_first` は表示行モデルの値です。ログのページングには履歴 API の `first_cursor` を使います。履歴はそのフレーム確定時の内容で、行の消去・再利用と物理行の保持範囲を反映します。

スナップショットは `offset:0,length:196608`（実際には hello の上限）から始めると、常にチャンク形式で読めます。JSON のチャンクは識別子と `encoding:"base64-json-utf8",offset,length,total_bytes,next_offset,data` を返します。毎回、対象、総バイト数、開始位置を照合し、各チャンクを個別に Base64 デコードしてバイト列を連結します。`next_offset:null` になってから全体を UTF-8 JSON として1回解析します。画素は `offset + length == total_bytes` で読み終わりです。画素順は R,G,B,A、各8ビット、straight alpha、`stride = width * 4` です。`updated_rect` はビットマップ内の `[x,y,width,height]`。画像の読取りオフセットはその世代の全画素列を基準にします。

### `image.draw` をホストで処理する場合

`image.draw` を提供すると `GDRAWG` の描画をホストで処理できます。`host.request` には `asset.read` で読める `source,destination` の記述子、長方形 `target,crop`、`color_matrix`（null または 1/256 単位の整数 5 × 5）、`upload` が入ります。ホストは出力先ビットマップ全体を返します。宣言中の世代は**書込み前の出力先世代**で、commit 時にもう一度照合されます。

次は2画素を返す説明用の例です。各行は別個の `host.reply` 要求の `params` です。実際には届いた `request_id` と宣言全体を転記し、要求自体の `id` は毎回新しくします。

```jsonl
{"request_id":"4","upload":{"action":"begin","asset_id":"g:1","asset_revision":"2","width":2,"height":1,"format":"RGBA8","total_bytes":8}}
{"request_id":"4","upload":{"action":"put","offset":4,"data":"AP8A/w=="}}
{"request_id":"4","upload":{"action":"put","offset":0,"data":"/wAA/w=="}}
{"request_id":"4","upload":{"action":"commit"}}
```

各応答を確認して次へ進みます。`put` の `received_bytes` は受信済みの累計です。順序が逆のチャンクや同じ内容の重複も受理されます。幅・高さはそれぞれ1～8192で、`total_bytes = width * height * 4` の2倍が `upload_bytes` に収まる必要があります。commit では全範囲の受信と出力先世代を検証してから画素を反映します。矛盾する重複、欠落したままの commit、世代違い、取消（`upload:{"action":"cancel"}`）、タイムアウトでは旧画像が保持されます。画素転送は通常の `result` では完了できません。処理失敗が ERB の診断・終了に至る場合もあります。実プロセス試験では 257 × 193 の画像を逆順の2チャンクで返し、`GGETCOLOR` の結果を確認しています。試験はソース版の `tests/test_graphics_v2_process.py` にあります。

### 正式 GUI の転送処理

Windows の描画処理では BGRA バッファーを直接利用できる場合があります。通信上の画素順は RGBA8 です。`display.patch` で更新したフレームでは、画像の識別子と世代を確認してキャッシュを再利用します。1 フレームの画像資源は最大 128 MiB です。サイズが分かっている画像の `asset.read` は 192 KiB ずつ、最大 4 要求を並行して送ります。

正式 GUI は描画後に `frame.ack` を送ります。画像取得に失敗すると、不完全なフレームに ACK を返さず、画面と保留中のフレームを消去して画像資源を解放し、そのセッションを停止します。

## ホスト操作と入力

`host.request` には `host.reply` で `request_id` と、`result,error,upload` のいずれか1つを返します。同時に進行するホスト操作は1件です。`host.update` は描画領域の変更を通知します。初回には幅と高さが必要で、以降は変更項目だけ送れます。フォント変更時は `font_changed:true` を送ります。DPI変更でも測定値が無効化され、フォーカス遷移時はキー状態のキャッシュが消去されます。

| ホスト操作 | 要求 → ホストが返す結果 |
| --- | --- |
| `viewport`（必須） | `{}` → `{width,height,dpi,focused}`。実際に描画できる領域の px。幅・高さは1～65535の整数、DPIは9600以下の正の有限値、フォーカスは真偽値。 |
| `font.measure`（必須） | `{text,style}` → px 単位の `{width,height,ascent,descent}`。指定のフォント、サイズ、装飾で文字列全体を測定する。レイアウトに使う `width` は非負整数。 |
| `pointer.position` | `{}` → `{x,y}`。領域外も含め、描画領域の左上を原点とした現在の座標。 |
| `key.state` | `{keycode}` → `{state}`。押下・トグルのビットを含む Win32 の符号付き16ビット値。 |
| `input.edit` | `{text}` → 入力欄に同じ文字列を反映した後、`{text}` を返す。ランタイムは `text,input_id` を持つ `input.changed` を送る。待機外の ID は null になり得る。 |

フォーカスのあるホストは、`viewport` の結果または `host.update` に `keyboard_state` を含めてキー状態を初期化し、各 `input.key` で更新できます。仮想キー番号順の256バイトを512桁の16進文字列で送ります。各バイトのビット7は押下、ビット0はトグル状態です。ランタイムは `AWAIT` の開始時や入力待機を終える時点など、本家が入力メッセージを処理する位置で、受け取ったキー状態をERBに反映します。`AWAIT` のスリープ中に届いたキー操作は、次に入力メッセージを処理する位置で反映されます。このフィールドを省略するホストは `key.state` と `state` で個々のキー状態を渡せます。

`input.requested` が `input_id,kind,default` を通知します。現在の待機に対応する ID を使います。同じ待機中に表示だけ更新された場合は同じ入力 ID が続きます。`input.accepted` が来たらその ID は消費済みで、期限切れの場合は `input.expired` が来ます。`get_state` は attach 前から呼べ、`phase,input,error,frame_id` を返します。実行段階には `detached,starting,running,input,exited,error` があります。入力期限はランタイムが管理します。

| メソッド | パラメーターと動作 |
| --- | --- |
| `input.submit` | `{"input_id":"1","value":{"type":"integer","value":"7"}}`。整数は符号付き Int64 の**十進文字列**。文字列入力やキー待ちは `type:"string"` で原文を送る。空 Enter は待機が要求する型の `""`。既定値のない整数待ちでは拒否される。主な kind は `integer,string,one_integer,one_string`、それらの `timed_` 付き、`wait,key_wait,timed_wait,mousekey`。`mousekey` はキー・ポインターイベントを使う。 省略可能な真偽値 `message_skip` の既定は false。true なら今回の値の受理と同時に文章送りを始め、値入力や強制停止で止まる。連続入力の展開はGUIが行う。 |
| `input.edit` | `{input_id,text}`。ホストを介して入力欄の内容を変更し、入力待ちは継続する。 |
| `input.key` | `{keycode,down,state?,keyboard_state?,keydata?,input_id?}`。`keycode` は仮想キー 0～255、`down` は真偽値。任意の `state` は符号付き16ビット値、`keydata` は修飾ビットを含む WinForms の非負のキーコード。`input_id` を省略すると状態だけを更新する。現行待機でキーを離した場合も状態更新のみ。押下時はキー待ち・生マウスキー待ちを解除できる。 |
| `input.pointer` | `{input_id,frame_id,layout_revision,x,y,action,button?,delta?,scroll_y?}`。**提示済み**のフレームとレイアウト世代、描画領域左上基準の px 座標を送る。`down` のボタン番号1～5は左・中央・右・X1・X2。`wheel` は符号付き `delta` を使う。通常の文字列入力待ちで数字ボタンを左クリックすると、その数値の十進文字列が ERB に渡る（例：`[ 34]` → `RESULTS == "34"`）。文字列ボタンは元の文字列を渡す。整数入力待ちでは数字ボタンの整数値が渡る。画像マップへのクリックだけでは通常入力は進まない。 |

submit/key/pointer の応答では `result.accepted` を確認します。状態更新だけなら false が返り得ます。`INPUTMOUSEKEY` では `RESULT:0..4` に、ボタン押下は `(1,buttonFlag,x,y-height,mapID)`、ホイールは `(2,delta,x,y-height,0)`、キー押下は `(3,VK,KeyData,0,0)`、期限切れは `(4,0,0,0,0)` が入ります。マップに該当がなければ ID は −1 です。ホストから送る前に Y を変換する必要はありません。

## 変数・設定・アプリ・デバッグ

`get_variable {"name":"RESULT:0"}` は `result.variable` に `name,type,value` を返します。添字にはリテラルを使います。`get_range {"name":"A","offset":0,"count":4}` は対応する1次元配列から最大100件を読み、`result.range` に `name,type,dimensions,offset,count,values` を返します。いずれも整数値を十進文字列で保持します。

| メソッド | パラメーターと結果 |
| --- | --- |
| `config.describe` / `config.get` | `scope` の既定は `main`。`debug` はデバッグ起動時に使用できる。キーを省略した describe は `{scope,items}` を返す。`key` を指定すると `key,label,type,default,active,persisted,fixed,scope,file,apply,inventory_id` と、該当する `choices` または `min,max` が返る。 |
| `config.set` | 単項目は `key,value`、一括保存は `values` オブジェクトを送る。`scope,save_mode` は省略可。要求例、型、エラーの扱いは後述。 |
| `app.state` / `app.actions` | `{}` → アプリ情報（`title,caption,engine,version,debug,menu_visible`）または `{actions}`。各操作は `action,enabled,params,inventory_id` を持つ。タイトルが変わると `app.state` が届く。 |
| `app.invoke` | `{action,...}`。`reboot,title,exit,reload_all`、`paths`（ERB 1～256件）を取る `reload_files`、`directory` を取る `reload_folder`、任意の `path`（既定 `emuera.log`）を取る `output_log`、`command` を取る `system_command`。後者には現行の `input_id` も添える。パスはゲームルートからの相対指定。任意の `confirmed:false` で取消。実行時の `app.result` は `action,result` を返す。 |
| `debug.describe` | `{}` → デバッグ状態と `operations`。操作ごとに実行可否とパラメーター名が入る。 |
| `debug.inspect` | `kind` は `state,trace,console,watch`。trace は関数・ファイル・行を含む `frames`、console は `lines,current` を返す。watch は `expressions` を順に評価し、行ごとに型付き値またはエラーを返す。更新のたびに再評価するので、インクリメントや ERB 関数内の代入もその都度実行される。 |
| `debug.invoke` | `open,close,clear,watch_load,watch_save` は `action` のみ。`watch_set` は `expressions`、`topmost` は真偽値 `value`、デバッグウィンドウを開いた入力待ちで使う `command` は `erb_text` を取る。ERB の式・代入のほか、`VARSET` などデバッガーで許可された命令を実行できる。命令が成功すると `{"executed":"VARSET"}` のように命令名が返る。入力待ち、フロー制御など本家 v24 のデバッガーが禁止する命令は引数評価の前に拒否する。状態と結果は `debug.state`、`debug.output` で確認できる。 |

独自のフロントエンドでは、メニューを開くときに `app.actions` で操作の実行可否を確認してください。再起動・タイトル復帰は旧 epoch で応答を返した後、新 epoch の `state.changed` を送ります。旧待機、フレーム、画像、差分キャッシュ、ホスト応答のコールバックを破棄します。再読込成功時は新 epoch で一時的な `key_wait` を経て、新しい `input_id` で元の入力待ちに戻ります。再読込の事前検証が失敗した場合は元の入力待ちが有効です。`app.invoke exit` はゲーム実行を終了します。これらの遷移はソース版の `tests/host_probe_controls_process.py` で確認できます。

正式 GUI で **ファイル → 終了** を選ぶと、確認画面が開きます。キャンセルするとゲームに終了要求を送りません。メインウィンドウの × では確認なしで閉じます。メニューの表示は `app.state` の `menu_visible`、デバッグメニューの有無は `debug` に従います。

**PyEmuera → CLI で再起動…** はフロントエンドの操作です。`app.invoke` の `reboot` は同じサービス内の再起動に使います。CLI への切替では、利用者の確認と起動環境の点検後に `get_state` で入力待ちを再確認し、`shutdown` を送ります。ランタイムの正常終了を確認してから `--cli` で別プロセスを起動します。VM の実行状態は移送しません。

### 画面の操作と要求の送り先

| プレイヤーの操作 | フロントエンドの処理 | 送信する要求 |
| --- | --- | --- |
| ログの一部をコピー | 取得した行を表示し、選択範囲を OS のクリップボードに書き込む。 | ゲーム側の `display.history` で順にページを取得する。ゲームログをファイルへ保存する場合は `app.invoke` に `action:"output_log"` を指定する。 |
| フォント・色・プリセットを選択 | ダイアログ内で変更を保持し、キャンセル時に破棄する。保存時に変更キーをまとめる。 | `config.describe` で一覧を読み、保存時に `config.set` を送る。 |
| 表示中の文を翻訳 | クリック位置から現行ノードを特定し、原文の版と一致した訳文を描画する。 | `observe` と `submit` は翻訳子プロセスへ送る。ゲーム入力は元の型付きの値と現行の入力 ID を使い、ゲーム側へ送る。 |

### 設定ダイアログから保存する

`config.describe` で通常設定（`scope:"main"`、64 項目）またはデバッグ設定（`scope:"debug"`、7 項目）を取得します。正式 GUI は通常設定を 8 タブ、デバッグ設定を独立した画面に配置します。画面には各言語の項目名を表示し、通信には大文字・小文字も含めて記述子の `key`（例 `useLanguage`）を使います。保存時は変更した項目だけを空でない `values` オブジェクトにまとめます。次の各行は独立した要求です。`SESSION` と `epoch` は接続中の値に置き換えてください。

```jsonl
{"protocol":"pyemuera.jsonl.2","session":"SESSION","epoch":"1","id":"settings","method":"config.describe","params":{"scope":"main"}}
{"protocol":"pyemuera.jsonl.2","session":"SESSION","epoch":"1","id":"save-size","method":"config.set","params":{"scope":"main","values":{"WindowX":800,"WindowY":600},"save_mode":"save"}}
```

既定のウィンドウサイズから保存した場合、`result.items` の `WindowX` は `active:760, saved:800, persisted:800`、`WindowY` は `active:480, saved:600, persisted:600` になります。`values` を使うと1項目でも結果は `{scope,items}` です。単項目形式では、たとえば `params` に `{"key":"FontSize","value":20}` を渡すと、その記述子が直接返ります。`config.changed` イベントの `setting` にも保存結果が同じ形式で入ります。一括保存ではファイルを書き替える前に全項目を検証します。

一つの要求で扱うスコープは一つです。たとえばデバッグ起動時の `params` は `{"scope":"debug","values":{"DebugWindowTopMost":false},"save_mode":"save"}` です。`values` があればそのオブジェクトを使います。`SkipFrame` のようなファイル専用キーはダイアログの公開キーに含まれません。変更がないとき、正式 GUI は「保存」で閉じ、「保存して再起動」では `app.invoke` に `{"action":"reboot"}` を送ります。

| 記述子の型 | `config.set` に渡す JSON 値 |
| --- | --- |
| `bool` | `true` または `false`。例は `"UseMouse":true`。 |
| `int` | 記述子の `min` 以上 `max` 以下の JSON 整数。既定設定の `WindowX` では 128～5000。 |
| `Color` | R、G、B 順の整数3個の配列。各値は 0～255。例は `"BackColor":[16,32,48]`。 |
| 列挙型（例 `TextDrawingMode`） | `choices` にある文字列と完全一致する値。例は `"TextDrawingMode":"GRAPHICS"`。 |
| `string` | 4096文字以内で NUL・CR・LF を含まない文字列。原則として空文字と前後の空白は不可。`EditorArgument` はこれらも許容。`:` を含められるのは `TextEditor` のみで、最初の `:` の直後にはバックスラッシュが必要。JSON の例は `"TextEditor":"C:\\Tools\\editor.exe"`。 |

既定の `scope:"main"` の保存先はゲームの `emuera.config` です。`save` 後の `active` は現在の VM の値、`persisted` は書き込み後に読み戻した値です。main の `save_mode:"save_reboot"`（別名 `"reboot"`）は保存後に再起動も要求します。`result.transition.next_epoch` を読み、`state.changed` 後に記述子を取り直してください。`scope:"debug"` は `--debug` 起動時に利用でき、保存先は `debug/debug.config`、指定可能なモードは `save` です。記述子の `apply:"next_config_load"` は次の設定読み込み時に反映することを示します。現在のデバッグ窓を直ちに最前面にする操作は `debug.invoke` の `topmost` です。

失敗時は `error.code` を確認します。`unknown_config_key` はスコープに存在しないキー、空の `values`、オブジェクト以外の `values` で返ります。未知のスコープは `invalid_scope`、通常起動時の debug 設定は `debug_disabled`、固定設定は `config_fixed` です。型・範囲・選択肢の違反は `invalid_config_value` です。上例の `WindowY` に `false` を入れると両項目とも保存されません。非対応の保存モードは `invalid_params` です。`action_unavailable` の場合は再起動の可否を確認し、`config_encoding` または `control_io` の場合はファイルの文字コードまたはアクセス権を確認して設定を読み戻してください。

## エラー回復と終了

| エラーコード・状態 | クライアントの処理 |
| --- | --- |
| `invalid_json,line_too_large,invalid_request,invalid_params` | 符号化、共通フィールド、型、長さを修正する。不正な入力行は LF まで読み捨てられる。 |
| `protocol_mismatch,unknown_session,stale_epoch` | 起動したプロトコルと hello の session を使い、古い世代の処理を破棄して現在状態を取得する。 |
| `missing_capability,not_attached,already_attached` | attach の一覧を修正するか、成立済みの接続を使う。実行中の `E_HOST_CAPABILITY` は、そのゲームが必要としたホスト操作を示す。 |
| `stale_input,invalid_input,stale_layout` | `get_state` と現行画面を照会し、入力値を訂正するか、提示済みの新しい配置に対するユーザー操作を待つ。 |
| `stale_snapshot,stale_cursor,stale_frame,E_STALE_ASSET` | 現行画面を取り直し、そこに属する履歴カーソル・画像参照を取得する。未確認のフレームだけを ack する。 |
| `stale_host_request,host_busy,E_HOST_TIMEOUT,E_HOST_REPLY` | 進行中の操作に応答を対応付け、遅着した応答を破棄する。ゲームが失敗した場合は `diagnostic` と `get_state` を確認する。 |
| `config_fixed,debug_disabled,action_unavailable` | 設定記述子またはメニューの実行可否を再取得する。 |
| `snapshot_limit,history_line_limit,E_ASSET_LIMIT` | hello の上限を確認し、提示済みフレームを解放する。単一の画面・行が上限を超えるとゲーム実行が終了する場合がある。 |

`session.ended` は、正常終了で `reason:"normal"`、アプリ終了操作で `"app_exit"`（いずれも phase は `exited`）を通知します。ゲームエラーでは `diagnostic` の後に `reason:"game_error"`、phase `error` となります。子プロセスはこの後も照会や ack を受けます。プロセスを閉じるには `shutdown` に `{}` を送り、`{phase:"closed",reason:"shutdown"}` の応答を受けます。標準出力を EOF まで読み、子の終了を回収してください。標準入力を閉じても終了要求になります。ゲーム実行中の通信終了では、可能なら phase `closed` の `session.ended` に `shutdown,eof,interrupt,disconnect,request_queue_full` のいずれかが入ります。パイプが閉じた場合や読み手が停止した場合は、最終通知が届かないことがあります。ゲーム終了済みなら2度目の終了イベントは省略されます。終了コードは通常0、ゲームエラーが残っている場合や要求キューあふれは1、中断は130です。変更要求の成否が確定しない場合は、現在状態を照会してから次の操作を判断します。

## 診断の確認応答・通知音・外部エディター

`client.attach.params.host_capabilities` に `"confirm"` を加えると、対話が必要な警告が届きます。`host.request` の `operation:"confirm"` は、本家の原文を保持した `caption,message`、`choices:["yes","no"]`、警告の種類 `kind` を伝えます。質問を表示している間も受信を続け、同じセッション・epoch・要求 ID で回答します。例えば epoch が `1`、要求 ID が `7` の警告で続行を選んだ場合は次を送ります。

```jsonl
{"protocol":"pyemuera.jsonl.2","session":"SESSION","epoch":"1","id":"answer-7","method":"host.reply","params":{"request_id":"7","result":{"answer":"no"}}}
```

| `kind` | 追加情報 | `yes` | `no` |
| --- | --- | --- | --- |
| `config`、`replace` | `details` に読み込み順の警告 | `E_INITIALIZATION_STOPPED` で初期化終了 | 読み込み済みの値で続行 |
| `infinite_loop` | `file,line,lines,elapsed_ms` | 現在行で `E_INFINITE_LOOP` 終了 | 行数と経過時間をリセットして続行 |

利用者の回答には時間制限がありません。不正な回答には `invalid_params` が返り、回答し直せます。回答済みの ID には `stale_host_request` が返ります。確認中でも `shutdown` や切断で終了できます。`confirm` を宣言しないホストでは従来どおり対話を挟まず実行します。`InfiniteLoopAlertTime` が正の場合、VM 命令 10,000 回ごとに経過時間を確認します。明示した `--max-steps` の上限も適用します。

実行エラーは `severity:"error"` の `diagnostic` に続いて `session.ended` の `game_error` で通知します。表示には原文の `diagnostic_message` を使い、省略時は `message` を使います。`file,line` があれば併記します。`sound:"hand"` は OS のエラー音です。利用者が初期化終了を選んだ場合は `sound:null` です。実行中に予告なく EOF になった場合は、フロントエンド自身が接続断を通知します。

利用者が現在の診断箇所を選んだら、hello に `diagnostic.editor` があることを確認して次の要求を送ります。

```jsonl
{"protocol":"pyemuera.jsonl.2","session":"SESSION","epoch":"1","id":"source","method":"diagnostic.editor","params":{}}
```

結果にはローカルの絶対パス `file`、1 始まりの `line`、本家設定の有効値 `TextEditor,EditorType,EditorArgument` が入ります。位置がない場合やファイルが見つからない場合は `no_source` です。エディターはフロントエンドが起動します。例えば 73 行目なら、SAKURA は `-Y=73`、TERAPAD は `/jl=73`、EMEDITOR は `/l` と `73` の 2 引数です。USER_SETTING は指定の引数文字列に行番号を連結してから引数に分解します。末尾の空白も有効です。空指定ならファイルだけを渡します。全方式でファイルパスは末尾の 1 引数として渡します。正式 GUI は実行ファイルと引数を表示し、利用者の確認後にシェルを介さず起動します。起動に失敗した場合はエラー音を鳴らし、表示言語に応じた案内を出します。

解析には `python PyEmuera.pyz --jsonl-api --jsonl-version 2 --analysis-root GAME --analysis GAME/ERB` で子を起動し、通常どおり attach します。`GAME/Analysis.log` の出力後に `code:"I_ANALYSIS_COMPLETE",severity:"info",sound:"asterisk"` の `diagnostic`、続いて `phase:"exited",reason:"analysis_complete"` の `session.ended` が届きます。ホストは OS の情報音を鳴らし、原文を表示します。ソースツリーや実行用 ZIP の展開先で解析結果を GUI に表示するには `python -m tools.reference_gui GAME --analysis GAME/ERB` を使います。単体 pyz の `--gui` に `--analysis` は指定できません。

呼び出し元を開く場合は、エラーイベントの `stack` で選んだ行の `file,line` を `diagnostic.editor` に渡します。例えば `{"file":"ERB/MAIN.ERB","line":2}` です。解析で位置のある警告が発生した場合は、完了通知の前に `severity:"warning"` の `diagnostic` が届きます。利用者が選んだ警告の `file,line` を同じ方法で渡せます。ゲームフォルダー外で明示的に解析した ERB も対象です。通知されていない位置には `no_source` が返ります。epoch が変わったときは保持していた位置を破棄します。

## ソース版の参照先

以下はソースツリーまたは展開したソース ZIP のルートからのパスです。

| 確認する内容 | 実装・実行例 |
| --- | --- |
| GUI の起動、子プロセスと CLI への切替 | `pyemuera/launch.py`、`tools/reference_gui/__main__.py`、`tools/reference_gui/wire.py`、`tools/reference_gui/cli_switch.py` |
| 接続、応答とイベントの交差、入力待ち、ゲーム終了後の ack | `pyemuera/jsonl_v2.py`、`tests/test_jsonl_v2_process.py` |
| UTF-8 のレコード境界、上限、終了処理 | `pyemuera/jsonl_v2_transport.py` |
| 画面・差分・履歴の取得とチャンクの組立て | `pyemuera/jsonl_v2_frames.py`、`tools/reference_gui/chunks.py` |
| px 単位の配置、ホスト測定と生入力 | `pyemuera/v2_display.py`、`pyemuera/jsonl_v2_input.py`、`tools/reference_gui/tk_host.py` |
| 画像世代と上り転送 | `pyemuera/v2_assets.py`、`tests/test_graphics_v2_process.py` |
| アプリ・設定・デバッグ操作 | `pyemuera/v2_controls.py`、`pyemuera/v2_debug.py`、`tests/host_probe_controls_process.py` |

## フォント選択の言語情報

ホストが `font.language` を宣言したときだけ、ランタイムは表示ノードの `style.language` にゲーム設定「内部で使用する東アジア言語」の値（既定 `JAPANESE`）を添えます。指定書体があるときはそれを優先し、見つからない場合に代替候補を絞るために使います。UI や翻訳の言語は別に選びます。従来のクライアントにはこのフィールドを要求しません。

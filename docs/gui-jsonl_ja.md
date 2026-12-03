# GUI でバリアントを起動する

[English](gui-jsonl.md)

実行用 ZIP を展開し、そのディレクトリで次のコマンドを実行します。GUI には Python 3.10 以上と Tcl/Tk、ウィンドウを表示できる環境が必要です。`python -m tkinter` で確認用ウィンドウを開けます。描画とクリック操作は Windows 10、Python 3.12.10、Tk 8.6.15 で検証しました。

```sh
python -m tools.reference_gui "バリアントフォルダー" --engine PyEmuera.pyz
```

ソースツリーでは `--engine` を省略すると同じツリーのランタイムを使います。通常の端末で遊ぶ場合は `python PyEmuera.pyz "バリアントフォルダー"` で起動できます。端末でのプレイと参照 GUI の `--stdio`、`--replay` には、Tk も画面も不要です。

## 表示文を翻訳する

通常どおりゲームを起動し、**Translation（翻訳）** メニューで **DeepL Free** または **OpenAI** を選びます。初めて使うときは、選んだサービスのAPIキーを入力してください。翻訳対象の表示文がそのサービスへ送られます。

既存のキーが見つかると、現在のキーを使うか、別のキーを入力するかを選べます。「今回だけ」を選ぶと、ゲームを終了した後も元の設定を使えます。Windowsではユーザー環境変数への保存も選べます。この場合、同じユーザーで動く他のアプリからもキーを読み取れます。保存済みのキーを変更する場合は、上書きの確認が表示されます。

参照 GUI は指定されたプロファイルで翻訳サービスを別プロセスとして起動します。たとえば LM Studio で同梱プロファイルのモデルを用意し、ローカルサーバーを起動してから次を実行します。

```sh
python -m tools.reference_gui "バリアントフォルダー" --engine PyEmuera.pyz --translation-profile examples/translation/local-plamo3.json
```

同梱プロファイルは `examples/translation/` にあります。CLIや自動試験では `DEEPL_AUTH_KEY` と `OPENAI_API_KEY` も使用できます。

自分の接続先を使う場合は、プロファイルをコピーし、`base_url`、`model`、`source_lang`、`target_lang` を設定します。チャット形式は `openai_chat`、PLaMo Translate の raw completions は `openai_completions` です。モデルによってプロンプト形式が異なるため、PLaMo 2 と 3 には個別の設定例があります。翻訳サービスだけを起動して別のクライアントから制御することもできます。

```sh
python PyEmuera.pyz --translation-jsonl --profile examples/translation/local-plamo3.json
```

翻訳は原文に紐付く表示です。ゲームが受け取るボタン値、プレイヤーが入力した文字、セーブ、ERB から読み戻す原文には元の値を使います。

## 独自のフロントエンドから接続する

```sh
python PyEmuera.pyz "バリアントフォルダー" --jsonl-api --jsonl-version 2
```

UTF-8 の標準入出力で JSON オブジェクトを 1 行ずつ交換します。`hello` の `session`、`epoch`、要求されるホスト機能を読み、`client.attach` で接続します。各要求には `protocol`、`id`、`session`、`epoch`、`method`、`params` を含めます。従来のクライアントは `--jsonl-api` だけで v1 を使用できます。

ホストは自身の描画面の寸法とフォントの実測値を返します。ランタイムが確定した位置で描画し、表示したフレームとレイアウトの世代をクリックに添えます。画像は ID と世代で識別します。`asset.read` のチャンクで必要な画素を取得し、フレームの提示後に `frame.ack` を送ります。フォントや DPI の違いは改行位置にも影響します。

メッセージ形式と接続例は、[GUI プロトコル](gui-protocol_ja.md)と[翻訳プロトコル](translation-jsonl_ja.md)にあります。

## 通信の記録と再生

```sh
python -m tools.reference_gui "バリアントフォルダー" --engine PyEmuera.pyz --record session.jsonl
python -m tools.reference_gui "バリアントフォルダー" --engine PyEmuera.pyz --replay session.jsonl
```

記録には画面の内容、入力、ホストの応答が含まれます。再生には同じバリアント、初期セーブ、ランタイムを用意してください。実時計や乱数によって結果が変わる経路では、条件の違いも比較結果に現れます。

## 環境による表示とタイミングの違い

異なる環境で記録を照合する際は、次のホスト側の条件を確認してください。

| ID | 差が出る箇所 | 確認方法 |
| --- | --- | --- |
| H01 · フォントと DPI | 代替フォントや表示倍率によって、文字幅、折り返し位置、クリックできる範囲が変わります。 | 同じ文字列について、描画領域の寸法、DPI、`font.measure` の応答を照合します。 |
| H02 · ウィンドウ | Tk と WinForms では、ウィンドウ枠、ダイアログ、既定のツールチップの外観が異なります。 | 選択値、フォーカス、反映された設定を照合します。外観の比較には画面を記録します。 |
| H03 · 時計 | タイマーの分解能と画面の描画時間によって、実時間の間隔が変わります。 | 初回の描画確認応答、入力 ID、期限切れイベントを照合します。 |

Windows では GDI+ で画像を復号します。他の環境の標準ライブラリ版は BMP と、非インターレースの 8 ビット RGBA やパレット画像を含む一部の PNG に対応します。16 ビットの PNG と Adam7 形式の PNG は、この復号器の対象外です。

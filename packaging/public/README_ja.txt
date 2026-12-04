PyEmuera 3.2.0（ぱみゅーら）
==============================================================

PyEmuera は、Emuera 用の ERB・ERH・CSV バリアントを端末または GUI で動かす
Python 製の独立した互換エンジンです。参照対象は Emuera1824+v24 です。
プレイ、バリアント開発、動作検証、外部ツールとの連携に使えます。

起動

  Python 3.10 以上を用意し、PyEmuera-3.2.0-runtime.zip を展開します。
  Windows では ERB と CSV が入ったバリアントフォルダーを
  Start_PyEmuera.bat にドラッグ＆ドロップしてください。
  端末からは次のように起動します。

      python PyEmuera.pyz "variant-folder"

  環境によっては python3 を使います。ウィンドウで遊ぶ場合は、Tcl/Tk を含む
  Python と画面を用意し、実行用 ZIP の展開先で次のコマンドを実行します。

      python -m tools.reference_gui "variant-folder" --engine PyEmuera.pyz

  参照 GUI では画像やスプライトを表示し、ボタンやマウスで操作できます。
  音声再生は対象外です。英語での案内は README_en.txt にあります。

同梱ゲーム

  ZORKERB r30 は Zork I・II の ERB 移植です。Windows では
  ZORKERB-I.bat または ZORKERB-II.bat をダブルクリックします。
  端末では展開先で次のように作品を選びます。

      python PyEmuera.pyz ZORKERB-I
      python PyEmuera.pyz ZORKERB-II

  タイトル画面の 0 で新規ゲームを開始します。ゲーム内の入力は英語です。
  ライセンスと出典は zorkerb/LICENSE、zorkerb/THIRD_PARTY_NOTICES.md、
  zorkerb/licenses/、zorkerb/docs/SOURCES.md にあります。
  原版の配布ページ https://github.com/Meistertech-JP/ZORKERB/releases/tag/r30

  zorkerb/ 内の原版文書は ZORKERB r30 単独配布用です。
  PyEmuera 3.2.0 の同梱版では上記の手順で起動してください。
  zorkerb/SHA256SUMS.txt は原版の PyEmuera-3.0.0.pyz とランチャーを
  含む r30 の記録です。この実行用 ZIP の内容は展開先直下の
  SHA256SUMS.txt で照合してください。

  「ぱみゅーら散歩帳」の再生例

      python PyEmuera.pyz sample --inputs sample/replay.txt --no-wait

PyPy

  Python 3.10 以上に対応する PyPy でも起動できます。計算や反復の
  多い ERB の速度は実行環境とゲームに依存します。過去の例では、3.1.0 で
  BadAppleERB v1.0.0 の時間同期モードを全編再生した平均が PyPy 8.0.1 で 29.4 fps、
  CPython 3.12.10 で 5.9 fps でした（Windows 10、80×25 の ConPTY 端末）。

      pypy3 PyEmuera.pyz "variant-folder"

スマートフォン

  Python 3.10 以上のターミナルで PC と同じ pyz を使えます。
  バリアントを読み込めて、保存先に書き込める場所から、
  「起動」の python または python3 コマンドを実行してください。

翻訳と外部ツール

  ふだんのプレイはオフラインでできます。翻訳 → 翻訳設定… で DeepL Free／Pro、
  OpenAI、LM Studio（PLaMo Translateなど）、その他のOpenAI互換APIを選べます。
  翻訳を有効にすると、ゲーム画面に表示された対象文が選択したサービスに送られ、
  訳文が別欄に表示されます。ゲームには元の入力とボタン値が渡ります。
  PLaMoを使うときはモデルに合う種類を選び、接続確認・モデル取得を押して、
  モデルを選ぶかIDを入力します。詳しい操作は docs/gui-jsonl_ja.md を参照してください。

  APIキーは既存のものを使うか、伏せ字で今回だけ入力できます。
  キーを保存する場合、Windowsではユーザー環境変数に、LinuxではPyEmueraの
  設定フォルダーに所有者専用の平文ファイルとして保存します。既存値を置き換える
  前に確認されます。同じユーザーのアプリも保存値を読めます。公式接続先は
  DEEPL_AUTH_KEY、OPENAI_API_KEY を使用できます。持ち込み接続先には専用のキーを
  設定します。GUIの表示言語と翻訳設定はユーザーのPyEmuera設定に保存されます。

  外部ツール向けの --jsonl-api は既定で v1（状態・選択肢・変数・入力）です。
  描画やマウスを扱うホストは --jsonl-api --jsonl-version 2 を使います。
  翻訳だけを独立して起動する例（ローカルサーバーとモデルを先に用意します）：

      python PyEmuera.pyz --translation-jsonl --profile examples/translation/local-plamo3.json

  起動手順は docs/gui-jsonl_ja.md、通信仕様は docs/gui-protocol_ja.md と
  docs/translation-jsonl_ja.md、v1 仕様はソース用 ZIP の docs/jsonl-api_ja.md
  にあります。

3.1.0 の変更

  SAVE/LOAD を含む互換性の修正、初期化・式評価・反復処理の見直し、
  JSONL API の追加を行いました。JSONL API は --jsonl-api で起動し、
  状態・選択肢・変数の取得と入力操作ができます。
  3.1.0 の端末版では一部のビットマップ・スプライト内部操作に対応しました。

セーブと GUI が保存するファイル

  セーブはバリアント内の .pyemuera/ に入ります。GUI で設定変更を保存すると
  emuera.config または debug/debug.config に書き込み、次回の設定読込時に
  反映します。「保存して再起動」は通常設定を保存してすぐに読み直します。
  変更したキーマクロは GUI の再起動・終了時に macro.txt に保存します。
  --debug ではウォッチ保存時に debug/watchlist.csv、デバッグ窓を閉じるときに
  ウォッチ一覧と debug/console.log をバリアント内に保存します。GUI のログ出力は
  バリアント内で選んだ .log（既定名 emuera.log）、--record は指定先に保存します。
  詳しくは HOW_TO_USE_ja.txt、KNOWN_ISSUES_ja.txt、
  CHANGELOG_ja.txt を参照してください。

  ソースとテストは PyEmuera-3.2.0-source.zip で配布します。その README_ja.md には
  docs/images/ のゲーム画面と ERB ワイヤーフレームの WebP デモがあります。
  https://github.com/Meistertech-JP/PyEmuera

  PyEmuera は MIT License（LICENSE.txt）に従います。
  第三者の権利表示は THIRD_PARTY_NOTICES.txt を参照してください。

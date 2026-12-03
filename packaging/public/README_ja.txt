PyEmuera 3.2.0（ぱみゅーら）
==============================================================

PyEmuera は、Emuera 用の ERB・ERH・CSV バリアントを端末で動かす
Python 製の独立した互換エンジンです。参照対象は Emuera1824+v24 です。
プレイ、バリアント開発、動作検証、外部ツールとの連携に使えます。

起動

  Python 3.10 以上を用意し、PyEmuera-3.2.0-runtime.zip を展開します。
  Windows では ERB と CSV が入ったバリアントフォルダーを
  Start_PyEmuera.bat にドラッグ＆ドロップしてください。
  端末からは次のように起動します。

      python PyEmuera.pyz "variant-folder"

  環境によっては python3 を使います。

同梱ゲーム

  ZORKERB r30 は Zork I・II の ERB 移植です。Windows では
  ZORKERB-I.bat または ZORKERB-II.bat をダブルクリックします。
  端末では展開先で次のように作品を選びます。

      python PyEmuera.pyz ZORKERB-I
      python PyEmuera.pyz ZORKERB-II

  タイトル画面の 0 で新規ゲームを開始します。ゲーム内の入力は英語です。
  ライセンスと出典は zorkerb/ の LICENSE、THIRD_PARTY_NOTICES.md、
  licenses/、docs/SOURCES.md を参照してください。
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
  多い ERB では JIT による高速化が期待できます。

      pypy3 PyEmuera.pyz "variant-folder"

スマートフォン

  Python 3.10 以上のターミナルで PC と同じ pyz を使えます。
  バリアントを読み込めて、保存先に書き込める場所から、
  「起動」の python または python3 コマンドを実行してください。

GUI 表示と翻訳

  python -m tools.reference_gui "variant-folder" --engine PyEmuera.pyz

  起動と翻訳プロファイルの設定は docs/gui-jsonl_ja.md を参照してください。

3.1.0 の変更

  SAVE/LOAD を含む互換性の修正、初期化・式評価・反復処理の見直し、
  JSONL API の追加を行いました。JSONL API は --jsonl-api で起動し、
  状態・選択肢・変数の取得と入力操作ができます。
  ビットマップとスプライトは一部の内部操作に対応しています。
  端末は文字を表示し、GUI の描画・マウス入力と音声は対象外です。

  新しく作成したセーブはバリアントの .pyemuera に保存します。
  詳しくは HOW_TO_USE_ja.txt、KNOWN_ISSUES_ja.txt、
  CHANGELOG_ja.txt を参照してください。

  ソースとテストは PyEmuera-3.2.0-source.zip で配布します。
  https://github.com/Meistertech-JP/PyEmuera

  PyEmuera は MIT License（LICENSE.txt）に従います。
  第三者の権利表示は THIRD_PARTY_NOTICES.txt を参照してください。

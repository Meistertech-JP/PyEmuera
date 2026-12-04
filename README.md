# PyEmuera（ぱみゅーら）

PyEmuera 3.2.0 · [English](README_en.md)

PyEmuera は Emuera 用のバリアント（ERB・ERH・CSV）を Python 環境で実行する独立した互換実装です。端末でゲームを遊ぶほか、バリアント開発、入力の再生による動作検証、外部ツールとの連携に使えます。Emuera 専用バリアントが動く高機能な eramaker のような感じです。互換性の参照対象は Emuera1824+v24 です。

## 起動

`PyEmuera-3.2.0-runtime.zip` を展開します。Python 3.10 以上が必要です。Windows では、`ERB` と `CSV` を含むバリアントフォルダーを `Start_PyEmuera.bat` にドラッグ＆ドロップできます。端末では次のように起動します。

```sh
python PyEmuera.pyz "variant-folder"
```

コマンドは展開先で実行し、`variant-folder` には手持ちのバリアントフォルダーのパスを指定してください。環境に応じて `python3` を使えます。端末で遊ぶには単体の `PyEmuera.pyz` も使えます。ソースとテストは `PyEmuera-3.2.0-source.zip` に収録しています。

![端末でのゲームプレイ](docs/images/gameplay-demo.webp)

## 3.2.0 の GUI 表示と翻訳

端末で遊ぶのに Tk は不要です。端末プレイと、翻訳を使わない GUI はオフラインで動作します。ウィンドウで遊ぶには、Tcl/Tk と画面を使える環境で、実行用 ZIP の展開先から次を実行します。参照 GUI は JSONL v2 でゲームに接続して画像やボタンを表示します。3.2.0 の描画とクリックは Windows 10、CPython 3.12.10、Tk 8.6.15 で確認しました。

```sh
python -m tools.reference_gui "variant-folder" --engine PyEmuera.pyz
```

**翻訳 → 翻訳設定…** で DeepL Free／Pro、OpenAI、LM Studio（PLaMo Translate など）、その他のOpenAI互換サービスを設定できます。翻訳を有効にすると対象の画面テキストが選んだ接続先に送られ、訳文は別欄に表示されます。ゲームは元の入力とボタン値で進みます。APIキーは既存のものを使うか、今回だけ入力できます。WindowsとLinuxではキーを保存でき、既存値を置き換える前に確認されます。[翻訳の設定とPLaMoの初回接続](docs/gui-jsonl_ja.md)

外部ツールからは、`--jsonl-api` で状態・選択肢・入力を扱う v1 に、`--jsonl-api --jsonl-version 2` で画面と入力を扱う v2 に接続します。どちらもローカルの標準入出力を使います。翻訳サービスだけを起動する入口は `--translation-jsonl` です。

標準ライブラリ版の CMYK・YCCK JPEG は、Windows の公開 API で独立測定した各軸16節点の較正データを使用します。4次元単体補間と最後の8ビット化を整数演算で行います。[ICC プロファイル仕様](https://www.color.org/icc-1_specification/) · [Windows の色変換 API](https://learn.microsoft.com/en-us/windows/win32/api/icm/nf-icm-translatecolors)

## 3.1.0 の変更

- Emuera の実測に基づき、式、配列、制御構文、入力、SAVE/LOAD などの動作を改善しました。
- 実行用 ZIP に ZORKERB I・II を収録しました。
- JSONL API で実行状態、選択肢、変数の取得と入力操作ができます。
- 初期化、式評価、反復処理、入力応答に関わる処理を見直しました。効果はバリアントと実行経路によって異なります。
- 3.1.0 の固定経路の計測では、3.0.0 に比べて処理時間が最大 25.9% 短縮されました。

![ERBによるリアルタイムのワイヤーフレーム描画](docs/images/wireframe-demo.webp)

## 同梱ゲーム

[ZORKERB r30](https://github.com/Meistertech-JP/ZORKERB/releases/tag/r30) は Infocom の Zork I・II を ERB に移植したテキストアドベンチャーです。遊ぶ作品のバッチ（`ZORKERB-I.bat` または `ZORKERB-II.bat`）をダブルクリックするか、展開先で次のように起動します。タイトル画面で `0` を入力すると新規ゲームを開始します。ゲーム内のコマンドは英語です。

```sh
python PyEmuera.pyz ZORKERB-I
python PyEmuera.pyz ZORKERB-II
python PyEmuera.pyz sample --inputs sample/replay.txt --no-wait
```

`sample` は「ぱみゅーら散歩帳」です。ZORKERB の移植と原作のライセンス・出典は [ZORKERB の権利表示](examples/zorkerb/THIRD_PARTY_NOTICES.md) と [原作情報](examples/zorkerb/docs/SOURCES.md) を参照してください。実行用 ZIP では `zorkerb/` に共通文書とライセンスがあります。

ソース用 ZIP では、同じエンジンに `examples/zorkerb/ZORKERB-I` または `examples/zorkerb/ZORKERB-II` をバリアントとして指定します。`examples/zorkerb/` 内の原版文書は r30 の単独配布用です。ソース用 ZIP の照合には展開先直下の `SHA256SUMS.txt` を、原版の照合には r30 の配布物と付属の一覧を使います。

## PyPy

端末での実行には、対応する Python バージョンの PyPy も使えます。計算や反復の多い ERB では JIT による高速化が期待でき、効果はプログラムと環境に依存します。

```sh
pypy3 PyEmuera.pyz "variant-folder"
```

[BadAppleERB v1.0.0](https://github.com/Meistertech-JP/BadAppleERB/releases/tag/v1.0.0) は『Bad Apple!!』の影絵を ERB で計算し、79 桁 × 24 行の端末文字画面に描画します。6,573 フレーム、30 fps の時間軸で 3 分 39.1 秒です。Windows・Linux 向けの公開配布物には PyEmuera 3.0.0 と PyPy 8.0.1（Python 3.12.15）が同梱されています。

PyEmuera 3.1.0 で時間同期モードを全編再生したときの平均は、**PyPy 8.0.1 で 29.4 fps**、**CPython 3.12.10 で 5.9 fps** でした（Windows 10、80×25 の ConPTY 端末）。

## スマートフォン

スマートフォンの Python ターミナルでも、PC と同じ `PyEmuera.pyz` を使えます。Python 3.10 以上を用意し、`python PyEmuera.pyz "variant-folder"`（環境に応じて `python3`）で起動します。バリアントを読み込めて、保存先に書き込める場所から実行してください。

## ドキュメント

- [起動オプション一覧](docs/cli_ja.md) · [セーブの使い方](README_ja.md#セーブ)
- [対応機能](docs/features_ja.md) · [互換性と検証範囲](COMPATIBILITY_ja.md)
- [JSONL API v1](docs/jsonl-api_ja.md) · [変更履歴](CHANGELOG_ja.md)
- [ライセンス](LICENSE) · [第三者の権利表示](THIRD_PARTY_NOTICES.md)

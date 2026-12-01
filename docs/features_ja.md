# PyEmuera 3.1.0 の対応機能

[English](features.md)

| 分野 | CLI の対応範囲 |
| --- | --- |
| バリアント実行 | ERB・ERH・CSV・Emuera の設定を読み込み、イベント関数、式、配列、制御構文、文字出力を実行します。参照対象は Emuera1824+v24 です。EE・EM 固有の拡張は対象外です。 |
| 端末 | 文字表示とキーボード入力に対応します。数値、文字列、時間制限付き入力を扱い、ボタンのラベルを文字で表示できます。本家 GUI のマウス入力、フォント、ピクセル配置、音声は対象外です。 |
| 画像データ | 一部の命令で画面外ビットマップの生成、ピクセル操作、メモリ上での描画、ファイル入出力、スプライト情報の照会を行えます。読み込みは非圧縮 24 ビット BMP と非インターレースの 8 ビット RGB・RGBA PNG の一部に対応し、書き出しは PNG です。これらの画像は端末には表示されません。 |
| セーブ | 既定は JSON 形式です。Emuera のテキスト・バイナリ形式も選べます。新規保存先は元ファイルと分かれています。相互運用の範囲はバリアントにより異なります。 |
| 開発・検証 | `--check` で読み込みと宣言を確認し、`--analysis` で解析ログを出力します。`--inputs` で入力を再生し、`--record-inputs` で受理した入力を記録できます。 |
| 外部連携 | [JSONL API](jsonl-api_ja.md) から文字出力、実行状態、選択肢、変数を取得し、対象の revision を指定して入力できます。 |

起動オプションは `python PyEmuera.pyz --help` または[使い方](../README_ja.md#起動オプション)を参照してください。`INPUTMOUSEKEY` の制限は [CLI の仕様](cli-inputmousekey.md)、命令単位の動作は [Emuera-Compatibility-Survey](https://github.com/Meistertech-JP/Emuera-Compatibility-Survey) に記載しています。

# PyEmuera 3.5.0 開発者向けガイド

[実行環境・テスト・ビルド](README_DEVELOPERS_ja.md) · [実行経路と責務](ARCHITECTURE_ja.md) · [互換性の確認範囲](COMPATIBILITY_ja.md)

`dev/3.5.0` のソースから正式 GUI を起動するには `python run_pyemuera.py --gui "バリアントフォルダー"` を使います。引数なしの対話起動で GUI が開くのは単体の `PyEmuera.pyz` です。従来のゲームの位置引数だけを渡すと CLI で起動します。[GUI の使い方](docs/gui-jsonl_ja.md)・[起動オプション](docs/cli_ja.md)

単体 pyz に GUI、ランタイム、翻訳サービスを収録しています。GUI は別プロセスのランタイムと [JSONL v2](docs/gui-protocol_ja.md) で通信し、翻訳には[独立したサービス](docs/translation-jsonl_ja.md)を使います。[JSONL v1](docs/jsonl-api_ja.md) も引き続き利用できます。

[開発・受入計画](dev/3.5.0/README_ja.md)と[正式回帰の対象](README_DEVELOPERS_ja.md#製品の正式回帰)を参照してください。互換性の判断には [Emuera Compatibility Survey](https://github.com/Meistertech-JP/Emuera-Compatibility-Survey) の本家観測とその条件を使います。3.2.0 の実績と 3.5.0 開発版の検証結果は分けて扱います。

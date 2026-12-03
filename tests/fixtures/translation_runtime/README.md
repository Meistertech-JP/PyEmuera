# 翻訳用の実行fixture

`@STRUCTURES` は分割本文、ボタン、自由入力、ゲージ、HTMLの見出しと地図を表示する。`@PAGES` は連続する2回のPRINTWの後に表示を消し、期限付き整数入力を行う。`@MAIN` でこの順に両方を実行できる。ゲーム本文はこの試験用に作成した。

## 原典位置と試験の対応

位置は設計書§8.3の調査記録に従う。各パスは該当ゲームルートからの相対パス。TF01〜TF06は `@STRUCTURES`、TF07・TF08は `@PAGES` を使う。

| 原典 | ファイル・関数・行 | 借りた表示／入力構造 | 試験 |
| --- | --- | --- | --- |
| V1 era紅魔館protoNTR0007 | `ERB/COMF400.ERB` 172–200 | 文字地図と部屋名ボタン | TF05 |
| V1 | `ERB/PRINT_STATE.ERB` 19–24 | 名称・ゲージ・数値 | TF04 |
| V1 | `ERB/CHARA_SET.ERB` 27–52 | 名前入力と空Enter | TF03 |
| V2 ZORKERB開発ブランチ | `ZORKERB-I/ERB/30_Display.ERB` の `@Z_DESCRIBE_ROOM` 63–80、`@Z_V_SCORE` 164–191 | 条件付きの分割本文と展開済み数値 | TF01 |
| V2 | `ZORKERB-I/ERB/42_CommandStream.ERB` 19–24 | parserが受け取る自由入力 | TF03 |
| V2 | `U-ZORK/ERB/Flow.ERB` の `@UC_CONTROL` 107–114、`@UC_OPTION` 231–247 | ラベルと型付き値 | TF02 |
| V3 東方触手変 Ver1.01.0 | `ERB/メインメニュー（SHOP）/WIKI用関数/SHOW_CHARA_WIKI.ERB` 32–96 | ページ送りボタンの文字列値と表示名 | TF02、TF07 |
| V3 | `ERB/メッセージ・口上関連/PRINT_MESSAGE.ERB` 52–121 | 展開済みの本文、消去、キー待ち | TF07 |
| V4 東方触手宮 Ver1.19.0 | `ERB/メインメニュー（SHOP）/PRINT_MAP_INFO.ERB` の `@PRINT_MAP_SET_TOOLTIP` 1122–1235 | 部屋番号・罫線に付くtooltipとHTML再表示 | TF05 |
| V4 | `ERB/BATTLE/SELECT_COMMAND_AI.ERB` の `@SELECT_COMMAND_ALL_AI` 418–445 | 期限付き入力と既定値 | TF08 |
| V5 eratohoJ+ v1.05.5 | `ERB/CONFIG.ERB` の `@NAME_CONVERT` 466–512 | 分割本文、名前、確認 | TF01、TF03 |
| V5 | `ERB/SHOP.ERB` の `@SHOW_SHOP` 25–64 | 名称・ゲージ・数値 | TF04 |
| V5 | `ERB/EVENT_K112.ERB` 270–273 | 中央揃え・太字のHTML見出し | TF06 |
| V6 eratohoYM Mk-3改8proto6 | `ERB/システム_イベント/PROLOGUE.ERB` の `@PROLOGUE_MENU_YM` 26–80、`@EXE_PROLOGUE_YM_0` 102–140 | ページ付きメニューと連続PRINTW | TF07 |
| V6 | `ERB/システム_メイン画面/PRINT_PALAM.ERB` の `@NEW_PRINT_PALAM` 51–92 | 同一行の名称・数値・記号ゲージ | TF04 |

## 公開APIと参照GUI

`python -B -S -m unittest discover -s tests -p test_translation_runtime.py -v` で、実際のランタイムと翻訳サービスをそれぞれ子プロセスとして起動する。HTTP応答はループバックの固定サーバーが返す。

GUIでも同じゲームを開ける。参照GUIの `--entry STRUCTURES` とこのディレクトリを指定し、`--translation-profile` にローカルfixtureのprofileを渡す。原文側の `Open/Mira/17` と、別領域の訳文、整数と文字列のボタン値が照合点になる。ページ送りだけを見る場合は `--entry PAGES` を使う。Tk、公開API二本、実際のクリックを通す試験は `tests/test_reference_gui_product.py` にある。

# PyEmuera（ぱみゅーら）

[English](README_en.md) · [配布ページ](https://github.com/Meistertech-JP/PyEmuera/releases) · [変更履歴](CHANGELOG_ja.md)

PyEmuera は、Emuera 用のゲーム（バリアント）を Python で遊べる互換エンジンです。互換性の対象は Emuera 1.824+v24 です。EE・EM 固有の拡張機能は対象外です。

PyEmuera 3.6.0 は通常、画像やマウス操作に対応した GUI で起動します。下の画面例は 3.5.0 のものです。

![PyEmuera 3.5.0 で同梱ゲーム「ぱみゅーら散歩帳」をプレイ](docs/images/pyemuera-350-ja.png)

## ゲームを始める

**ゲームのフォルダーに `PyEmuera.pyz` を置いてダブルクリック**すると、GUI で遊べます。Windows での手順は次のとおりです。

1. **Python を用意する**
   [Windows 用 Python](https://www.python.org/downloads/windows/) の 3.10 以降を、Tcl/Tk と一緒にインストールします。インストール済みなら、`.pyz` ファイルを Tk 対応の Python で開けることを確認してください。
2. **ゲームのフォルダーに置く**
   [配布ページ](https://github.com/Meistertech-JP/PyEmuera/releases) から `PyEmuera.pyz` を入手します。実行用 ZIP を展開して中の同名ファイルを使うこともできます。ゲームの `ERB` や `CSV` がある階層に **`PyEmuera.pyz` だけ**をコピーします。`Emuera.exe` は残しておけます。3.2.0 の参照 GUI で必要だった `tools` や `examples` の別途配置も不要です。
3. **ダブルクリックする**
   `.pyz` が Python に関連付けられていれば、ゲームが始まります。フォルダー選択画面が開いたら、遊びたいゲームの `ERB` が入っているフォルダーを選びます。

設定やマクロを保存すると、本家 Emuera と共有するファイルも更新されます。初めて試すときはゲームのコピーを使うと安心です。

Linux では Python と Tkinter を用意し、ゲームのフォルダーで `python3 PyEmuera.pyz` を実行します。GUI が開かない場合は `python -m tkinter`（Linux では `python3 -m tkinter`）で確認用の小さな画面が表示されるかを確かめてください。

## 表示文を翻訳する

**翻訳 → 翻訳設定…** から、DeepL Free／Pro、OpenAI、LM Studio（PLaMo Translate など）、その他の OpenAI 互換 API を選べます。翻訳元と翻訳先の言語、必要に応じて接続先、モデル、API キーを設定します。接続を確認して「翻訳を有効にする」を押すと、表示中の対象文が自動で翻訳されます。

翻訳欄の上の境界線をドラッグすると高さを変えられます。**翻訳** メニューで非表示・分離・再結合を選べます。**翻訳表示の設定…** で書体・文字サイズ・色を変更できます。非表示にしても翻訳は続きます。送信を止めるには翻訳設定で翻訳を停止してください。

文字を右クリックすると、その文を手動で翻訳できます。メッセージ送りの待機中は Shift＋右クリックを使います。`INPUTMOUSEKEY` の待機中はゲームが右クリックを受け取ります。ゲームに渡す入力やボタンの値、原文、セーブ内容は翻訳で変わりません。

通常のプレイはオフラインでできます。翻訳では、画面に表示された名前なども選んだ接続先に送られることがあります。外部サービスにはインターネット接続が必要です。API キーは既存の値を使うか、今回だけ入力できます。保存を選ぶと Windows ではユーザー環境変数、Linux では所有者だけが読める設定フォルダー内の平文ファイルに記録されます。既存値の置き換えには確認があり、保存後は同じユーザーで動く他のプログラムからも読み取れます。[詳しい設定方法](docs/gui-jsonl_ja.md)

<details>
<summary>翻訳設定と表示例を見る</summary>

画面例には、説明用に用意した文章と訳文を使用しています。

![翻訳サービスの選択と設定](docs/screenshots/translation-setup.png)

![翻訳欄をゲーム画面に結合](docs/screenshots/translation-docked.png)

![翻訳ウィンドウを分離](docs/screenshots/translation-detached.png)

</details>

## 端末で遊ぶ・ゲームの外から起動する

実行用 ZIP の展開先で、`variant-folder` を遊びたいゲームのパスに置き換えます。最初の行は GUI、次の行は端末での起動です。

```sh
python PyEmuera.pyz --gui "variant-folder"
python PyEmuera.pyz --cli "variant-folder"
```

これまでの `python PyEmuera.pyz "variant-folder"` や、Windows でゲームのフォルダーを `Start_PyEmuera.bat` にドラッグ＆ドロップする方法でも端末で遊べます。引数なしの対話起動ではゲームを探し、見つからなければフォルダー選択画面を開きます。Tk やディスプレイが使えないときは端末で起動します。標準入力または標準出力をファイルやパイプにつないだ場合も端末版が動きます。

GUI の **PyEmuera → CLI で再起動** は、通常の入力待ちで利用できます。確認の既定はキャンセルです。実行するとゲームが最初から始まり、未保存の進行は失われます。マウス操作などが必須の場面では利用できないことがあります。

## 3.6.0 の変更

- Linux などでゲームの指定フォントが見つからないとき、ゲームの言語に合う書体を探します。日本語の「、」「。」が中央に出る場合は、[フォントの確認方法](docs/platforms_ja.md)をご覧ください。
- **PyEmuera → 保存形式（次回起動）** でゲームごとに JSON、Emuera テキスト、Emuera バイナリを選べます。既定は JSON のままです。選択だけで既存のセーブが書き換わることはありません。
- **PyEmuera → 実行環境レポート** でフォントや描画方式を確認できます。端末では `python PyEmuera.pyz --diagnose` を使えます。
- 変数や配列の参照と、変数の型を調べる処理を高速化しました。画面の変更箇所を効率よく送るようにし、Linux で PyPy を使う場合は画像取得の待ち時間も短縮しました。効果はゲームと環境で異なります。

動作を確認したのは Windows 10 と QEMU 上の Alpine Linux です。Windows 11 と macOS はソース上の移植性を調べましたが、実機での確認はしていません。Ubuntu と Android でも今回は実行していません。Linux では日本語用のフォントを用意し、実行環境レポートで実際に選ばれた書体を確認できます。

[Emuera Compatibility Survey 1.4.0](https://github.com/Meistertech-JP/Emuera-Compatibility-Survey/releases/tag/v1.4.0) の主シナリオ 2,898 件のうち、観測した範囲で Windows は全件、Linux は 2,896 件が本家と一致しました。Linux の残り 2 件は Arial の有無による違いです。過去の観測を含む集計です。

## 前版（3.5.0）の変更

- GUI、ランタイム、翻訳設定例を単体の pyz に収録しました。GUI は JSONL v2 でランタイムと通信し、翻訳サービスも独立したプロセスで動きます。
- 本家の配置に合わせて通常設定を 8 タブにまとめ、デバッグ設定を別画面にしました。表示言語と翻訳欄の設定はゲームの設定と分けて保存します。
- 読み込み時の重複する関数検索を減らし、式評価では通常のローカル変数を少ない手順で参照できるようにしました。[変更ごとの測定結果](dev/3.5.0/P2_ja.md)
- 端末版、JSONL v1・v2、解析、入力再生も引き続き使えます。[対応機能と制限](docs/features_ja.md)
- 文字列の幅を測るときの応答待ちを短縮しました。画像は変更箇所や単色の情報を優先して送り、十分に小さくなるデータには可逆圧縮を使います。Windows の GDI+ で描画をやり直すために複製する範囲を絞り、Tk でも変更された行を部分的に更新します。
- Windows では通信中に新しいメッセージが届くと GUI に通知します。画像の上下に離れた変更があるときは、間の行の変換を省きます。圧縮に向くかどうかは画像の複数箇所から見積もります。

<details>
<summary>画像表示と設定画面を見る</summary>

![画像とスプライトの表示](docs/screenshots/graphics.png)

![通常設定の 8 タブ](docs/screenshots/settings.png)

![独立したデバッグ設定](docs/screenshots/debug.png)

</details>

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

GUI を使うときは同じ処理系で `pypy3 -m tkinter` を確認してください。Linux では PyPy の Tk バインディングと、互いに対応する Tcl/Tk のライブラリ・スクリプトが必要です。CPython の Tk だけでは確認できません。

[BadAppleERB v1.0.0](https://github.com/Meistertech-JP/BadAppleERB/releases/tag/v1.0.0) は『Bad Apple!!』の影絵を ERB で計算し、79 桁 × 24 行の端末文字画面に描画します。6,573 フレーム、30 fps の時間軸で 3 分 39.1 秒です。Windows・Linux 向けの公開配布物には PyEmuera 3.0.0 と PyPy 8.0.1（Python 3.12.15）が同梱されています。

PyEmuera 3.1.0 で時間同期モードを全編再生したときの平均は、**PyPy 8.0.1 で 29.4 fps**、**CPython 3.12.10 で 5.9 fps** でした（Windows 10、80×25 の ConPTY 端末）。

## スマートフォン

Python 3.10 以上の端末アプリで試す場合は、ゲームを読み込めて保存先に書き込める場所から `python PyEmuera.pyz "variant-folder"` を実行してください。3.6.0 のスマートフォンでの動作は未確認です。

## どうしてPythonで？

本家EmueraはWindowsを中心に発展してきたため、Windows以外の環境で動かすにはいくつかのハードルがありました。細かな挙動を調べたり修正したりするにもC#コードの変更と再ビルドが必要で、文字列処理など一部の動作は.NETランタイムやOSの実装に依存するため、アプリケーションのソースコードだけでは追いきれないこともあります。

PyEmueraは、既存のEmuera用バリアントを活かしながら、**動作を読み、変更し、試しやすい実行環境**を目指して作られました。Pythonならソースを変更して再コンパイルなしに試すことができ、Pythonの標準ライブラリを中心とした実装によって、特定のOSに依存しない実行環境を目指すことができます。

現在のPyEmueraは、端末とGUIの両方でゲームを実行できます。標準入出力やJSONL APIを通じて、外部プログラムからゲームの状態を取得したり、入力を行ったりすることもできます。

AIを活用したバリアントの制作・動作検証、プレイの自動化、外部ツールとの連携、そして新しい遊び方の開拓にも使えます。

**PyEmueraは、Emueraを遊ぶためだけでなく、Emueraで新しいことをするための実行環境です。**

## ドキュメント

- [起動オプション](docs/cli_ja.md) · [セーブ](#セーブ) · [GUI の操作](docs/gui-jsonl_ja.md)
- [対応機能](docs/features_ja.md) · [互換性と検証範囲](COMPATIBILITY_ja.md) · [変更履歴](CHANGELOG_ja.md)
- [JSONL v1](docs/jsonl-api_ja.md) · [JSONL v2](docs/gui-protocol_ja.md) · [翻訳サービス](docs/translation-jsonl_ja.md)
- [開発者ガイド](README_DEVELOPERS_ja.md) · [アーキテクチャ](ARCHITECTURE_ja.md) · [Emuera Compatibility Survey](https://github.com/Meistertech-JP/Emuera-Compatibility-Survey/releases)
- [ライセンス](LICENSE) · [第三者の権利表示](THIRD_PARTY_NOTICES.md) · [出典](SOURCES.md)

ソースとテストは Release に添付した `PyEmuera-3.6.0-source.zip` に収録しています。GitHub が自動生成する「Source code」とは内容が異なります。以下の動画は従来の端末表示の例です。

![端末でのゲームプレイ](docs/images/gameplay-demo.webp)
![ERBによるリアルタイムのワイヤーフレーム描画](docs/images/wireframe-demo.webp)

## 起動オプション

[起動オプション一覧](docs/cli_ja.md)に、表示・文字コード、保存形式、入力再生、解析、レポートなど、すべての引数と既定値をまとめています。端末で一覧を表示するには `python PyEmuera.pyz --help` を実行してください。

## 事前確認と解析

```console
python PyEmuera.pyz "バリアントフォルダー" --check --report check-01.json
```

`--check` はバリアントを開始せずに、読み込み・登録・宣言の静的な確認だけを行います。終了コードは、問題が見つからなければ 0、検査で問題を報告した場合は 2、致命的なエラーでは 1 です。バリアントが最後まで動くことの証明にはなりません。

```console
python PyEmuera.pyz --analysis "バリアントフォルダー/ERB" --analysis-root "バリアントフォルダー"
python PyEmuera.pyz --analysis "対象A.ERB" "対象B.ERB" --analysis-root "バリアントフォルダー" --analysis-log "analysis-01.log"
```

`--analysis` は本家の解析モードに相当する出力（UTF-16LE BOM・CRLF の `Analysis.log`）を作ります。出力先を指定しない場合は、バリアントフォルダーに `Analysis.log` を書き込みます。既存のファイルを残したい場合は `--analysis-log` で別の場所を指定してください。

## ファイルの書き込み先

バリアントの ERB・ERH・CSV と既存の本家セーブ（`.sav`）は読み込み元です。ゲームのセーブや ERB 命令によるログ・テキストの出力先は、バリアントフォルダー内の `.pyemuera` にあります。

| 場所 | 内容 |
| --- | --- |
| `.pyemuera/saves` | PyEmuera 形式（JSON）のセーブ（既定） |
| `.pyemuera/native-saves` | `--save-format emuera-text` / `emuera-binary` を指定したときのセーブ |
| `.pyemuera/deleted-saves` | ゲームがセーブを削除したときの記録（本家のセーブ自体は消しません） |
| `.pyemuera/logs` | バリアントが OUTPUTLOG で出力したログ |
| `.pyemuera/character-data`、`.pyemuera/text-root`、`.pyemuera/text-sav` | バリアントが保存したキャラクターデータ・テキストファイル |

GUI で設定を保存すると、バリアント内の `emuera.config` または `debug/debug.config` を更新します。編集したキーマクロは `macro.txt` に保存されます。デバッグウィンドウを閉じると、監視式とログを `debug/watchlist.csv` と `debug/console.log` に保存する場合があります。GUI の「ログを保存する...」は選択したログファイルに、展開版の GUI モジュールで使える `--record` は表示内容・入力・ホストの応答を含むゲームとの通信記録を指定ファイルに書き込みます。

このほか、`--report`・`--session-report`・`--error-report`・`--record-inputs`・`--trace-report`・`--profile-vm` で指定した JSON ファイルは、指定した場所に作られます（相対パスは、コマンドを実行したフォルダーからの位置です）。これらの JSON ファイルは、バリアントの `ERB`・`CSV`・`.pyemuera` の中には作れず、同名のファイルがあると上書きせずに停止します（`--overwrite-reports` で上書き）。`--analysis` の `Analysis.log` は、指定した場所、または指定がなければバリアントフォルダーに作られます。

## セーブ

**PyEmuera → 保存形式（次回起動）** の選択は次にそのゲームを起動したときから有効です。JSON の保存先は `.pyemuera/saves` です。Emuera の 2 形式は `.pyemuera/native-saves` を共有するので、同じ番号に保存すると上書きされます。読み込みは選択中の保存先、もう一方、本家の順です。削除済みのスロットは自動で復活しません。

選択しても既存セーブの変換や本家フォルダーへの書き戻しは行いません。本家で試すときは、別に複製した同じゲームで、空きスロットを使ってください。ユーザー定義の `SAVEDATA CHARADATA` にはバイナリが必要です。テキスト形式では `SAVESTR` の改行で読み込み時の要素がずれることがあります。全ゲームでの復元は保証できません。

PyEmuera では、本家 Emuera のテキスト形式・バイナリ形式でもセーブできます。次のいずれかで起動し、バリアント内の保存操作を行ってください。

```console
python PyEmuera.pyz "バリアントフォルダー" --save-format emuera-text
python PyEmuera.pyz "バリアントフォルダー" --save-format emuera-binary
```

本家形式で作成したセーブは、バリアントフォルダー内の `.pyemuera/native-saves` に入ります。既定の形式は PyEmuera の JSON（`--save-format json`）です。既存の本家セーブ（`save00.sav` など）は読み込み元として使えます。同じ番号に保存すると、PyEmuera 側のファイルが更新されます。バックアップには `.pyemuera` も含めてください。

本家で読み戻せるデータの範囲と乱数の引き継ぎは、[互換性と検証範囲](COMPATIBILITY_ja.md)と[起動オプション一覧](docs/cli_ja.md)を参照してください。

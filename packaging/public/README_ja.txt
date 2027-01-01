PyEmuera 3.6.0（ぱみゅーら）
==============================================================

PyEmuera は Emuera 用のゲーム（バリアント）を Python で遊べる互換エンジンです。
PyEmuera は Emuera 1.824+v24 を互換性の対象としています。EE・EM 固有の拡張機能は対象外です。
英語版は README_en.txt です。

3.6.0 では、指定書体がないときにゲームの言語に合わせて代替フォントを選びます。
Linux で日本語の句読点が中央に出る場合は、日本語向けの書体（Noto Sans CJK JP など）が
利用できるか、PyEmuera メニューの「実行環境レポート」で確認してください。
端末からは python PyEmuera.pyz --diagnose で環境情報を表示できます。

Windows 10 と QEMU 上の Alpine Linux で GUI を確認しました。正式回帰 4,461 件のうち、
各 OS で対象となる試験はすべて合格しました。

「保存形式（次回起動）」でゲームごとに保存形式を選べます。既定は JSON です。
設定を変えるだけでは、既存のセーブは移動も変換もされません。JSON は .pyemuera/saves、
本家テキストとバイナリは共通の .pyemuera/native-saves に保存します。同じ保存先で
同じ番号を使うと上書きされます。本家に移す前に、ゲームとセーブのコピーで試してください。
SAVEDATA CHARADATA の独自変数にはバイナリが必要です。テキストでは SAVESTR 内の改行で
読み込み時に要素がずれる場合があります。

また、変数や配列の参照を高速化し、モニターの取り外しで画面外に残ったウィンドウが
見える位置に戻るようにしました。

Windows でゲームを始める

  1. Python 3.10 以上と Tcl/Tk を用意します。コマンド プロンプトで
     python -m tkinter を実行し、小さなウィンドウが開くことを確認します。
     導入手順は HOW_TO_USE_ja.txt の2章にあります。
     https://www.python.org/downloads/windows/
  2. PyEmuera-3.6.0-runtime.zip を右クリックし、「すべて展開」を選びます。
     ゲームの設定やマクロは本家 Emuera と共有するので、初めて試すときは
     ゲームのコピーを使うと安心です。
  3. PyEmuera.pyz だけをゲームのフォルダーにコピーします。GUI と翻訳用の
     設定例はこのファイルに入っています。tools と examples のコピーは不要です。

      ゲームのフォルダー
        ├ ERB
        ├ CSV
        ├ emuera.config （ある場合）
        ├ Emuera.exe    （そのまま残せます）
        └ PyEmuera.pyz  ← ここにコピー

  4. .pyz が Tk を使える Python に関連付け済みなら、PyEmuera.pyz を
     ダブルクリックすると GUI が開きます。関連付けがない場合は、
     ゲームのフォルダーで次のコマンドを実行します。

      python PyEmuera.pyz

  ゲームにコピーせずに遊ぶには、展開先の Start_PyEmuera.bat を引数なしで
  ダブルクリックし、ゲームのフォルダーを選びます。ゲームのフォルダーを
  Start_PyEmuera.bat にドラッグ＆ドロップすると、従来どおり端末（CLI）で
  起動します。画像やマウス操作が必要なゲームには GUI を使ってください。

GUI と CLI の選び方

  展開先で variant-folder をゲームのパスに置き換えます。1行目は GUI、
  2行目は CLI です。3行目のようにパスだけを渡す従来の方法も CLI です。

      python PyEmuera.pyz --gui "variant-folder"
      python PyEmuera.pyz --cli "variant-folder"
      python PyEmuera.pyz "variant-folder"

  引数なしの対話起動は GUI が標準です。まず pyz のあるフォルダー、次に
  作業フォルダーで ERB を探し、どちらにもなければフォルダー選択画面を開きます。
  Tk や画面を使えないときは CLI に移ります。--gui を明示したときは
  エラーで終了します。標準入力または標準出力をリダイレクトする場合、
  引数なしでは CLI になり、--gui は使えません。CLI には Tk は不要です。

  GUI の「PyEmuera → CLI で再起動…」は、通常の入力待ちで選べます。
  先にゲーム内でセーブしてください。自動保存は行いません。保存していない進行は
  失われます。確認の既定はキャンセルです。切替が無効なときは理由を表示します。
  切り替えられても、後の場面でマウス入力などが必要になることがあります。
  GUI に戻るには CLI を終了し、同じゲームを --gui で起動し直します。

表示言語とゲームの設定

  初回は日本語です。「PyEmuera → 表示言語 → English」で英語に切り替えます。
  ゲームの原文や翻訳元・翻訳先の言語は変わりません。

  「ヘルプ → 設定」の 8 タブで通常設定 64 項目を確認できます。
  ゲーム側で固定された項目は変更できません。「保存」は次回起動時に反映し、
  「保存して再起動」は保存後にゲームを起動し直します。「キャンセル」で
  変更を破棄します。デバッグ設定 7 項目を変更するには --gui --debug で起動し、
  Ctrl+D でデバッグウインドウを開いて「設定 → コンフィグ」を選びます。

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
  PyEmuera 3.6.0 の同梱版では上記の手順で起動してください。
  zorkerb/SHA256SUMS.txt は原版の PyEmuera-3.0.0.pyz とランチャーを
  含む r30 の記録です。この実行用 ZIP の内容は展開先直下の
  SHA256SUMS.txt で照合してください。

  「ぱみゅーら散歩帳」は、1行目で GUI を開き、2行目で入力例を自動再生できます。

      python PyEmuera.pyz --gui sample
      python PyEmuera.pyz sample --inputs sample/replay.txt --no-wait

Linux・PyPy・スマートフォン

  Linux では必要に応じて python3 を使います。GUI には画面と、使う Python に
  対応する tkinter と Tcl/Tk が必要です。足りない場合は OS のパッケージ管理で
  導入し、python3 -m tkinter で確認します。Python 3.10 以上に対応する PyPy を
  使う場合は pypy3 -m tkinter で別途確認してください。

      pypy3 PyEmuera.pyz "variant-folder"

  スマートフォンで端末版を試す場合は、Python 3.10 以上の端末アプリで
  ゲームとセーブ先を読み書きできる場所を使います。3.6.0 での動作は未確認です。

翻訳を使う

  通常のプレイはオフラインでできます。「翻訳 → 翻訳設定…」で DeepL Free／Pro、
  OpenAI、LM Studio（PLaMo Translate など）、その他の OpenAI 互換 API から
  選びます。翻訳元と翻訳先の言語、必要に応じて接続先、モデル、API キーを
  指定します。PLaMo はモデルに合う種類を選び、「接続確認・モデル取得」を
  押してモデルを選ぶか ID を入力します。

  「翻訳を有効にする」を押すと、画面の対象文が選んだ接続先に自動で送られます。
  画面上の名前なども含まれます。外部サービスにはインターネット接続が必要です。
  手動で翻訳するには文字を右クリックします。メッセージ送りの待機中は
  Shift＋右クリックを使います。INPUTMOUSEKEY の待機中はゲームの操作が優先です。
  翻訳で原文、ゲームに渡す入力やボタンの値、セーブ内容は変わりません。

  ・境界線をドラッグすると翻訳欄の高さを調整できます。「翻訳」メニューの
    「翻訳欄を非表示」「翻訳欄を表示」で表示を切り替えます。隠しても翻訳は
    続きます。新たな送信を止めるには「翻訳を停止」を選びます。
  ・「翻訳欄を分離」で別ウィンドウに移し、「翻訳欄を再結合」または別窓の × で
    元に戻します。訳文の履歴はそのままです。別窓が見つからない場合は
    「翻訳ウィンドウの位置を戻す」を選びます。
  ・「翻訳表示の設定…」でフォント、文字サイズ、文字色、背景色を変更できます。

  API キーは既存のものを使うか、今回だけ伏せ字で入力できます。保存を選ぶと
  Windows ではユーザー環境変数、Linux では設定フォルダー内の所有者専用の
  平文ファイルに記録します。既存値を置き換える前に確認されます。同じユーザーの
  他のアプリも保存値を読めます。公式接続先には DEEPL_AUTH_KEY、OPENAI_API_KEY、
  自分で指定した接続先には専用のキーを使います。

外部ツールと記録

  GUI は別プロセスのランタイムと JSONL v2 で通信します。翻訳サービスも独立して
  動きます。--jsonl-api は既定で v1、描画やマウスを扱うホストは --jsonl-api
  --jsonl-version 2 を使います。静的検査（--check）、入力再生（--inputs）や
  各サービスの単独起動では GUI は開きません。

  ローカルサーバーとモデルを用意し、展開先の設定例で翻訳サービスだけを起動する例

      python PyEmuera.pyz --translation-jsonl --profile examples/translation/local-plamo3.json

  GUI の通信を記録する --record は、展開先の tools.reference_gui 用です。
  --gui で指定できるのはゲームのパスと --debug です。設定と記録の手順は
  docs/gui-jsonl_ja.md、通信仕様は docs/gui-protocol_ja.md、
  docs/translation-jsonl_ja.md とソース用 ZIP の docs/jsonl-api_ja.md にあります。

セーブと設定の保存先

  ゲーム内のセーブはバリアントの .pyemuera/ に入ります。本家と共有する
  通常設定は emuera.config、デバッグ設定は debug/debug.config に保存します。
  変更したキーマクロは GUI の再起動・終了時に macro.txt に保存します。
  デバッグ時のウォッチ保存先は debug/watchlist.csv です。デバッグ窓を閉じると
  ウォッチ一覧と debug/console.log を保存します。GUI のログ出力はゲーム内で
  選んだ .log（既定名 emuera.log）です。

  GUI の表示言語と翻訳欄の外観は gui.json、保存した翻訳設定は translation.json
  に記録します。通常の保存先は Windows では %APPDATA%/PyEmuera、Linux では
  ~/.config/PyEmuera です。Windows の Check_PyEmuera.bat は読み込みを確認し、
  Diagnose_PyEmuera.bat は端末で診断記録を取ります。記録は展開先の reports/ に
  保存されます。

  詳しくは HOW_TO_USE_ja.txt、KNOWN_ISSUES_ja.txt、CHANGELOG_ja.txt を
  参照してください。ソースとテストは PyEmuera-3.6.0-source.zip にあります。
  https://github.com/Meistertech-JP/PyEmuera

  PyEmuera は MIT License（LICENSE.txt）に従います。
  第三者の権利表示は THIRD_PARTY_NOTICES.txt を参照してください。

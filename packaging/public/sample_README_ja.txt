PyEmuera サンプルバリアント「ぱみゅーら散歩帳」
==============================================================

PyEmuera の動作確認用に作った、短いサンプルバリアントです（非成人向け）。
既存のバリアントの文章や素材は含んでいません。

遊び方
  GUI では、実行用 ZIP の展開先で Start_PyEmuera.bat をダブルクリックし、
  フォルダー選択で「sample」を選びます。コマンドで起動する場合は、
  同じ展開先で次の1行を実行してください（Python 3.10 以上と Tcl/Tk が必要です）。

    python PyEmuera.pyz --gui sample

  端末（CLI）で遊ぶには、sample を Start_PyEmuera.bat にドラッグ＆ドロップするか、
  展開先で次のどちらかを実行します。

    python PyEmuera.pyz --cli sample
    python PyEmuera.pyz sample

  [0] はじめる  … 新しく始めます
  お店の画面
    [0]   地図を買う
    [100] 散歩に出る（散歩の画面で 0 を入力すると散歩、100 でお店に戻る）
    [101] 保存  [102] 読込  [999] 終了

  保存すると、このフォルダーの中に「.pyemuera」フォルダーが作られます。

自動で動かす（確認用）
  replay.txt には、入力の順番が書かれています。コマンド プロンプトで
  次のように起動すると、入力を自動で行い最後まで進みます。

    python PyEmuera.pyz sample --inputs sample/replay.txt --no-wait

  （PyEmuera のフォルダーでコマンド プロンプトを開いて実行してください）

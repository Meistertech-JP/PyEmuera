# P0 の再現

Python 標準ライブラリで動作する。記録済みの数値だけを再集計する場合は、この親ディレクトリで `python -B bench/results.py` を実行する。出力は MEASUREMENTS_ja.md。`-O` は使わない。

## 新しい測定用ディレクトリ

1. 空ディレクトリにこの bench の .py をコピーする。公開タグ v3.2.0 の PyEmuera.pyz と tools/reference_gui を同じ場所へ置く。直下が `PyEmuera.pyz`、`reference_gui/client.py` 等になる。正式 pyz の SHA-256 は `091f916d89ed7ba1d401739bf7c0fee962a1a17103fcac8c8f9c2f42a24018f0`。
2. 製品の examples/zorkerb/ZORKERB-I、ZORKERB-II から ERB と CSV だけをそれぞれ z1、z2 にコピーする。別途用意した RASTERB の ERB と CSV を raster にコピーする。各ディレクトリ内の相対名と原バイトを[マニフェスト](../results/assets.json)で確認する。RASTERB 本体とゲームの保存領域はここには含めない。z2 は入力を与えず予約する。
3. 以下はこの空ディレクトリでの実行例。prepare.py は合成試験とマニフェストを作成する。既存ゲームの場所で実行しない。assets.json の SHA-256 を `d40502fb313c092e8995ac5783fc48301ddd6a083ac37fe3ea4145376634228e` と照合する。次版の実行物を使う場合は旧成果物を保ち、固定するエンジンとクライアント以外が一致していることを確認する。

```powershell
$env:PYTHONUTF8='1'
$env:PYTHONDONTWRITEBYTECODE='1'
$env:PYTHONHASHSEED='350'
python -B prepare.py
Get-FileHash -Algorithm SHA256 -LiteralPath assets.json
python -B measure.py win-cp
pypy3 -B measure.py win-pp
python -B isolate.py win-cp --capture
pypy3 -B isolate.py win-pp
python -B initial.py win-cp
python -B tokens.py win-cp
```

Windows で実際に使った pypy3 は 8.0.1。isolate.py は別デスクトップに自分の子だけを起動する。デスクトップの切替も全体へのキー送信もしない。通常の Tk 環境で表示してよければ `python -B gui_probe.py 新規結果名` も使える。翻訳プロファイルは与えない。診断用ログと session-report にはローカルのファイル情報が入り得るので非公開で扱う。

## Linux

同一の assets.json とその全対象ファイル、measure.py、initial.py、gui_probe.py、prepare.py を p0.zip に入れる。アーカイブ内のルートは測定用ディレクトリの直下。Alpine の既存検証環境と [仮想機の識別値](../results/qemu.json) を使い、別々の一時ディスクで次を実行した。

- `run-guest.sh` は Xvfb 上の CPython GUI、CPython CLI とプロファイル、既存 PyPy の GUI 可否と CLI。PyPy 同梱 Tcl の読み込みが失敗する組合せの GUI 結果は集計外。
- `run-guest-pypy-tk.sh` は PyPy をゲスト内の一時先にコピーし、システムの Tcl/Tk 一式と組み合わせて実画面で測る。ホストでゲスト用シェルを直接実行しない。
- 各ジョブの入力に p0.zip と選んだスクリプトを run-guest.sh として入れ、出力用仮想ディスクに少なくとも12 MiBの余裕を作る。共通環境では `python -B run_job.py JOB --timeout 1300`。REVIEW05_JOB_0 と results.zip を確認する。仮想機がない場合も Xvfb または表示可能な Linux 上で上記の環境変数を export し、measure.py と gui_probe.py を順に実行できる。別環境として記録する。

## 画面と設定

Windows の比較には native/ERB と native/CSV に canvas と同じ原バイトをコピーし、Survey の保全物から SHA-256 `14cf28c137c6b76396c4d02fcb23ba6a31132301ce1fe0fcbab8c9f1c29d8964` の元 exe を native/Emuera1824+v24.exe として配置した。`python -B isolate.py native2`、`python -B isolate.py settings` で本家の初回入力と設定、参照 GUI の設定をキャプチャした。操作対象は検証子のウィンドウに限定する。言語は日本語。設定のキーと所属タブは `python -B inventory.py PRODUCT_ROOT SURVEY_ROOT` で照合する。製品側は 3.2.0 の pyz と dev/3.2.0 を使用する。

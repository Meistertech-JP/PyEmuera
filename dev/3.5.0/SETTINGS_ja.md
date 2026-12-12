# 本家の設定画面と 3.2.0 の対照

Emuera 1.824+v24 の ConfigDialog.Designer.cs と resx から所属タブを取得した。項目名、初期値、型、選択肢、数値範囲を保存済みインベントリと公開 pyz の設定定義に突き合わせた。数値は初期範囲で、保存済みの範囲外値を扱う制御は別途試験する。行番号は本家 Forms/ConfigDialog.cs、最後の表のみ Forms/DebugConfigDialog.cs。表示順は各タブ内の調査順。

本体64項目は emuera.config、デバッグ7項目は debug/debug.config。3.2.0 では同じ一覧編集画面を使う。通常の保存は次の起動、デバッグは次の設定読込で適用。取消では下書きを破棄する。詳細は [設計案](GUI_ja.md) を参照。

## 環境

| 項目 | キー | 初期値 | 入力 | 保存行 |
|---|---|---|---|---|
| マウスを使用する | UseMouse | YES | YES / NO | 283 |
| メニューを使用する | UseMenu | YES | YES / NO | 284 |
| デバッグコマンドを使用する | UseDebugCommand | NO | YES / NO | 285 |
| 多重起動を許可する | AllowMultipleInstances | YES | YES / NO | 286 |
| オートセーブを行なう | AutoSave | YES | YES / NO | 287 |
| キーボードマクロを使用する | UseKeyMacro | YES | YES / NO | 297 |
| セーブデータをsavフォルダ内に作成する | UseSaveFolder | NO | YES / NO | 305 |
| 履歴ログの行数 | MaxLog | 5000 | 500〜1000000 | 325 |
| 無限ループ警告までのミリ秒数 | InfiniteLoopAlertTime | 5000 | 0〜100000 | 331 |
| 表示するセーブデータ数 | SaveDataNos | 20 | 20〜80 | 332 |
| テキストエディタコマンドライン指定 | EditorType | USER_SETTING | SAKURA / TERAPAD / EMEDITOR / USER_SETTING | 409,411,413,415 |
| 関連づけるテキストエディタ | TextEditor | notepad | 実行ファイル | 418 |
| エディタに渡す行指定引数 | EditorArgument | 空文字 | 引数、空可 | 419 |

## 表示

| 項目 | キー | 初期値 | 入力 | 保存行 |
|---|---|---|---|---|
| ボタンの途中で行を折りかえさない | ButtonWrap | NO | YES / NO | 293 |
| PRINTCを並べる数 | PrintCPerLine | 3 | 1〜100 | 326 |
| PRINTCの文字数 | PrintCLength | 25 | 1〜100 | 327 |
| フレーム毎秒 | FPS | 5 | 1〜240 | 329 |
| 描画インターフェース | TextDrawingMode | TEXTRENDERER | WINAPI / TEXTRENDERER / GRAPHICS | 354,356,358 |

## ウィンドウ

| 項目 | キー | 初期値 | 入力 | 保存行 |
|---|---|---|---|---|
| ウィンドウの高さを可変にする | SizableWindow | YES | YES / NO | 288 |
| 起動時のウィンドウ位置を指定する | SetWindowPos | NO | YES / NO | 296 |
| 起動時にウィンドウを最大化する | WindowMaximixed | NO | YES / NO | 300 |
| ウィンドウ幅 | WindowX | 760 | 128〜5000 | 323 |
| ウィンドウ高さ | WindowY | 480 | 128〜5000 | 324 |
| スクロール行数 | ScrollHeight | 1 | 1〜10 | 330 |
| ウィンドウ位置X | WindowPosX | 0 | 0〜10000 | 334 |
| ウィンドウ位置Y | WindowPosY | 0 | 0〜10000 | 335 |

## フォント

| 項目 | キー | 初期値 | 入力 | 保存行 |
|---|---|---|---|---|
| 一行の高さ | LineHeight | 19 | 8〜144 | 328 |
| フォントサイズ | FontSize | 18 | 8〜144 | 337 |
| フォント名 | FontName | ＭＳ ゴシック | フォント名 | 340,342 |
| 文字色 | ForeColor | 192,192,192 | RGB 各0〜255 | 346 |
| 背景色 | BackColor | 0,0,0 | RGB 各0〜255 | 347 |
| 選択中文字色 | FocusColor | 255,255,0 | RGB 各0〜255 | 348 |
| 履歴文字色 | LogColor | 192,192,192 | RGB 各0〜255 | 349 |

## システム

| 項目 | キー | 初期値 | 入力 | 保存行 |
|---|---|---|---|---|
| 大文字小文字の違いを無視する | IgnoreCase | YES | YES / NO | 281 |
| _Rename.csvを利用する | UseRenameFile | NO | YES / NO | 282 |
| _Replace.csvを利用する | UseReplaceFile | YES | YES / NO | 289 |
| サブディレクトリを検索する | SearchSubdirectory | NO | YES / NO | 294 |
| 読み込み順をファイル名順にソートする | SortWithFilename | NO | YES / NO | 295 |
| システム関数の上書きを許可する | AllowFunctionOverloading | YES | YES / NO | 298 |
| システム関数が上書きされたとき警告を表示する | WarnFunctionOverloading | YES | YES / NO | 299 |
| 同名の非イベント関数が複数定義されたとき警告する | WarnNormalFunctionOverloading | NO | YES / NO | 301 |
| 全角スペースをホワイトスペースに含める | SystemAllowFullSpace | YES | YES / NO | 317 |
| 内部で使用する東アジア言語 | useLanguage | JAPANESE | JAPANESE / KOREAN / CHINESE_HANS / CHINESE_HANT | 398,400,402,404 |

## システム2

| 項目 | キー | 初期値 | 入力 | 保存行 |
|---|---|---|---|---|
| セーブデータをUTF-8で保存する | SystemSaveInUTF8 | NO | YES / NO | 309 |
| セーブデータをバイナリ形式で保存する | SystemSaveInBinary | NO | YES / NO | 313 |
| FORM中の三連記号を展開しない | SystemIgnoreTripleSymbol | NO | YES / NO | 314 |
| キャラクタ変数の引数を補完しない | SystemNoTarget | NO | YES / NO | 320 |

## 互換性

| 項目 | キー | 初期値 | 入力 | 保存行 |
|---|---|---|---|---|
| 解釈不可能な行があっても実行する | CompatiErrorLine | NO | YES / NO | 303 |
| CALLNAMEが空文字列の時にNAMEを代入する | CompatiCALLNAME | NO | YES / NO | 304 |
| 擬似変数RANDの仕様をeramakerに合わせる | CompatiRAND | NO | YES / NO | 306 |
| ver1739以前の非ボタン折り返しを再現する | CompatiLinefeedAs1739 | NO | YES / NO | 307 |
| イベント関数のCALLを許可する | CompatiCallEvent | NO | YES / NO | 308 |
| ユーザー関数の全ての引数の省略を許可する | CompatiFuncArgOptional | NO | YES / NO | 311 |
| ユーザー関数の引数に自動的にTOSTRを補完する | CompatiFuncArgAutoConvert | NO | YES / NO | 312 |
| 関数・属性については大文字小文字を無視しない | CompatiFunctionNoignoreCase | NO | YES / NO | 316 |
| SPキャラを使用する | CompatiSPChara | NO | YES / NO | 318 |
| TIMESの計算をeramakerにあわせる | TimesNotRigorousCalculation | NO | YES / NO | 319 |

## 解析

| 項目 | キー | 初期値 | 入力 | 保存行 |
|---|---|---|---|---|
| 呼び出されなかった関数を無視する | IgnoreUncalledFunction | YES | YES / NO | 290 |
| ロード時にレポートを表示する | DisplayReport | NO | YES / NO | 292 |
| eramaker互換性に関する警告を表示する | WarnBackCompatibility | YES | YES / NO | 302 |
| ロード時に引数を解析する | ReduceArgumentOnLoad | NO | NO / ONCE / YES | 364,366,368 |
| 表示する最低警告レベル | DisplayWarningLevel | 1 | 0 / 1 / 2 / 3 | 370 |
| 関数が見つからない警告の扱い | FunctionNotFoundWarning | IGNORE | IGNORE / LATER / ONCE / DISPLAY | 376,378,380,382 |
| 関数が呼び出されなかった警告の扱い | FunctionNotCalledWarning | IGNORE | IGNORE / LATER / ONCE / DISPLAY | 387,389,391,393 |

## デバッグ

| 項目 | キー | 初期値 | 入力 | 保存行 |
|---|---|---|---|---|
| 起動時にデバッグウインドウを表示する | DebugShowWindow | YES | YES / NO | 89 |
| デバッグウインドウを最前面に表示する | DebugWindowTopMost | YES | YES / NO | 90 |
| デバッグウィンドウ位置を指定する | DebugSetWindowPos | NO | YES / NO | 91 |
| デバッグウィンドウ幅 | DebugWindowWidth | 400 | 0〜10000 | 92 |
| デバッグウィンドウ高さ | DebugWindowHeight | 300 | 0〜10000 | 93 |
| デバッグウィンドウ位置X | DebugWindowPosX | 0 | 0〜10000 | 94 |
| デバッグウィンドウ位置Y | DebugWindowPosY | 0 | 0〜10000 | 95 |

## ファイルのみの設定

AllowLongInputByMouse、ChangeMasterNameIfDebug、CompatiDRAWLINE、LastKey、SkipFrame、SystemIgnoreStringSet。本家の設定画面には追加しない。

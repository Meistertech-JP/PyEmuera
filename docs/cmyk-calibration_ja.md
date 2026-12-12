# Windows の CMYK 較正を再生成する

[English](cmyk-calibration.md)

リポジトリ直下で、Windows 版 Python 3.10 以降を使う。`$output` に作成先の未使用のパスを指定する。Python の追加パッケージは不要。

```powershell
python -I -S -B tools/calibrate_cmyk_windows.py --out $output
Get-Item -LiteralPath $output | Select-Object Length
Get-FileHash -LiteralPath $output -Algorithm SHA256
```

| 項目 | 期待値 |
| --- | --- |
| 長さ | 393,216 bytes |
| SHA-256 | `accff6eeb6718a3f898fb86ca84617203df514a86a9fc739c3243b6a302b27bb` |

ツールは公開 ICM API でインストール済みの CMYK プロファイルを列挙し、登録済みの標準 sRGB プロファイルと組み合わせる。CMYK の候補が複数あるときは、元の Windows 環境で使用するものを `--cmyk-profile BASENAME` で指定する。出力の長さや SHA-256 が期待値に一致しない環境では、測定結果を表示して終了する。Windows の設定は変更しない。 [プロファイルの列挙](https://learn.microsoft.com/windows/win32/api/icm/nf-icm-enumcolorprofilesw) · [標準色空間プロファイルの取得](https://learn.microsoft.com/windows/win32/api/icm/nf-icm-getstandardcolorspaceprofilew)

## 測定と等価性の確認

1. 数式から生成した合成デバイスリンクをメモリ上で開く。互いに補完するランプで16格子の位置を測り、全 WORD 値の3種類の順列で Windows API の応答を校正する。同じ格子の65,536色をインストール済みの変換に送り、応答から各色成分の WORD 範囲を求める。 [プロファイルの開き方](https://learn.microsoft.com/windows/win32/api/icm/ns-icm-profile) · [変換の作成](https://learn.microsoft.com/windows/win32/api/icm/nf-icm-createmultiprofiletransform) · [色サンプルの変換](https://learn.microsoft.com/windows/win32/api/icm/nf-icm-translatecolors)
2. 隣の格子点の値が確定している辺で、区間の下限と上限を用いた合成変換を比較する。観測値から選べた WORD を確定する。検証環境では、最初の2,850成分が3巡の測定後に658成分まで減り、残ったのはすべて赤の0／1だった。
3. 各セルは、4軸の端数の降順で分けた24個の単体からなる。単体の5頂点を使う補間重みは非負なので、頂点の WORD をすべて下限またはすべて上限にした結果が、可能な値の範囲を挟む。残った区間を含む630セルのうち、279セルは全頂点が同じ8 bit 値の範囲にあり、セル全体を除外できた。ほかのセルでも同じ条件を単体ごとに適用した。残った28単体について、端数順を満たす8 bit 入力由来の108,484組を評価し、下限と上限がすべて同じ8 bit 値になることを確認した。
4. 赤の残存区間は下限を採用する。較正に使っていない決定的乱数と等間隔の入力、計131,072色を `TranslateBitmapBits` に送り、この選択から求めた RGB8 値と直接照合した。Windows 10 22H2 x64 で全色一致した。 [ビットマップ色の変換](https://learn.microsoft.com/windows/win32/api/icm/nf-icm-translatebitmapbits)

出力は、C・M・Y・K の順で K が最も速く変化する16⁴点の配列。各点に R・G・B の符号なし16 bit 値をビッグエンディアンで並べる。これは観測に基づく CMYK8→RGB8 の等価較正であり、Windows の ICC プロファイル本体とは別のデータである。ツールが取得するのは API の色応答で、インストール済みプロファイルのタグ・バイト列や Windows ライブラリは成果物に含まれない。RGB16 の一致、別プロファイルや別の Windows 色変換経路への適用は検証範囲外。

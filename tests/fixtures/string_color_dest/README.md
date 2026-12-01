# STRING_COLOR_DEST regression fixtures

The six cases reproduce four STRJOIN boundaries, COLOR_FROMRGB argument
validation, and GETLINESTR with an empty dynamic argument. Their official
inventory entries are `STRING_COLOR_DEST_20261116_*` in the pinned
`Meistertech-JP/Emuera-Compatibility-Survey` v1.0.0 catalog at commit
`1306dcfe74a1b4fb0b6f42e08c8683b377cbf415`. All six are catalogued as
`different_scoped`. The Git blob for the pinned catalog has SHA-256
`5a67e49af3008b671d37b27f5fbac746fb7677d9d1cdc982b9d278ced38b4754`.
The six IDs, order and verdicts were checked against that blob. Five now pass their recorded native primary observations
in the 3.1.0 candidate. LINE_EMPTY_DYNAMIC is an observed match that also
matched primary in 3.0.0.

| Case | Exact native primary diagnostic from the retained UTF-16 log |
| --- | --- |
| JOIN_NEGCOUNT | `エラー内容：STRJOINの第4引数(-1)が負の値になっています` |
| JOIN_NEGSTART | `エラー内容：STRJOIN命令の第2引数(-1)は配列ZZSCARRの範囲外です` |
| JOIN_START5 | `エラー内容：STRJOIN命令の第2引数(5)は配列ZZSCARRの範囲外です` |
| JOIN_END5 | `エラー内容：STRJOIN命令の第3引数(5)は配列ZZSCARRの範囲外です` |
| RGB_NEGFIRST_LATEFAULT | `エラー内容：第１引数が0から255の範囲外です` |
| LINE_EMPTY_DYNAMIC | `エラー内容：GETLINESTR関数の引数が空文字列です` |

`ledger.json` includes the original fixture hashes, both identical native
primary-run hashes per case, exact decoded messages, pre-fault markers and
separately captured auxiliary state. Fatal primary post-state is unobserved.
The RGB auxiliary run's late division-by-zero is kept separate from the
primary argument-range diagnostic.

Run `python -X utf8 -m unittest discover -s tests -p test_string_color_dest.py`
from the extracted source package. The tests launch the bundled pyz in a separate
process for each case. When invoked by the release runner, they launch the same
pyz that the runner loaded. The package hashes in `run_inventory.json` identify
the earlier comparison runs.

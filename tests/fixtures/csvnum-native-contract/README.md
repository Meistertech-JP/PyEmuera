# CSVNUM native-contract regressions

This fixture contains 40 redistributable CSVNUM input variants and compact expected results. Each case includes its ERB, CSV and emuera.config inputs, their SHA-256 hashes, the expected public stdout, and native stop-line, diagnostic and warning expectations. Native raw logs and other captured evidence are not included.

The fixtures cover 40 historical `different_scoped` conditions. Four optional-SP cases (B029, B034, B039 and B044) remain unverified and are excluded. B001 matched the public behavior and is also excluded. Original native process natural exit was not observed because the captured processes were terminated during cleanup.

The frozen survey archive SHA-256 is recorded in `case-map.json`. A separate read-only baseline build from commit `94126ec2a3badf5de898acc53f5802bebbf92ade` reproduced the public stdout and native stop lines in all 40 cases. It emitted 36 of 40 native diagnostics and 36 of 40 native warning sets. The four missing diagnostics and four missing warning sets are recorded per case and in the map. The expected native messages and stop locations were checked against both saved Native-01 and Native-02 logs before those raw logs were omitted.

Run the ordinary release suite from the source root after building `PyEmuera.pyz`:

```console
python -X utf8 -B tools/run_final_tests_r47.py --pyz PyEmuera.pyz --suite release --out ../test-result/release.json
```

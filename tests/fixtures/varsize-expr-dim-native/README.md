# VARSIZE expression dimension regressions

This fixture set contains five historical differences and one matched control. The six survey cases cover a valid 3D dimension 1, 2D and 3D requests past the last dimension, negative dimensions for both ranks, and an unknown name returned by a side-effecting helper. `case-map.json` ties each survey ID to its input hashes, two native runs, and earlier PyEmuera 3.0.0 observation.

The `951b94a` change resolves the variable name before evaluating the optional dimension, matching native evaluation order. If the name is unknown, it evaluates the name expression again for the diagnostic and does not evaluate the dimension. `UNKNOWN_NAME` observes this order through helper counters. The `D3_DIM1` control checks a successful 3D lookup and the following state markers.

For declared 2D and 3D arrays, the tests compare the diagnostic body directly with each saved native log. Positive overrun identifies the array by name. Negative dimensions report the CLR array boundary exception. PyEmuera carries both messages through its CLI error code `E_INDEX`. The fatal native runs recorded the preceding helper events and stop line. Post-fault state was not observed.

All twelve original native logs are included under `native-logs/`. The case map pins their SHA-256 digests, the frozen archive, the native executable, and the historical release pyz. The supplied C# source describes the token-specific dimension checks. The retained evidence does not establish source-to-executable build identity.

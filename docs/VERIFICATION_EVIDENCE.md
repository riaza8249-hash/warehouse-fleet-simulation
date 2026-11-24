# Verification evidence

## M1 · Scenario loading and validation

Python 3.12.3, as reported by `python3 --version`. From the repository root,
`python3 -m unittest discover -s tests -v` exited with status 0.
The final run used `PYTHONDONTWRITEBYTECODE=1` to keep generated caches out
of the checkout.

```text
Ran 10 tests in 0.030s

OK
```

| ID | Scenario and purpose | Input | Expected result | Actual result | Status | Evidence |
|---|---|---|---|---|---|---|
| V02 | Load a baseline scenario and minimum valid configuration | Sample file and a one-cell grid with an empty order list and tick cap of 1 | Immutable data with the expected scenario values | Both inputs loaded and assertions passed | Pass | `test_baseline`, `test_minimum_grid_and_tick_cap_with_no_orders` |
| V02 | Reject unreadable or malformed input | Missing file, invalid UTF-8, incomplete JSON and duplicate keys | File-specific diagnostics | All four errors matched the expected diagnostics | Pass | `test_file_and_json_errors` |
| V02 | Reject violations of the M1 schema | Missing fields, malformed grids, invalid coordinates and tick limits, duplicate IDs, unsupported record fields and wrong types | Field-specific validation errors | All rejection assertions passed, including Boolean coordinates and tick limits | Pass | Remaining cases in `tests/test_scenario.py` |

No test failures occurred. This evidence covers the M1 portion of V02.

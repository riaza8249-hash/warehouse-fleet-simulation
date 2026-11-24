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

## M2 · Grid, positions and robot abstraction

On Python 3.12.3, `python3 -m unittest discover -s tests -v` exited
with status 0. The run used `PYTHONDONTWRITEBYTECODE=1`.

```text
Ran 21 tests in 0.037s

OK
```

| ID | Scenario and purpose | Input | Expected result | Actual result | Status | Evidence |
|---|---|---|---|---|---|---|
| V03 | Check coordinate and terrain rules | Equal and invalid coordinates, all terrain kinds, malformed grids, corner and interior queries | Value equality and hashing, rejected invalid data, and fixed orthogonal neighbour order | All assertions passed | Pass | `GridTests` |
| V14 | Check encapsulation and transitions | Attempts to mutate values, source rows and the terrain mapping, plus accepted and rejected robot operations | Immutable values, independent terrain, read-only public robot state and consistent pose and battery | All assertions passed | Pass | `GridTests`, `RobotTests` |
| V02 | Preserve M1 loader behaviour and construct a warehouse | Existing M1 fixtures and baseline scenario conversion | Existing validation passes and conversion supplies typed terrain | All 10 M1 tests and the conversion test passed | Pass | `ScenarioTests`, `test_loaded_scenario_constructs_warehouse` |

No test failures occurred.

## M3 · Three baseline robot types

On Python 3.12.3, `python3 -m unittest discover -s tests -v` exited
with status 0. The run used `PYTHONDONTWRITEBYTECODE=1`.

```text
Ran 26 tests in 0.037s

OK
```

| ID | Scenario and purpose | Input | Expected result | Actual result | Status | Evidence |
|---|---|---|---|---|---|---|
| V04 | Verify baseline robot capabilities and fixed layers | All terrain kinds, parcel and scan work with or without loads, and incompatible layers | Picker handles small parcels, forklift handles large parcels and excludes narrow aisles, drone scans without carrying, and all three reject incompatible layers | All capability and constructor assertions passed | Pass | `BaselineRobotTests` |
| V02 | Verify starting terrain and occupancy | Shelf, blocked and narrow aisle starts, two robots on the same layer, ground and air co-location on floor and dock cells | Invalid terrain and same-layer collisions rejected, cross-layer floor sharing accepted, cross-layer dock sharing rejected | All loader assertions passed | Pass | `test_starting_terrain_compatibility`, `test_same_layer_start_collision`, `test_distinct_layers_can_share_floor_but_not_dock` |
| V02, V03, V14 | Preserve earlier milestone behaviour | Complete M1 and M2 suites | Existing loader and domain checks pass | All 21 existing tests passed | Pass | `test_scenario.py`, `test_domain.py` |

No test failures occurred. V04 evidence here covers the three baseline types.

## M4 · Navigation and movement coordination

On Python 3.12.3, `python3 -m unittest discover -s tests -v` exited
with status 0. The run used `PYTHONDONTWRITEBYTECODE=1`. The interpreter
reported a recursion limit of 1,000.

```text
Ran 39 tests in 0.101s

OK
```

| ID | Scenario and purpose | Input | Expected result | Actual result | Status | Evidence |
|---|---|---|---|---|---|---|
| V06 | Compare both shortest-path planners | Open, narrow, blocked, excluded-cell and dock fixtures | Same legal shortest route or unreachable result, with deterministic tie order | Both planners returned the expected routes and unreachable results | Pass | `NavigationTests` |
| V06 | Distinguish stack exhaustion from no route | One-row grid of 1,001 floor cells | Iterative BFS reaches the goal and recursive BFS signals exhaustion | Iterative BFS returned a route of 1,001 cells and recursive BFS raised `RouteRecursionLimit` | Pass | `test_recursion_exhaustion_is_distinct_from_unreachability` |
| V09 | Verify priority, destination reservation and alternate approval | Two pickers contest a narrow aisle, with reversed fleet and request input orders | ID breaks the tie, the losing robot can reserve its alternate, and both runs commit identical moves | Both runs committed the same two intents and applied one debit to each robot on commit | Pass | `test_reservation_and_approved_alternate_are_deterministic` |
| V09 | Verify occupancy, move guards and tick limits | Swaps, following, layered floor and dock moves, stale state and invalid intents | Start-of-tick occupancy holds, valid layer sharing succeeds, and invalid moves leave pose and energy intact | All assertions passed | Pass | `MovementTests` |
| V02, V03, V04, V14 | Preserve earlier milestone behaviour | Existing M1–M3 tests | All prior tests pass | All 26 prior tests passed | Pass | `test_scenario.py`, `test_domain.py`, `test_baseline_robots.py` |

An initial module import check failed because `collections.abc` exposes
`Set` rather than `AbstractSet`. The planner now uses `collections.abc.Set`
and both planner and coordinator modules loaded successfully in the full suite.

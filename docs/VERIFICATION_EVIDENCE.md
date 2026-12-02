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

## M5 · Order assignment and delivery

On Python 3.12.3, `python3 -m unittest discover -s tests -v` exited with
status 0. The run used `PYTHONDONTWRITEBYTECODE=1`.

```text
Ran 50 tests in 0.075s

OK
```

| ID | Scenario and purpose | Input | Expected result | Actual result | Status | Evidence |
|---|---|---|---|---|---|---|
| V05 | Check FIFO, workload and suitability | A large order before two small orders with a single picker, then a reachability case with a forklift and drone | Skip unsuitable work in place, assign at most one order, and leave work with an unreachable delivery pending | All queue and proposal assertions passed | Pass | `DispatcherTests` |
| V05 | Rank reachable robots and break ties | A wall makes the geometrically closer robot farther by route. Additional inputs include equal-distance candidates, reversed fleet order, an unavailable robot and a test preference override. | Use shortest legal route, then preference, then stable ID | The three-step candidate won over the six-step candidate. Reversing fleet order preserved the tie result. The override applied only at equal distances. | Pass | `test_closest_means_shortest_route_and_availability`, `test_equal_route_lengths_use_preference_then_stable_id` |
| V05 | Complete parcel and scan work through coordinated ticks | `scenarios/baseline.json`, with capacity and starting battery of 20 supplied to fleet construction | Two deliveries and one scan complete once with deterministic assignments and moves | The drone completed O3 at tick 2. The picker delivered O1 at tick 3 and the forklift delivered O2 at tick 4. The integration test observed identical traces with reversed fleet input. | Pass | `test_baseline_fleet_delivers_and_scans_with_deterministic_results` and local tick trace |
| V02, V05 | Validate service positions and per-tick work limits | Blocked parcel and isolated scan endpoints, co-located parcel endpoints, and scan targeting a dock | Reject invalid endpoints, allow adjacent dock service and perform pickup and delivery on separate ticks | Field errors matched. The dock scan and parcel pickup ran at tick 1, and the parcel completed at tick 2. | Pass | `test_invalid_service_endpoint_identifies_order_field`, `test_dock_scan_and_colocated_parcel_endpoints_use_legal_service_positions` |
| V08 | Check ownership and custody across release and redispatch | Repeat release, stale generation for the same robot, release while carrying, and duplicate completion attempt | Requeue once at tail, preserve assignment identity and cargo position, and complete the original order once | Duplicate and stale operations could not mutate custody. The replacement waited for the dropped cell to clear and delivered the original order at tick 6. | Pass | `OrderQueueTests` |
| V02–V04, V06, V09, V14 | Preserve earlier milestone behaviour | Complete M1–M4 regression suite | All prior tests pass | All 39 prior tests passed | Pass | Existing scenario, domain, robot, navigation and movement tests |

No test failures occurred. The V08 evidence covers order ownership and
custody during explicit release and reassignment.

## M6 · Battery and charging

On Python 3.12.3, `python3 -m unittest discover -s tests -v` exited with
status 0. The run used `PYTHONDONTWRITEBYTECODE=1`.

```text
Ran 63 tests in 0.120s

OK
```

| ID | Scenario and purpose | Input | Expected result | Actual result | Status | Evidence |
|---|---|---|---|---|---|---|
| V02, V07 | Validate per-robot energy settings | Baseline settings, a different starting level and move cost, omitted settings, Booleans and out-of-range values | Use per-robot values, require explicit settings for charging, and identify invalid fields | All settings and fallback assertions passed. All invalid fields produced the expected diagnostics. | Pass | `test_energy_is_configured_per_robot_with_no_implicit_defaults`, `test_invalid_energy_fields_identify_robot_and_setting` |
| V07, V09 | Verify debit and work reserve | Two-unit move cost, blocked and unauthorised requests, threshold equality, and work detours with and without reserve | Debit once after commit, allow threshold equality, and interrupt before an unsafe move | The two-unit move changed energy from 20 to 18 after commit. Rejected moves did not change energy. A delivery at energy 5 completed and the unsafe detour left energy at 7. | Pass | `test_configured_cost_is_debited_once_and_never_for_denied_move`, `test_threshold_equality_allows_final_delivery`, `test_unsafe_work_detour_interrupts_before_moving` |
| V07 | Check preventive dispatch and cargo release | Undercharged work with and without a feasible full-charge route, then a detour crossing the threshold at the destination | Charge preventively only for feasible work, release before delivery service, and preserve custody for redispatch | Full-charge feasibility caused a preventive charging transition. The final detour step left energy 4 and dropped the parcel. After charging, a fresh assignment completed that parcel once. | Pass | `test_dispatch_preventively_charges_only_if_full_battery_can_make_work_safe`, `test_detour_crossing_threshold_releases_before_final_service` |
| V07, V09 | Select and retain exclusive reachable claims | Terrain restrictions, equal and unequal dock distances, occupied docks, cross-layer competition, and unaffordable travel | Choose the shortest affordable free route with coordinate tie-breaking, retain exclusive claims while waiting, and refuse unsafe or unclaimed travel | Expected docks were selected, only one layer claimed the contested dock, and the claim persisted across two waits. Unaffordable and unclaimed travel left energy unchanged. | Pass | `test_dock_selection_uses_terrain_distance_coordinate_and_occupancy`, `test_cross_layer_claim_is_exclusive_and_persists_across_waits`, `test_insufficient_dock_energy_and_unclaimed_travel` |
| V07, V09 | Verify dock detours and charging availability | Direct travel blocked with 3 or 4 energy, plus robots starting on a dock | Follow an affordable detour, release an unaffordable claim, charge at the configured rate up to capacity, and wait until the next tick for dispatch | The four-step detour arrived with 0 energy and charged on the next tick. The three-energy trip released its claim without moving. Robots charged up to 20 and released their claims. | Pass | `test_dock_travel_accepts_safe_detour_and_releases_unaffordable_detour`, `test_charging_at_initial_dock_and_available_on_following_tick`, `test_drone_charges_on_shared_dock_and_caps_at_capacity` |
| V02–V06, V08, V09, V14 | Preserve earlier milestone behaviour | Complete M1–M5 regression suite | All prior tests pass with the configured baseline | All 50 prior tests passed | Pass | Existing scenario, domain, robot, navigation, movement and order-work tests |

No test failures occurred.

## M7 · Seeded faults and timed repair

On Python 3.12.3, `python3 -m unittest discover -s tests -v` exited with
status 0. The run used `PYTHONDONTWRITEBYTECODE=1`.

```text
Ran 73 tests in 0.105s

OK
```

| ID | Scenario and purpose | Input | Expected result | Actual result | Status | Evidence |
|---|---|---|---|---|---|---|
| V02, V08 | Validate fault configuration and seed | Missing fault section, probability boundaries, invalid values, and missing or non-integer seed | Accept the boundaries and optional section, reject invalid fields, and require an explicit seed for configured checks | All configuration and seed assertions passed | Pass | `test_fault_settings_are_optional_and_validate_both_boundaries`, `test_invalid_fault_probability_and_duration_identify_fields`, `test_configured_faults_require_explicit_integer_seed` |
| V08, V11 | Verify draw order and repair boundary | Two robots, probability 0 or 1, two repair ticks, and seeded replay with probability 0.5 | No faults at 0. At 1 every operational robot faults in ID order, skips draws while faulted, and can fault again on its repair tick. Equivalent seeded runs match. | No faults at 0. At 1 both robots faulted at tick 1, remained faulted through tick 2 and repaired and faulted again at tick 3. Seed 1 replay matched when fleet order was reversed. Seed 2 produced a different trace. | Pass | `test_probability_boundaries_and_two_tick_repair`, `test_same_seed_and_stable_id_draw_order` |
| V08 | Protect unfinished orders before and after pickup | Fault before pickup, fault carrying after a committed move, repeated tick and stale assignment calls | Requeue once, preserve cargo at its actual location, keep the robot stationary, and complete once under a new assignment | The second robot took the pre-pickup order and delivered at tick 2. The carrying robot dropped at (0, 1) with energy 19, repaired and collected there at tick 5, and completed at tick 7. Replayed or stale operations did not change ownership. | Pass | `test_fault_before_pickup_reassigns_to_other_robot_in_same_tick`, `test_fault_while_carrying_drops_at_committed_pose_and_repairs_in_place` |
| V08, V09 | Retain physical occupancy and reconcile dock claims | Faulted robot in a one-cell corridor, charging fault, and fault travelling to a dock | Faulted robot blocks movement, loses its dock claim, and retains pose and energy through repair | The corridor move was blocked. Both dock claims cleared immediately. The charging robot reclaimed its occupied dock at tick 4 and charged at tick 5. | Pass | `test_faulted_robot_still_blocks_same_layer_movement`, `test_fault_before_charge_preserves_dock_occupancy_and_reclaims_after_repair`, `test_fault_while_travelling_to_dock_releases_claim_and_prevents_step` |
| V02–V09, V14 | Preserve earlier milestone behaviour | Complete M1–M6 regression suite, including baseline work with zero fault probability | All earlier checks pass and baseline work completes | All 63 earlier tests passed | Pass | Existing regression suite |

No test failures occurred. V11 evidence here covers seeded fault-phase
replay within the test process.

## M8 · Deadlock detection and recovery

On Python 3.12.3, `python3 -m unittest discover -s tests -v` exited with
status 0. The run used `PYTHONDONTWRITEBYTECODE=1`.

```text
Ran 84 tests in 0.136s

OK
```

| ID | Scenario and purpose | Input | Expected result | Actual result | Status | Evidence |
|---|---|---|---|---|---|---|
| V10 | Filter wait edges and confirm persistent cycles | Primary and alternate refusals, committed moves, energy denials, a simple queue, a disconnected route, and one-tick or nonconsecutive cycles | Retain concrete blockers for waiting robots and confirm only the same sorted membership on adjacent ticks | Primary and alternate blockers both contributed to the expected groups. A committed move removed the mover's dependencies. Single-tick and skipped-tick observations produced no confirmation. | Pass | `DeadlockGraphTests`, `test_simple_queue_and_unreachable_route_never_create_cycles` |
| V10 | Resolve a swap with a safe refuge and verify progress | Two carrying pickers contest a corridor beside a refuge. An unrelated drone scans concurrently. | Confirm twice-observed cycle, give one picker a normal move to refuge, and count one resolution only after the other picker advances | Detected at tick 3. Picker A yielded on tick 4 while the drone completed its scan. Picker B advanced on tick 5 and the count became 1. Both original parcels completed. | Pass | `test_swap_yield_waits_for_real_progress_and_preserves_work` |
| V10 | Handle an unresolvable bounded swap, a four-way cycle and an unverified refuge arrival | Seven-tick corridor case, four occupied grid cells, and a refuge arrival followed by no peer advance | Record each persistent cycle once and count zero resolutions without a peer advance | The capped swap retained one unresolved group. The four-way group was detected once. Refuge arrival without progress left the episode unresolved pending normal observation. | Pass | `test_bounded_swap_without_refuge_is_reported_once_and_never_counted`, `test_four_robot_cycle_is_detected_with_stable_membership`, `test_refuge_arrival_without_peer_progress_does_not_clear_unresolved_episode` |
| V07–V10 | Verify priority, charging reserve and interruption | Unequal priorities and equal-length refuge choices, a low-battery dock traveller, and a seeded fault after a picker has yielded | Resolve ties deterministically, preserve energy and claim constraints, and cancel incompatible recovery without counting it | Lower-priority work yielded and coordinates broke the refuge tie. An unaffordable dock traveller did not yield and kept its claim. A fault cancelled the active yield and left the cargo at the committed refuge. | Pass | `test_lower_priority_yields_first_and_refuge_coordinate_breaks_ties`, `test_charging_travel_uses_affordable_victim_and_keeps_dock_claim`, `test_fault_interrupts_active_yield_without_counting_resolution` |
| V18 | Verify the pre-variant fleet | Complete regression suite including the baseline picker, forklift and drone | All prior checks pass and both parcels and the scan complete | All 73 prior tests passed, including the baseline three-robot work trace. | Pass | `test_baseline_fleet_delivers_and_scans_with_deterministic_results` and complete M1–M7 regression suite |

The first focused run failed three assertions because an empty refuge could
occupy a peer's destination or sole route to its dock. Refuge selection now
requires a feasible onward route for the yielder and a route around the
refuge for each same-layer peer. Checking only the initially contested
cells would be cheaper but could replace the original obstruction with a
new one. The swap, charging and interruption tests passed after the fix.

A subsequent full run failed the unverified-arrival test because its
configured robot had no dock for the reserve check. The fixture now
provides a reachable dock and asserts that the movement grant was approved
before checking the unresolved episode. The final full run passed.

## M9 · Requirements check before implementation

At the initial review, A01 was open. The working tree and available Git
history contained no assignment brief or allocated personalised profile.

The pre-variant checkpoint `c73f855` was verified on Python 3.12.3 using
`python3 -m unittest discover -s tests -v` with
`PYTHONDONTWRITEBYTECODE=1`. All 84 existing tests passed in 0.146 seconds.

## M9 · Approved fourth robot

The assignment requires a fourth type. The approved project design for
F04/F05/N06 uses `PriorityPickerRobot`, a `PickerRobot` subclass that
inherits ground movement, narrow-aisle access, small-parcel eligibility
and standard picker energy settings. It overrides only the preference
value. Reusing the picker class avoids duplicating its restrictions and
means any shared picker capability changes flow to both types.

Compared with checkpoint `c73f855`, production changes are limited to
`domain/robots.py` and `scenario.py`. The former adds the subtype and
documents `Robot.dispatch_preference`. The latter registers the
`priority_picker` type for existing validation and construction.
The shared dispatcher already sorts by feasible route length, preference,
then stable robot ID. The UML records the subtype relationship.

On Python 3.12.3, `python3 -m unittest discover -s tests -v` passed all 92
tests in 0.143 seconds with `PYTHONDONTWRITEBYTECODE=1`.
`git diff --check` passed.

| ID | Scenario and purpose | Input | Expected result | Actual result | Status | Evidence |
|---|---|---|---|---|---|---|
| V04 | Validate priority-picker capabilities | Ground and air poses, valid and invalid IDs, work kinds and terrain, and a narrow-aisle step | Apply standard picker construction, eligibility, and movement costs | Air and blank ID rejected, only small parcels accepted, and narrow-aisle movement debited one energy unit | Pass | `PriorityPickerTests` construction, capabilities and coordinator cases |
| V05 | Verify dispatch ranking and eligibility | Equal and unequal routes, equal preference, unusable load, insufficient energy and busy state | Select by feasible route length, preference, then stable robot ID | All ranking and exclusion assertions passed, including reversed input order for equal distances or preferences | Pass | `PriorityPickerTests` dispatch cases |
| V04, V18 | Verify scenario construction and all four types together | Blocked start and narrow-aisle start in a temporary four-type scenario | Reject blocked start, then complete all scheduled work | Blocked start rejected. Three parcels and one scan completed with their expected assignees. All 84 pre-variant tests also passed. | Pass | `test_scenario_start_validation_and_four_type_regression` and full regression suite |

The first focused run left the standard picker's parcel in progress because
the priority picker finished on the same destination and occupied it. The
fixture now gives the priority picker a distinct destination. The focused
and full runs passed with the existing occupancy rules.

## M10.1 · Simulation lifecycle

On Python 3.12.3, `python3 -m unittest discover -s tests -v` exited with
status 0. The run used `PYTHONDONTWRITEBYTECODE=1`. `git diff --check` passed.

```text
Ran 102 tests in 0.212s

OK
```

| ID | Scenario and purpose | Input | Expected result | Actual result | Status | Evidence |
|---|---|---|---|---|---|---|
| V02, V14 | Initialise a run and expose immutable state | Valid baseline, invalid seed and tick cap, and a robot without energy settings | Initial tick zero, stable snapshot order, and actionable errors for invalid execution inputs | Snapshot stayed unchanged after advancing. Invalid seeds, tick cap and missing energy produced the expected errors. | Pass | `test_initial_snapshot_is_immutable_and_uses_stable_orders`, `test_rejects_invalid_seed_tick_cap_and_missing_run_energy` |
| V04, V05 | Complete work once and stop on completion | Baseline with a four-tick cap, a four-type fixture, and an empty workload | Finish all feasible work, treat completion at the cap as success, and stop an empty run at tick zero | Baseline deliveries completed at ticks 3 and 4 and its scan at tick 2. The four-type fixture completed all work with the expected assignees. Empty and already terminal runs did not advance. | Pass | `test_run_continues_from_a_step_and_completion_at_cap_takes_precedence`, `test_empty_orders_stop_at_tick_zero_before_fault_checks`, `test_four_robot_types_finish_and_results_ignore_fleet_order` |
| V07, V08, V11 | Verify fault and charging phases and snapshot replay | Low-energy picker at a dock, seed 37, and an explicit repeat of the same scenario and seed | Fault releases the claim before charging, repair restores charging eligibility, and matching runs produce matching snapshots | Tick 2 faulted the picker with energy 4, tick 4 restored its claim, and tick 5 charged it to 8. Same-seed snapshots matched and seed 1 gave a different trace. | Pass | `test_fault_precedes_charging_and_repair_restores_dock_eligibility`, `test_same_seed_replays_complete_snapshot_progression` |
| V08, V10 | Preserve work and report bounded execution | Unreachable parcel, recoverable swap and no-refuge swap | Stop unfinished runs at the cap, retain custody and unresolved groups, and count a successful yield only after verified progress | Unreachable work stayed pending. The recoverable swap produced one resolution and completed each parcel once. The no-refuge swap retained both assignments and one unresolved group at tick 7. | Pass | `test_unreachable_work_waits_until_tick_limit_without_inventing_progress`, `test_resolvable_deadlock_retains_custody_and_finishes_once`, `test_no_refuge_deadlock_is_reported_at_cap` |

All 92 previously existing tests and 10 new lifecycle tests passed. V11
evidence at this stage covers in-memory state progression.

## M10.2 · Command-line execution and event logs

Run from the repository root.

```sh
python3 -m warehouse_fleet --scenario scenarios/baseline.json --seed 42
```

Redirect standard output to save the log. It contains compact UTF-8 JSON
Lines with LF endings. Each record starts with `tick`, `phase`, `sequence`
and `event_type`, followed by ordered event details. Sequence starts at
one each tick. Coordinates are zero-based row-column arrays.
`run_stopped` records the stop reason and unresolved deadlock groups.
Input errors go to standard error and return status 2. Reaching either
configured termination condition returns status 0.

| Phase | Event types |
|---|---|
| 1 | `repair`, `fault`, `order_released` |
| 2 | `charge`, `charge_complete`, `dock_claimed`, `assignment`, `order_released` |
| 3 | `move`, `order_released`, `deadlock_yield_started`, `deadlock_interrupted` |
| 4 | `pickup`, `delivery`, `scan`, `dock_arrival`, `order_released` |
| 5 | `deadlock_detected`, `deadlock_interrupted`, `deadlock_resolved`, `run_stopped` |

On Python 3.12.3, `python3 -m unittest discover -s tests -v` passed
all 109 tests in 2.232 seconds with `PYTHONDONTWRITEBYTECODE=1`.
`git diff --check` passed.

| ID | Scenario and purpose | Input | Expected result | Actual result | Status | Evidence |
|---|---|---|---|---|---|---|
| V01, V02 | Execute unattended and validate input | Baseline, missing flags or scenario file, invalid seed, malformed and invalid JSON scenario data | Baseline completes. Invalid inputs exit nonzero with an error and empty stdout. | Baseline stopped at tick 4. All tested input errors returned status 2 and the expected diagnostics. | Pass | `test_baseline_success_keeps_phase_and_sequence_order`, CLI error tests |
| V07–V11 | Capture events in execution order | Baseline, seeded cargo fault, charging and recoverable swap | Log actual releases, grants, work, charge and deadlock outcomes in stable order | Release at tick 3 recorded cargo at [0, 1]. Dock arrival was at tick 1 and energy first increased at tick 2. Deadlock detection, yield and resolution appeared at ticks 3, 4 and 5. | Pass | `test_cli.py` event cases |
| V11 | Compare raw bytes across processes | Identical seeded scenario with non-ASCII IDs, two temporary paths, hash seeds 1 and 99, and ASCII process stdout configuration | Identical UTF-8 bytes with LF endings and no temporary paths | Byte equality, Unicode content, LF and path exclusion assertions passed. | Pass | `test_seeded_raw_bytes_match_across_paths_hash_seeds_and_utf8_stdout` |

## M10.3 · Final metrics

`Simulation.summary()` returns a frozen `RunSummary` after termination.
The CLI appends the same metrics to the existing `run_stopped` record.

- `delivered_orders` counts final completed parcels. `scans_completed`
  counts completed scans separately.
- `faults` counts recorded fault occurrences once per committed tick.
  `deadlocks_resolved` comes from the resolver's verified resolution count.
- `average_delivery_ticks_by_type` uses completion tick minus first queue
  tick and attributes each parcel to its final carrier's type. The API
  returns exact fractional means in robot-type order, with `None` for a
  fleet type without a completed parcel. In JSON these means are rounded
  to two decimal places using ties-to-even and missing means are `null`.
- `pending_orders` counts queued orders. `assigned_orders` includes assigned
  orders awaiting service and parcels in progress.

On Python 3.12.3, `python3 -m unittest discover -s tests -v` passed all 111
tests in 3.459 seconds with `PYTHONDONTWRITEBYTECODE=1`.
`git diff --check` passed.

| ID | Scenario and purpose | Expected result | Actual result | Status | Evidence |
|---|---|---|---|---|---|
| V12 | Baseline scenario and mixed-carrier records | Baseline has two deliveries and one scan. Reassigned deliveries use final carrier type and original queue tick. Types without deliveries have no average. | Baseline picker mean was 3 ticks, forklift mean was 4 ticks and drone mean was null. Controlled records returned exact means of 5/2, 8 and 10/3 in their respective cases. | Pass | `test_metrics.py`, baseline CLI test |
| V12 | Fault, repair, deadlock and terminal re-reads | Count a fault once, count only verified resolution, and keep terminal metrics stable across repeated reads and run calls | The single-fault fixture stayed at one after replaying terminal calls. Recoverable and no-refuge cases counted one and zero resolutions respectively. | Pass | `test_simulation.py`, CLI fault event comparison |
| V12 | Empty and incomplete workloads | Completed delivery count stays zero, incomplete orders retain their statuses and empty averages are absent | All expected totals and statuses matched. | Pass | Empty, unreachable and no-refuge simulation tests |
| V11 | Compare seeded CLI output and the baseline event stream | Match bytes across repeated runs and preserve pre-terminal records from M10.2 | Separate runs matched with the summary present. All 16 baseline pre-terminal records matched commit `8282ffe` byte-for-byte, and prior terminal fields retained their values. | Pass | CLI byte comparison test and baseline command with seed 42 against a temporary archive of `8282ffe` |

## M10.4 · Assessment verification

Python 3.12.3 and Coverage.py 7.17.5 on Linux x86_64. The before and after
measurements use `coverage run --branch --source=warehouse_fleet -m unittest
discover -s tests -v`. Coverage JSON supplies the separate branch denominator.
The smoke tests also invoke the real module CLI in child processes. The numeric
coverage measurement comes from the test runner and its in-process CLI tests.

| Measurement | Before | After |
|---|---:|---:|
| Tests passed | 111 | 115 |
| Branch destinations covered | 546 of 612 | 558 of 612 |
| Branch coverage | 89.22% | 91.18% |
| Statements covered | 1545 of 1633 | 1584 of 1633 |
| Combined Coverage.py score | 93.14% | 95.41% |

Four tests cover the CLI success and loader error paths, premature summary
access, missing and duplicate dock claims, and overlapping coordinator ticks.
The remaining 54 branch destinations include the module entry shim (covered
by subprocess smoke tests), defensive order/state errors, alternative recovery
paths, some conflicting fleet/claim inputs, and fault-manager misuse guards.
Use `coverage report -m` or `coverage json` to locate remaining arcs.
The import audit parsed all production modules against Python 3.11 syntax
and found only standard-library absolute import roots. CPython 3.12.3 was
the runtime used for execution.

### Task 4 planner experiment

`PYTHONDONTWRITEBYTECODE=1 python3 -m tools.measure_planners` on CPython
3.12.3, Linux x86_64, recursion limit 1000. Both planners returned the
same 38-move route on a 20×20 floor grid from (0, 0) to (19, 19).

| Planner | Median of 21 untraced calls | Peak traced allocations for a separate call |
|---|---:|---:|
| Iterative BFS | 4,957,057 ns | 49,160 bytes |
| Recursive BFS | 5,653,998 ns | 45,896 bytes |

On the 1,001-cell corridor iterative BFS succeeded. Recursive BFS
raised `RouteRecursionLimit`. The traced peak measures Python allocations
seen by tracemalloc. It does not measure whole-process or native-stack
memory. Timings describe this fixture and interpreter run.

### Initial assessment provenance

The audit covers the baseline's 21 requirement IDs and the approved M9
profile. The full original brief, student ID and confirmed word limit were
unavailable. The existing technical report was unavailable for audit. The four editable UML
diagrams were rendered with PlantUML 1.2025.10.

### Final brief and regression audit

The original 2026/27 module 2219 brief confirms the 2,500-word limit,
2,750-word maximum with allowance, and a delivery deadline of 14 January
2027 at 17:00. It requires a separate Word or PDF report covering Tasks 1,
3 and 4. The existing report and AI declaration were unavailable, so the
word count, citations, formatting and declaration could not be verified.

CPython 3.12.3 with Coverage.py 7.18.0 measured 559 of 612 branch
destinations (91.34%) and 1,586 of 1,633 statements (97.12%). The combined
Coverage.py score was 95.55%. All 116 tests passed under the coverage
command in the README. The 53 unmeasured branch destinations still
include the subprocess-only module entry shim, defensive transition
and input guards, and alternative recovery paths.

The additional zero-battery test verifies that a rejected move preserves
position and energy. The subprocess fixture with nonzero fault
probability matches raw bytes for seed 53 across hash seeds and paths.
Using seed 42 gives a different trace with a first fault at tick 2,
compared with tick 3 for seed 53. Tests cover malformed JSON, coordinate
and identity validation, impossible assignments, docks, faults, deadlock
and termination with all four types exercised across the suite.

The history before this audit had 15 commits dated 24–25 November 2026.
The audit adds genuine verification and documentation work. The dates
do not demonstrate work distributed across the module.

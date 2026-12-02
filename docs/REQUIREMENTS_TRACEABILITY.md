# Requirements traceability

Audited against the original 2026/27 module 2219 brief, *LogiTech Warehouse
Fleet Simulation Engine*. The brief lists handout week 8 October 2026 and
a 14 January 2027 deadline. The IDs below are project IDs. F01–F12 cover
System Requirements 1–6 and Task 2 clauses 1–6. N03 covers Task 1 clauses
1–2, N04 covers Task 3 clauses 1–3, N05 and N06 cover the three Task 4
topics, and N07–N09 cover submission, report guidance, and Part B.

| ID | Required behaviour | Implementation or evidence owner | Verification | Result and limitation |
|---|---|---|---|---|
| F01 | Unattended JSON scenario and explicit seed | `cli.main`, `Simulation` | V01, `test_cli.CLITests` | Pass on Python 3.12.3 |
| F02 | Load terrain, fleet and orders with actionable validation | `scenario.load_scenario`, `Scenario.to_fleet` | V02, `test_scenario`, CLI input tests | Pass for exercised inputs |
| F03 | Immutable coordinates and all five terrain kinds | `domain.grid` | V03, `test_domain.GridTests` | Pass |
| F04 | Unique identities and four robot types | `domain.robots`, scenario fleet construction | V04, `test_baseline_robots`, `test_priority_picker` | Pass |
| F05 | FIFO dispatch to nearest suitable robot with deterministic ties | `Dispatcher.plan`, `OrderQueue` | V05, `test_order_work`, `test_priority_picker` | Pass, infeasible work can remain pending |
| F06 | Comparable iterative and recursive legal routing | `engine.navigation` | V06, `test_navigation`, planner observations | Pass, recursion is bounded by interpreter stack budget |
| F07 | Commit-only debit, low energy release and docking | `Robot`, `ChargingManager`, `OrderWork` | V07, `test_charging`, `test_simulation` | Pass for covered reserve, threshold and charging cases. Unaffordable docks can strand a robot until the cap. |
| F08 | Fault repair preserves work and ownership | `FaultManager`, `OrderQueue` | V08, `test_faults`, `test_order_work` | Pass for covered release, repair and stale-token cases |
| F09 | Central reservation and layer-aware collision prevention | `MovementCoordinator` | V09, `test_movement`, `test_charging` | Pass, held cells prevent same-tick following |
| F10 | Detect persistent cycles and confirm safe resolution | `DeadlockResolver`, `OrderWork` | V10, `test_deadlock`, `test_simulation` | Pass for observed cycles, including a no-refuge cap with zero resolutions |
| F11 | Deterministic ticks and byte-identical seeded logs | `Simulation`, `EventLog`, `cli.main` | V11, `test_same_seed_replays_complete_snapshot_progression`, `test_seeded_raw_bytes_match_across_paths_hash_seeds_and_utf8_stdout` | Pass across separate processes on the tested runtime |
| F12 | Report deliveries, faults, verified resolutions and per-type means | `RunMetrics`, `RunSummary`, `cli.main` | V12, `test_metrics`, CLI and simulation terminal checks | Pass, scans have a separate count and zero deliveries yield no mean |
| N01 | Python 3.11+, modular CLI and stdlib production | Package imports and CLI | V13, import audit and clean extraction smoke test | Standard library only. Runtime tested on Python 3.12.3. |
| N02 | Typed domain, encapsulated state and safe snapshots | `domain`, `SimulationSnapshot`, `RunSummary` | V14, `test_domain`, initial snapshot test | Pass for tested aliasing and transitions |
| N03 | Domain analysis and class, state and movement sequence UML | Baseline domain analysis, `docs/warehouse_fleet.puml` | V15, compare editable diagrams with concrete modules and movement tests | Editable sources prepared. Figure references in the Word report remain unverified. |
| N04 | Automated normal, edge and invalid-input tests, branch coverage and replay evidence | `tests/`, `VERIFICATION_EVIDENCE.md` | V16, unittest, Coverage.py and raw subprocess comparison | Measured results and residual branches recorded in verification evidence |
| N05 | Evaluate reference semantics, mutability and planner trade-offs | Technical report, `engine.navigation` | V17, controlled planner run and `test_navigation` | Planner experiment recorded. Report discussion of references, aliasing, the call stack, and extensibility remains unaudited. |
| N06 | Verify standard fleet before introducing fourth robot and inspect extension | Git checkpoints `c73f855` and `acc44d5` | V18, baseline and priority-picker tests, M9 diff | Pass, checkpoint precedes subtype addition |
| N07 | Separate report covering Tasks 1, 3 and 4, layout, appendices and references | Technical report and baseline checklist | V19, compare report with known checklist | Blocked. Existing Word report and student ID unavailable. Brief confirms 2,500 words and a 2,750-word maximum. Structure, formatting, citations and appendices could not be audited. |
| N08 | Runnable source ZIP with tests, sample scenario/log and authentic Git history | README, source ZIP and Git bundle | V20, archive extraction, suite, CLI comparison and bundle check | Verify against package evidence. History spans 24–25 November and the assessment audit commit. This does not establish distribution across the module. |
| N09 | Fifteen-minute face-to-face presentation | Student assessment presentation | V21, timed rehearsal | Pending. Live presentation and rehearsal are outside this preparation. |
| N10 | Follow institutional AI guidance and complete the AI declaration if applicable | Student submission | Review declaration and course policy | Pending. Declaration unavailable. |

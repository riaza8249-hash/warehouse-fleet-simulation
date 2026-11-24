# Implementation plan

Execute the milestones in order. Each has a runnable check or a testable boundary. Start with `python -m unittest discover -s tests -v` once the test directory exists and use targeted modules while developing. Record commands, interpreter version, actual results, failures and evidence with each milestone. Use the baseline's verification IDs. A milestone check is prospective until executed.

## M1 · Scenario loading and validation

**Deliverables.** A documented JSON contract, sample scenario, independent standard-library scenario loader, and `unittest` loader tests. Use a rectangular grid of terrain tokens, with shelf and dock locations identified by grid cells, plus arrays of robot and order records and a positive tick cap. Coordinates are zero-based row/column pairs. Robot records identify ID, type and start location. Parcel orders identify ID, source, destination and load category. Scan orders identify ID and target. Document each stage-supported field, type, range, required status and default. Add energy and fault sections when their milestones start, with documented defaults or fixture updates. Introduce the variant discriminator in M9.

**Acceptance.** A valid baseline scenario loads without starting a simulation. Malformed JSON, missing fields, empty or nonrectangular grid, invalid terrain, duplicate IDs, unknown types, invalid coordinate shapes or bounds and wrong value types raise actionable errors that identify the field or file. Reject Boolean values for integer fields. Same-layer occupancy and terrain capability checks become enforceable as the domain is introduced. Preserve the loader tests through later milestones. V02 in part.

## M2 · Grid, positions and robot abstraction

**Deliverables.** Immutable typed positions and terrain values, warehouse representation and a Robot ABC with common ownership of mutable robot state. Integrate grid construction with the loader.

**Acceptance.** Location equality and hashing work, mutation fails, grid bounds and types are enforced, and external callers cannot change internal maps or robot state through references. Use a small test double for the ABC as needed. V03 and V14.

## M3 · Three baseline robot types

**Deliverables.** PickerRobot, HeavyForklift and DroneScanner, with validated construction and load/traversal capability rules.

**Acceptance.** The picker accepts small parcels, the forklift accepts large loads and rejects narrow aisles, and the drone scans on the air layer with no carrying capability. Invalid starting poses and duplicate same-layer occupancy fail validation. Test distinct-layer co-location, subject to dock exclusion. V04 and V02 extensions. Preserve the three-type checkpoint.

## M4 · Navigation and movement coordination

**Deliverables.** Iterative and recursive BFS over the same legal neighbours, movement intents and central per-tick reservation and commit logic. Provide a deterministic narrow fixture for movement tests.

**Acceptance.** Routes are legal and minimum-length, unreachability has a clear result, and recursion exhaustion is distinguishable from an unreachable goal. Same-target contention, swaps and following into a newly vacated cell are refused. Demonstrate initial refusal, alternate route and approved move with stable priority. V06/V09.

## M5 · Order assignment and delivery

**Deliverables.** Order queue and authoritative records, stable FIFO dispatch, legal pickup/delivery and scan service, and a minimal deterministic step/run path connecting dispatch, movement and service.

**Acceptance.** A small three-type scenario delivers parcels and completes scans. Closest eligible robot is selected by route distance, equal baseline distances resolve by stable ID, temporarily infeasible work remains queued, and orders complete once. Demonstrate co-located pickup/drop-off across separate service actions and invalid endpoints. V05/V08 ownership subset.

## M6 · Battery and charging

**Deliverables.** Movement debit, strict threshold transitions, reserve checks, charging claims and charging ticks. Validate configured parameters and apply reserve checks in dispatch and movement.

**Acceptance.** A committed move debits exactly once. Denied steps and waits do not debit. At threshold equality work can continue if remaining guards hold. A crossing releases work once and routes to the nearest compatible available reachable dock. A release while carrying leaves one re-dispatchable record. Verify dock contention across both layers, insufficient reserve, a safe detour and charge completion. V07/V09.

## M7 · Fault recovery

**Deliverables.** Seeded fault scheduling, timed stationary repair and atomic release/recovery rules.

**Acceptance.** Before-pickup, while-carrying and while-charging fault fixtures retain occupancy, release claims and preserve work. Redispatch delivers the original order once. Repeated and stale events cannot change ownership incorrectly. Recovery after repair uses the correct energy state. V08 and the fault subset of V11.

## M8 · Deadlock handling

**Deliverables.** Concrete wait dependencies, two-tick cycle confirmation and deterministic refuge manoeuvres through normal coordinator grants. Record detection, recovery and unresolved outcomes.

**Acceptance.** A real denied-move cycle with a usable refuge resolves and resumes the original objective. A simple queue, timed stationary fault and no-path condition produce no false resolution. A no-refuge cycle terminates at the configured cap and counts zero resolutions. Run the three-standard-type suite and commit a verified checkpoint before M9. V10/V18.

## M9 · Personalised robot variant

**Deliverables.** Documented applicable profile, concrete robot subtype and the exact equal-distance rule. Record the pre-variant checkpoint and actual files and classes changed.

**Acceptance.** The variant differs meaningfully, respects its restrictions and wins or loses ties as specified. It never outranks a closer suitable available robot based solely on the tie rule. Standard robot regressions pass. V04/V05/V18. This milestone requires resolution of A01.

## M10 · Deterministic CLI, logging, verification and submission evidence

**Deliverables.** Unattended CLI with scenario and seed, canonical log, final summary, sample scenarios, README, test evidence, reconciled UML and submission materials. Integrate the already implemented tick path rather than introducing a second run model.

**Acceptance.** A clean Python 3.11+ run follows README commands. Identical input/seed produces byte-identical logs in separate processes. Compare a different seed and explain the outcome. Cross-check deliveries, faults, resolved deadlocks and per-type mean delivery time by hand. Execute the complete suite and record measured branch coverage with a test-only tool. Record actual recursive/iterative planner findings. Final report combines Tasks 1, 3 and 4 in Word or PDF. Source ZIP contains source, tests, README, scenarios, sample log and required Git history, with at least 15 meaningful commits spread across development. Validate final UML and evidence, references and report formatting, and prepare a 15-minute face-to-face demonstration. V01/V11–V13/V15–V21.

Use meaningful commits from M1 onward, splitting naturally reviewable work. Record changes to the frozen baseline by requirement ID, rationale, alternatives, impact on UML or tests and actual verification. A milestone failure is recorded and corrected before dependent implementation proceeds.

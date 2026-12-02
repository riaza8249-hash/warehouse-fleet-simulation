# Warehouse Fleet Simulation
## Implementation baseline

**Frozen provisional baseline · 24 November 2026**

Derived from Software Architecture Specification v0.1 and the supplied assignment. The requirements catalogue, verification references, class responsibilities, all three UML specifications and D01–D13 are carried forward. The implementation clarifications below govern where the inherited text leaves an executable rule ambiguous. [OPEN_QUESTIONS.md](OPEN_QUESTIONS.md) records deferred questions. [IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md) governs delivery order. [AGENTS.md](AGENTS.md) governs implementation practice.

Milestone 1 is ready to start. The actual personalised robot profile and tie-break rule are required inputs for milestone 9. If no allocated profile exists, establish a student-defined profile and tie rule only after confirming that the brief delegates those choices. Baseline milestones use the three standard robots.

## 1. Requirements catalogue and traceability matrix

**Table 1. Functional requirements and verification trace**

| ID | Source | Required behaviour | Design owner | Planned verification |
|---|---|---|---|---|
| F01 | S1, T2.6 | Run unattended from a CLI using a JSON scenario and specified random seed | CLI, Simulation | V01 subprocess run with scenario and seed, no stdin |
| F02 | S2, T2.1/6 | Load grid, shelves, docks, robots and orders. Reject invalid or incomplete inputs with clear errors | ScenarioLoader | V02 malformed JSON, missing fields, bad references, duplicate IDs, invalid positions and seed |
| F03 | S3, T2.1 | Represent an immutable two-dimensional location and support floor, shelf, charging dock, narrow aisle and blocked cell types | Location, Warehouse | V03 all cell types, mutation rejection, coordinate bounds |
| F04 | S4, T2.1/2 | Give robots unique IDs and provide a common abstraction with picker, heavy forklift, drone scanner and personalised variant | Robot family, ScenarioLoader | V04 polymorphic fleet, picker small load, forklift large load and narrow-aisle rejection, drone air travel and no carrying, approved variant behaviour |
| F05 | S5, T2.3 | Maintain an order queue and assign to closest suitable available robot, applying personalised tie-break on equal distances | OrderQueue, Dispatcher | V05 queue order, reachability, unequal distances, equal-distance and unsuited candidates |
| F06 | T2.3, T4 | Find valid routes and implement recursive and iterative planners for evaluation | Navigation | V06 connectivity, equal minimum path lengths, unreachable goals and recursion boundary |
| F07 | S5, T2.4 | Consume energy when moving. Below the specified threshold release unfinished work and travel to the nearest available dock | Robot, ChargingManager, Simulation | V07 equality versus below threshold, committed move accounting, nearest reachable dock, contention, charge completion |
| F08 | T2.4 | Recover from faults without losing or duplicating orders | Simulation, OrderQueue | V08 pre-pickup, carrying and charging faults, repeated handling and redispatch |
| F09 | S6, T2.5 | Approve moves centrally and prevent collisions through cell reservations | MovementCoordinator | V09 same target, head-on swap, held cell, distinct layers, alternate move |
| F10 | T2.5 | Detect and resolve robot deadlocks | DeadlockResolver, MovementCoordinator | V10 wait cycle with a refuge, swap cycle, ordinary queue, unresolvable blockage and recovery count |
| F11 | S6, T2.6 | Execute deterministic ticks and produce byte-identical tick-stamped logs for the same scenario and seed | Simulation, EventLog | V11 repeated processes with different hash seeds, byte compare, alternate-seed explanation |
| F12 | S6, T2.6 | Summarise deliveries, faults, deadlocks resolved and mean delivery time per robot type | RunMetrics | V12 hand-calculated totals, per-type denominator, empty sample and stable output |

**Table 2. Quality, academic and delivery requirements and verification trace**

| ID | Source | Requirement | Design or evidence owner | Planned verification |
|---|---|---|---|---|
| N01 | S6, P | Python 3.11+, standard-library production, modular CLI | Package, CLI | V13 clean Python 3.11 run and dependency inspection |
| N02 | T2.1–3/5, P | Encapsulate mutable state, provide meaningful representations, and use justified OOP, meaningful typing and dataclasses where suitable | Domain and service boundaries | V14 review public APIs, aliasing tests and stable representations |
| N03 | T1, G | Noun/verb analysis and full class UML showing relevant visibility, attributes, operations, class members, abstraction, interfaces, generics and relationships where appropriate. Provide robot state and refused/alternate/approved move sequence UML | Figures 1–3 and final UML | V15 reconcile against public and internal APIs, transition tests and movement traces. Export labelled figures using a professional UML tool |
| N04 | T3, P | Use automated unittest coverage of normal, boundary and error paths. Report measured branch coverage, same-seed evidence and different-seed observations | Tests and Task 3 report | V16 record commands, coverage results and system table with ID, scenario/purpose, input, expected, actual, pass/fail, evidence |
| N05 | T4, P | Critically evaluate Python reference semantics, call stack and heap, mutability and real aliasing risks. Compare both planners for correctness, memory and observed recursion limit, and justify engine choice | Task 4 evaluation | V17 inspect code, run controlled comparisons and record actual environment, data and observations |
| N06 | T4 | Add the variant after the other three are working and record which existing classes changed | Git history, Task 4 | V18 baseline checkpoint with passing tests before variant commit, then review actual diff |
| N07 | G, P | One Word/PDF report for Tasks 1, 3 and 4 with required structure, formatting, word count and 10–15 quality UCB Harvard references | Final report and appendices | V19 submission review against guidance and confirmed word limit |
| N08 | S1, G | Submit separate source ZIP with README, tests, scenarios, sample log and git history. README includes exact simulation and test commands and Python version. Provide git bundle or private repository shared with module leader and at least 15 meaningful commits spread across the module | Source package and history | V20 unpack in clean directory, follow README, verify archive/history and review commit chronology |
| N09 | Part B, G | Deliver 15-minute face-to-face presentation demonstrating the engine, OOP decisions, testing evidence, limitations and improvements | Presentation | V21 timed rehearsal using verified runs and evidence |

Report checklist for N07. Include title page with student ID, variant parameters and word count, contents, introduction, Tasks 1/3/4, conclusion, references, decision log and sample execution log. Use A4, 2.5 cm margins, Arial 14 bold centred main headings, Arial 12 bold left-aligned subheadings and Arial 12 body, 1.5 line spacing and a blank line between paragraphs. Use single spacing for references and space between entries. Number tables and figures and place centred Arial 12 labels above them. Apply the supplied exclusions and 10% allowance to the confirmed base limit. The original module 2219 brief confirms a base limit of 2,500 words and a maximum of 2,750 words.

## 2. Domain analysis and package architecture

| Brief terms | Candidate elements | Behaviour and ownership |
|---|---|---|
| Warehouse, grid, location, shelf, narrow aisle, dock | Warehouse, Location, CellKind, Layer | Warehouse owns immutable cell data. Shelf and aisle are cell kinds. A dock is a cell with a separate charging claim managed at runtime |
| Fleet, picker, forklift, drone, personalised robot | Robot ABC and four concrete subclasses | Simulation owns fleet. Robot encapsulates pose, activity and battery. Subclasses define mobility and work eligibility |
| Order, load, scan, queue | Order, OrderRecord, OrderQueue | Immutable order specification describes work. Queue owns lifecycle and dispatch order. Record holds assignment, phase and cargo location |
| Assign, plan, move, reserve | Dispatcher, navigation functions, MoveIntent, MovementCoordinator | Dispatcher ranks viable robots. Planners compute routes. Coordinator validates and arbitrates moves |
| Charge, fault, recover, deadlock | ChargingManager, DeadlockResolver, Simulation | Manager owns dock claims. Resolver proposes a safe yield. Simulation applies recovery and transitions |
| Tick, seed, log, summary | Simulation, EventLog, RunMetrics | Simulation owns clock and RNG. EventLog serialises events. RunMetrics aggregates committed outcomes |

| Package or module under `warehouse_fleet` | Responsibility and dependency direction |
|---|---|
| `domain.grid`, `domain.robots`, `domain.orders` | Domain values, entities and rules. Robot APIs use immutable order and location values |
| `engine.navigation`, `engine.dispatch`, `engine.movement` | Routing, dispatch and contention against domain data. Navigation has no mutable simulation dependency |
| `engine.charging`, `engine.deadlock`, `engine.simulation` | Dock allocation, wait analysis and orchestration. Simulation is the only orchestrator and owns cross-entity commits |
| `engine.events` | EventLog, immutable event records and RunMetrics |
| `scenario`, `cli`, `__main__` | Parse and validate input, construct domain and engine objects, handle exit status. Domain and engine are independent of CLI |
| `tests/`, `scenarios/` | External verification and reproducible inputs |

## 3. UML class specification

**Figure 1. Principal UML relationships**

```mermaid
classDiagram
direction TB
class Robot {
  <<abstract>>
}
class Location {
  <<immutable>>
}
class Order {
  <<immutable>>
}
Robot <|-- PickerRobot
Robot <|-- HeavyForklift
Robot <|-- DroneScanner
PickerRobot <|-- PriorityPickerRobot
Simulation "1" *-- "1..*" Robot
Simulation "1" *-- "1" Warehouse
Warehouse "1" *-- "1..*" Location
Simulation "1" *-- "1" OrderQueue
OrderQueue "1" *-- "0..*" OrderRecord
OrderRecord "1" --> "1" Order
OrderRecord "0..1" --> "0..1" Robot : assigned to
Robot "0..*" --> "1" Location : current position
Simulation *-- Dispatcher
Simulation *-- MovementCoordinator
Simulation *-- ChargingManager
Simulation *-- DeadlockResolver
Simulation *-- EventLog
Simulation *-- RunMetrics
ScenarioLoader ..> Simulation : constructs
Dispatcher ..> Navigation
MovementCoordinator ..> Warehouse
DeadlockResolver ..> Navigation
DeadlockResolver ..> MovementCoordinator
```

**Class compartments for the full UML.** Plus denotes public, minus internal and underlined members in the final figure denote class scope. The diagram uses composition for run-owned parts and association for references. Show assignment by ID, with a logical association to the assigned robot. Position multiplicity spans layers and is constrained to one robot per layer and cell. Navigation is a module dependency, marked «module» in the final drawing. The approved M9 variant inherits from PickerRobot.

| Element | Attributes and responsibilities / operations |
|---|---|
| Location | Immutable +row, +column. Coordinate equality and hashing. No setter |
| Warehouse | −cells as a read-only mapping of Location to CellKind, +rows, +columns, +kind_at, +neighbours. Validates coordinates and supplies stable neighbour order |
| Robot «abstract» | +id and read-only +location, +layer, +battery, +state. Internal state changes via validated operations +commit_move, +transition, +accept_charge. Abstract +can_enter and +can_service. +dispatch_preference defaults to neutral. Show actual constant capabilities as class members when confirmed |
| PickerRobot, HeavyForklift, DroneScanner | Override eligibility and traversal for small packages, heavy handling with narrow-aisle exclusion, and scanning on the air layer respectively. Shared move and energy accounting remains in Robot |
| PriorityPickerRobot | Inherits picker capabilities, movement constraints and energy configuration. Overrides +dispatch_preference for equal-distance dispatch |
| Order | Immutable +id, +kind, +source, +destination where applicable, +load size where applicable |
| OrderRecord | −status, −assignee_id, −cargo_location, −first_queue_tick, −completion_tick. Internal lifecycle changes via OrderQueue. Public snapshots are immutable |
| OrderQueue | −pending IDs and −records. +pending_snapshot, +assign, +pickup, +release, +complete. Enforces legal lifecycle transitions and queue uniqueness |
| Dispatcher | +propose_assignments. Ranks feasible candidates by route distance, variant policy and stable identity |
| Navigation «module» | +iterative_route, +recursive_route. Returns an immutable route or an unreachable outcome for a given profile and exclusions |
| MoveIntent | Immutable +robot_id, +layer, +source, +target, +priority. Describes a request independently of other robots |
| MovementCoordinator | −tick reservations and −occupancy snapshot. +request, +commit_batch, +blockers. Sole movement grant authority |
| ChargingManager | −claims. +request_dock, +release_claim, +apply_charge. Enforces one claim per dock and exposes read-only availability |
| DeadlockResolver | −active recovery, +detect_cycles, +propose_yield, +observe_progress. Plans recovery and reports verified resolution |
| Simulation | −tick, −RNG, −fleet, −services. +run, +step. Orders phase execution and commits composite lifecycle changes |
| EventLog, RunMetrics | EventLog +emit and deterministic serialisation. RunMetrics +record and +summary derive figures from committed events |
| ScenarioLoader | +load. Validates references, schema and cross-field constraints before returning a run-ready scenario |

Show standard generic containers such as Mapping<Location, CellKind>, deque<OrderId> and tuple<MoveIntent, …> where realised. The Robot ABC is the behavioural contract. Add a Protocol or interface only if independent implementations need a separate contract. Enum specifications cover CellKind, Layer, RobotState, OrderKind and OrderStatus. Rendered submission UML will reflect final names and members.

## 4. Robot state machine

**Figure 2. Robot states and primary triggers**

```mermaid
stateDiagram-v2
[*] --> Idle
Idle --> Working : assignment
Working --> Idle : completion
Idle --> NeedsDock : low battery or preventive charge
Working --> NeedsDock : low battery or unsafe detour and release
NeedsDock --> ToCharge : dock claimed
ToCharge --> NeedsDock : claim or safe route lost
ToCharge --> Charging : dock entered
NeedsDock --> Charging : own cell claimed
Charging --> Idle : charge target reached
Idle --> Faulted : fault
Working --> Faulted : fault and release
NeedsDock --> Faulted : fault
ToCharge --> Faulted : fault and release claim
Charging --> Faulted : fault and release claim
Faulted --> Idle : repair and sufficient charge
Faulted --> NeedsDock : repair and charging required
```

A fault may lead to Faulted from **every operational state**. On entry release any unfinished order and dock claim, cancel uncommitted movement, and preserve physical occupancy. Faulted stays in place through a configured repair duration. Repeated fault processing while already Faulted has no effect. Idle at initialisation transitions immediately to NeedsDock if already below threshold. A robot already on a compatible dock can enter Charging through NeedsDock. NeedsDock, ToCharge and Working may wait across ticks. Pickup and route refusal change work phase or route, respectively, within Working. Deadlock yielding is an orthogonal movement directive, temporarily replacing a route while retaining robot state and objective. Fault, low-energy interruption or claim invalidation cancels incompatible directives and triggers replanning. Fault checks precede action selection. Committed movement is followed by energy accounting before pickup or completion. All other cross-state transitions are illegal.

## 5. Movement sequence and reservations

**Figure 3. Refusal followed by an approved alternative**

```mermaid
sequenceDiagram
participant R as Robot
participant S as Simulation
participant C as MovementCoordinator
participant N as Navigation
R->>S: Submit next step
S->>C: Request move
C-->>S: Refused with blocker
S->>N: Replan excluding denied cell
N-->>S: Alternative route
S->>C: Request alternate first step
C-->>S: Approve and reserve
S->>C: Commit batch
S->>R: Apply committed pose and charge cost
```

Select intents from a stable tick snapshot and arbitrate in the configured stable priority order, with ID as final tie-break. Authorise at most one adjacent move per robot per tick. Use layer, cell and tick for destination reservations. Validate source, traversal capability and energy before granting. Hold all start-of-tick cells for that tick, including occupied docks and faulted robots. Reject any target occupied at tick start and any already reserved target. This conservative rule prevents both swaps and following into a freshly vacated cell in the same tick. Validate reverse edges explicitly if the occupancy policy changes. Separate layers may share coordinates. A refusal permits one bounded alternative request using the same snapshot and reservation table. If the alternate also fails or no route exists, wait and log the reason. A stale cached route confers no rights. Commit only sanctioned moves, then clear ephemeral reservations. Dock claims persist separately. Dock entry on either layer requires the robot’s exclusive claim to that dock, including for a route crossing the cell. Route planning treats other docks as goal-only cells, except for departure from the current cell.

## 6. Order lifecycle and ownership

**Pending → Assigned → In progress → Completed.** Pending may be assigned once to an Idle, eligible robot with a reachable work route and energy feasibility. Process pending orders in FIFO order, preserving relative order among skipped orders. Break ties at the minimum legal route distance to the current pickup or scan location. Compare the approved personalised preference among equal-distance candidates, then stable robot ID. Use static legal shortest paths for ranking with temporary contention handled by the coordinator. Revalidate suitability before recording the assignment.

Assignment establishes one owner and one active order per robot. Pickup moves the cargo from its current location into the owner's custody. Delivery only completes after the robot reaches the specified destination with custody. For a scan, completion occurs at the scan target and creates a scan outcome. Scans do not contribute to parcel delivery counts or averages under the proposed metrics. Emit scan completions separately for observability. Completed is terminal and generates one completion event.

**Release → Pending.** Fault or low battery releases unfinished work exactly once, appending the order ID at the queue tail and clearing its assignee in the same transition. If carrying, place cargo at the current ground cell as order metadata. This does not change terrain or create a new order. A replacement routes to that position. If it is temporarily occupied, approach is coordinated and pickup waits until lawful entry. Static feasibility and the replacement's eligibility must still hold. Repeated release is idempotent for the same revoked assignment, with stale attempts rejected if the order has since been reassigned. Records keep original queue ticks across requeues. Only the OrderQueue mutates lifecycle and custody; Simulation coordinates robot activity with each queue change.

## 7. Energy, charging and fault recovery

- Use integer energy, configured capacity, strict low threshold and positive move cost. Charge per committed move on the appropriate layer. Waits, denied moves, pickup and delivery have zero energy cost under the proposed model. Charging adds a fixed rate up to capacity. A robot that charges this tick becomes dispatchable from the next tick.
- Threshold and reserve solve different problems. Before dispatch, simulate the proposed work path and check the battery after each planned step, including the final step. If any step would trigger release before completion, defer assignment until eligible. At each actual work or yield step, also verify that remaining energy can reach at least one compatible dock along a legal route in the static map. A low threshold event still releases work even if that dock is reachable. If a dynamic detour cannot preserve reserve, stop taking work steps, release unfinished work and request charging as a proposed preventive policy. Recheck the next step on every replan. This establishes static energy feasibility and does not guarantee temporary traffic will clear.
- Rank compatible unclaimed docks by shortest reachable route, then coordinates. A dock occupied by another robot is unavailable for a new claim. Claim before routing and hold the claim during travel and charging. On fault release the claim while retaining occupancy. A robot can reclaim its current compatible dock after repair if available. If all docks are busy or a feasible path is temporarily unavailable, hold position and retry without battery drain. For a permanent lack of feasible docks, report a blocked outcome under the termination policy.
- Proposed drone charging uses the air-layer position over a charging dock, sharing the physical dock allocation with ground occupancy. Air travel is grounded in an explicit air passability rule. Keep the energy model common across types.
- Seeded faults occur at tick start on eligible operating robots in stable ID order. Use scenario-configured fault probability and repair duration. Recovery retains location and energy. On repair re-evaluate low threshold and energy feasibility, then either request charging or join Idle. Pending work is available to any suitable robot. Count one fault per entry into Faulted. A disabled robot remains an obstacle until repaired and able to move.

## 8. Deadlock detection and resolution

Build a directed wait-for graph after movement arbitration. An edge points from a robot that could make an otherwise legal next step to the robot retaining the needed cell or competing reservation. Dock waits may link to the claimant only when there is a concrete compatible dock dependency. Stationary or energy-infeasible robots may block traffic but do not acquire fabricated outgoing edges. Re-evaluate a stable cycle on a second consecutive tick before initiating recovery, using actual unresolved blockers after alternate routing. A fault under timed repair, ordinary single-resource queuing and a disconnected route require distinct diagnostics.

Choose a side-step or backtrack refuge deterministically for a cycle member, searching candidates in priority order (prefer yielding lower-priority work, then stable ID) and shortest feasible refuge route, then coordinates. A refuge is outside the cells needed to release the identified cycle. Recovery gives the yielding member temporary movement priority and pauses other **cycle members** only as needed for the proposed yield; all moves still require normal reservations, passability and energy checks. Reassess the planned refuge after each tick and retain the original objective for replanning. Confirm resolution only after the original cycle clears and a formerly blocked participant advances toward its original objective. Log detection, attempted resolution and verified outcome once per recorded episode. If no authorised yield exists, retry when conditions change and report unresolved at the configured tick bound. A corridor swap with no usable refuge may be irrecoverable under one-cell exclusion. Do not move through other robots to manufacture progress. Serialise recovery attempts initially and test that unrelated robots continue operating.

## 9. Deterministic execution and logging

1. Advance the integer tick, complete due repairs and apply scheduled seed-driven fault checks to eligible robots in stable order. Reconcile releases and claims.
2. Service charging robots, process energy mode changes and allocate available docks. Dispatch queued work to robots eligible at the start of dispatch, excluding newly charged robots until the next tick.
3. Build movement intents from the current snapshot. Apply recovery priorities, consider at most one alternate per refused request and commit approved moves.
4. Debit move energy and handle low-battery releases before order service. Apply pickup, completion and dock arrivals once per robot. A robot may perform one work service action per tick including at its current cell. Charge begins the tick after arrival.
5. Analyse wait dependencies using recorded denials and current progress. Schedule recovery for the next tick. Emit events and evaluate termination.

Use a single seeded run-local RNG and document draw eligibility and order. Use integer costs and fixed neighbour order. Use FIFO queue traversal, explicit tie keys for all choices and canonical ordering for serialisation. Stable input enumeration is defined by scenario order for orders and by ID for robots. Use UTF-8, LF and ordered fields, with tick, phase, sequence, event type and relevant IDs or quantities. Exclude wall-clock timestamps, process IDs, paths and memory addresses. Compare raw bytes across processes in the supported runtime, and record the interpreter when reporting reproducibility. Prefer integer arithmetic or explicit fixed rounding for summary output.

Stop when all orders reach terminal completion or the configured positive maximum tick is reached. Include stop reason, pending/assigned counts and unresolved deadlock details where applicable. Summarise parcel deliveries, distinct fault entries and verified deadlock resolutions. Proposed delivery latency is completion tick minus first queue tick, attributed to the robot type that completes delivery. Include all fleet types with a stable no-sample value when appropriate. A different seed may produce identical results if no random fault event changes the run.

## 10. Testing strategy

Implement V01–V21 against the catalogue. Use small scenario fixtures for unit and integration tests and subprocess execution for CLI and log stability. For planners, test optimal distance with a hand-derived reference, fixed neighbour order, disconnection, forklift exclusion, layer policy and recursion depth. Compare iterative and recursive planner behaviour on equivalent inputs and disclose any difference in route or performance. Measure recursion failure and memory empirically under a recorded interpreter and grid. Prefer recursive breadth-first expansion for a comparable shortest-path evaluator, with one recursive call per expanded cell and an explicit failure outcome when the runtime recursion limit is reached. Use the iterative BFS engine route planner throughout production runs.

Test the invariants across ticks. Each layer/cell pair has at most one occupant, each order has at most one owner, order completion is unique, dock use respects exclusive claims, and energy stays within capacity. Include co-located pickup/drop-off, scan-only and empty workloads, insufficient battery, post-move threshold equality and crossing, transient and permanent dock blockage, faulted cargo at a constrained cell, deadlock recovery interruption and multiple independent waits. Use deterministic fault injection for precise transition tests and a seeded end-to-end fault fixture for integration. Record system test results with the required table fields and measure branch coverage with an allowed test-only tool. No results or coverage measurements exist at design stage.


## Implementation clarifications and change record

| ID | Affected design | Binding implementation rule | Reason and acceptance check |
|---|---|---|---|
| B01 | F05–F07, F09, D04/D07/D08/D10 | Route planning, service-position selection and movement approval use the same static traversal rules. Dock cells are goal-only and claims govern entry. A robot can leave a dock cell it already occupies. A parcel endpoint on a dock may be serviced from a legal adjacent cell, like a shelf. A scan targeting a dock uses legal adjacent air positions by the same provisional rule. Use the same service candidates for validation, ranking and completion | Avoid accepting a target that can never be legally serviced or choosing a shortest route through an impassable dock. V02/V05/V06/V07/V09 must cover dock endpoints, no transit and departure |
| B02 | F07, D05/D08, robot state machine | At dispatch, choose a feasible route through pickup to completion and a compatible dock escape from every post-move work position. Check the strict low threshold after debit and before work service, even on the last delivery step. Treat an energy-feasible detour that would cross the threshold as a threshold release after commit. If the next proposed step cannot preserve the reserve, interrupt before moving. At this preventive interruption, enter NeedsDock and plan charging during the next eligible allocation phase | Makes the guards and action order executable. V07 must cover threshold equality, crossing, unsafe detours, and charging entry from an already occupied dock |
| B03 | F10/F12, D10/D11 | Retain the primary refusal's concrete blocker when an alternate route fails to produce an approved move. Include a genuine alternate blocker where applicable. Discard dependencies for robots making progress and ignore terrain-only or energy-only denials. Compare stable sorted cycle membership across ticks and count one resolution only on observed progress | Failed replanning must not erase evidence of a recoverable wait cycle. V10 must cover both a cycle with a refuge and a no-refuge cycle with zero resolutions |
| B04 | F08, D06/D09 | Commit fault/charge release of order ownership and cargo location together. Dropped cargo at an occupied cell remains pending until lawful pickup is possible. An old assignment must never release or complete a later assignment of the same order | Prevent duplicate completion and loss under repeated handling. V08 must exercise stale operations after redispatch |

The diagrammed transitions and following state guards describe the same state machine. Reflect all trigger details in the final submission figures once the code exists.

Additional state guards. Dispatch-time energy rejection leaves the order pending. If a robot could fulfil the order at full charge and is otherwise eligible but undercharged, direct it to NeedsDock as a preventive transition even above threshold. If full charge cannot make the work feasible, keep the order pending for another suitable robot and report the reason at termination. A repair may also route to NeedsDock when energy feasibility calls for charging. If an uncommitted directive is no longer feasible, cancel it and re-evaluate. When a robot is already at a dock, claim it before applying any charge. Check the other layer for occupancy when claiming or entering a dock with a shared physical charging slot. Check that a dock traveller's next authorised step still leaves enough energy for its claimed dock, including detours. If no safe route to that dock remains, release the claim and return to NeedsDock. Claim release and reacquisition follow stable ordering.

## 12. Design Decision Log

**Table 4. Proposed decisions and acceptance checks**

| ID | Decision | Reason | Alternative considered | Trade-off | Requirements | Verification needed |
|---|---|---|---|---|---|---|
| D01 | Single-threaded simulation orchestrates phased ticks and lifecycle commits | Reproducible ordering and a single point for cross-entity invariants | Each robot owns its own tick callback and mutations | Engine controls phase transitions and must keep orchestration focused | F08–F12 | V08–V12 phase order, simultaneous events and replay |
| D02 | Immutable typed values, private mutable entities and immutable snapshots | Safe sharing across planning and execution | Pass live objects or deep-copy full state | Snapshot allocation and explicit mutation methods | F03, N02, N05 | V03/V14 aliasing and representation checks |
| D03 | Robot ABC with subtype capability overrides, shared lifecycle and delayed variant integration | Model stable behaviour contracts and collect real extensibility evidence | Capability table as the sole robot mechanism | A small hierarchy needs clear override boundaries | F04, F05, N06 | V04/V05/V18 subtype rules and before/after diff |
| D04 | Deterministic iterative BFS in engine and recursive BFS for comparison | Uniform step cost and comparable shortest-path semantics | A* in engine and recursive DFS demonstration | BFS can explore a larger frontier. Recursive expansion is bounded by the interpreter’s recursion limit | F05–F07, N05 | V06/V17 optimality, disconnection, memory and empirical recursion failure |
| D05 | Stable FIFO scan with nearest eligible robot by route distance | Respects queue and suitability while allowing other work to proceed | Strict head-of-line blocking or Manhattan distance | More path evaluations and possible delay for hard-to-serve orders | F05 | V05 blocked head, obstacle distance and variant tie |
| D06 | Single authoritative order record and explicit cargo drop | Preserves physical cargo and ownership across faults and charging | Reset cargo to original shelf or let the faulted robot keep ownership | Replacement may face difficult pickup access | F05, F07, F08 | V08 repeated interruption and redispatch from dropped position |
| D07 | Air scanner with scan work and shared dock allocation | Preserves drone role and separate layer with a consistent energy model | Drones never receive queue work or use a dedicated dock type | Requires explicit scan semantics and dock compatibility | F04, F05, F07, F09, F12 | V04/V07/V09/V12 scan, layer overlap and shared charger |
| D08 | Threshold release plus energy feasibility and dock claims | Limits preventable stranding and prevents contested charging | Threshold-only routing or no pre-claim | Can defer jobs and temporarily leave a claimed dock unoccupied | F05, F07, F09 | V07 boundary, threshold crossing during work, charger contention and detour reserve |
| D09 | Timed stationary repair and deterministic fault draws | Exercises recovery without teleporting robots or cargo | Permanent removal or immediate relocation | Disabled units can block corridors for multiple ticks | F08, F10, F11 | V08/V10/V11 deterministic faults, repair and occupancy |
| D10 | Start-of-tick occupancy with exclusive per-tick destination grants and one retry | Simple collision invariants and bounded replanning | Allow coordinated follow-through and simultaneous cycles | Lower throughput and some avoidable deadlocks | F09, F10, N03 | V09/V10 same target, swap, following, alternate and hold |
| D11 | Persistent wait-for cycle detection with safe refuge resolution and bounded failure | Distinguishes cyclic waits from ordinary blockage and respects movement constraints | Global stall counter with priority reversal | Some layouts admit no safe move. Recovery may delay affected work | F09, F10, F12 | V10 recoverable cycle, interrupted recovery, no-refuge outcome and verified count |
| D12 | Explicit tick ordering, canonical event bytes, seeded RNG and bounded runs | Enables repeatable regression evidence and clean unattended exits | Wall-clock logger and unbounded run | Identical bytes require controlled serialization and stable RNG consumption | F01, F11, F12, N04 | V01/V11/V12/V16 subprocess comparison, stop reason and exact metrics |
| D13 | Validate scenario before run and keep I/O at package edge | Errors can identify the bad JSON field without partial simulation state | Hydrate mutable domain objects directly during file read | Requires an explicit schema and a construction boundary | F01–F04, N01–N02 | V02/V13 invalid file paths, malformed content, bad references and clean CLI |


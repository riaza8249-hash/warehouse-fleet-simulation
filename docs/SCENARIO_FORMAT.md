# Scenario JSON format

Pass a UTF-8 JSON file path to `warehouse_fleet.scenario.load_scenario`.
The loader returns immutable scenario data and raises `ScenarioError`
with the file path and relevant field or JSON location when available.
Object keys are case-sensitive and duplicate or unknown keys are rejected.
Fields are required unless marked optional. Fields have no implicit defaults.

| Object | Field | Type and allowed values |
|---|---|---|
| Root | `grid` | Nonempty array of rows, each a nonempty array of equal length. Cells are `floor`, `shelf`, `dock`, `narrow_aisle`, or `blocked`. Shelves and docks are defined by these cells. |
| Root | `robots` | Nonempty array of robot records |
| Root | `orders` | Array of parcel and scan records in queue order. An empty array is allowed. |
| Root | `max_ticks` | Integer greater than zero |
| Root | `faults` | Optional fault settings object. Omit it to disable fault checks. |
| Fault settings | `probability` | Number from zero through one inclusive |
| Fault settings | `repair_duration` | Positive integer in ticks |
| Robot | `id` | Nonblank string unique among robots |
| Robot | `type` | `picker`, `heavy_forklift`, `drone_scanner`, or `priority_picker` |
| Robot | `start` | Coordinate |
| Robot | `energy` | Energy settings object. Optional for loading older fixtures and required to construct a charging-capable fleet. |
| Energy settings | `capacity` | Positive integer |
| Energy settings | `starting_energy` | Integer from zero through `capacity` |
| Energy settings | `move_cost` | Positive integer per committed move |
| Energy settings | `low_threshold` | Integer from zero through `capacity`. Energy strictly below this value triggers charging. |
| Energy settings | `charge_rate` | Positive integer per charging tick, capped at `capacity` |
| Parcel or scan | `id` | Nonblank string unique across both order kinds |
| Parcel | `kind` | `parcel` |
| Parcel | `source` | Coordinate |
| Parcel | `destination` | Coordinate |
| Parcel | `load` | `small` or `large` |
| Scan | `kind` | `scan` |
| Scan | `target` | Coordinate |

A coordinate is a JSON array of exactly two integers in `[row, column]`
order. Indices start at zero and must fall within the grid. Boolean and
fractional values are invalid for integer fields. IDs are case-sensitive
and preserved as supplied.

See [baseline.json](../scenarios/baseline.json) for an example.

Starting positions must match the robot's terrain and layer. Either picker type can
start on floor, narrow aisle, or dock cells. A heavy forklift can start on
floor or dock cells. A drone scanner can start over any terrain. Robots on
the same layer must start in distinct cells. A dock can have only one
starting occupant across both layers.

Parcel endpoints on shelves and docks require an adjacent ground service
cell. Other parcel endpoints require a serviceable ground cell at the
specified coordinate. A dock scan requires an adjacent air service cell.
Other scan targets are serviced at the target coordinate. The loader
rejects endpoints with no legal service cell. Dispatch checks whether an
available robot has a valid route through the required service positions.

The baseline fixture uses the example settings in A03. Each robot can
supply its own settings. For older fixtures, callers can explicitly pass
`capacity` and `battery` to `Scenario.to_fleet` for robots whose records omit
`energy`. Those robots retain the earlier movement behaviour without
charging. A `priority_picker` uses the standard picker energy fields,
ground terrain rules, and small-parcel eligibility. Dispatch compares
shortest feasible route distance first, followed by picker preference
and stable robot ID. A priority picker wins an equal-distance tie against
a standard picker.

To enable the configured fault phase, pass `faults=scenario.faults` and an
explicit integer `seed` when constructing `OrderWork`. The baseline fixture
uses probability zero and a repair duration of two ticks as described in
A04. A robot faulted at tick `t` is stationary through tick
`t + repair_duration - 1`. Repair occurs at the start of tick
`t + repair_duration`, before the fault checks. Each operational robot,
including newly repaired robots, receives one draw in ascending robot-ID
order. Faulted robots consume no draws. A draw strictly below the
configured probability causes a fault. A repaired robot that passes its
fault check can enter charging or dispatch in that tick under the usual
energy rules.

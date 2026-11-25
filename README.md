# Warehouse Fleet Simulation

A deterministic warehouse simulation for ground pickers, heavy forklifts,
airborne drone scanners and priority pickers. The engine dispatches work,
arbitrates movement, manages energy and repairs, and attempts to resolve
persistent wait cycles.

## Setup and execution

Use Python 3.11 or newer. Production uses only the standard library.
Run these commands from the repository root. No package installation is needed.

```sh
python3 -m warehouse_fleet --scenario scenarios/baseline.json --seed 42
python3 -m warehouse_fleet --scenario scenarios/baseline.json --seed 42 > baseline.jsonl
python3 -m unittest discover -s tests -v
```

The seed is a required integer. A run-local random generator drives fault
draws in robot-ID order. With the same scenario and seed, output is
deterministic. The baseline fixture has zero fault probability, so changing
its seed alone leaves the outcome unchanged.

### Branch coverage

Install coverage.py in a test-only virtual environment. On systems where
venv is packaged separately, install the Python venv support package first.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install coverage
.venv/bin/python -m coverage run --branch --source=warehouse_fleet -m unittest discover -s tests -v
.venv/bin/python -m coverage report -m
```

The coverage command measures code executed by the test runner. CLI subprocesses
are verified by tests that compare raw bytes.

## Scenario and output

The [scenario specification](docs/SCENARIO_FORMAT.md) describes the JSON
grid, zero-based row and column coordinates, four robot types, per-robot
energy settings, orders, optional faults and positive tick limit.
Every robot in a CLI run needs explicit energy settings.

Standard output is UTF-8 JSON Lines with LF endings. Records start with
`tick`, `phase`, `sequence` and `event_type`. Sequence starts at one on
each tick. The final `run_stopped` record includes the stop reason,
pending and assigned work, unresolved cycles, completed parcel deliveries,
completed scans, actual faults and verified deadlock resolutions.
The mean delivery time for each fleet type uses completion tick minus
first queue tick and attributes the delivery to its final carrier. JSON
rounds means to two decimal places and uses `null` for types with no deliveries.
Input errors go to standard error and return status 2.

## Project structure

| Path | Contents |
|---|---|
| `warehouse_fleet/domain/` | Terrain, layered positions, robot types and order custody |
| `warehouse_fleet/engine/` | Simulation, dispatch, routing, reservations, charging, faults, deadlocks and metrics |
| `warehouse_fleet/scenario.py` and `cli.py` | JSON validation and command-line output |
| `tests/` and `scenarios/` | Regression tests and a runnable baseline |
| `docs/` | [Traceability matrix](docs/REQUIREMENTS_TRACEABILITY.md), [verification evidence](docs/VERIFICATION_EVIDENCE.md) and [editable UML](docs/warehouse_fleet.puml) |

## Known limitations

Start-of-tick occupancy prevents following into a cell vacated during the
same tick. A corridor swap with no safe refuge may remain unresolved.
Unavailable docks, disconnected routes and insufficient energy can also
leave orders unfinished at the configured cap. Recursive BFS is provided
for evaluation and can exhaust Python's call stack. The simulation uses
iterative BFS.

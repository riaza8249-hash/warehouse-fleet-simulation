"""Command-line boundary and UTF-8 JSON Lines serialization."""

import argparse
import json
import sys
from collections.abc import Sequence

from .engine.events import Event
from .engine.simulation import Simulation
from .scenario import ScenarioError, load_scenario


def _encode(event: Event, **fields: object) -> bytes:
    record = {
        "tick": event.tick,
        "phase": event.phase,
        "sequence": event.sequence,
        "event_type": event.event_type,
        **dict(event.details),
        **fields,
    }
    return (json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8", errors="backslashreplace")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the warehouse fleet simulation.")
    parser.add_argument("--scenario", required=True, help="path to a UTF-8 JSON scenario")
    parser.add_argument("--seed", required=True, type=int, help="integer random seed")
    args = parser.parse_args(argv)

    try:
        simulation = Simulation(load_scenario(args.scenario), seed=args.seed)
    except ScenarioError as error:
        parser.exit(2, f"warehouse_fleet: {error}\n")

    state = simulation.snapshot()
    sequence = 0
    while state.stop_reason is None:
        state = simulation.step()
        assert state.last_step is not None
        sequence = len(state.last_step.events)
        for event in state.last_step.events:
            sys.stdout.buffer.write(_encode(event))
    terminal = Event(state.tick, 5, sequence + 1, "run_stopped", (
        ("reason", state.stop_reason.value), ("unresolved_deadlocks", state.unresolved_deadlocks),
    ))
    summary = simulation.summary()
    sys.stdout.buffer.write(_encode(
        terminal,
        delivered_orders=summary.delivered_orders,
        faults=summary.faults,
        deadlocks_resolved=summary.deadlocks_resolved,
        average_delivery_ticks_by_type={
            robot_type: None if mean is None else float(round(mean, 2))
            for robot_type, mean in summary.average_delivery_ticks_by_type
        },
        scans_completed=summary.scans_completed,
        pending_orders=summary.pending_orders,
        assigned_orders=summary.assigned_orders,
    ))
    return 0

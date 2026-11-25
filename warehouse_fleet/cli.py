"""Command-line boundary and UTF-8 JSON Lines serialization."""

import argparse
import json
import sys
from collections.abc import Sequence

from .engine.events import Event
from .engine.simulation import Simulation
from .scenario import ScenarioError, load_scenario


def _encode(event: Event) -> bytes:
    record = {
        "tick": event.tick,
        "phase": event.phase,
        "sequence": event.sequence,
        "event_type": event.event_type,
        **dict(event.details),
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
    sys.stdout.buffer.write(_encode(terminal))
    return 0

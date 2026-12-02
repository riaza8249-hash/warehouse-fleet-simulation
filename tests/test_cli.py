import json
import os
import subprocess
import sys
import tempfile
import unittest
from itertools import groupby
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASELINE = ROOT / "scenarios" / "baseline.json"


def picker(robot_id, column, energy=20):
    return {
        "id": robot_id, "type": "picker", "start": [0, column],
        "energy": {"capacity": 20, "starting_energy": energy, "move_cost": 1,
                   "low_threshold": 5, "charge_rate": 4},
    }


def parcel(order_id, source, destination):
    return {"id": order_id, "kind": "parcel", "source": [0, source],
            "destination": [0, destination], "load": "small"}


class CLITests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)

    def invoke(self, *arguments, hash_seed="1"):
        return subprocess.run(
            [sys.executable, "-m", "warehouse_fleet", *map(str, arguments)],
            cwd=ROOT, env=dict(os.environ, PYTHONHASHSEED=hash_seed, PYTHONIOENCODING="ascii",
                               PYTHONDONTWRITEBYTECODE="1"),
            stdin=subprocess.DEVNULL, capture_output=True, timeout=10, check=False,
        )

    def scenario(self, name, **data):
        path = self.directory / name
        path.write_text(json.dumps(data), encoding="utf-8")
        return path

    def records(self, path, seed=42):
        result = self.invoke("--scenario", path, "--seed", seed)
        self.assertEqual((result.returncode, result.stderr), (0, b""))
        return [json.loads(line) for line in result.stdout.decode("utf-8").splitlines()]

    def test_baseline_success_keeps_phase_and_sequence_order(self):
        events = self.records(BASELINE)
        self.assertEqual([event["tick"] for event in events],
                         sorted(event["tick"] for event in events))
        for _, group in groupby(events, key=lambda event: event["tick"]):
            batch = list(group)
            self.assertEqual([event["sequence"] for event in batch], list(range(1, len(batch) + 1)))
            self.assertEqual([event["phase"] for event in batch],
                             sorted(event["phase"] for event in batch))
        for event in events:
            self.assertEqual(list(event)[:4], ["tick", "phase", "sequence", "event_type"])
        self.assertEqual([event["order_id"] for event in events if event["event_type"] == "assignment"],
                         ["O1", "O2", "O3"])
        self.assertEqual([(event["event_type"], event["tick"], event["order_id"]) for event in events
                          if event["event_type"] in ("delivery", "scan")],
                         [("scan", 2, "O3"), ("delivery", 3, "O1"), ("delivery", 4, "O2")])
        summary = events[-1]
        self.assertEqual(summary["reason"], "all_orders_complete")
        self.assertEqual((summary["delivered_orders"], summary["scans_completed"], summary["faults"],
                          summary["deadlocks_resolved"]), (2, 1, 0, 0))
        averages = summary["average_delivery_ticks_by_type"]
        self.assertEqual(list(averages.items()), [("drone_scanner", None), ("heavy_forklift", 4.0),
                                                  ("picker", 3.0)])

    def test_required_arguments_and_invalid_seed(self):
        for args, message in (
            (("--seed", "42"), b"--scenario"),
            (("--scenario", BASELINE), b"--seed"),
            (("--scenario", BASELINE, "--seed", "4.2"), b"invalid int value"),
        ):
            with self.subTest(args=args):
                result = self.invoke(*args)
                self.assertEqual((result.returncode, result.stdout), (2, b""))
                self.assertIn(message, result.stderr)

    def test_missing_malformed_and_invalid_scenario_errors(self):
        malformed = self.directory / "malformed.json"
        malformed.write_text("{", encoding="utf-8")
        for path, message in (
            (self.directory / "missing.json", b"No such file"),
            (malformed, b"invalid JSON at line 1"),
            (self.scenario("invalid.json", grid=[]), b"required field"),
        ):
            with self.subTest(path=path.name):
                result = self.invoke("--scenario", path, "--seed", 42)
                self.assertEqual((result.returncode, result.stdout), (2, b""))
                self.assertIn(message, result.stderr)

    def test_seeded_raw_bytes_match_across_paths_hash_seeds_and_utf8_stdout(self):
        first_path = self.scenario(
            "first.json", grid=[["floor"] * 4 + ["dock"]], robots=[picker("Pé", 0)],
            orders=[parcel("箱", 0, 3)], max_ticks=9,
            faults={"probability": 0.5, "repair_duration": 2},
        )
        second_path = self.directory / "second.json"
        second_path.write_bytes(first_path.read_bytes())
        first = self.invoke("--scenario", first_path, "--seed", 53, hash_seed="1")
        second = self.invoke("--scenario", second_path, "--seed", 53, hash_seed="99")
        self.assertEqual((first.returncode, second.returncode, first.stderr, second.stderr), (0, 0, b"", b""))
        self.assertEqual(first.stdout, second.stdout)
        different = self.invoke("--scenario", first_path, "--seed", 42)
        self.assertEqual((different.returncode, different.stderr), (0, b""))
        self.assertNotEqual(first.stdout, different.stdout)
        alternate_events = [json.loads(line) for line in different.stdout.splitlines()]
        first_fault = next(event for event in alternate_events if event["event_type"] == "fault")
        self.assertEqual(first_fault["tick"], 2)
        self.assertIn("箱".encode(), first.stdout)
        self.assertTrue(first.stdout.endswith(b"\n"))
        self.assertNotIn(b"\r", first.stdout)
        self.assertNotIn(os.fsencode(self.directory), first.stdout)
        events = [json.loads(line) for line in first.stdout.decode("utf-8").splitlines()]
        release, = [event for event in events if event["event_type"] == "order_released"]
        self.assertEqual((release["tick"], release["cargo_location"], release["reason"]), (3, [0, 1], "fault"))
        self.assertIn("fault", [event["event_type"] for event in events])
        self.assertIn("repair", [event["event_type"] for event in events])
        self.assertEqual(events[-1]["faults"], sum(event["event_type"] == "fault" for event in events))

    def test_dock_arrival_and_committed_charging_are_recorded(self):
        path = self.scenario("charge.json", grid=[["floor", "dock"]], robots=[picker("P", 0, 4)],
                             orders=[parcel("O", 0, 0)], max_ticks=10)
        events = self.records(path)
        arrival, = [event for event in events if event["event_type"] == "dock_arrival"]
        self.assertEqual((arrival["tick"], arrival["phase"], arrival["dock"]), (1, 4, [0, 1]))
        charges = [event for event in events if event["event_type"] == "charge"]
        self.assertEqual([(event["tick"], event["battery"]) for event in charges],
                         [(2, 7), (3, 11), (4, 15), (5, 19), (6, 20)])
        self.assertEqual(charges[-1]["energy_added"], 1)

    def test_deadlock_events_distinguish_yield_from_resolution(self):
        path = self.scenario(
            "swap.json", grid=[["floor"] * 5, ["blocked", "floor", "blocked", "blocked", "dock"]],
            robots=[picker("A", 1), picker("B", 2)],
            orders=[parcel("east", 1, 3), parcel("west", 2, 0)], max_ticks=12,
        )
        events = self.records(path)
        self.assertEqual([(event["tick"], event["event_type"]) for event in events
                          if event["event_type"].startswith("deadlock_")],
                         [(3, "deadlock_detected"), (4, "deadlock_yield_started"), (5, "deadlock_resolved")])

    def test_empty_work_stops_with_only_one_event_at_tick_zero(self):
        path = self.scenario("empty.json", grid=[["floor"]], robots=[picker("P", 0)],
                             orders=[], max_ticks=1)
        event, = self.records(path)
        self.assertEqual((event["tick"], event["sequence"], event["event_type"]), (0, 1, "run_stopped"))

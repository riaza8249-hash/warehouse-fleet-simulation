import json
import tempfile
import unittest
from dataclasses import FrozenInstanceError
from pathlib import Path

from warehouse_fleet.scenario import ParcelSpec, ScanSpec, ScenarioError, load_scenario

EXAMPLE = Path(__file__).resolve().parents[1] / "scenarios" / "baseline.json"


class ScenarioTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "scenario.json"
        self.data = json.loads(EXAMPLE.read_text(encoding="utf-8"))

    def load(self):
        self.path.write_text(json.dumps(self.data), encoding="utf-8")
        return load_scenario(self.path)

    def assert_invalid(self, field):
        with self.assertRaises(ScenarioError) as caught:
            self.load()
        self.assertIn(str(self.path), str(caught.exception))
        self.assertIn(field, str(caught.exception))

    def test_baseline(self):
        scenario = load_scenario(EXAMPLE)
        self.assertEqual([robot.id for robot in scenario.robots], ["P1", "F1", "D1"])
        self.assertEqual(scenario.grid[1][3], "dock")
        self.assertEqual(scenario.robots[0].start, (0, 1))
        self.assertEqual(scenario.orders[0], ParcelSpec("O1", (0, 0), (0, 3), "small"))
        self.assertEqual(scenario.orders[2], ScanSpec("O3", (2, 0)))
        self.assertEqual(scenario.max_ticks, 100)
        with self.assertRaises(FrozenInstanceError):
            scenario.robots[0].id = "changed"

    def test_minimum_grid_and_tick_cap_with_no_orders(self):
        self.data = {
            "grid": [["floor"]],
            "robots": [{"id": "P", "type": "picker", "start": [0, 0]}],
            "orders": [],
            "max_ticks": 1,
        }
        self.assertEqual(self.load().orders, ())

    def test_file_and_json_errors(self):
        with self.assertRaisesRegex(ScenarioError, "scenario.json"):
            load_scenario(self.path)
        self.path.write_bytes(b"\xff")
        with self.assertRaisesRegex(ScenarioError, "scenario.json.*utf-8"):
            load_scenario(self.path)
        self.path.write_text("{", encoding="utf-8")
        with self.assertRaisesRegex(ScenarioError, "invalid JSON at line 1, column 2"):
            load_scenario(self.path)
        self.path.write_text('{"grid": [], "grid": []}', encoding="utf-8")
        with self.assertRaisesRegex(ScenarioError, "duplicate JSON object key 'grid'"):
            load_scenario(self.path)

    def test_missing_required_fields(self):
        for record, path in (
            (self.data, "$"),
            (self.data["robots"][0], "$.robots[0]"),
            (self.data["orders"][0], "$.orders[0]"),
            (self.data["orders"][2], "$.orders[2]"),
        ):
            for key in tuple(record):
                if key in ("energy", "faults"):
                    continue
                with self.subTest(path=path, key=key):
                    value = record.pop(key)
                    self.assert_invalid(f"{path}.{key}: required")
                    record[key] = value

    def test_invalid_grid(self):
        for value, field in (
            ([], "$.grid"),
            ([[]], "$.grid[0]"),
            ([["floor"], []], "$.grid[1]"),
            (["floor"], "$.grid[0]"),
            ([["water"]], "$.grid[0][0]"),
            ([[True]], "$.grid[0][0]"),
        ):
            with self.subTest(value=value):
                self.data["grid"] = value
                self.assert_invalid(field)

    def test_invalid_tick_cap(self):
        for value in (0, -1, True, False, 1.0, "1", None):
            with self.subTest(value=value):
                self.data["max_ticks"] = value
                self.assert_invalid("$.max_ticks: expected a positive integer")

    def test_invalid_coordinates(self):
        for record, field, path in (
            (self.data["robots"][0], "start", "$.robots[0]"),
            (self.data["orders"][0], "source", "$.orders[0]"),
            (self.data["orders"][0], "destination", "$.orders[0]"),
            (self.data["orders"][2], "target", "$.orders[2]"),
        ):
            original = record[field]
            for value in ([0], [0, 0, 0], [True, 0], [0, False], [0.0, 0],
                          [-1, 0], [3, 0], [0, 4], "0,0"):
                with self.subTest(path=path, field=field, value=value):
                    record[field] = value
                    self.assert_invalid(f"{path}.{field}:")
            record[field] = original

    def test_duplicate_ids(self):
        self.data["robots"][1]["id"] = "P1"
        self.assert_invalid("$.robots[1].id: duplicate ID")
        self.data["robots"][1]["id"] = "F1"
        self.data["orders"][2]["id"] = "O1"
        self.assert_invalid("$.orders[2].id: duplicate ID")

    def test_invalid_record_fields(self):
        for record, key, value, path in (
            (self.data["robots"][0], "id", " ", "$.robots[0]"),
            (self.data["robots"][0], "type", "personalised", "$.robots[0]"),
            (self.data["robots"][0], "type", [], "$.robots[0]"),
            (self.data["orders"][0], "kind", "delivery", "$.orders[0]"),
            (self.data["orders"][0], "load", "medium", "$.orders[0]"),
            (self.data["orders"][2], "id", 7, "$.orders[2]"),
        ):
            with self.subTest(path=path, key=key, value=value):
                original = record[key]
                record[key] = value
                self.assert_invalid(f"{path}.{key}:")
                record[key] = original
        self.data["orders"][2]["load"] = "small"
        self.assert_invalid("$.orders[2].load: unknown field")

    def test_starting_terrain_compatibility(self):
        for index, start, terrain in (
            (0, [0, 0], "shelf"),
            (0, [2, 0], "blocked"),
            (1, [0, 2], "narrow_aisle"),
        ):
            with self.subTest(index=index, terrain=terrain):
                robot = self.data["robots"][index]
                original = robot["start"]
                robot["start"] = start
                self.assert_invalid(f"$.robots[{index}].start: {robot['type']} cannot start on {terrain}")
                robot["start"] = original
        self.data["robots"][0]["start"] = [0, 2]
        self.data["robots"][2]["start"] = [2, 0]
        self.assertEqual([robot.start for robot in self.load().robots], [(0, 2), (2, 1), (2, 0)])

    def test_same_layer_start_collision(self):
        self.data["robots"][1]["start"] = [0, 1]
        self.assert_invalid("$.robots[1].start: ground position already occupied by 'P1'")
        self.data["robots"][1]["start"] = [2, 1]
        self.data["robots"].append({"id": "D2", "type": "drone_scanner", "start": [0, 0]})
        self.assert_invalid("$.robots[3].start: air position already occupied by 'D1'")

    def test_distinct_layers_can_share_floor_but_not_dock(self):
        self.data["robots"][2]["start"] = [0, 1]
        scenario = self.load()
        self.assertEqual(scenario.robots[0].start, scenario.robots[2].start)
        for first, second in ((0, 2), (2, 0)):
            with self.subTest(first=first, second=second):
                robots = self.data["robots"]
                robots[first]["start"] = [1, 3]
                self.load()
                robots[second]["start"] = [1, 3]
                self.assert_invalid(f"$.robots[2].start: dock already occupied by '{robots[0]['id']}'")
                robots[0]["start"] = robots[2]["start"] = [0, 1]

    def test_invalid_service_endpoint_identifies_order_field(self):
        self.data["orders"][0]["destination"] = [2, 0]
        self.assert_invalid("$.orders[0].destination: parcel endpoint")
        self.data["orders"][0]["destination"] = [1, 0]
        self.data["orders"][1]["source"] = [2, 2]
        self.data["grid"][0][3] = "dock"
        self.data["grid"][1][2] = "dock"
        self.data["grid"][2][3] = "dock"
        self.data["orders"][2]["target"] = [1, 3]
        self.assert_invalid("$.orders[2].target: scan endpoint")

    def test_energy_is_configured_per_robot_with_no_implicit_defaults(self):
        settings = self.data["robots"][0]["energy"]
        settings.update(starting_energy=4, move_cost=2)
        scenario = self.load()
        picker, forklift, _ = scenario.to_fleet()
        self.assertEqual((picker.battery, picker.energy.move_cost, forklift.battery), (4, 2, 20))
        del self.data["robots"][0]["energy"]
        legacy = self.load()
        with self.assertRaisesRegex(ScenarioError, "P1.*requires energy settings"):
            legacy.to_fleet()
        fallback, _, _ = legacy.to_fleet(capacity=20, battery=20)
        self.assertIsNone(fallback.energy)

    def test_invalid_energy_fields_identify_robot_and_setting(self):
        energy = self.data["robots"][0]["energy"]
        for field in energy:
            with self.subTest(field=field):
                value = energy[field]
                energy[field] = True
                self.assert_invalid(f"$.robots[0].energy.{field}: expected an integer")
                energy[field] = value
        for field, invalid in (
            ("capacity", 0), ("starting_energy", 21), ("move_cost", 0),
            ("low_threshold", -1), ("low_threshold", 21), ("charge_rate", 0),
        ):
            with self.subTest(field=field, invalid=invalid):
                value = energy[field]
                energy[field] = invalid
                self.assert_invalid(f"$.robots[0].energy.{field} must be")
                energy[field] = value
        del energy["charge_rate"]
        self.assert_invalid("$.robots[0].energy.charge_rate: required")

    def test_fault_settings_are_optional_and_validate_both_boundaries(self):
        self.assertEqual(self.load().faults.probability, 0)
        self.data["faults"]["probability"] = 1
        scenario = self.load()
        self.assertEqual((scenario.faults.probability, scenario.faults.repair_duration), (1, 2))
        del self.data["faults"]
        self.assertIsNone(self.load().faults)

    def test_invalid_fault_probability_and_duration_identify_fields(self):
        settings = self.data["faults"]
        for invalid in (True, "0", -0.1, 1.1, float("nan"), float("inf")):
            with self.subTest(probability=invalid):
                settings["probability"] = invalid
                self.assert_invalid("$.faults.probability")
        settings["probability"] = 0
        for invalid in (False, 0, -1, 2.0):
            with self.subTest(repair_duration=invalid):
                settings["repair_duration"] = invalid
                self.assert_invalid("$.faults.repair_duration")
        del settings["repair_duration"]
        self.assert_invalid("$.faults.repair_duration: required")

    def test_wrong_container_types(self):
        for key, value, field in (
            ("robots", {}, "$.robots"),
            ("robots", [], "$.robots"),
            ("robots", [False], "$.robots[0]"),
            ("orders", None, "$.orders"),
            ("orders", ["scan"], "$.orders[0]"),
        ):
            with self.subTest(key=key, value=value):
                original = self.data[key]
                self.data[key] = value
                self.assert_invalid(f"{field}:")
                self.data[key] = original
        self.data = []
        self.assert_invalid("$: expected an object")

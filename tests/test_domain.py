import unittest
from dataclasses import FrozenInstanceError
from pathlib import Path
from typing import Literal

from warehouse_fleet.domain.grid import CellKind, Layer, Location, Position, Warehouse
from warehouse_fleet.domain.robots import Robot, RobotState
from warehouse_fleet.scenario import load_scenario


class RobotDouble(Robot):
    def can_enter(self, kind: CellKind) -> bool:
        return kind is CellKind.FLOOR

    def can_service(
        self, kind: Literal["parcel", "scan"], load: Literal["small", "large"] | None
    ) -> bool:
        return False


class GridTests(unittest.TestCase):
    def test_location_and_position_are_immutable_values(self):
        location = Location(0, 1)
        equal_location = Location(0, 1)
        ground = Position(location, Layer.GROUND)
        self.assertEqual({location, equal_location}, {location})
        self.assertEqual(ground, Position(equal_location, Layer.GROUND))
        self.assertEqual(len({ground, Position(location, Layer.AIR)}), 2)
        with self.assertRaises(FrozenInstanceError):
            location.row = 1
        with self.assertRaises(FrozenInstanceError):
            ground.layer = Layer.AIR

    def test_invalid_value_objects(self):
        for row, column in ((True, 0), (0, False), (0.0, 0), ("0", 0)):
            with self.subTest(row=row, column=column), self.assertRaises(TypeError):
                Location(row, column)
        with self.assertRaises(ValueError):
            Location(0, -1)
        with self.assertRaises(TypeError):
            Position(Location(0, 0), "ground")
        with self.assertRaises(TypeError):
            Position((0, 0), Layer.GROUND)

    def test_warehouse_defensively_copies_terrain(self):
        terrain = [list(CellKind)]
        warehouse = Warehouse(terrain)
        self.assertEqual((warehouse.rows, warehouse.columns), (1, 5))
        self.assertEqual(tuple(warehouse.cells.values()), tuple(CellKind))
        terrain[0][0] = CellKind.BLOCKED
        self.assertIs(warehouse.kind_at(Location(0, 0)), CellKind.FLOOR)
        with self.assertRaises(TypeError):
            warehouse.cells[Location(0, 0)] = CellKind.BLOCKED
        with self.assertRaises(AttributeError):
            warehouse.rows = 2

    def test_neighbour_order_and_boundaries(self):
        warehouse = Warehouse([[CellKind.FLOOR] * 3 for _ in range(3)])
        self.assertEqual(warehouse.neighbours(Location(1, 1)), (
            Location(0, 1), Location(1, 2), Location(2, 1), Location(1, 0)
        ))
        self.assertEqual(warehouse.neighbours(Location(0, 0)), (Location(0, 1), Location(1, 0)))
        single = Warehouse([[CellKind.BLOCKED]])
        self.assertEqual(single.neighbours(Location(0, 0)), ())
        for operation in (warehouse.kind_at, warehouse.neighbours):
            with self.assertRaisesRegex(ValueError, "outside"):
                operation(Location(3, 0))
            with self.assertRaises(TypeError):
                operation((0, 0))

    def test_bad_terrain_grids(self):
        for grid in ([], [[]], [[CellKind.FLOOR], []]):
            with self.subTest(grid=grid), self.assertRaises(ValueError):
                Warehouse(grid)
        with self.assertRaises(TypeError):
            Warehouse([["floor"]])

    def test_loaded_scenario_constructs_warehouse(self):
        path = Path(__file__).resolve().parents[1] / "scenarios" / "baseline.json"
        scenario = load_scenario(path)
        warehouse = scenario.to_warehouse()
        self.assertEqual((warehouse.rows, warehouse.columns), (3, 4))
        self.assertIs(warehouse.kind_at(Location(1, 3)), CellKind.DOCK)
        self.assertEqual(scenario.grid[1][3], "dock")


class RobotTests(unittest.TestCase):
    def setUp(self):
        self.start = Position(Location(0, 0), Layer.GROUND)
        self.robot = RobotDouble("R1", self.start, capacity=5, battery=4)

    def test_abstract_contract_and_read_only_state(self):
        with self.assertRaises(TypeError):
            Robot("R1", self.start, capacity=5, battery=4)
        for name in ("id", "position", "location", "layer", "state", "battery"):
            with self.subTest(name=name), self.assertRaises(AttributeError):
                setattr(self.robot, name, None)
        self.assertIs(self.robot.state, RobotState.IDLE)
        self.assertEqual(self.robot.dispatch_preference(), 0)

    def test_invalid_construction(self):
        for capacity, battery in ((0, 0), (True, 0), (5, True), (5, -1), (5, 6)):
            with self.subTest(capacity=capacity, battery=battery), self.assertRaises(ValueError):
                RobotDouble("R1", self.start, capacity=capacity, battery=battery)
        with self.assertRaises(ValueError):
            RobotDouble(" ", self.start, capacity=5, battery=0)
        with self.assertRaises(TypeError):
            RobotDouble("R1", self.start.location, capacity=5, battery=0)

    def test_move_commits_pose_and_energy_and_preserves_snapshot(self):
        before = self.robot.position
        self.robot.transition(RobotState.WORKING)
        self.robot.commit_move(Location(0, 1), energy_cost=4)
        self.assertEqual(self.robot.position, Position(Location(0, 1), Layer.GROUND))
        self.assertEqual(self.robot.battery, 0)
        self.assertEqual(before, self.start)

    def test_failed_moves_leave_pose_and_energy_unchanged(self):
        with self.assertRaises(ValueError):
            self.robot.commit_move(Location(0, 1), energy_cost=1)
        self.robot.transition(RobotState.WORKING)
        for target, cost in ((Location(1, 1), 1), (Location(0, 0), 1),
                             (Location(0, 1), 5), (Location(0, 1), True)):
            with self.subTest(target=target, cost=cost), self.assertRaises(ValueError):
                self.robot.commit_move(target, energy_cost=cost)
        self.assertEqual(self.robot.position, self.start)
        self.assertEqual(self.robot.battery, 4)

    def test_state_transitions_and_bounded_charge(self):
        with self.assertRaises(ValueError):
            self.robot.transition(RobotState.CHARGING)
        with self.assertRaises(ValueError):
            self.robot.accept_charge(1)
        self.robot.transition(RobotState.NEEDS_DOCK)
        self.robot.transition(RobotState.CHARGING)
        with self.assertRaises(ValueError):
            self.robot.transition(RobotState.IDLE)
        with self.assertRaises(ValueError):
            self.robot.accept_charge(True)
        self.robot.accept_charge(4)
        self.assertEqual(self.robot.battery, 5)
        self.robot.transition(RobotState.IDLE)
        self.robot.transition(RobotState.FAULTED)
        self.robot.transition(RobotState.FAULTED)
        self.assertEqual(self.robot.position, self.start)
        self.robot.transition(RobotState.NEEDS_DOCK)
        self.assertIs(self.robot.state, RobotState.NEEDS_DOCK)

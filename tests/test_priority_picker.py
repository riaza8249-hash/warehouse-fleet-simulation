import json
import tempfile
import unittest
from pathlib import Path

from warehouse_fleet.domain.grid import CellKind, Layer, Location, Position, Warehouse
from warehouse_fleet.domain.orders import Order, OrderKind, OrderQueue, OrderStatus
from warehouse_fleet.domain.robots import (
    DroneScanner, EnergySettings, HeavyForklift, PickerRobot, PriorityPickerRobot, RobotState,
)
from warehouse_fleet.engine.dispatch import Dispatcher
from warehouse_fleet.engine.movement import MoveIntent, MovementCoordinator
from warehouse_fleet.engine.work import OrderWork
from warehouse_fleet.scenario import ScenarioError, load_scenario

ENERGY = EnergySettings(20, 20, 1, 5, 4)
EXAMPLE = Path(__file__).resolve().parents[1] / "scenarios" / "baseline.json"


def picker(robot_class, robot_id, column, energy=ENERGY):
    return robot_class(robot_id, Position(Location(0, column), Layer.GROUND), energy=energy)


class PriorityPickerTests(unittest.TestCase):
    def test_construction_uses_picker_energy_and_validates_ground_layer(self):
        robot = picker(PriorityPickerRobot, "P", 0)
        standard = picker(PickerRobot, "S", 0)
        self.assertEqual((robot.id, robot.layer), ("P", Layer.GROUND))
        self.assertEqual((robot.energy, robot.battery, robot.capacity),
                         (standard.energy, standard.battery, standard.capacity))
        with self.assertRaisesRegex(ValueError, "ground layer"):
            PriorityPickerRobot("P", Position(Location(0, 0), Layer.AIR), energy=ENERGY)
        with self.assertRaisesRegex(ValueError, "nonblank"):
            picker(PriorityPickerRobot, " ", 0)

    def test_inherited_work_and_terrain_capabilities(self):
        robot = picker(PriorityPickerRobot, "P", 0)
        self.assertTrue(robot.can_service("parcel", "small"))
        self.assertFalse(robot.can_service("parcel", "large"))
        self.assertFalse(robot.can_service("parcel", None))
        self.assertFalse(robot.can_service("scan", None))
        self.assertEqual({kind for kind in CellKind if robot.can_enter(kind)},
                         {CellKind.FLOOR, CellKind.NARROW_AISLE, CellKind.DOCK})

    def test_coordinator_approves_narrow_aisle_step_at_standard_cost(self):
        warehouse = Warehouse([[CellKind.FLOOR, CellKind.NARROW_AISLE, CellKind.DOCK]])
        robot = picker(PriorityPickerRobot, "P", 0)
        robot.transition(RobotState.WORKING)
        coordinator = MovementCoordinator(warehouse)
        coordinator.begin_tick(1, [robot])
        intent = MoveIntent(robot.id, robot.layer, robot.location, Location(0, 1))
        self.assertTrue(coordinator.request([intent])[0].approved)
        self.assertEqual(coordinator.commit_batch(), (intent,))
        self.assertEqual((robot.location, robot.battery), (Location(0, 1), 19))

    def test_preference_breaks_equal_distance_before_id(self):
        standard = picker(PickerRobot, "A", 0)
        priority = picker(PriorityPickerRobot, "Z", 2)
        for fleet in ((standard, priority), (priority, standard)):
            with self.subTest(fleet=[robot.id for robot in fleet]):
                self.assertEqual(self.proposal(fleet).robot_id, "Z")

    def test_shorter_route_wins_over_priority(self):
        standard = picker(PickerRobot, "Z", 1)
        priority = picker(PriorityPickerRobot, "A", 2)
        proposal = self.proposal([priority, standard])
        self.assertEqual((proposal.robot_id, proposal.route), ("Z", (Location(0, 1),)))

    def test_equal_preference_falls_back_to_stable_id(self):
        a = picker(PriorityPickerRobot, "A", 2)
        z = picker(PriorityPickerRobot, "Z", 0)
        for fleet in ((a, z), (z, a)):
            with self.subTest(fleet=[robot.id for robot in fleet]):
                self.assertEqual(self.proposal(fleet).robot_id, "A")

    def test_preference_does_not_override_work_or_energy_eligibility(self):
        priority = picker(PriorityPickerRobot, "A", 1)
        forklift = picker(HeavyForklift, "Z", 2)
        self.assertEqual(self.proposal([priority, forklift], load="large").robot_id, "Z")

        low = picker(PriorityPickerRobot, "A", 0, EnergySettings(20, 5, 1, 5, 4))
        standard = picker(PickerRobot, "Z", 2)
        self.assertEqual(self.proposal([low, standard]).robot_id, "Z")

        priority.transition(RobotState.WORKING)
        self.assertEqual(self.proposal([priority, standard]).robot_id, "Z")

    def test_scenario_start_validation_and_four_type_regression(self):
        data = json.loads(EXAMPLE.read_text(encoding="utf-8"))
        priority_spec = dict(data["robots"][0], id="P2", type="priority_picker", start=[0, 2])
        data["robots"].append(priority_spec)
        data["orders"].append({
            "id": "O4", "kind": "parcel", "source": [0, 2], "destination": [1, 2], "load": "small",
        })
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "four_robots.json"
            priority_spec["start"] = [2, 0]
            path.write_text(json.dumps(data), encoding="utf-8")
            with self.assertRaisesRegex(ScenarioError, r"robots\[3\]\.start.*cannot start on blocked"):
                load_scenario(path)
            priority_spec["start"] = [0, 2]
            path.write_text(json.dumps(data), encoding="utf-8")
            scenario = load_scenario(path)

        fleet = scenario.to_fleet()
        self.assertEqual(tuple(type(robot) for robot in fleet),
                         (PickerRobot, HeavyForklift, DroneScanner, PriorityPickerRobot))
        queue = OrderQueue(scenario.to_warehouse(), scenario.to_orders())
        work = OrderWork(queue, fleet, faults=scenario.faults, seed=0)
        for tick in range(1, scenario.max_ticks + 1):
            work.step(tick)
            if all(queue.record(spec.id).status is OrderStatus.COMPLETED for spec in scenario.orders):
                break
        records = [queue.record(spec.id) for spec in scenario.orders]
        self.assertEqual([record.status for record in records], [OrderStatus.COMPLETED] * 4)
        self.assertEqual([record.assignee_id for record in records], ["P1", "F1", "D1", "P2"])

    @staticmethod
    def proposal(fleet, *, load="small"):
        warehouse = Warehouse([[CellKind.FLOOR] * 3 + [CellKind.DOCK]])
        order = Order("O", OrderKind.PARCEL, Location(0, 1), Location(0, 1), load)
        proposal, = Dispatcher().propose_assignments(OrderQueue(warehouse, [order]), fleet)
        return proposal

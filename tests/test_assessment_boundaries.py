import io
import unittest
from pathlib import Path
from unittest.mock import patch

from warehouse_fleet.cli import main
from warehouse_fleet.domain.grid import CellKind, Layer, Location, Position, Warehouse
from warehouse_fleet.domain.robots import EnergySettings, PickerRobot, RobotState
from warehouse_fleet.engine.charging import ChargingManager
from warehouse_fleet.engine.movement import MoveIntent, MovementCoordinator
from warehouse_fleet.engine.simulation import Simulation
from warehouse_fleet.scenario import load_scenario

BASELINE = Path(__file__).resolve().parents[1] / "scenarios" / "baseline.json"


class AssessmentBoundaryTests(unittest.TestCase):
    def test_command_handler_writes_binary_log_and_reports_loader_error(self):
        with patch("sys.stdout", io.TextIOWrapper(io.BytesIO(), encoding="ascii")) as output:
            self.assertEqual(main(["--scenario", str(BASELINE), "--seed", "42"]), 0)
            self.assertIn(b'"delivered_orders":2', output.buffer.getvalue())
        with patch("sys.stderr", io.StringIO()) as errors, self.assertRaises(SystemExit) as failure:
            main(["--scenario", str(BASELINE.with_name("absent.json")), "--seed", "42"])
        self.assertEqual(failure.exception.code, 2)
        self.assertIn("absent.json", errors.getvalue())

    def test_summary_requires_termination(self):
        simulation = Simulation(load_scenario(BASELINE), seed=42)
        with self.assertRaisesRegex(RuntimeError, "finished run"):
            simulation.summary()
        simulation.run()
        self.assertEqual(simulation.summary().delivered_orders, 2)

    def test_dock_claim_is_idempotent_and_required_before_charging(self):
        dock = Location(0, 0)
        warehouse = Warehouse([[CellKind.DOCK]])
        robot = PickerRobot("P", Position(dock, Layer.GROUND), energy=EnergySettings(8, 0, 1, 1, 4))
        manager = ChargingManager(warehouse)
        self.assertIsNone(manager.route_to_claim(robot))
        with self.assertRaisesRegex(ValueError, "claimed dock"):
            manager.apply_charge(robot)
        self.assertFalse(manager.can_escape(robot, dock, -1))
        self.assertEqual(manager.request_dock(robot, [robot]), dock)
        self.assertEqual(manager.request_dock(robot, [robot]), dock)
        robot.transition(RobotState.CHARGING)
        with self.assertRaisesRegex(ValueError, "needs charging"):
            manager.request_dock(robot, [robot])
        self.assertFalse(manager.apply_charge(robot))
        self.assertTrue(manager.apply_charge(robot))

    def test_coordinator_rejects_duplicate_dock_claims_and_overlapping_ticks(self):
        left, right = Location(0, 0), Location(0, 2)
        warehouse = Warehouse([[CellKind.DOCK, CellKind.FLOOR, CellKind.DOCK]])
        robot = PickerRobot("P", Position(Location(0, 1), Layer.GROUND), capacity=6, battery=5)
        coordinator = MovementCoordinator(warehouse)
        with self.assertRaisesRegex(ValueError, "more than one dock claim"):
            coordinator.begin_tick(1, [robot], dock_claims={left: "P", right: "P"})
        coordinator.begin_tick(1, [robot])
        with self.assertRaisesRegex(RuntimeError, "active movement tick"):
            coordinator.begin_tick(2, [robot])
        self.assertEqual(coordinator.commit_batch(), ())
        coordinator.begin_tick(2, [robot])
        self.assertEqual(coordinator.commit_batch(), ())

    def test_exhausted_robot_holds_its_cell_without_debit(self):
        start, target = Location(0, 0), Location(0, 1)
        warehouse = Warehouse([[CellKind.FLOOR, CellKind.FLOOR, CellKind.DOCK]])
        robot = PickerRobot("P", Position(start, Layer.GROUND),
                            energy=EnergySettings(8, 0, 1, 0, 4))
        robot.transition(RobotState.WORKING)
        coordinator = MovementCoordinator(warehouse)
        coordinator.begin_tick(1, [robot])
        decision, = coordinator.request([MoveIntent("P", Layer.GROUND, start, target)])
        self.assertFalse(decision.approved)
        self.assertEqual(coordinator.commit_batch(), ())
        self.assertEqual((robot.location, robot.battery), (start, 0))

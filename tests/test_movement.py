import unittest
from dataclasses import FrozenInstanceError, replace

from warehouse_fleet.domain.grid import CellKind, Layer, Location, Position, Warehouse
from warehouse_fleet.domain.robots import DroneScanner, HeavyForklift, PickerRobot, Robot, RobotState
from warehouse_fleet.engine.movement import MoveIntent, MovementCoordinator
from warehouse_fleet.engine.navigation import iterative_route


def working_robot(robot_class: type[Robot], robot_id: str, row: int, column: int) -> Robot:
    layer = Layer.AIR if robot_class is DroneScanner else Layer.GROUND
    robot = robot_class(robot_id, Position(Location(row, column), layer), capacity=5, battery=5)
    robot.transition(RobotState.WORKING)
    return robot


def move(robot: Robot, row: int, column: int, *, priority: int = 0) -> MoveIntent:
    return MoveIntent(robot.id, robot.layer, robot.location, Location(row, column), priority)


class MovementTests(unittest.TestCase):
    def test_reservation_and_approved_alternate_are_deterministic(self):
        warehouse = Warehouse([
            [CellKind.FLOOR, CellKind.NARROW_AISLE, CellKind.FLOOR],
            [CellKind.FLOOR, CellKind.FLOOR, CellKind.FLOOR],
        ])
        results = []
        for reverse in (False, True):
            a, b = working_robot(PickerRobot, "A", 0, 0), working_robot(PickerRobot, "B", 0, 2)
            coordinator = MovementCoordinator(warehouse)
            fleet = (a, b)[::-1] if reverse else (a, b)
            coordinator.begin_tick(1, fleet)
            primary = (move(a, 0, 1), move(b, 0, 1))
            decisions = coordinator.request(primary[::-1] if reverse else primary)
            self.assertTrue(decisions[0].approved)
            self.assertEqual(decisions[1].reason, "destination reserved")
            self.assertEqual(decisions[1].blocker_id, "A")
            self.assertEqual((a.battery, b.battery), (5, 5))
            self.assertEqual((a.location, b.location), (primary[0].source, primary[1].source))
            route = iterative_route(warehouse, b, b.location, Location(1, 0),
                                    excluded={primary[1].target})
            self.assertEqual(route, (Location(0, 2), Location(1, 2), Location(1, 1), Location(1, 0)))
            alternate = replace(primary[1], target=route[1])
            self.assertTrue(coordinator.request([alternate])[0].approved)
            results.append(coordinator.commit_batch())
            self.assertEqual((a.battery, b.battery), (4, 4))
            self.assertEqual((a.location, b.location), (Location(0, 1), Location(1, 2)))
        self.assertEqual(results[0], results[1])

    def test_swap_and_following_refused_by_start_snapshot(self):
        warehouse = Warehouse([[CellKind.FLOOR] * 3])
        a, b = working_robot(PickerRobot, "A", 0, 0), working_robot(PickerRobot, "B", 0, 1)
        coordinator = MovementCoordinator(warehouse)
        coordinator.begin_tick(0, (a, b))
        decisions = coordinator.request([move(a, 0, 1), move(b, 0, 0)])
        self.assertEqual([decision.reason for decision in decisions], ["occupied at start of tick"] * 2)
        self.assertEqual([decision.blocker_id for decision in decisions], ["B", "A"])
        self.assertEqual(coordinator.commit_batch(), ())

        coordinator.begin_tick(1, (a, b))
        decisions = coordinator.request([move(a, 0, 1), move(b, 0, 2, priority=-1)])
        self.assertTrue(decisions[0].approved)
        self.assertEqual(decisions[1].blocker_id, "B")
        coordinator.commit_batch()
        self.assertEqual((a.location, b.location), (Location(0, 0), Location(0, 2)))

        coordinator.begin_tick(2, (a, b))
        self.assertTrue(coordinator.request([move(a, 0, 1)])[0].approved)
        coordinator.commit_batch()
        self.assertEqual(a.location, Location(0, 1))

    def test_separate_layers_can_reserve_the_same_floor_coordinate(self):
        warehouse = Warehouse([[CellKind.FLOOR, CellKind.FLOOR]])
        a = working_robot(PickerRobot, "A", 0, 0)
        d = working_robot(DroneScanner, "D", 0, 0)
        coordinator = MovementCoordinator(warehouse)
        coordinator.begin_tick(0, (a, d))
        self.assertTrue(all(decision.approved for decision in coordinator.request([
            move(d, 0, 1), move(a, 0, 1),
        ])))
        coordinator.commit_batch()
        self.assertEqual(a.location, d.location)
        self.assertIsNot(a.layer, d.layer)

    def test_dock_entry_requires_claim_and_other_layer_to_be_clear(self):
        dock = Location(0, 1)
        warehouse = Warehouse([[CellKind.FLOOR, CellKind.DOCK, CellKind.FLOOR]])
        a = working_robot(PickerRobot, "A", 0, 0)
        d = working_robot(DroneScanner, "D", 0, 1)
        coordinator = MovementCoordinator(warehouse)
        coordinator.begin_tick(0, (a, d), dock_claims={dock: "A"})
        decisions = coordinator.request([move(a, 0, 1), move(d, 0, 2)])
        self.assertEqual(decisions[0].blocker_id, "D")
        self.assertTrue(decisions[1].approved)
        coordinator.commit_batch()
        coordinator.begin_tick(1, (a, d))
        self.assertEqual(coordinator.request([move(a, 0, 1)])[0].reason, "dock claim required")
        coordinator.commit_batch()
        claims = {dock: "A"}
        coordinator.begin_tick(2, (a, d), dock_claims=claims)
        claims.clear()
        self.assertTrue(coordinator.request([move(a, 0, 1)])[0].approved)
        coordinator.commit_batch()
        self.assertEqual(a.location, dock)

    def test_invalid_moves_do_not_reserve_or_change_robot(self):
        warehouse = Warehouse([[CellKind.FLOOR, CellKind.NARROW_AISLE, CellKind.FLOOR]])
        f = working_robot(HeavyForklift, "F", 0, 0)
        coordinator = MovementCoordinator(warehouse)
        cases = (
            (move(f, 0, 1), "terrain"),
            (move(f, 0, 2), "orthogonal step"),
            (move(f, 1, 0), "terrain"),
            (replace(move(f, 0, 1), energy_cost=6), "available battery"),
            (replace(move(f, 0, 1), layer=Layer.AIR), "starting pose"),
            (replace(move(f, 0, 1), source=Location(0, 2)), "starting pose"),
            (replace(move(f, 0, 1), robot_id="missing"), "unknown robot"),
        )
        for tick, (intent, reason) in enumerate(cases):
            with self.subTest(intent=intent):
                coordinator.begin_tick(tick, [f])
                self.assertIn(reason, coordinator.request([intent])[0].reason)
                self.assertEqual(coordinator.commit_batch(), ())
                self.assertEqual((f.location, f.battery), (Location(0, 0), 5))

    def test_tick_and_retry_limits_and_intent_immutability(self):
        warehouse = Warehouse([[CellKind.FLOOR] * 3])
        a = working_robot(PickerRobot, "A", 0, 0)
        coordinator = MovementCoordinator(warehouse)
        intent = move(a, 0, 1)
        with self.assertRaises(FrozenInstanceError):
            intent.priority = 10
        with self.assertRaises(ValueError):
            replace(intent, energy_cost=True)
        coordinator.begin_tick(0, [a])
        with self.assertRaises(ValueError):
            coordinator.request([intent, intent])
        self.assertTrue(coordinator.request([intent])[0].approved)
        with self.assertRaises(ValueError):
            coordinator.request([move(a, 0, 2)])
        coordinator.request([])
        with self.assertRaises(RuntimeError):
            coordinator.request([])
        coordinator.commit_batch()
        with self.assertRaises(RuntimeError):
            coordinator.commit_batch()
        with self.assertRaises(ValueError):
            coordinator.begin_tick(0, [a])

    def test_preflight_rejects_stale_state_before_any_commit(self):
        warehouse = Warehouse([[CellKind.FLOOR] * 4])
        a, b = working_robot(PickerRobot, "A", 0, 0), working_robot(PickerRobot, "B", 0, 3)
        coordinator = MovementCoordinator(warehouse)
        coordinator.begin_tick(0, (a, b))
        self.assertTrue(all(decision.approved for decision in coordinator.request([
            move(a, 0, 1), move(b, 0, 2),
        ])))
        b.transition(RobotState.FAULTED)
        with self.assertRaisesRegex(ValueError, "faulted"):
            coordinator.commit_batch()
        self.assertEqual((a.location, a.battery), (Location(0, 0), 5))
        coordinator.begin_tick(1, (a, b))
        self.assertEqual(coordinator.commit_batch(), ())

    def test_invalid_initial_fleet(self):
        warehouse = Warehouse([[CellKind.FLOOR, CellKind.DOCK]])
        a = working_robot(PickerRobot, "A", 0, 0)
        b = working_robot(PickerRobot, "B", 0, 0)
        coordinator = MovementCoordinator(warehouse)
        with self.assertRaisesRegex(ValueError, "conflicting starting position"):
            coordinator.begin_tick(0, (a, b))
        with self.assertRaisesRegex(ValueError, "duplicate robot ID"):
            coordinator.begin_tick(0, (a, a))
        with self.assertRaisesRegex(ValueError, "dock claims"):
            coordinator.begin_tick(0, (a,), dock_claims={Location(0, 0): "A"})
        coordinator.begin_tick(0, (a,))
        self.assertEqual(coordinator.commit_batch(), ())

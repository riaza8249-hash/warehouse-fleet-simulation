import unittest

from warehouse_fleet.domain.grid import CellKind, Layer, Location, Position, Warehouse
from warehouse_fleet.domain.orders import Order, OrderKind, OrderQueue, OrderStatus
from warehouse_fleet.domain.robots import (
    DroneScanner,
    EnergySettings,
    HeavyForklift,
    PickerRobot,
    RobotState,
)
from warehouse_fleet.engine.charging import ChargingManager
from warehouse_fleet.engine.movement import MoveIntent, MovementCoordinator
from warehouse_fleet.engine.work import OrderWork

FLOOR = CellKind.FLOOR
DOCK = CellKind.DOCK


def configured(robot_class, robot_id, row, column, *, start, move_cost=1):
    return robot_class(
        robot_id, Position(Location(row, column), robot_class.START_LAYER),
        energy=EnergySettings(20, start, move_cost, 5, 4),
    )


def blocker(row, column):
    return HeavyForklift(
        "blocker", Position(Location(row, column), Layer.GROUND), capacity=20, battery=20,
    )


def order(source, destination):
    return Order("O", OrderKind.PARCEL, Location(*source), Location(*destination), "small")


class ChargingTests(unittest.TestCase):
    def test_configured_cost_is_debited_once_and_never_for_denied_move(self):
        warehouse = Warehouse([[FLOOR, FLOOR, DOCK]])
        robot = configured(PickerRobot, "P", 0, 0, start=20, move_cost=2)
        robot.transition(RobotState.WORKING)
        coordinator = MovementCoordinator(warehouse)
        intent = MoveIntent("P", Layer.GROUND, Location(0, 0), Location(0, 1), energy_cost=2)
        coordinator.begin_tick(1, [robot, blocker(0, 1)])
        self.assertFalse(coordinator.request([intent])[0].approved)
        self.assertEqual(coordinator.commit_batch(), ())
        self.assertEqual(robot.battery, 20)
        coordinator.begin_tick(2, [robot])
        cheap = MoveIntent("P", Layer.GROUND, intent.source, intent.target)
        self.assertIn("energy settings", coordinator.request([cheap])[0].reason)
        self.assertEqual(coordinator.commit_batch(), ())
        coordinator.begin_tick(3, [robot])
        self.assertTrue(coordinator.request([intent])[0].approved)
        self.assertEqual(robot.battery, 20)
        self.assertEqual(coordinator.commit_batch(), (intent,))
        self.assertEqual(robot.battery, 18)

    def test_dock_selection_uses_terrain_distance_coordinate_and_occupancy(self):
        warehouse = Warehouse([[DOCK, CellKind.NARROW_AISLE, FLOOR, FLOOR, DOCK]])
        p = configured(PickerRobot, "P", 0, 2, start=4)
        f = configured(HeavyForklift, "F", 0, 2, start=4)
        manager = ChargingManager(warehouse)
        self.assertEqual(manager.request_dock(p, [p]), Location(0, 0))
        manager.release_claim(p.id)
        self.assertEqual(manager.request_dock(f, [f]), Location(0, 4))
        manager.release_claim(f.id)
        self.assertEqual(manager.request_dock(p, [p, blocker(0, 0)]), Location(0, 4))
        asymmetric = ChargingManager(Warehouse([[DOCK, FLOOR, FLOOR, FLOOR, FLOOR, DOCK]]))
        p = configured(PickerRobot, "P", 0, 3, start=4)
        self.assertEqual(asymmetric.request_dock(p, [p]), Location(0, 5))

    def test_cross_layer_claim_is_exclusive_and_persists_across_waits(self):
        warehouse = Warehouse([[FLOOR, FLOOR, DOCK]])
        ground = configured(PickerRobot, "A", 0, 0, start=4)
        air = configured(DroneScanner, "B", 0, 0, start=4)
        work = OrderWork(OrderQueue(warehouse, []), [air, blocker(0, 1), ground])
        self.assertEqual(work.step(1).moves, ())
        snapshot = work.dock_claims
        self.assertEqual(snapshot, {Location(0, 2): "A"})
        with self.assertRaises(TypeError):
            snapshot[Location(0, 2)] = "B"
        self.assertEqual(ground.state, RobotState.TO_CHARGE)
        self.assertEqual(air.state, RobotState.NEEDS_DOCK)
        self.assertEqual(work.step(2).moves, ())
        self.assertEqual(work.dock_claims, snapshot)
        self.assertEqual((ground.battery, air.battery), (4, 4))

    def test_insufficient_dock_energy_and_unclaimed_travel(self):
        warehouse = Warehouse([[FLOOR, FLOOR, DOCK]])
        robot = configured(PickerRobot, "P", 0, 0, start=1)
        work = OrderWork(OrderQueue(warehouse, []), [robot])
        self.assertEqual(work.step(1).moves, ())
        self.assertEqual(work.dock_claims, {})
        self.assertEqual((robot.state, robot.battery), (RobotState.NEEDS_DOCK, 1))

        traveller = configured(PickerRobot, "T", 0, 0, start=4)
        traveller.transition(RobotState.TO_CHARGE)
        coordinator = MovementCoordinator(warehouse)
        coordinator.begin_tick(1, [traveller])
        intent = MoveIntent("T", Layer.GROUND, Location(0, 0), Location(0, 1))
        self.assertIn("claim required", coordinator.request([intent])[0].reason)
        self.assertEqual(coordinator.commit_batch(), ())
        self.assertEqual(traveller.battery, 4)

    def test_dock_travel_accepts_safe_detour_and_releases_unaffordable_detour(self):
        warehouse = Warehouse([[FLOOR] * 3, [FLOOR, FLOOR, DOCK]])
        for initial in (3, 4):
            with self.subTest(initial=initial):
                robot = configured(PickerRobot, "P", 1, 0, start=initial)
                work = OrderWork(OrderQueue(warehouse, []), [robot, blocker(1, 1)])
                first = work.step(1)
                if initial == 3:
                    self.assertEqual((first.moves, work.dock_claims), ((), {}))
                    self.assertEqual((robot.state, robot.battery), (RobotState.NEEDS_DOCK, 3))
                else:
                    self.assertEqual(first.moves[0].target, Location(0, 0))
                    self.assertEqual(work.dock_claims, {Location(1, 2): "P"})
                    for tick in range(2, 5):
                        work.step(tick)
                    self.assertEqual(robot.location, Location(1, 2))
                    self.assertEqual((robot.state, robot.battery), (RobotState.CHARGING, 0))
                    work.step(5)
                    self.assertEqual(robot.battery, 4)

    def test_charging_at_initial_dock_and_available_on_following_tick(self):
        warehouse = Warehouse([[DOCK, FLOOR]])
        robot = configured(PickerRobot, "P", 0, 0, start=4)
        queue = OrderQueue(warehouse, [order((0, 1), (0, 1))])
        work = OrderWork(queue, [robot])
        self.assertEqual(work.step(1).assignments, ())
        self.assertEqual((robot.state, robot.battery), (RobotState.CHARGING, 4))
        self.assertEqual(work.dock_claims, {Location(0, 0): "P"})
        for tick, battery in ((2, 8), (3, 12), (4, 16), (5, 20)):
            self.assertEqual(work.step(tick).assignments, ())
            self.assertEqual(robot.battery, battery)
        self.assertEqual(robot.state, RobotState.IDLE)
        self.assertEqual(work.dock_claims, {})
        self.assertEqual(work.step(6).assignments[0].robot_id, "P")
        self.assertEqual(queue.record("O").status, OrderStatus.IN_PROGRESS)
        self.assertEqual(work.step(7).services[0].status, OrderStatus.COMPLETED)

    def test_drone_charges_on_shared_dock_and_caps_at_capacity(self):
        warehouse = Warehouse([[DOCK]])
        drone = configured(DroneScanner, "D", 0, 0, start=3)
        work = OrderWork(OrderQueue(warehouse, []), [drone])
        for tick, energy in enumerate((3, 7, 11, 15, 19, 20), start=1):
            work.step(tick)
            self.assertEqual(drone.battery, energy)
        self.assertEqual(drone.state, RobotState.IDLE)
        self.assertEqual(work.dock_claims, {})

    def test_threshold_equality_allows_final_delivery(self):
        warehouse = Warehouse([[DOCK, FLOOR, FLOOR]])
        robot = configured(PickerRobot, "P", 0, 1, start=6)
        queue = OrderQueue(warehouse, [order((0, 1), (0, 2))])
        work = OrderWork(queue, [robot])
        self.assertEqual(work.step(1).services[0].status, OrderStatus.IN_PROGRESS)
        self.assertEqual(work.step(2).services[0].status, OrderStatus.COMPLETED)
        self.assertEqual((robot.state, robot.battery), (RobotState.IDLE, 5))
        equal_start = configured(PickerRobot, "E", 0, 1, start=5)
        self.assertEqual(equal_start.state, RobotState.IDLE)

    def test_dispatch_preventively_charges_only_if_full_battery_can_make_work_safe(self):
        for has_dock in (False, True):
            with self.subTest(has_dock=has_dock):
                warehouse = Warehouse([[DOCK if has_dock else FLOOR, FLOOR, FLOOR]])
                robot = configured(PickerRobot, "P", 0, 1, start=5)
                queue = OrderQueue(warehouse, [order((0, 1), (0, 2))])
                work = OrderWork(queue, [robot])
                self.assertEqual(work.step(1).assignments, ())
                self.assertEqual(queue.record("O").status, OrderStatus.PENDING)
                self.assertEqual(robot.state, RobotState.NEEDS_DOCK if has_dock else RobotState.IDLE)
                self.assertEqual(robot.battery, 5)
                if has_dock:
                    self.assertEqual(work.step(2).moves[0].target, Location(0, 0))

    def test_detour_crossing_threshold_releases_before_final_service(self):
        warehouse = Warehouse([[FLOOR] * 3, [FLOOR] * 3, [FLOOR, FLOOR, DOCK]])
        robot = configured(PickerRobot, "P", 1, 0, start=8)
        queue = OrderQueue(warehouse, [order((1, 0), (1, 2))])
        work = OrderWork(queue, [robot, blocker(1, 1)])
        original = work.step(1)
        self.assertEqual(original.services[0].status, OrderStatus.IN_PROGRESS)
        for tick in (2, 3, 4):
            self.assertEqual(len(work.step(tick).moves), 1)
        final_step = work.step(5)
        self.assertEqual(final_step.moves[0].target, Location(1, 2))
        self.assertEqual(final_step.services, ())
        self.assertEqual((robot.state, robot.battery), (RobotState.NEEDS_DOCK, 4))
        pending, = queue.pending_snapshot()
        self.assertEqual((pending.order.id, pending.cargo_location), ("O", Location(1, 2)))
        self.assertIsNone(pending.assignee_id)
        self.assertEqual(work.step(6).moves[0].target, Location(2, 2))
        self.assertEqual(len(queue.pending_snapshot()), 1)
        for tick in range(7, 12):
            self.assertEqual(work.step(tick).assignments, ())
        reassigned = work.step(12)
        self.assertNotEqual(reassigned.assignments[0], original.assignments[0])
        self.assertEqual(reassigned.services[0].status, OrderStatus.IN_PROGRESS)
        self.assertEqual(work.step(13).services[0].status, OrderStatus.COMPLETED)
        self.assertEqual(work.step(14).services, ())
        self.assertEqual(queue.pending_snapshot(), ())

    def test_unsafe_work_detour_interrupts_before_moving(self):
        warehouse = Warehouse([[FLOOR] * 7, [FLOOR] * 6 + [DOCK]])
        robot = configured(PickerRobot, "P", 1, 0, start=7)
        queue = OrderQueue(warehouse, [order((1, 0), (1, 2))])
        work = OrderWork(queue, [robot, blocker(1, 1)])
        self.assertEqual(work.step(1).services[0].status, OrderStatus.IN_PROGRESS)
        interrupted = work.step(2)
        self.assertEqual((interrupted.moves, interrupted.services), ((), ()))
        self.assertEqual((robot.state, robot.battery), (RobotState.NEEDS_DOCK, 7))
        pending, = queue.pending_snapshot()
        self.assertEqual(pending.cargo_location, Location(1, 0))
        self.assertEqual(work.dock_claims, {})

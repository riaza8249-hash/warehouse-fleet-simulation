import unittest

from warehouse_fleet.domain.grid import CellKind, Layer, Location, Position, Warehouse
from warehouse_fleet.domain.orders import Order, OrderKind, OrderQueue, OrderStatus
from warehouse_fleet.domain.robots import EnergySettings, PickerRobot, RobotState
from warehouse_fleet.engine.faults import FaultEvent, FaultSettings
from warehouse_fleet.engine.work import OrderWork

FLOOR = CellKind.FLOOR
DOCK = CellKind.DOCK


def picker(robot_id, row, column):
    return PickerRobot(robot_id, Position(Location(row, column), Layer.GROUND),
                       capacity=20, battery=20)


def parcel(source, destination):
    return Order("O", OrderKind.PARCEL, Location(*source), Location(*destination), "small")


class FaultTests(unittest.TestCase):
    def test_probability_boundaries_and_two_tick_repair(self):
        warehouse = Warehouse([[FLOOR, FLOOR]])
        for probability in (0, 1):
            with self.subTest(probability=probability):
                a, b = picker("A", 0, 0), picker("B", 0, 1)
                work = OrderWork(OrderQueue(warehouse, []), [b, a],
                                 faults=FaultSettings(probability, 2), seed=1)
                first, second, third = (work.step(tick) for tick in (1, 2, 3))
                self.assertEqual(second.faults, ())
                self.assertEqual(second.repaired, ())
                if probability == 0:
                    self.assertEqual((first.faults, third.faults, third.repaired), ((), (), ()))
                else:
                    self.assertEqual(first.faults, (FaultEvent("A", 3), FaultEvent("B", 3)))
                    self.assertEqual(third.repaired, ("A", "B"))
                    self.assertEqual(third.faults, (FaultEvent("A", 5), FaultEvent("B", 5)))
                expected = RobotState.FAULTED if probability == 1 else RobotState.IDLE
                self.assertIs(a.state, expected)
                self.assertIs(b.state, expected)
                self.assertEqual((a.location, b.location), (Location(0, 0), Location(0, 1)))
                self.assertEqual((a.battery, b.battery), (20, 20))

    def test_same_seed_and_stable_id_draw_order(self):
        warehouse = Warehouse([[FLOOR, FLOOR]])

        def trace(seed, reverse=False):
            fleet = (picker("A", 0, 0), picker("B", 0, 1))
            work = OrderWork(OrderQueue(warehouse, []), reversed(fleet) if reverse else fleet,
                             faults=FaultSettings(0.5, 2), seed=seed)
            return tuple(work.step(tick) for tick in range(1, 5))

        first = trace(1)
        self.assertEqual(first, trace(1))
        self.assertEqual(first, trace(1, reverse=True))
        self.assertEqual(first[0].faults, (FaultEvent("A", 3),))
        self.assertEqual(first[1].faults, ())
        self.assertEqual(first[2].repaired, ("A",))
        self.assertEqual(first[2].faults, (FaultEvent("A", 5), FaultEvent("B", 5)))
        self.assertEqual(first[3].faults, ())
        self.assertNotEqual(first, trace(2))

    def test_fault_before_pickup_reassigns_to_other_robot_in_same_tick(self):
        warehouse = Warehouse([[FLOOR] * 3 for _ in range(2)])
        a, b = picker("A", 0, 0), picker("B", 1, 1)
        queue = OrderQueue(warehouse, [parcel((1, 1), (1, 2))])
        old = queue.assign("O", a, tick=0)
        a.transition(RobotState.WORKING)
        work = OrderWork(queue, [b, a], faults=FaultSettings(0.5, 2), seed=1)
        first = work.step(1)
        self.assertEqual(first.faults, (FaultEvent("A", 3),))
        self.assertEqual(first.moves, ())
        self.assertEqual(first.assignments[0].robot_id, "B")
        self.assertEqual(first.services[0].status, OrderStatus.IN_PROGRESS)
        self.assertEqual((a.state, a.location, a.battery), (RobotState.FAULTED, Location(0, 0), 20))
        with self.assertRaisesRegex(ValueError, "stale"):
            queue.release(old, a, tick=1)
        with self.assertRaisesRegex(ValueError, "previous tick"):
            work.step(1)
        second = work.step(2)
        self.assertEqual(second.services[0].status, OrderStatus.COMPLETED)
        self.assertEqual(queue.record("O").assignee_id, "B")
        self.assertEqual(queue.pending_snapshot(), ())

    def test_fault_while_carrying_drops_at_committed_pose_and_repairs_in_place(self):
        warehouse = Warehouse([[FLOOR] * 4])
        robot = picker("P", 0, 0)
        queue = OrderQueue(warehouse, [parcel((0, 0), (0, 3))])
        work = OrderWork(queue, [robot], faults=FaultSettings(0.5, 2), seed=53)
        original, = work.step(1).assignments
        self.assertEqual(work.step(2).moves[0].target, Location(0, 1))
        third = work.step(3)
        self.assertEqual(third.faults, (FaultEvent("P", 5),))
        self.assertEqual((third.moves, third.services), ((), ()))
        dropped, = queue.pending_snapshot()
        self.assertEqual(dropped.cargo_location, Location(0, 1))
        self.assertIsNone(dropped.assignee_id)
        self.assertFalse(queue.release(original, robot, tick=3))

        fourth = work.step(4)
        self.assertEqual((fourth.faults, fourth.repaired, fourth.assignments, fourth.moves),
                         ((), (), (), ()))
        self.assertEqual((robot.state, robot.location, robot.battery),
                         (RobotState.FAULTED, Location(0, 1), 19))
        with self.assertRaisesRegex(ValueError, "unavailable"):
            queue.assign("O", robot, tick=4)
        with self.assertRaisesRegex(ValueError, "faulted"):
            robot.validate_move(Location(0, 2), energy_cost=1)
        self.assertEqual(queue.pending_snapshot(), (dropped,))

        fifth = work.step(5)
        self.assertEqual(fifth.repaired, ("P",))
        reassigned, = fifth.assignments
        self.assertNotEqual(original, reassigned)
        self.assertEqual(fifth.services[0].status, OrderStatus.IN_PROGRESS)
        self.assertEqual((fifth.moves, robot.location, robot.battery), ((), Location(0, 1), 19))
        with self.assertRaisesRegex(ValueError, "stale"):
            queue.complete(original, robot, tick=5)
        work.step(6)
        self.assertEqual(work.step(7).services[0].status, OrderStatus.COMPLETED)
        self.assertEqual(queue.pending_snapshot(), ())

    def test_faulted_robot_still_blocks_same_layer_movement(self):
        warehouse = Warehouse([[FLOOR] * 3])
        a, b = picker("A", 0, 1), picker("B", 0, 0)
        queue = OrderQueue(warehouse, [parcel((0, 0), (0, 2))])
        work = OrderWork(queue, [a, b], faults=FaultSettings(0.5, 2), seed=1)
        self.assertEqual(work.step(1).services[0].status, OrderStatus.IN_PROGRESS)
        self.assertEqual(work.step(2).moves, ())
        self.assertEqual((a.state, a.location), (RobotState.FAULTED, Location(0, 1)))
        self.assertEqual((b.location, b.battery), (Location(0, 0), 20))

    def test_fault_before_charge_preserves_dock_occupancy_and_reclaims_after_repair(self):
        warehouse = Warehouse([[DOCK]])
        position = Position(Location(0, 0), Layer.GROUND)
        robot = PickerRobot("P", position, energy=EnergySettings(20, 4, 1, 5, 4))
        work = OrderWork(OrderQueue(warehouse, []), [robot],
                         faults=FaultSettings(0.5, 2), seed=37)
        work.step(1)
        self.assertEqual((robot.state, work.dock_claims), (RobotState.CHARGING, {position.location: "P"}))
        second = work.step(2)
        self.assertEqual(second.faults, (FaultEvent("P", 4),))
        self.assertEqual(work.dock_claims, {})
        self.assertEqual((robot.state, robot.position, robot.battery), (RobotState.FAULTED, position, 4))
        self.assertEqual(work.step(3).repaired, ())
        self.assertEqual((robot.position, robot.battery), (position, 4))
        self.assertEqual(work.step(4).repaired, ("P",))
        self.assertEqual((robot.state, work.dock_claims), (RobotState.CHARGING, {position.location: "P"}))
        self.assertEqual(robot.battery, 4)
        work.step(5)
        self.assertEqual(robot.battery, 8)

    def test_fault_while_travelling_to_dock_releases_claim_and_prevents_step(self):
        warehouse = Warehouse([[FLOOR, FLOOR, FLOOR, DOCK]])
        robot = PickerRobot("P", Position(Location(0, 0), Layer.GROUND),
                            energy=EnergySettings(20, 4, 1, 5, 4))
        work = OrderWork(OrderQueue(warehouse, []), [robot],
                         faults=FaultSettings(0.5, 2), seed=37)
        self.assertEqual(work.step(1).moves[0].target, Location(0, 1))
        self.assertEqual((robot.state, work.dock_claims), (RobotState.TO_CHARGE, {Location(0, 3): "P"}))
        second = work.step(2)
        self.assertEqual(second.faults, (FaultEvent("P", 4),))
        self.assertEqual((second.moves, work.dock_claims), ((), {}))
        self.assertEqual((robot.state, robot.location, robot.battery),
                         (RobotState.FAULTED, Location(0, 1), 3))

    def test_configured_faults_require_explicit_integer_seed(self):
        warehouse = Warehouse([[FLOOR]])
        robot = picker("P", 0, 0)
        queue = OrderQueue(warehouse, [])
        for seed in (None, True, 1.0):
            with self.subTest(seed=seed), self.assertRaisesRegex(ValueError, "seed"):
                OrderWork(queue, [robot], faults=FaultSettings(0, 2), seed=seed)

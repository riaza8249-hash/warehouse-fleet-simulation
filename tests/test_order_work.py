import unittest
from dataclasses import FrozenInstanceError
from pathlib import Path

from warehouse_fleet.domain.grid import CellKind, Layer, Location, Position, Warehouse
from warehouse_fleet.domain.orders import Order, OrderKind, OrderQueue, OrderStatus
from warehouse_fleet.domain.robots import DroneScanner, HeavyForklift, PickerRobot, RobotState
from warehouse_fleet.engine.dispatch import Dispatcher
from warehouse_fleet.engine.movement import MoveIntent, MovementCoordinator
from warehouse_fleet.engine.work import OrderWork
from warehouse_fleet.scenario import load_scenario


def parcel(order_id, source=(0, 0), destination=(0, 1), load="small"):
    return Order(order_id, OrderKind.PARCEL, Location(*source), Location(*destination), load)


def picker(robot_id, row, column, robot_class=PickerRobot):
    return robot_class(robot_id, Position(Location(row, column), Layer.GROUND),
                       capacity=20, battery=20)


class PreferredPicker(PickerRobot):
    def dispatch_preference(self):
        return -1


class DispatcherTests(unittest.TestCase):
    def setUp(self):
        self.dispatcher = Dispatcher()

    def test_fifo_skips_ineligible_work_and_reserves_each_robot_once(self):
        warehouse = Warehouse([[CellKind.FLOOR] * 4])
        queue = OrderQueue(warehouse, [
            parcel("large-first", load="large"), parcel("small-first"), parcel("small-second")
        ])
        robot = picker("P", 0, 0)
        proposal, = self.dispatcher.propose_assignments(queue, [robot])
        self.assertEqual((proposal.order_id, proposal.robot_id), ("small-first", "P"))
        self.assertEqual([record.order.id for record in queue.pending_snapshot()],
                         ["large-first", "small-first", "small-second"])
        queue.assign(proposal.order_id, robot, tick=0)
        self.assertEqual(self.dispatcher.propose_assignments(queue, [robot]), ())
        with self.assertRaisesRegex(ValueError, "unavailable"):
            queue.assign("small-second", robot, tick=0)
        self.assertEqual([record.order.id for record in queue.pending_snapshot()],
                         ["large-first", "small-second"])

    def test_closest_means_shortest_route_and_availability(self):
        floor, wall = CellKind.FLOOR, CellKind.BLOCKED
        warehouse = Warehouse([
            [floor, floor, floor, wall, floor],
            [floor, floor, floor, wall, floor],
            [floor, floor, floor, floor, floor],
        ])
        queue = OrderQueue(warehouse, [parcel("O", (0, 4), (1, 4))])
        near_in_coordinates = picker("A", 0, 2, PreferredPicker)
        near_by_route = picker("B", 2, 3)
        proposal, = self.dispatcher.propose_assignments(queue, [near_in_coordinates, near_by_route])
        self.assertEqual(proposal.robot_id, "B")
        self.assertEqual(len(proposal.route) - 1, 3)
        near_by_route.transition(RobotState.WORKING)
        proposal, = self.dispatcher.propose_assignments(queue, [near_by_route, near_in_coordinates])
        self.assertEqual((proposal.robot_id, len(proposal.route) - 1), ("A", 6))

    def test_equal_route_lengths_use_preference_then_stable_id(self):
        warehouse = Warehouse([[CellKind.FLOOR] * 3])
        queue = OrderQueue(warehouse, [parcel("O", (0, 1), (0, 1))])
        a, b = picker("A", 0, 0), picker("B", 0, 2)
        for fleet in ((a, b), (b, a)):
            proposal, = self.dispatcher.propose_assignments(queue, fleet)
            self.assertEqual(proposal.robot_id, "A")
        preferred_b = picker("B", 0, 2, PreferredPicker)
        proposal, = self.dispatcher.propose_assignments(queue, [a, preferred_b])
        self.assertEqual(proposal.robot_id, "B")

    def test_reachable_pickup_with_unreachable_delivery_stays_pending(self):
        warehouse = Warehouse([[CellKind.FLOOR, CellKind.NARROW_AISLE, CellKind.FLOOR]])
        queue = OrderQueue(warehouse, [parcel("O", (0, 0), (0, 2), load="large")])
        forklift = HeavyForklift("F", Position(Location(0, 0), Layer.GROUND), capacity=20, battery=20)
        drone = DroneScanner("D", Position(Location(0, 0), Layer.AIR), capacity=20, battery=20)
        self.assertEqual(self.dispatcher.propose_assignments(queue, [forklift, drone]), ())
        self.assertEqual(queue.pending_snapshot()[0].status, OrderStatus.PENDING)
        with self.assertRaisesRegex(ValueError, "cannot service"):
            queue.assign("O", drone, tick=0)


class OrderQueueTests(unittest.TestCase):
    def setUp(self):
        self.warehouse = Warehouse([[CellKind.FLOOR] * 4])

    def test_parcel_lifecycle_rejects_wrong_pose_phase_and_duplicate_completion(self):
        queue = OrderQueue(self.warehouse, [parcel("O", (0, 1), (0, 1))])
        robot = picker("P", 0, 0)
        assigned = queue.assign("O", robot, tick=1)
        robot.transition(RobotState.WORKING)
        with self.assertRaisesRegex(ValueError, "custody"):
            queue.complete(assigned, robot, tick=1)
        with self.assertRaisesRegex(ValueError, "legal service positions"):
            queue.pickup(assigned, robot, tick=1)
        coordinator = MovementCoordinator(self.warehouse)
        coordinator.begin_tick(1, [robot])
        coordinator.request([MoveIntent("P", robot.layer, robot.location, Location(0, 1))])
        coordinator.commit_batch()
        picked = queue.pickup(assigned, robot, tick=1)
        self.assertIsNone(picked.cargo_location)
        with self.assertRaises(FrozenInstanceError):
            picked.status = OrderStatus.PENDING
        with self.assertRaisesRegex(ValueError, "already serviced"):
            queue.complete(assigned, robot, tick=1)
        completed = queue.complete(assigned, robot, tick=2)
        self.assertEqual((completed.status, completed.completion_tick, completed.assignee_id),
                         (OrderStatus.COMPLETED, 2, "P"))
        with self.assertRaisesRegex(ValueError, "custody"):
            queue.complete(assigned, robot, tick=3)
        with self.assertRaisesRegex(ValueError, "completed orders"):
            queue.release(assigned, robot, tick=3)
        self.assertEqual(queue.pending_snapshot(), ())
        self.assertIsNone(queue.active_for("P"))

    def test_fifo_release_once_and_stale_generation_for_same_robot(self):
        queue = OrderQueue(self.warehouse, [parcel("first"), parcel("second")])
        robot = picker("P", 0, 0)
        old = queue.assign("first", robot, tick=0)
        self.assertTrue(queue.release(old, robot, tick=1))
        self.assertFalse(queue.release(old, robot, tick=1))
        self.assertEqual([record.order.id for record in queue.pending_snapshot()],
                         ["second", "first"])
        current = queue.assign("first", robot, tick=2)
        self.assertNotEqual(current, old)
        robot.transition(RobotState.WORKING)
        self.assertEqual(queue.active_for(robot.id).cargo_location, Location(0, 0))
        for action in (queue.pickup, queue.complete, queue.release):
            with self.subTest(action=action.__name__), self.assertRaisesRegex(ValueError, "stale"):
                action(old, robot, tick=2)
        self.assertEqual(queue.record("first").first_queue_tick, 0)
        self.assertEqual(queue.record("first").assignment, current)

    def test_release_after_pickup_uses_actual_cargo_cell_and_waits_for_clearance(self):
        warehouse = Warehouse([[CellKind.FLOOR] * 4 for _ in range(2)])
        queue = OrderQueue(warehouse, [parcel("O", (0, 0), (0, 3))])
        original, replacement = picker("A", 0, 0), picker("B", 1, 1)
        work = OrderWork(queue, [original, replacement])
        work.step(1)
        work.step(2)
        old = queue.record("O").assignment
        self.assertEqual(original.location, Location(0, 1))
        self.assertTrue(queue.release(old, original, tick=2))
        self.assertEqual(queue.record("O").cargo_location, Location(0, 1))
        wait = work.step(3)
        self.assertEqual(wait.assignments[0].robot_id, "B")
        self.assertEqual((wait.moves, wait.services), ((), ()))
        coordinator = MovementCoordinator(warehouse)
        coordinator.begin_tick(3, [original, replacement])
        coordinator.request([MoveIntent("A", original.layer, original.location, Location(0, 0))])
        coordinator.commit_batch()
        original.transition(RobotState.IDLE)
        pickup = work.step(4)
        self.assertEqual(pickup.services[0].status, OrderStatus.IN_PROGRESS)
        self.assertEqual(replacement.location, Location(0, 1))
        work.step(5)
        work.step(6)
        final = queue.record("O")
        self.assertEqual((final.status, final.assignee_id, final.completion_tick),
                         (OrderStatus.COMPLETED, "B", 6))
        self.assertIsNone(final.cargo_location)
        self.assertEqual(queue.pending_snapshot(), ())
        self.assertEqual(work.step(7).services, ())

    def test_invalid_order_models_and_endpoints(self):
        with self.assertRaisesRegex(ValueError, "scan requires"):
            Order("scan", OrderKind.SCAN, Location(0, 0), load="small")
        with self.assertRaisesRegex(ValueError, "legal service cell"):
            OrderQueue(self.warehouse, [parcel("far", destination=(1, 0))])
        with self.assertRaisesRegex(ValueError, "duplicate order"):
            OrderQueue(self.warehouse, [parcel("O"), parcel("O")])


class OrderWorkTests(unittest.TestCase):
    def test_baseline_fleet_delivers_and_scans_with_deterministic_results(self):
        path = Path(__file__).resolve().parents[1] / "scenarios" / "baseline.json"
        scenario = load_scenario(path)
        traces = []
        for reverse in (False, True):
            queue = OrderQueue(scenario.to_warehouse(), scenario.to_orders())
            fleet = scenario.to_fleet(capacity=20, battery=20)
            work = OrderWork(queue, reversed(fleet) if reverse else fleet,
                             faults=scenario.faults, seed=0)
            trace = []
            for tick in range(1, scenario.max_ticks + 1):
                trace.append(work.step(tick))
                if all(queue.record(spec.id).status is OrderStatus.COMPLETED for spec in scenario.orders):
                    break
            records = [queue.record(spec.id) for spec in scenario.orders]
            self.assertEqual([record.status for record in records], [OrderStatus.COMPLETED] * 3)
            self.assertEqual([record.assignee_id for record in records], ["P1", "F1", "D1"])
            self.assertEqual(sum(len(step.services) for step in trace), 5)
            self.assertTrue(all(robot.state is RobotState.IDLE for robot in fleet))
            traces.append(trace)
        self.assertEqual(traces[0], traces[1])

    def test_dock_scan_and_colocated_parcel_endpoints_use_legal_service_positions(self):
        warehouse = Warehouse([[CellKind.DOCK, CellKind.FLOOR]])
        queue = OrderQueue(warehouse, [
            parcel("parcel", (0, 0), (0, 0)), Order("scan", OrderKind.SCAN, Location(0, 0))
        ])
        robot = picker("P", 0, 1)
        drone = DroneScanner("D", Position(Location(0, 1), Layer.AIR), capacity=20, battery=20)
        work = OrderWork(queue, [robot, drone])
        first = work.step(1)
        self.assertEqual(first.moves, ())
        self.assertEqual(queue.record("scan").completion_tick, 1)
        self.assertEqual(queue.record("parcel").status, OrderStatus.IN_PROGRESS)
        second = work.step(2)
        self.assertEqual(second.moves, ())
        self.assertEqual(queue.record("parcel").completion_tick, 2)

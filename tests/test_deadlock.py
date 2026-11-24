import unittest

from warehouse_fleet.domain.grid import CellKind, Layer, Location, Position, Warehouse
from warehouse_fleet.domain.orders import Order, OrderKind, OrderQueue, OrderStatus
from warehouse_fleet.domain.robots import DroneScanner, EnergySettings, PickerRobot, RobotState
from warehouse_fleet.engine.deadlock import DeadlockResolver, detect_cycles, wait_dependencies
from warehouse_fleet.engine.faults import FaultSettings
from warehouse_fleet.engine.movement import MoveDecision, MoveIntent, MovementCoordinator
from warehouse_fleet.engine.work import OrderWork

FLOOR, BLOCKED, DOCK = CellKind.FLOOR, CellKind.BLOCKED, CellKind.DOCK


def picker(robot_id, row, column, *, battery=20):
    return PickerRobot(
        robot_id, Position(Location(row, column), Layer.GROUND),
        energy=EnergySettings(20, battery, 1, 5, 4),
    )


def parcel(order_id, start, goal):
    return Order(order_id, OrderKind.PARCEL, Location(*start), Location(*goal), "small")


def refusal(waiter, blocker, *, priority=0):
    intent = MoveIntent(waiter, Layer.GROUND, Location(0, 0), Location(0, 1), priority=priority)
    return MoveDecision(intent, "occupied at start of tick", blocker)


class DeadlockGraphTests(unittest.TestCase):
    def test_keep_both_refusals_until_a_move_commits_and_ignore_nontraffic_denials(self):
        eligible = ("A", "B", "C")
        primary = refusal("A", "B")
        alternate = refusal("A", "C")
        traffic = (primary, alternate, refusal("B", "A"), refusal("C", "A"))
        energy = MoveDecision(primary.intent, "insufficient energy")
        self.assertEqual(detect_cycles(wait_dependencies(traffic + (energy,), (), eligible)),
                         (("A", "B", "C"),))
        self.assertEqual(detect_cycles(wait_dependencies(traffic, (alternate.intent,), eligible)), ())
        self.assertEqual(detect_cycles(wait_dependencies(traffic, (), ("B", "C"))), ())
        self.assertEqual(detect_cycles(wait_dependencies((energy,), (), eligible)), ())

    def test_cycle_membership_and_disconnected_groups_are_deterministic(self):
        decisions = (refusal("A", "B"), refusal("B", "C"), refusal("C", "A"),
                     refusal("D", "E"), refusal("E", "D"), refusal("F", "D"), refusal("C", "D"))
        ids = tuple("ABCDEF")
        for order in (decisions, reversed(decisions)):
            self.assertEqual(detect_cycles(wait_dependencies(order, (), ids)),
                             (("A", "B", "C"), ("D", "E")))
        chain = (refusal("A", "B"), refusal("B", "C"))
        self.assertEqual(detect_cycles(wait_dependencies(chain, (), ids)), ())

    def test_gap_or_single_tick_does_not_confirm_but_repeated_membership_does(self):
        resolver = DeadlockResolver(Warehouse([[FLOOR]]))
        cycle = wait_dependencies((refusal("A", "B"), refusal("B", "A")), (), ("A", "B"))
        for tick, edges in ((1, cycle), (2, ()), (3, cycle), (5, cycle)):
            self.assertEqual(resolver.observe_progress(tick, edges, None, (), {}), ())
        event, = resolver.observe_progress(6, tuple(reversed(cycle)), None, (), {})
        self.assertEqual((event.kind, event.members), ("detected", ("A", "B")))
        self.assertEqual(resolver.observe_progress(7, cycle, None, (), {}), ())
        self.assertEqual(resolver.unresolved, (("A", "B"),))
        self.assertEqual(resolver.observe_progress(8, (), None, (), {}), ())
        self.assertEqual(resolver.unresolved, ())
        self.assertEqual(resolver.resolved_count, 0)

    def test_lower_priority_yields_first_and_refuge_coordinate_breaks_ties(self):
        warehouse = Warehouse([[FLOOR] * 4 for _ in range(3)])
        a, b = picker("A", 1, 1), picker("B", 1, 2)
        resolver = DeadlockResolver(warehouse)
        edges = wait_dependencies((refusal("A", "B"), refusal("B", "A", priority=5)), (), ("A", "B"))
        for tick in (1, 2):
            resolver.observe_progress(tick, edges, None, (), {})
        plan, events = resolver.propose_yield(
            {"B": b, "A": a}, {"A": Location(1, 2), "B": Location(1, 1)},
            lambda robot, route, members: True,
        )
        self.assertEqual((plan.robot_id, plan.route), ("B", (Location(1, 2), Location(0, 2))))
        self.assertEqual(events[0].kind, "yield_started")
        self.assertEqual(resolver.resolved_count, 0)

    def test_refuge_arrival_without_peer_progress_does_not_clear_unresolved_episode(self):
        warehouse = Warehouse([[FLOOR, FLOOR, DOCK], [FLOOR] * 3])
        a, b = picker("A", 1, 0), picker("B", 1, 1)
        a.transition(RobotState.WORKING)
        fleet = {"A": a, "B": b}
        objectives = {"A": Location(1, 1), "B": Location(1, 0)}
        resolver = DeadlockResolver(warehouse)
        edges = wait_dependencies((refusal("A", "B"), refusal("B", "A")), (), fleet)
        for tick in (1, 2):
            resolver.observe_progress(tick, edges, None, (), objectives)

        def safe(robot, route, members):
            return True

        plan, _ = resolver.propose_yield(fleet, objectives, safe)
        coordinator = MovementCoordinator(warehouse)
        coordinator.begin_tick(3, fleet.values())
        decision, = coordinator.request([MoveIntent(a.id, a.layer, a.location, plan.route[1])])
        self.assertTrue(decision.approved)
        self.assertEqual(resolver.observe_progress(3, (), plan, coordinator.commit_batch(), objectives),
                         ())
        hold, _ = resolver.propose_yield(fleet, objectives, safe)
        self.assertEqual(hold.route, (a.location,))
        interrupted, = resolver.observe_progress(4, (), hold, (), objectives)
        self.assertEqual(interrupted.kind, "interrupted")
        self.assertEqual(resolver.unresolved, (("A", "B"),))
        self.assertEqual(resolver.resolved_count, 0)
        self.assertEqual(resolver.propose_yield(fleet, objectives, safe), (None, ()))
        self.assertEqual(resolver.observe_progress(5, (), None, (), objectives), ())
        self.assertEqual(resolver.unresolved, ())


class DeadlockWorkTests(unittest.TestCase):
    def swap_fixture(self, *, with_drone=False):
        warehouse = Warehouse([[FLOOR] * 5, [BLOCKED, FLOOR, BLOCKED, BLOCKED, DOCK]])
        a, b = picker("A", 0, 1), picker("B", 0, 2)
        fleet = [b, a]
        orders = [parcel("east", (0, 1), (0, 3)), parcel("west", (0, 2), (0, 0))]
        if with_drone:
            fleet.insert(0, DroneScanner("D", Position(Location(0, 0), Layer.AIR),
                                        energy=EnergySettings(20, 20, 1, 5, 4)))
            orders.append(Order("scan", OrderKind.SCAN, Location(0, 4)))
        return OrderQueue(warehouse, orders), fleet, a, b

    def test_swap_yield_waits_for_real_progress_and_preserves_work(self):
        queue, fleet, a, b = self.swap_fixture(with_drone=True)
        work = OrderWork(queue, fleet)
        first = work.step(1)
        self.assertEqual(len(first.assignments), 3)
        self.assertEqual(work.step(2).deadlocks, ())
        detected, = work.step(3).deadlocks
        self.assertEqual((detected.kind, detected.members), ("detected", ("A", "B")))
        self.assertEqual((a.battery, b.battery), (20, 20))

        attempt = work.step(4)
        event, = attempt.deadlocks
        self.assertEqual((event.kind, event.robot_id, event.refuge), ("yield_started", "A", Location(1, 1)))
        self.assertEqual([move.robot_id for move in attempt.moves], ["A", "D"])
        self.assertEqual(queue.record("scan").status, OrderStatus.COMPLETED)
        self.assertEqual(work.deadlocks_resolved, 0)
        self.assertEqual(work.unresolved_deadlocks, (("A", "B"),))
        self.assertEqual((a.location, a.battery, b.location, b.battery),
                         (Location(1, 1), 19, Location(0, 2), 20))
        self.assertEqual(queue.record("east").assignment, first.assignments[0])
        self.assertIsNone(queue.record("east").cargo_location)

        progress = work.step(5)
        self.assertEqual([move.robot_id for move in progress.moves], ["B"])
        self.assertEqual(b.location, Location(0, 1))
        self.assertEqual([event.kind for event in progress.deadlocks], ["resolved"])
        self.assertEqual(work.deadlocks_resolved, 1)
        self.assertEqual(work.unresolved_deadlocks, ())
        for tick in range(6, 11):
            self.assertEqual(work.step(tick).deadlocks, ())
        self.assertEqual(work.deadlocks_resolved, 1)
        for record in (queue.record("east"), queue.record("west")):
            self.assertEqual(record.status, OrderStatus.COMPLETED)
        self.assertEqual(queue.pending_snapshot(), ())

    def test_bounded_swap_without_refuge_is_reported_once_and_never_counted(self):
        warehouse = Warehouse([[FLOOR, FLOOR], [DOCK, BLOCKED]])
        a, b = picker("A", 0, 0), picker("B", 0, 1)
        queue = OrderQueue(warehouse, [parcel("east", (0, 0), (0, 1)), parcel("west", (0, 1), (0, 0))])
        work = OrderWork(queue, [b, a])
        max_ticks = 7
        steps = [work.step(tick) for tick in range(1, max_ticks + 1)]
        self.assertEqual([event.kind for step in steps for event in step.deadlocks], ["detected"])
        self.assertTrue(all(not step.moves for step in steps))
        self.assertEqual(work.unresolved_deadlocks, (("A", "B"),))
        self.assertEqual(work.deadlocks_resolved, 0)
        self.assertEqual((a.battery, b.battery), (20, 20))
        self.assertEqual([queue.record(key).status for key in ("east", "west")],
                         [OrderStatus.IN_PROGRESS] * 2)

    def test_four_robot_cycle_is_detected_with_stable_membership(self):
        warehouse = Warehouse([[FLOOR, FLOOR], [FLOOR, FLOOR]])
        cells = ((0, 0), (0, 1), (1, 1), (1, 0))
        fleet = [PickerRobot(robot_id, Position(Location(*cell), Layer.GROUND), capacity=20, battery=20)
                 for robot_id, cell in zip("ABCD", cells)]
        orders = [parcel(robot.id, cells[i], cells[(i + 1) % 4]) for i, robot in enumerate(fleet)]
        work = OrderWork(OrderQueue(warehouse, orders), reversed(fleet))
        work.step(1)
        self.assertEqual(work.step(2).deadlocks, ())
        detected, = work.step(3).deadlocks
        self.assertEqual((detected.kind, detected.members), ("detected", ("A", "B", "C", "D")))
        self.assertEqual(work.step(4).moves, ())
        self.assertEqual(work.deadlocks_resolved, 0)

    def test_charging_travel_uses_affordable_victim_and_keeps_dock_claim(self):
        warehouse = Warehouse([[FLOOR] * 4 + [DOCK], [BLOCKED, BLOCKED, FLOOR, BLOCKED, BLOCKED]])
        traveller, worker = picker("A", 0, 1, battery=4), picker("B", 0, 2)
        queue = OrderQueue(warehouse, [parcel("west", (0, 2), (0, 0))])
        assignment = queue.assign("west", worker, tick=0)
        worker.transition(RobotState.WORKING)
        queue.pickup(assignment, worker, tick=0)
        work = OrderWork(queue, [worker, traveller])
        self.assertEqual(work.step(1).deadlocks, ())
        self.assertEqual(work.step(2).deadlocks[0].kind, "detected")
        attempted = work.step(3)
        self.assertEqual((attempted.deadlocks[0].robot_id, attempted.moves[0].target),
                         ("B", Location(1, 2)))
        self.assertEqual(work.step(4).deadlocks[0].kind, "resolved")
        self.assertEqual(work.dock_claims, {Location(0, 4): "A"})
        work.step(5)
        work.step(6)
        self.assertEqual((traveller.state, traveller.location, traveller.battery),
                         (RobotState.CHARGING, Location(0, 4), 1))
        work.step(7)
        self.assertEqual(traveller.battery, 5)
        self.assertEqual(queue.record("west").assignment, assignment)
        self.assertEqual(work.deadlocks_resolved, 1)

    def test_fault_interrupts_active_yield_without_counting_resolution(self):
        queue, fleet, a, _ = self.swap_fixture()
        work = OrderWork(queue, fleet, faults=FaultSettings(0.5, 2), seed=1444)
        for tick in range(1, 5):
            self.assertEqual(work.step(tick).faults, ())
        self.assertEqual(a.location, Location(1, 1))
        fault = work.step(5)
        self.assertEqual([event.robot_id for event in fault.faults], ["A"])
        self.assertEqual([event.kind for event in fault.deadlocks], ["interrupted"])
        self.assertEqual([move.robot_id for move in fault.moves], ["B"])
        self.assertEqual((a.location, a.battery, a.state), (Location(1, 1), 19, RobotState.FAULTED))
        self.assertEqual(queue.record("east").cargo_location, Location(1, 1))
        self.assertEqual(work.deadlocks_resolved, 0)
        self.assertEqual(work.unresolved_deadlocks, ())

    def test_simple_queue_and_unreachable_route_never_create_cycles(self):
        warehouse = Warehouse([[FLOOR, FLOOR, FLOOR, BLOCKED, FLOOR, DOCK]])
        a = PickerRobot("A", Position(Location(0, 0), Layer.GROUND), capacity=20, battery=20)
        b = PickerRobot("B", Position(Location(0, 1), Layer.GROUND), capacity=20, battery=20)
        queue = OrderQueue(warehouse, [
            parcel("blocked-by-idle", (0, 0), (0, 2)), parcel("unreachable", (0, 0), (0, 4)),
        ])
        work = OrderWork(queue, [a, b])
        for tick in range(1, 5):
            self.assertEqual(work.step(tick).deadlocks, ())
        self.assertEqual(queue.record("unreachable").status, OrderStatus.PENDING)
        self.assertEqual(work.unresolved_deadlocks, ())
        self.assertEqual(work.deadlocks_resolved, 0)

import sys
import unittest

from warehouse_fleet.domain.grid import CellKind, Layer, Location, Position, Warehouse
from warehouse_fleet.domain.robots import DroneScanner, HeavyForklift, PickerRobot
from warehouse_fleet.engine.navigation import RouteRecursionLimit, iterative_route, recursive_route

PLANNERS = (iterative_route, recursive_route)


class NavigationTests(unittest.TestCase):
    def setUp(self):
        self.start = Location(0, 0)
        self.picker = PickerRobot("P", Position(self.start, Layer.GROUND), capacity=20, battery=20)
        self.forklift = HeavyForklift("F", Position(self.start, Layer.GROUND), capacity=20, battery=20)
        self.drone = DroneScanner("D", Position(self.start, Layer.AIR), capacity=20, battery=20)

    def test_shortest_route_and_stable_tie_order(self):
        warehouse = Warehouse([[CellKind.FLOOR] * 3 for _ in range(3)])
        goal = Location(2, 2)
        expected = (self.start, Location(0, 1), Location(0, 2), Location(1, 2), goal)
        for planner in PLANNERS:
            with self.subTest(planner=planner.__name__):
                self.assertEqual(planner(warehouse, self.picker, self.start, goal), expected)
                self.assertEqual(
                    planner(warehouse, self.picker, self.start, self.start), (self.start,)
                )

    def test_narrow_aisle_and_blocked_terrain(self):
        warehouse = Warehouse([[CellKind.FLOOR, CellKind.NARROW_AISLE, CellKind.FLOOR]])
        goal = Location(0, 2)
        for planner in PLANNERS:
            with self.subTest(planner=planner.__name__):
                self.assertEqual(
                    planner(warehouse, self.picker, self.start, goal),
                    (self.start, Location(0, 1), goal),
                )
                self.assertIsNone(planner(warehouse, self.forklift, self.start, goal))
                blocked = Warehouse([[CellKind.FLOOR, CellKind.BLOCKED, CellKind.FLOOR]])
                self.assertIsNone(planner(blocked, self.picker, self.start, goal))
                self.assertEqual(
                    planner(blocked, self.drone, self.start, goal),
                    (self.start, Location(0, 1), goal),
                )

    def test_exclusion_and_unreachable_endpoints(self):
        warehouse = Warehouse([[CellKind.FLOOR] * 2 for _ in range(2)])
        for planner in PLANNERS:
            with self.subTest(planner=planner.__name__):
                self.assertEqual(
                    planner(warehouse, self.picker, self.start, Location(1, 1),
                            excluded={Location(0, 1)}),
                    (self.start, Location(1, 0), Location(1, 1)),
                )
                self.assertIsNone(planner(warehouse, self.picker, self.start, Location(0, 2)))
                self.assertIsNone(
                    planner(warehouse, self.picker, self.start, Location(1, 1),
                            excluded={Location(1, 1)})
                )

    def test_docks_are_endpoints_and_support_departure_on_both_layers(self):
        dock, far = Location(0, 1), Location(0, 2)
        warehouse = Warehouse([[CellKind.FLOOR, CellKind.DOCK, CellKind.FLOOR]])
        for planner in PLANNERS:
            for robot in (self.picker, self.drone):
                with self.subTest(planner=planner.__name__, robot=robot.id):
                    self.assertIsNone(planner(warehouse, robot, self.start, far))
                    self.assertEqual(planner(warehouse, robot, self.start, dock), (self.start, dock))
                    self.assertEqual(planner(warehouse, robot, dock, far), (dock, far))

    def test_recursion_exhaustion_is_distinct_from_unreachability(self):
        length = sys.getrecursionlimit() + 1
        warehouse = Warehouse([[CellKind.FLOOR] * length])
        goal = Location(0, length - 1)
        route = iterative_route(warehouse, self.picker, self.start, goal)
        self.assertIsNotNone(route)
        self.assertEqual(len(route), length)
        with self.assertRaises(RouteRecursionLimit):
            recursive_route(warehouse, self.picker, self.start, goal)

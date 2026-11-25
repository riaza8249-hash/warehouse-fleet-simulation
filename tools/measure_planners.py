"""Run the Task 4 planner comparison from the repository root."""

import platform
import statistics
import sys
import time
import tracemalloc

from warehouse_fleet.domain.grid import CellKind, Layer, Location, Position, Warehouse
from warehouse_fleet.domain.robots import PickerRobot
from warehouse_fleet.engine.navigation import RouteRecursionLimit, iterative_route, recursive_route


def main() -> None:
    origin = Location(0, 0)
    robot = PickerRobot("P", Position(origin, Layer.GROUND), capacity=20, battery=20)
    warehouse = Warehouse([[CellKind.FLOOR] * 20 for _ in range(20)])
    goal = Location(19, 19)
    expected = iterative_route(warehouse, robot, origin, goal)
    assert expected is not None and len(expected) - 1 == 38

    print(f"{platform.python_implementation()} {platform.python_version()} on "
          f"{platform.system()} {platform.machine()}, recursion limit {sys.getrecursionlimit()}")
    for planner in (iterative_route, recursive_route):
        samples = []
        for _ in range(21):
            start = time.perf_counter_ns()
            route = planner(warehouse, robot, origin, goal)
            samples.append(time.perf_counter_ns() - start)
            assert route == expected

        tracemalloc.start()
        try:
            assert planner(warehouse, robot, origin, goal) == expected
            _, peak = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()
        print(f"{planner.__name__}: 38 moves, median {statistics.median(samples):.0f} ns, "
              f"traced peak {peak} bytes")

    length = sys.getrecursionlimit() + 1
    corridor = Warehouse([[CellKind.FLOOR] * length])
    far = Location(0, length - 1)
    route = iterative_route(corridor, robot, origin, far)
    assert route is not None and len(route) == length
    try:
        recursive_route(corridor, robot, origin, far)
    except RouteRecursionLimit:
        print(f"{length}-cell corridor: iterative BFS succeeded, recursive BFS raised RouteRecursionLimit")
    else:
        raise AssertionError("expected recursive stack exhaustion")


if __name__ == "__main__":
    main()

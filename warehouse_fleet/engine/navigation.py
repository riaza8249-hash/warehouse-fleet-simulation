"""Deterministic breadth-first routing over shared traversal rules."""

from collections import deque
from collections.abc import Set

from ..domain.grid import CellKind, Location, Warehouse
from ..domain.robots import Robot

Route = tuple[Location, ...]


class RouteRecursionLimit(RuntimeError):
    """Recursive BFS exhausted the available Python call stack."""


def can_enter(
    warehouse: Warehouse, robot: Robot, location: Location, *, dock_goal: Location | None
) -> bool:
    """Check static entry eligibility with an optional permitted dock endpoint."""
    kind = warehouse.cells.get(location)
    return (
        kind is not None
        and robot.can_enter(kind)
        and (kind is not CellKind.DOCK or location == dock_goal)
    )


class _BreadthFirstSearch:
    def __init__(
        self, warehouse: Warehouse, robot: Robot, start: Location, goal: Location,
        excluded: Set[Location],
    ) -> None:
        self.warehouse = warehouse
        self.robot = robot
        self.goal = goal
        self.excluded = excluded
        self.frontier: deque[Location] = deque()
        self.parent: dict[Location, Location | None] = {}
        if goal not in excluded and can_enter(warehouse, robot, start, dock_goal=start):
            if can_enter(warehouse, robot, goal, dock_goal=goal):
                self.frontier.append(start)
                self.parent[start] = None

    def expand(self, current: Location) -> None:
        for neighbour in self.warehouse.neighbours(current):
            if neighbour in self.parent or neighbour in self.excluded:
                continue
            if can_enter(self.warehouse, self.robot, neighbour, dock_goal=self.goal):
                self.parent[neighbour] = current
                self.frontier.append(neighbour)

    def route(self) -> Route:
        path = []
        current: Location | None = self.goal
        while current is not None:
            path.append(current)
            current = self.parent[current]
        return tuple(reversed(path))


def iterative_route(
    warehouse: Warehouse, robot: Robot, start: Location, goal: Location, *,
    excluded: Set[Location] = frozenset(),
) -> Route | None:
    """Return a shortest route including both endpoints, or None if unreachable."""
    search = _BreadthFirstSearch(warehouse, robot, start, goal, excluded)
    while search.frontier:
        current = search.frontier.popleft()
        if current == goal:
            return search.route()
        search.expand(current)
    return None


def _recursive_step(search: _BreadthFirstSearch) -> Route | None:
    if not search.frontier:
        return None
    current = search.frontier.popleft()
    if current == search.goal:
        return search.route()
    search.expand(current)
    return _recursive_step(search)


def recursive_route(
    warehouse: Warehouse, robot: Robot, start: Location, goal: Location, *,
    excluded: Set[Location] = frozenset(),
) -> Route | None:
    """Evaluate the same BFS with one recursive call per expansion."""
    search = _BreadthFirstSearch(warehouse, robot, start, goal, excluded)
    try:
        return _recursive_step(search)
    except RecursionError as error:
        raise RouteRecursionLimit("recursive BFS exhausted the Python call stack") from error
